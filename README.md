# Darkside Arch

Darksiders **Warmastered (Steam x64)** Archipelago client — two deployable player runtimes plus the mapping toolchain.

## Sacha — playtest (start here)

From the repository root, using the project Python environment:

```powershell
pip install -r requirements-dev.txt
python -m tools dashboard
```

**Open [the dedicated playtest page](http://127.0.0.1:8765/test).** The dashboard initially opens the mapping tools; either use the direct link or click **PLAYTEST** in the main navigation.

Use **Warmastered Steam x64**. Back up your save and use spare manual slots. No AP connection or world edits. For DLL tests use **TEST**, never LIVE. If WAR is missing, open **Location Checks → Identify from Saves → Install WAR** first.

| Step | What to do |
|------|------------|
| Select chest | Search any world chest by name/region. Identified chests can be checked; unidentified ones provide save-diff candidates. |
| DLL | Open **DLL checks**, choose **First injection**, follow the instructions in DLL Lab (TEST), then collect evidence. Choose **Open chest** before opening. |
| RAM | Open **Live memory**, choose **Open chest** near an unopened identified chest, perform the action, then **Compare memory now**. Repeat with **Idle control**. |
| Save diff | Open **Chest saves**, save before/after in different slots, refresh, click Before and After slot buttons, then **Check chest opened**. Repeat on a non-hotel chest. |
| Souls / restart | Check HUD at Start, Earn, Spend, Idle, Reload, then fully exit and relaunch for Restart. Reinject DLL in TEST mode and collect new evidence. |
| Symbol table | Open **Symbol table** and click **Check my game build**. |
| Report | **Copy complete report**, including skipped tests or errors. Keep this tab open across restarts. |

Save/HUD matches are separate from RAM candidates, DLL observations and actual AP delivery. Candidate-only results are not confirmation.

[Full playtest instructions](docs/sacha_test.md) · [Dashboard review and cleanup plan](docs/dashboard_handoff.md) · [Agent handoff for chest and soul detection](docs/chest_pilot.md)

## Runtimes (ship one)

| Path | Entry | How-to |
|------|-------|--------|
| **mem** | `python -m runtime.mem` | [runtime/mem/README.md](runtime/mem/README.md) |
| **dll** | `python -m runtime.dll` + inject | [runtime/dll/README.md](runtime/dll/README.md) |

Architecture (mem vs dll): [docs/runtime.md](docs/runtime.md) · runtime helper: [runtime/README.md](runtime/README.md).

## Mapping — find RAM offsets

- **Dashboard (start here):** `python -m tools dashboard` → guide [docs/DASHBOARD.md](docs/DASHBOARD.md)
- **Tools CLI** (`scan`, `identify`, `poke`, `capture`, `save-diff`, …): [tools/README.md](tools/README.md)
- **Keen object dumps + provenance** (`Chests.json` / `Artifacts.json` / …): [game_data/README.md](game_data/README.md)

## Save handling

- Keen `.sav` slots, ObjectIDs, `war`, UserId install: [docs/SAVES.md](docs/SAVES.md)
- Sacha's world fork, catalog sync, mapping queue: [docs/WORLD.md](docs/WORLD.md)

## Data & shared code

- [`targets.json`](targets.json) — our Keen identities + RAM offsets (source of truth)
- [`ap/`](ap/) — shared Archipelago client code
- [`ds_client/`](ds_client/) — `python -m ds_client` (mem path entry)
- [`docs/`](docs/README.md) — full docs index
