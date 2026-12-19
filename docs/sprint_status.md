# Sprint status — Warmastered x64 reliability

Master `ad419e8`. Scope: `docs/chest_pilot.md`. Phase: **offline first reports complete and machine-verified**; the live-game session is queued, not run.

## Result per track (first report)

| Track | Reproducible result | Evidence (file:line / run) | Offline verdict | Next experiment |
|---|---|---|---|---|
| **A** — legacy research | war-is-here is **32-bit** (`abi_thiscall`, i686); only symbol names / call-chain shape transfer to x64. `/pickup_item` → `gfc::Player::pickupItem` (companions `pickupItem_2`, `Inventory::addItem`). Soul balance **missing**, persistent object state **partial**, chest events **collision-level only**. | [docs/track_a_war_is_here.md](track_a_war_is_here.md) (pin `3a7ea4f`) | pass (trace) | Resolve ONE x64 signature for `pickupItem`/`Inventory::addItem` in the running game. |
| **B** — soul stability | Recorder does never-list-order selection, per-`(build,pid,create_time)` session keying, exit→detach→relaunch state machine, exact JSONL schema. `tools/stable.py` opens one PID + menu reload only + `stable[0]`, so it cannot prove cold-start. | [runtime/mem/recorder.py](../runtime/mem/recorder.py), [tests/test_recorder.py](../tests/test_recorder.py) — 17/17 | pass (offline) | Live matrix [docs/soul_balance_acceptance.md](soul_balance_acceptance.md) scenarios 1–9. |
| **C** — chest detection | DLL confirm gate accepted **any** 0→1 byte in the ±0x80 window (false positive proven). **Fixed**: the DLL now emits `confirmed:false` *candidates* only; the host credits a check only on `confirmed:true` (save-diff `Triggered` absent→true). Save-diff fallback detects both hotel chests `(2,6,342)` and `(260,1,16)`. | [scan.rs](../runtime/dll/native/src/scan.rs) tests — 5/5; [confirm.py](../runtime/dll/host/confirm.py) + [tests/test_confirm.py](../tests/test_confirm.py); `tools save-diff` | pass (bug fixed) | Live DLL-vs-save-diff matrix (idle/combat/soul/unrelated-chest/reload/re-entry/fresh-process); wire save-diff confirmation into the live host. |
| **D** — AP delivery | Catalog-miss persisted and recovered **without a second opening**; pending/sent/confirmed scoped by `(seed, team, slot, location_id)`; repeated observation = one credited check. **Native ack/rescan** added: the DLL re-delivers un-acked opens on reconnect and the host acks each received open, closing the dropped-connection gap. | [ap/state.py](../ap/state.py), [ap/reconcile.py](../ap/reconcile.py), [scan.rs](../runtime/dll/native/src/scan.rs) `PENDING_ACK`, [handler.py](../runtime/dll/host/handler.py) — 13/13 + ack tests | pass (offline) | Live: local AP server + dropped-connection test. |

Offline suite total: **39 Python tests + 6 Rust tests pass**; `runtime.dll --no-ap --simulate-open` emits `CHECK Seraphim Hotel Life Chest 1 (AP 2000)` (candidates are logged, never credited).

## Shared JSONL schema (reconciled)

```
build, session, save, action, expected, observed, source, timestamp, verdict
```

`verdict ∈ {pass, fail, untested}`. B settled on `save`; D had emitted `save alias` (literal space) — standardized to `save` in [ap/verdict.py](../ap/verdict.py).

## Consolidated offline matrix

`python -m runtime.dll.host.offline_matrix [--out recordings/offline_verdicts.jsonl]`
renders the **single** offline pass/fail/untested table: 5 save-diff confirmation
rows (C) + 6 delivery-reconciliation rows (D) = **11/11 pass**, written to
`recordings/offline_verdicts.jsonl` (gitignored). B's soul rows are live-only.

## Acceptance gate (zero wrong readings / false checks / missed events before enabling)

- **DLL location channel** — candidate-only now: the emit-level false positive is fixed (candidate/confirm split). Still **not enabled** as a check source until save-diff confirmation is wired into the live host and the full matrix passes.
- **Save-diff channel** — 2/2 hotel chests confirmed; carries an explicit save-latency caveat (an open is only visible once the game writes a slot).
- **`soul_count` row** — `enabled: true` in `targets.json`, but type (float) and pointer path are still hypotheses; do not rely on it in production until B's live matrix passes.
- **Missed events (DLL→host)** — closed by native ack/rescan: un-acked opens are re-delivered on reconnect and each received open is acked; the live drop test is still pending.

## Environment fixes this session

- Repaired the workspace ACL (missing `WRITE_OWNER` on `C:\dev\github\darkside_arch` → added the signed-in user's full-control entry; verified). Recovery: `C:\dev\github\acl-recovery\`.
- Installed `websockets 14.2` (was missing from the venv; `psutil 6.1.1` already present).

## Live-game checklist (queued — coordinated session)

1. Launch Darksiders Warmastered x64, inject `darkside_arch.dll`.
2. **A**: resolve a `pickupItem`/`Inventory::addItem` signature; run the grant proof (valid, invalid, duplicate receipt, native chest reward still fires).
3. **B**: run soul matrix 1–9 (HUD earn/spend/reload, two fresh launches, post-reboot held-out + second save).
4. **C**: wire save-diff confirmation into the live host, then replay the DLL-vs-save-diff matrix; measure misses / false positives / CPU / delay.
5. **D**: local AP server + recording client; DLL→host dropped-connection test.
