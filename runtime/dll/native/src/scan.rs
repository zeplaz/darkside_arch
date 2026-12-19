//! In-process heap scan for Keen ObjectID+RegionID+LayerID triples.
//!
//! When a byte in a small window around a newly seen triple flips 0→1, we treat
//! that as the chest/object open (mirrors mem-path RAM DUMP heuristics).

use std::collections::{HashMap, HashSet};
use std::mem;
use std::ptr;
use std::sync::Mutex;

use serde::Deserialize;
use windows::Win32::System::Memory::{
    VirtualQuery, MEM_COMMIT, MEMORY_BASIC_INFORMATION, PAGE_EXECUTE_READWRITE,
    PAGE_EXECUTE_WRITECOPY, PAGE_READWRITE, PAGE_WRITECOPY,
};

const WINDOW: isize = 0x80;
const MAX_ANCHORS_PER_WATCH: usize = 64;

#[derive(Debug, Clone, Deserialize)]
pub struct Watch {
    pub region_id: u32,
    pub layer_id: u32,
    pub object_id: u32,
    #[serde(default = "default_triggered")]
    pub value_key: String,
}

fn default_triggered() -> String {
    "Triggered".into()
}

#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct OpenEvent {
    pub region_id: u32,
    pub layer_id: u32,
    pub object_id: u32,
    pub value_key: String,
    /// A nearby 0→1 is a *candidate*, not proof. The DLL scans memory and
    /// cannot localize the save's `Triggered` flag (an hstring, not a single
    /// byte), so it never confirms. Confirmation comes from persistent state
    /// via save-diff (`Triggered` absent→true) in the host.
    pub confirmed: bool,
}

impl OpenEvent {
    /// The only event shape the DLL is allowed to emit: a candidate.
    pub fn candidate(
        region_id: u32,
        layer_id: u32,
        object_id: u32,
        value_key: String,
    ) -> Self {
        Self {
            region_id,
            layer_id,
            object_id,
            value_key,
            confirmed: false,
        }
    }
}

#[derive(Clone)]
struct AnchorState {
    addr: usize,
    /// Bytes at [addr-WINDOW, addr+4+WINDOW) from the last sample where the
    /// ObjectID dword sat at ``addr``.
    prev: Vec<u8>,
    armed: bool,
}

static STATES: Mutex<Option<HashMap<(u32, u32, u32), Vec<AnchorState>>>> = Mutex::new(None);
static REPORTED: Mutex<Option<HashSet<(u32, u32, u32)>>> = Mutex::new(None);
/// Opens emitted but not yet acknowledged by the host. Re-delivered on
/// reconnect so a dropped connection cannot lose a check.
static PENDING_ACK: Mutex<Option<HashMap<(u32, u32, u32), OpenEvent>>> = Mutex::new(None);

fn mark_pending(key: (u32, u32, u32), event: OpenEvent) {
    let mut guard = PENDING_ACK.lock().unwrap_or_else(|e| e.into_inner());
    let map = guard.get_or_insert_with(HashMap::new);
    map.insert(key, event);
}

/// Snapshot of opens the host has not acked yet (for reconnect resend).
pub fn pending_opens() -> Vec<OpenEvent> {
    let guard = PENDING_ACK.lock().unwrap_or_else(|e| e.into_inner());
    match &*guard {
        Some(map) => map.values().cloned().collect(),
        None => Vec::new(),
    }
}

/// Acknowledge an open the host received. Returns true if it was pending.
pub fn ack_open(region_id: u32, layer_id: u32, object_id: u32) -> bool {
    let mut guard = PENDING_ACK.lock().unwrap_or_else(|e| e.into_inner());
    let map = guard.get_or_insert_with(HashMap::new);
    map.remove(&(region_id, layer_id, object_id)).is_some()
}

fn is_writable_protect(p: u32) -> bool {
    // Ignore modifier bits (GUARD, NOCACHE, …); match the base protect.
    if p & 0x100 != 0 {
        // PAGE_GUARD — touching these can raise STATUS_GUARD_PAGE_VIOLATION.
        return false;
    }
    let base = p & 0xFF;
    base == PAGE_READWRITE.0
        || base == PAGE_EXECUTE_READWRITE.0
        || base == PAGE_WRITECOPY.0
        || base == PAGE_EXECUTE_WRITECOPY.0
}

fn pack_triple(object_id: u32, region_id: u32, layer_id: u32) -> [u8; 12] {
    let mut out = [0u8; 12];
    out[0..4].copy_from_slice(&object_id.to_le_bytes());
    out[4..8].copy_from_slice(&region_id.to_le_bytes());
    out[8..12].copy_from_slice(&layer_id.to_le_bytes());
    out
}

