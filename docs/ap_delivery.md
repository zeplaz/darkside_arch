# AP delivery: drop/duplicate map, pending↔confirmed, offline replay

Track D (docs/chest_pilot.md). Owner of `runtime/dll/host/handler.py`, AP
reconciliation, and the offline replay harness.

## Pipeline

```
Rust DLL scan::poll_opens
  └─ REPORTED (in-memory HashSet, key = region/layer/object)   ← suppresses re-send
       └─ ipc.rs writes {"op":"open", region/layer/object/value_key}
            └─ IpcServer.serve_forever → OpenHandler.handle_line → _on_open
                 ├─ identities[key]  (targets.json save_object → label)
                 ├─ catalog.location_id(label)   (docs/world_locations.json)
                 └─ ApRuntime.submit_location_checks([loc_id])
                      ├─ ApState.checked_locations (SQLite PK: seed/team/slot/loc_id)
                      ├─ outbox → ApClient._flush_outbox → LocationChecks
                      └─ reconnect: reconcile_checks resends unconfirmed
```

## Where an observation can be dropped or duplicated

| # | Scenario | Old behavior | New behavior |
|---|----------|--------------|--------------|
| 1 | **Catalog miss** | `_reported.add(key)` ran *before* `catalog.location_id`; a miss printed and returned, the key was already marked reported, and the DLL's own `REPORTED` never re-sent. Lost permanently. | Resolve catalog first; persist the observation as `resolved=0`; recovered by `flush_observations()` on reload/reconnect without a second opening. |
| 2 | **Disconnect before send** | Persisted in `checked_locations`, resent on reconnect (ok), *unless* it happened before the first `Connected`, where it lived only in `_pending_locations` (lost on process restart). | `_pending_locations` still holds pre-connect checks, but the observation ledger + `location_check_status` persist them; `reconcile_checks` merges pending and resends unconfirmed. |
| 3 | **Reconnect** | Resent the *entire* `checked_locations` every time; no notion of server-confirmed, so a permanently refused id was re-sent forever. | `confirm_checks(server_checked)` marks confirmed; `unconfirmed_checks()` returns only pending/sent, so each id is resent at most once per drop. |
| 4 | **Process restart** | `_reported` and the DLL `REPORTED` are in-memory; a cold game load has `Triggered=1` (no 0→1), so any un-sent observation was lost. | `location_observations` + `location_check_status` are SQLite; a fresh `ApState` over the same db recovers and re-sends via `flush_observations()` + `reconcile_checks`. |
| 5 | **Different AP seed** | `_reported` / `REPORTED` were not seed-scoped, so a genuine re-open in a new seed was suppressed. | The check is scoped by `(seed, team, slot, location_id)`; a new seed re-arms the same identity independently. |
| 6 | **Repeated observations** | Dedup relied on in-memory `_reported` + DLL `REPORTED` + server dedup; a restart could double-submit. | Exactly-one is enforced by the `checked_locations` / `location_check_status` primary key (seed/team/slot/location_id) — belt-and-suspenders with server-side dedup. |

## Design: pending → sent → confirmed

`ap/state.py` gains two tables:

- `location_observations(identity_key PK, label, location_id, resolved, …)` —
  the raw observation ledger, keyed by `region/layer/object/value_key`. Its
  `resolved` flag keeps catalog misses so they can be recovered; it is *not*
  the delivery dedup (delivery dedup is per seed/team/slot).
- `location_check_status(seed_name, team, slot, location_id PK, status)` —
  delivery state machine, `status ∈ {pending, sent, confirmed}`.

`ap/reconcile.py:reconcile_checks(state, seed, team, slot, *, server_checked,
pending)` is the pure, network-free reconciliation: it persists pending,
marks `server_checked` confirmed, and returns the ids still needing delivery.

`OpenHandler._on_open` now resolves the catalog *before* any state mutation and
always submits (dedup happens in `ApState`). `flush_observations()` re-resolves
catalog misses and re-submits resolved observations, surviving restarts.

## Verdict schema (shared JSONL)

One JSON object per line. Exact fields, in order:

```
build, session, save, action, expected, observed, source, timestamp, verdict
```

`verdict ∈ {pass, fail, untested}`. A missing game or a reboot is `untested`.
Rendered by `ap/verdict.py:render_table` into a single pass/fail/untested table.

## Reproduce

```powershell
# unit tests (no AP server, no game, no websockets)
python -m unittest discover -s tests -p "test_ap_delivery.py" -v

# verdict table demo (same scenarios, self-contained)
python -m runtime.dll.host.replay            # prints the table
python -m runtime.dll.host.replay --out verdicts.jsonl
```

Local saves are never committed. `ap_state.db` and any `.sav` stay local.
