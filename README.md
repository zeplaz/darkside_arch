# Darkside Arch

Darksiders **Warmastered (Steam x64)** Archipelago client — two deployable player runtimes plus the mapping toolchain.

## Sacha — playtest (start here)

From the repository root, using the project Python environment:

```powershell
pip install -r requirements-dev.txt
python -m tools dashboard
```

**Open [the dedicated playtest page](http://127.0.0.1:8765/test).** The dashboard initially opens the mapping tools; either use the direct link or click **Playtest** in the top-right header next to **? HELP** and **RELOAD**.

Use **Warmastered Steam x64**. Back up your save and use spare manual slots. No AP connection, DLL injection or world edits are needed. If the **WAR** indicator on the mapping dashboard is red, open **SAVE DIFF → INSTALL WAR** first ([setup guide](docs/DASHBOARD.md#save-diff---identify)).

| Step | What to do | Expected |
|------|------------|----------|
| Hotel chests | Save A before both life chests, B after the first, C after the second. Click **Refresh slots**; compare A → B with **Chest 1** selected, then B → C with **Chest 2** selected. | MATCH twice |
| Souls | Enter the current HUD count under **Start**, click **Check now**. Earn souls and repeat under **Earn**. | MATCH twice |
| Restart | Save, exit the game completely, relaunch and load the save. Keep the same playtest tab open. Select **Restart**, enter the current HUD count and click **Check now**. | MATCH in a new game session |
| Report | Click **Copy report** and send the text back, including mismatches, skipped steps and errors. | One report |

Keep the dashboard running throughout. If you cannot obtain a closed-chest checkpoint, skip that comparison. These tests check saved chest changes and live soul readings, not AP delivery or real-time chest detection.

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
