# Track A — war-is-here `/pickup_item` trace + x64 adapter spec

First-report artifact. Scope: Darksiders Warmastered (Steam app 462780) x64 reliability sprint.
This document pins war-is-here, traces `/pickup_item` end to end, reports exposed/missing
capabilities, and gives a written x64 adapter spec + a grant-proof plan (live-game steps are
queued, not run).

## 0. Pin

| | |
|--|--|
| Repo | https://github.com/whatisaphone/war-is-here |
| Revision | `3a7ea4ff2a7c92321b6cc0a979da4df8576a643a` ("v0.3.2", John Simon, 2021-02-14) |
| Branch | `master` (default) |
| Build target | `nightly-2020-10-07-i686-pc-windows-msvc` (README, "Set the toolchain") |
| Binary model | 32-bit x86: `#![feature(abi_thiscall)]` (`crates/aether/src/lib.rs`), `unsafe extern "thiscall"` throughout `crates/darksiders1-sys/src/symbols.rs`, offsets `Text(0x…)`/`Data(0x…)` in the 0x000000–0xFFFFFF range |
| Bindings source | `darksiders1.pdb`, shipped with the older 32-bit Warmastered build the mod targets, via `pdbindgen` (`crates/darksiders1-sys/README.md`) |

**Relationship to the vendored repo.** `tools/vendor/war` is a git clone of
`https://github.com/whatisaphone/war.git` (confirmed by `.git/config` remote, HEAD
`8bdbc5b4915d3adb59d1f810590795f318c14942`). That is the **`war` save/asset codec**, a **sibling**
of `war-is-here`, not the same codebase: same author (John Simon / whatisaphone), same "war"
branding, both Rust, and both carry a partial reimplementation of the Vigil engine source under
`darksiders1/code/vigil/...` — but different remotes, different crate layout
(`crates/war` + `crates/war-cli` vs `crates/aether` + `crates/darksiders1-sys` + `crates/horseman`
+ `crates/d3d11`), no shared history, and different purpose (offline `.sav`/asset codec vs
in-process injection mod).

## 1. `/pickup_item` chain (mod wrapper vs game function)

Command text → observed inventory change. All paths relative to repo root at the pinned SHA.

1. **Registration / dispatch** — `crates/aether/src/commands/mod.rs`:
   `COMMANDS` array contains `"/pickup_item"`; `run()` matches `"pickup_item" => pickup_item::run(message)`.
   Console strips the leading `/` in `commands/console.rs::run_command_inner` before calling
   `commands::run`. A debug-only TCP listener (`commands/control.rs`, port 43508) also calls
   `commands::run`. *(mod wrapper — not a game function)*

2. **Argument parsing** — `crates/aether/src/commands/pickup_item.rs::parse()`:
   `split_ascii_whitespace()`, drops token 0 (the command), token 1 is `classname` (the item path,
   e.g. `bfg_sentinel/weapon_bfg_sentinel`). *(mod wrapper)*

3. **Deferral onto the game thread** — `pickup_item.rs::run()` pushes `go(&args)` onto
   `hooks::ON_POST_UPDATE_QUEUE` (`crates/aether/src/hooks.rs`,
   `Mutex<Option<VecDeque<Box<dyn FnOnce() + Send>>>>`). The queue is drained inside the detoured
   `gfc__OblivionGame__update` hook (`hooks.rs::hook::gfc__OblivionGame__update`) *before* calling the
   trampoline, so pickup executes on the game's update thread, not the console/UI thread.
   *(mod wrapper around the real `OblivionGame::update`, `Text(0xe8d960)`)*

