# Track B · Soul balance acceptance matrix

Owner: `b-souls`. Recorder: `runtime/mem/recorder.py` (offline core) + `tools/record.py`
(live glue). Verdict log is **separate from `targets.json`** and defaults to
`recordings/verdicts.jsonl`.

## Schema (agreed with tracks C and D)

One JSON object per line, fields exactly:

```
build, session, save, action, expected, observed, source, timestamp, verdict
```

* `build`   — SHA-256 of the running `darksiders1.exe` (executable build).
* `session` — `"{build[:12]}-{pid}-{int(create_time)}"` (process start, not bare PID).
* `save`    — save alias (e.g. `hotel`, `crossroads`, `second`).
* `action`  — `reload` | `earn` | `spend` | `idle` | `menu` | `relaunch` | `reboot`.
* `expected`— independent reference value (HUD read, or Track A's verified reader).
* `observed`— value the candidate path resolves to, or `""` when unreadable.
* `source`  — `hud` | `track-a` | `prompt-unverified` (no verified reference existed).
* `timestamp` — UTC ISO-8601.
* `verdict` — `pass` | `fail` | `untested`.

`verdict` is `untested` whenever no independent `expected` exists, and `fail`
when the read is stale/unreadable/ambiguous. This is enforced by
`runtime.mem.recorder.Verdict.from_dict` (schema baked in).

## Scenarios

Each row is one verdict row. `expected` comes from the HUD number the operator
reads at that instant (or Track A's verified reader once it exists); it is never
taken from the candidate itself.

| # | Session kind | save | action | expected (independent) | pass condition |
|---|---|---|---|---|---|
| 1 | process A (cold) | hotel | idle | HUD balance | observed == expected (float band ±0.5) |
| 2 | process A | hotel | earn | HUD before+Δ | observed increased by Δ |
| 3 | process A | hotel | spend | HUD before−Δ | observed decreased by Δ |
| 4 | process A | hotel | reload (menu→load, same PID) | HUD after reload | observed == expected |
| 5 | process A | hotel | menu | HUD in menu | observed == expected **or** fail if it animates |
| 6 | process B (fresh launch) | hotel | idle | HUD balance | observed == expected (proves cold-start) |
| 7 | process C (fresh launch) | second | idle | HUD balance (second save) | observed == expected |
| 8 | after Windows reboot | hotel | idle | HUD balance | observed == expected (held-out) |
| 9 | after Windows reboot | second | idle | HUD balance | observed == expected |

Scenarios 1–5 cannot prove cold-start stability; 6–9 are the actual acceptance
criteria. 7 and 9 are the second save.

## Rejection rules (baked into `select_candidate` / `Recorder.record`)

* **stale** — a read taken after the owning process exited is discarded with the
  session (`Recorder._detach` clears identity, session and candidate store).
* **unreadable** — `resolve_address`/`read_memory` returns `None` → `observed=""`,
  verdict `fail` (or `untested` if no expected).
* **ambiguous** — more than one candidate agrees with `expected` → `select_candidate`
  returns reason `ambiguous`, matched `None`; **never** `candidates[0]`.
* **none** — zero candidates agree → reason `none`, verdict `fail`.
* **no reference** — `expected` absent → verdict `untested`, and the live tool
  prompts for a HUD value before recording (prompt only where unverified).

## Failure reporting

`tools/record.py` prints, on exit, `summarize(rows)` (pass/fail/untested counts)
and `failures_by_session(rows)` — every non-`pass` row grouped by session id.
Deduplication is last-wins on `(build, session, save, action)`.

## Fallback

If no `pass` survives scenarios 6–9, do **not** promote `tools/stable.py`'s
`stable[0]`. Instead compare against Track A's verified game-state reader
(`source="track-a"`), or report `"unavailable"` for Soul_Count.

## Run

```
.venv\Scripts\python.exe -m unittest tests.test_recorder -v    # offline (no game)
.venv\Scripts\python.exe -m tools record --save hotel --action idle --expected 300
```
