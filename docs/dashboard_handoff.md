# Dashboard review and agent handoff

Review of 96e17a6. Sacha owns world design. Use [the playtest](sacha_test.md) for live evidence: selectable world chests, save candidates, RAM baseline/diff and DLL TEST log windows. Keep the new /test route independent of the mapping workflow.

## Reliability work before live AP

| Priority | Finding and owner | Acceptance |
|---|---|---|
| P0 · AP | ap/state.py location_observations has an identity-only key. runtime/dll/host/main.py calls flush_observations at startup. handler.py resubmits all resolved observations. ap/client.py queues pre-connect IDs for the next identity. Old checks can transfer to a different seed even though delivery rows are scoped. | Bind observation and replay to seed/team/slot and save context. Quarantine legacy unscoped rows. Test A → restart → B using one DB, including unresolved labels. B receives zero A checks. Reconnect A and recover A once. |
| P0 · Confirmation | Native candidates are acknowledged and discarded by handler.py. No live save confirmation producer. bool(msg.get("confirmed")) also treats the string "false" as true. | Require strict boolean and trusted confirmation source. Reconcile confirmed save deltas independently of transient candidates. Replay candidate-only, malformed, missed candidate, duplicate, stale save and reversed-slot cases. Exactly one correct check per confirmed chest. |
| P1 · Recorder | tools/record.py reads only on identity change. Loading screens can consume the only sample. A single supplied expected number can follow subsequent launches. | Allow explicit named samples inside one process, retry after unavailable reads, bind each HUD expectation to its sample. Test earn, spend, idle, reload, process restart and OS reboot. /test supports manual samples only. |
| P1 · Fixtures | Local svd_fmt_0_0.sav showed slot 0→1 chest 1, 1→2 neither, 2→3 chest 2, 3→2 reversed. Slot numbers vary. | Keep anonymized fixtures keyed by world, region, layer, object and flag. Never assume tester slots. Cover explicit false, absent, true and missing world data. |

War Is Here research documents the old pickup path. Keep x64 grant verification separate. No grant or delivery conclusion follows from the offline suite.

## HTML cleanup work order

One agent owns tools/static/mapping_terminal.html at a time. Capture current keyboard shortcuts and API calls before restructuring. Preserve the existing dark palette and route contracts.

1. **Navigation and language.** The header combines six status pills with actions. CHECKS counts offsets while DLL identities follow different rules. Split navigation into Playtest, Map, Saves and DLL Lab. Keep connection and active mode visible. Move dependency, AP configuration and offset details into expandable diagnostics. Replace CHECKS with separate Identified, Memory verified and AP confirmed counts backed by actual evidence. Show unknown where evidence is missing.
2. **Mapping flow.** Location and inventory lists, save decoding, mapping edits and runtime controls share a long inline script. Give each task one primary action. Keep selected target, region and relevant save pair visible. Distinguish Compare saves from Save mapping. Use full names for RAM and AP on first use. Mark candidate, verified and stale states in text. Test long labels, filtering, empty catalogs and missing decoder.
3. **Refresh and selection.** Audit fillSlotSelects, refresh handlers, pickObj and saveDiff. Ignore late responses after target, path or slot changes. Clear stale picks and block applying old results. Preserve focus, scroll, selection and typed input across unrelated refreshes. Test delayed A→B selection, rapid double clicks, game exit and reconnect.
4. **Separate risky actions.** Group target removal, save install, test writes and LIVE controls under explicit advanced actions with target and effect previews. Keep /test free of mutation controls. Distinguish simulated, observed, confirmed and server-credited events. Never show a candidate as a passed check.
5. **Maintainability and visual QA.** Extract shared styles, API errors and view-specific scripts incrementally. Add explicit static routes for extracted assets. Verify keyboard-only use, visible focus, text contrast, readable errors, 1280×720, 1920×1080 and 150% scaling. Capture before/after screenshots and run the smoke test after each change.

Return a concise issue list with screenshots, reproduction, changed files, regressions and untested cases. Keep the simple test flow usable without AP configuration or DLL setup.
