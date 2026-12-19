# Warmastered x64 reliability sprint

Master ad419e8. Our scope is game tooling and the AP client. Sacha owns world logic. Run A–D in parallel. First report from each agent should give one reproducible result, evidence location, remaining uncertainty and next experiment. No full playthrough required.

## A · Legacy command research and x64 feature parity

Start with [War Is Here](https://github.com/whatisaphone/war-is-here). Pin a revision. Its README documents /pickup_item with an item path. Actual receiver, method and 2026 equivalent remain unverified.

1. Trace command registration → argument parsing → item lookup → game/player ownership → pickup operation → observed inventory change. Cite source files and symbols at each step. Distinguish mod wrappers from game functions. Check whether the same source already exposes soul balance, persistent object state or chest events. Report missing capabilities explicitly.
2. Define a small x64 adapter for available player, item lookup and grant with observable result. Reuse verified game behavior where available. Rebuild only required glue. No legacy addresses, assumed layouts or console port. Return unavailable on unknown builds, menus and transitions.
3. Prove one grant on a disposable checkpoint. Record inventory, UI and persistence after reload. Test invalid item and duplicate AP receipt. Do not retry an ambiguous grant automatically. Separately test whether the native chest reward still occurs. Granting an item alone does not establish replacement.

## B · Soul balance across restarts

Owner of tools/stable.py and read-only stat validation. Current scanner opens one PID, prompts for menu reload, then selects stable[0]. That cannot demonstrate cold-start stability. Soul_Count is an enabled float with a historical address in notes. Treat type and path as hypotheses.

- First test the existing target unchanged against HUD values before/after earning, spending and reloading. Include idle and menu controls. Distinguish current balance from lifetime totals and animated HUD values.
- Automate a resumable recording per executable build and process start. Detect exit, discard old process state, wait for relaunch and reacquire. Save candidate results separately from targets.json. Require independent expected values, prompt only where no verified reference exists.
- Compare same-process reload, two fresh launches and a final held-out launch after Windows reboot. Include a second save. Reject stale, unreadable or ambiguous results. Report failures per session. Never select by list order. If no stable result, compare A's verified game-state reader or report unavailable.

## C · Chest detection and false positives

Owner of runtime/dll/native/src/scan.rs and detector tests. poll_opens currently accepts any nearby 0→1 around a matching triple, then suppresses repeats. The DLL is itself scanning memory. A match is a candidate, not proof.

- Use docs/SAVES.md and existing Seraphim Hotel checkpoints. Expected overworld Triggered keys (region, layer, object) are (2,6,342) and (260,1,16). Artifacts use Persisting separately.
- Replay identical actions against DLL observations, external observations and save diffs. Include idle, combat, soul gain, unrelated chest, menu reload, area re-entry, already-open save, opening immediately after load and fresh process. Test stale observations after unloading. A synthetic unrelated byte change must never emit a confirmed check.
- Prefer verified persistent state or an explicit game event confirmed by state. Separate initial reconciliation from new openings. If live evidence fails, ship confirmed save-based checks with explicit save latency where supported. Measure misses, false positives, CPU cost and detection delay per method.

## D · AP delivery and automated verdict

Owner of runtime/dll/host/handler.py, AP reconciliation and offline replay harness. OpenHandler adds to _reported before catalog lookup. Native REPORTED can also prevent replay. Test catalog miss → correction without a second opening, disconnect before send, reconnect, process restart and different AP seed.

- Keep pending observations distinct from server-confirmed checks. Scope by room/seed, team and slot. Reconcile on reconnect. Ensure repeated observations yield one credited check. Test with a recording client before LIVE.
- Agree with B/C on JSONL fields: build, session, save alias, action, expected, observed, source, timestamp, verdict. Produce a single pass/fail/untested table. A missing game or reboot is untested. Keep local saves private.

## Decision

Run B/C against existing fixtures immediately while A investigates. Use the DLL for verified game semantics, memory diffs for discovery and save diffs for persistent evidence. Select each channel independently. Require zero wrong readings, false checks or missed expected events in the recorded matrix before enabling that channel. Report sample counts. Extend to one non-hotel chest before requesting bulk collection. Keep item grants separate from detection acceptance.