4. **Item lookup (real game calls)** — `pickup_item.rs::go()`:
   - `gfc::HString::from_str(&classname)` → `gfc__HString__HString_3` `Text(0xa6e550)` (from `*const i8`).
   - `gfc::Singleton::<gfc::ClassRegistry>::get_instance()` → reads the singleton handle
     `gfc__Singleton_gfc__ClassRegistry_…_InstanceHandle` `Data(0xa4230)`.
   - `class_registry.class_for_name(&classname, true)` → `gfc__ClassRegistry__classForName`
     `Text(0xa16e50)` (`this`, `*const HString`, `bool`, `bool` → `*mut Class`).
   - `class.new_instance()` (vtable call) and `gfc::object_safecast::<gfc::Item>` narrow the result
     to an `Item` (`gfc__Item___Class` `Data(0x56bc10)`); non-Item → `"object is not an Item"`.

5. **Player ownership (mod helper reads a real field)** — `pickup_item.rs::go()`:
   `gfc::OblivionGame::get_instance()` → `Darksiders::get_player_actor()` (both in
   `crates/aether/src/darksiders1/code/vigil/darksiders/client/darksiders.rs`). `get_player_actor`
   reads `self.inner.mPlayerActor.ptr()` — a direct member access, *not* a game function call.
   The `OblivionGame` singleton handle is `gfc__Singleton_gfc__Darksiders_…_InstanceHandle`
   `Data(0xa1afc)`.

6. **Pickup operation (real game call)** — `crates/aether/src/darksiders1/code/vigil/darksiders/world/actor/player/mod.rs`:
   `Player::pickup_item(item)` → `target::gfc__Player__pickupItem(self, item)` → the real game function
   `gfc::Player::pickupItem` `Text(0x83ab00)` (`this`, `AutoRef<Item>`). Companion game functions:
   `gfc__Player__pickupItem_2` `Text(0x849000)` (`AutoRef<ItemActor>`, in-world pickup) and
   `gfc__Inventory__addItem` `Text(0x81bdd0)` (`AutoRef<Item> -> bool`, the inventory mutation).

7. **Observed inventory change** — not instrumented by the mod; pickup is fire-and-forget. The
   observable is the game's normal acquisition path (HUD + `Inventory::addItem` internally). The mod
   reports only `"OK"` / `"class not found"` / `"object is not an Item"` (`commands/mod.rs` +
   `println!` in `pickup_item.rs`).

## 2. Exposed vs missing (war-is-here source)

| Capability | Status | Evidence |
|--|--|--|
| Soul balance | **missing** | `world/actor/player/playerstattracker.rs` exposes only `number_of_kills_on_bird`, `total_game_time`, `delta_time`, `total_game_time_precise`. No currency/soul getter, though `PlayerStatTracker` (and presumably its soul field) is in the PDB types. |
| Persistent object state | **partial** | `gfc__SaveData__setValue` `Text(0x99d580)` and `gfc__DSSaveGameManager__saveGame` `Text(0x294fa0)` are bound *and* detoured (`hooks.rs` → `log_events::hook_savedata_set_value` / `hook_dssavegamemanager_save_game`). Writes/save events are observable, but there is no typed reader of a `WorldObject`'s `Triggered`/`Destroyed`/`Open`/`Persisting` flags — that lives in the sibling `war` codec and this repo's `save-diff`. |
| Chest events | **exposed (collision level)** | `gfc__DetectorRegion__bodyEntered` `Text(0x9c58b0)` / `bodyExited` `Text(0x9c5ba0)` are bound and detoured (`hooks.rs`). These are body-enter/exit detector-region events (candidate chest signal), **not** a persistent "chest opened" flag. |

## 3. x64 adapter spec (item 2)

No legacy addresses, no assumed struct layouts, no console-port assumptions. Return `unavailable`
on unknown builds, menus, and transitions. Three ops, reusing only verified game behavior:

1. `available_player() -> PlayerRef | unavailable`
   Resolve the live player through the game's own object model (OblivionGame singleton →
   `mPlayerActor`), same shape as `darksiders.rs::get_player_actor`. On x64 the singleton/offset is
   re-derived by signature scan or an already-mapped stable pointer chain (`tools/stable.py`), never
   taken from war-is-here. Gate on: build fingerprint (exe hash/PE timestamp) match, in-game state
   (not main menu / loading), `mPlayerActor != null`. Otherwise `unavailable`.