fn find_triples(object_id: u32, region_id: u32, layer_id: u32) -> Vec<usize> {
    let needle = pack_triple(object_id, region_id, layer_id);
    // `needle` is a local on this thread's stack; without this, the scanner
    // matches its own needle every poll and reports a false 0→1 "open".
    let needle_addr = needle.as_ptr() as usize;
    let mut hits = Vec::new();
    let mut address = 0usize;
    loop {
        let mut mbi = MEMORY_BASIC_INFORMATION::default();
        let got = unsafe {
            VirtualQuery(
                Some(address as *const _),
                &mut mbi,
                mem::size_of::<MEMORY_BASIC_INFORMATION>(),
            )
        };
        if got == 0 {
            break;
        }
        let base = mbi.BaseAddress as usize;
        let size = mbi.RegionSize;
        let next = base.saturating_add(size);
        if next <= address {
            break;
        }

        if mbi.State == MEM_COMMIT && is_writable_protect(mbi.Protect.0) && size >= 12 {
            let region_end = base.saturating_add(size);
            if needle_addr >= base && needle_addr < region_end {
                // our own stack — skip
                address = next;
                continue;
            }
            let slice = unsafe { std::slice::from_raw_parts(base as *const u8, size) };
            let mut off = 0usize;
            while off + 12 <= slice.len() {
                if slice[off..off + 12] == needle {
                    hits.push(base + off);
                    if hits.len() >= MAX_ANCHORS_PER_WATCH {
                        return hits;
                    }
                    off += 4;
                } else {
                    off += 4; // dword-aligned search
                }
            }
        }
        address = next;
    }
    hits
}

fn read_window(addr: usize) -> Option<Vec<u8>> {
    let start = addr.checked_sub(WINDOW as usize)?;
    let len = (WINDOW as usize) * 2 + 12;
    // VirtualQuery to ensure readable
    let mut mbi = MEMORY_BASIC_INFORMATION::default();
    let got = unsafe {
        VirtualQuery(
            Some(start as *const _),
            &mut mbi,
            mem::size_of::<MEMORY_BASIC_INFORMATION>(),
        )
    };
    if got == 0 || mbi.State != MEM_COMMIT {
        return None;
    }
    let end = start + len;
    let region_end = (mbi.BaseAddress as usize).saturating_add(mbi.RegionSize);
    if end > region_end {
        return None;
    }
    let mut buf = vec![0u8; len];
    unsafe {
        ptr::copy_nonoverlapping(start as *const u8, buf.as_mut_ptr(), len);
    }
    Some(buf)
}

fn zero_to_one(prev: &[u8], cur: &[u8]) -> bool {
    if prev.len() != cur.len() {
        return false;
    }
    prev.iter().zip(cur.iter()).any(|(&p, &c)| p == 0 && c == 1)
}