2. `lookup_item(path) -> ItemRef | not_found`
   Mirror `pickup_item.go()`: `HString(path)` → `ClassRegistry::classForName(path, true)` →
   `new_instance()` → safecast to `Item`. Requires re-derived x64 locations of the `ClassRegistry`
   singleton, `classForName`, the `new_instance` vtable, and the `Item` class — all from signature
   scan, not war-is-here's `Data(0xa4230)` / `Text(0xa16e50)`.

3. `grant(item) -> { before, after, ok } | unavailable`
   Call the real `Player::pickupItem(item)` (x64 re-derived, not `Text(0x83ab00)`), then read back a
   verified observable (the repo's already-mapped `soul_count` row or a per-item inventory counter
   via `targets.json`). Observable result = a before/after change in that verified marker, **not**
   "the call returned". No auto-retry of an ambiguous grant.

Glue is minimal: this is `runtime/dll` + a new grant path that resolves Player + ClassRegistry on
x64 and calls the real `Player::pickupItem`; the save/chest side stays as-is.

### x64 addresses found so far

`python -m tools symbols` recovers 976 script methods by name from the current exe (see
[tools/README.md](../tools/README.md#symbols)); the table is `docs/symbols_x64.json`.

| Adapter need | Status |
|--|--|
| Live `Player` | found: `[[exe + 0x32D7328] + 0x280]`, from `Actor.getPlayer`; read by `python -m tools game` |
| `ClassRegistry` instance, `classForName` | found (inferred from a call pattern shared by all 976 registrations) |
| `Inventory.addItem` | found by name |
| Soul balance (`Player.getSouls` / `addSouls` / `removeSouls`) | found by name; `getSouls` returns a float at `Player + 0x7B0` |
| `Player::pickupItem` | **not found**: not script-exposed. Candidates are the unnamed callers of `Inventory.addItem` in the Player code range: `0xA7BD10`, `0xA88910` (`0xA861E0` is `Player.triggerHavocForm`) |

All static analysis; none of it has been called or read in the running game yet.

### Wrapper order

Each stage needs the one before it proven in game.

1. **Read** (built, needs a live check): `tools/game.py`. The playtest **Soul balance** panel records this reading next to the old `soul_count` one.
2. **Call on the game thread**: find x64 `OblivionGame::update` and run queued work from it, as war-is-here does. Calling from the DLL's own thread is not safe.
3. **Low-risk calls**: `Player.addSouls`, then compare HUD, reload and save.
4. **Item grants**: `classForName` → new instance → `Player::pickupItem` or `Inventory.addItem`, using the grant proof plan below.

## 4. Grant proof plan (item 3) — needs live game (queued, not run)

Disposable checkpoint (new slot; Crossroads-after-Vulgrim). For one mapped grant:

1. Record inventory + UI before (`save-brief`/HUD + `targets.json` mapped rows).
2. Grant via the adapter; record HUD + inventory marker immediately.
3. Reload the save (same process, then a fresh launch) and confirm persistence.
4. Invalid item: `lookup_item("garbage/path")` → `not_found`, no state change.
5. Duplicate AP receipt: grant an already-owned item twice → second grant must be idempotent
   (no double count / no crash) — record whether the game itself rejects or stacks it.
6. Separately confirm the **native chest reward still occurs** after the grant (open the Seraphim
   Hotel Life Chest 1, `save_object` overworld r=2 L=6 obj=342 `Triggered`): granting an item alone
   does not establish replacement — the native chest open must still fire its own reward.
7. Any ambiguous result → stop and report, do not retry automatically.

Live steps require the game running; flagged for the coordinated session (game is installed at
`C:\Program Files (x86)\Steam\steamapps\common\Darksiders Warmastered Edition`, not currently
running).