pub fn poll_opens(watches: &[Watch]) -> Vec<OpenEvent> {
    let mut out = Vec::new();
    let mut states_guard = STATES.lock().unwrap_or_else(|e| e.into_inner());
    if states_guard.is_none() {
        *states_guard = Some(HashMap::new());
    }
    let states = states_guard.as_mut().unwrap();

    let mut reported_guard = REPORTED.lock().unwrap_or_else(|e| e.into_inner());
    if reported_guard.is_none() {
        *reported_guard = Some(HashSet::new());
    }
    let reported = reported_guard.as_mut().unwrap();

    for w in watches {
        // Note: region/layer/object order (NOT object/region/layer) so the key
        // tuple's memory layout never matches the packed scan needle — otherwise
        // the dedup maps on the heap self-match and fire false "open"s.
        let key = (w.region_id, w.layer_id, w.object_id);
        if reported.contains(&key) {
            continue;
        }
        let hits = find_triples(w.object_id, w.region_id, w.layer_id);
        let entry = states.entry(key).or_default();

        let hit_set: HashSet<usize> = hits.iter().copied().collect();
        entry.retain(|a| hit_set.contains(&a.addr));

        for addr in hits {
            let Some(cur) = read_window(addr) else {
                continue;
            };
            if let Some(anchor) = entry.iter_mut().find(|a| a.addr == addr) {
                if anchor.armed && zero_to_one(&anchor.prev, &cur) {
                    reported.insert(key);
                    let ev = OpenEvent::candidate(
                        w.region_id,
                        w.layer_id,
                        w.object_id,
                        w.value_key.clone(),
                    );
                    mark_pending(key, ev.clone());
                    out.push(ev);
                    anchor.prev = cur;
                    break;
                }
                anchor.prev = cur;
                anchor.armed = true;
            } else if entry.len() < MAX_ANCHORS_PER_WATCH {
                entry.push(AnchorState {
                    addr,
                    prev: cur,
                    armed: false, // second sample arms 0→1 detection
                });
            }
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    /// ``read_window`` captures WINDOW bytes before the anchor and WINDOW+12
    /// bytes after it (scan.rs:126-128), so every sample is exactly this long.
    fn window_len() -> usize {
        (WINDOW as usize) * 2 + 12
    }

    /// Two identical windows except byte ``flip_at`` goes ``from -> to``.
    fn windows_with_flip(flip_at: usize, from: u8, to: u8) -> (Vec<u8>, Vec<u8>) {
        let mut prev = vec![0u8; window_len()];
        let mut cur = prev.clone();
        prev[flip_at] = from;
        cur[flip_at] = to;
        (prev, cur)
    }

    /// The decision predicate ``poll_opens`` calls at scan.rs:193 is
    /// ``zero_to_one(&anchor.prev, &cur)``. It checks the WHOLE ±0x80 window,
    /// not the ``Triggered`` flag. This test proves the failure mode: an
    /// unrelated byte flipping 0→1 anywhere in the window is a confirmed check.
    ///
    /// The ObjectID dword sits at bytes [128, 132). Byte 0 is 128 bytes BEFORE
    /// the anchor — it cannot be the chest's ``Triggered`` flag — yet it fires.
    #[test]
    fn unrelated_byte_flip_inside_window_emits_a_check() {
        let (prev, cur) = windows_with_flip(0, 0, 1);
        assert!(
            zero_to_one(&prev, &cur),
            "a byte 128 bytes before the anchor, unrelated to Triggered, still \
             satisfies the detector's 0→1 predicate"
        );
    }

    /// No window offset is special: every byte position can fire the detector.
    #[test]
    fn every_offset_in_the_window_can_fire() {
        for off in [0usize, 1, 5, 127, 128, 132, 200, window_len() - 1] {
            let (prev, cur) = windows_with_flip(off, 0, 1);
            assert!(zero_to_one(&prev, &cur), "offset {off} fires");
        }
    }

    /// Controls: the predicate is a single-bit 0→1 edge detector, nothing more.
    #[test]
    fn only_a_zero_to_one_edge_fires() {
        let prev = vec![0u8; window_len()];
        let cur = prev.clone();
        assert!(!zero_to_one(&prev, &cur), "no change must not fire");

        // 0 -> 2: a counter/timer byte incrementing past 1 is silently missed.
        let (prev, cur) = windows_with_flip(0, 0, 2);
        assert!(!zero_to_one(&prev, &cur));

        // 1 -> 0: a flag being cleared (true -> false) is silently missed.
        let (prev, cur) = windows_with_flip(0, 1, 0);
        assert!(!zero_to_one(&prev, &cur));
    }

    /// The Keen flag is an hstring ``"true"`` (see the decoded saves:
    /// ``SaveValue.Key = "Triggered", SaveValue.Value = "true"``), not a single
    /// memory byte. Nothing in scan.rs ties the 0→1 edge to that value, so the
    /// detector cannot distinguish the flag from any neighbouring byte.
    #[test]
    fn packed_needle_layout_matches_documented_triples() {
        // Needle is object_id | region_id | layer_id (LE), scan.rs:66-71.
        let needle = pack_triple(342, 2, 6);
        assert_eq!(&needle[0..4], &342u32.to_le_bytes()[..]);
        assert_eq!(&needle[4..8], &2u32.to_le_bytes()[..]);
        assert_eq!(&needle[8..12], &6u32.to_le_bytes()[..]);
    }

    /// The DLL's memory 0→1 is only ever a *candidate*: even a synthetic
    /// unrelated byte flip can fire the loose predicate (see the tests above),
    /// so no DLL event may claim `confirmed`. Confirmation is save-diff's job.
    #[test]
    fn dll_nearby_edge_is_candidate_never_confirmed() {
        let ev = OpenEvent::candidate(2, 6, 342, "Triggered".into());
        assert!(
            !ev.confirmed,
            "the DLL must never emit a confirmed check from a nearby 0→1"
        );
    }

    /// The DLL re-delivers un-acked opens on reconnect; the host ack removes
    /// them from the pending set, so a re-delivered open is exactly-once.
    #[test]
    fn pending_ack_roundtrip() {
        mark_pending((2, 6, 342), OpenEvent::candidate(2, 6, 342, "Triggered".into()));
        assert_eq!(pending_opens().len(), 1);
        assert!(ack_open(2, 6, 342));
        assert!(pending_opens().is_empty());
        assert!(!ack_open(2, 6, 342), "second ack is a no-op");
    }
}
