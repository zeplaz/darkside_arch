# World fork

Names and AP ids live in Sacha’s `worlds/darksiders/data/*.json`. This repo stores Keen object keys + RAM offsets in `targets.json`. Two JSON sources — do not merge RAM into the world package. `targets.json` is ours; Sacha will not recognize it.

| | |
|--|--|
| Fork | https://github.com/Sachaqc/Archipelago-Darksiders |
| vs AP `main` | https://github.com/ArchipelagoMW/Archipelago/compare/main...Sachaqc:Archipelago-Darksiders:main |
| Local clone | `world/Archipelago-Darksiders/` (gitignored) |
| AP catalog | `worlds/darksiders/data/` (per-region JSON + `Items.json`) |

## Pin

Bump this table after every `git pull` of the clone.

| Field | Value |
|-------|--------|
| Branch | `main` |
| Commit | `aae1eb7` — *Update Rules.py* (2026-12-10) |

```powershell
if (-not (Test-Path world\Archipelago-Darksiders)) {
  New-Item -ItemType Directory -Path world -Force | Out-Null
  git clone https://github.com/Sachaqc/Archipelago-Darksiders.git world\Archipelago-Darksiders
}
git -C world\Archipelago-Darksiders pull --ff-only origin main
python -m tools sync-world
```

`sync-world` reads `data/*.json` and writes [world_locations.json](world_locations.json) and [world_items.json](world_items.json). `Locations.py` `create_location_table_from_json` decides `"in_ap"`. Catalog now: **507** names (**505** in AP catalog, **2** local hotel tests), including **210** chests. Join key is still the location **name**. The December schema uses region-keyed JSON objects; the parser supports both formats. AP IDs and some names changed, so revalidate runtime item/goal aliases and existing seed state before LIVE delivery. [proposed/Seraphim Hotel.json](proposed/Seraphim%20Hotel.json) is **our test file only** (ids **2000 / 2001**) — not for his world, never reuse his ids.

## Contract

| | Who | |
|--|--|--|
| Location **name** + AP **id** | Sacha `data/*.json` | Join key. `targets.json` `label` is byte-for-byte the same |
| `vanilla item` | Sacha JSON | Hint only — several Hollows rows currently say Currency for armor/keys |
| Keen **object** | This repo `save_object` | `world` + RegionID + LayerID + ObjectID + `Triggered`/`Destroyed`/`Open` + `source` provenance (`Chests.json` / `Artifacts.json` / `save-diff`) |
| RAM **offset** | This repo `targets.json` only | Warmastered x64 / ASLR. Never write RVAs into the world |
| Live game | Warmastered Steam x64 | Never map on 2016 32-bit — Keen IDs diverge |

If Sacha later adds Keen keys on a location object, we ingest them. RAM offsets stay here. `runtime.mem` watches RAM; `runtime.dll` joins on `save_object` after hooks.

| | |
|--|--|
| Goal | Event `Abaddon defeated` → `Victory` plus separate `Abaddon The Destroyer defeated` check (19018), both in `Bosses.json`; runtime goal alias requires review |
| Client | AP ≥ **0.6.7**, game name `Darksiders` |

## Mapping queue

Hotel is **our** mapping test, not a world location. Do not send it to Sacha. [proposed/Seraphim Hotel.json](proposed/Seraphim%20Hotel.json) ids **2000 / 2001**.

| Location | |
|----------|--|
| `Seraphim Hotel Life Chest 1` | Local AP **2000**. Keen `SB_G_Chest_HealthChest_01` `overworld` r=2 L=6 obj=342 `Triggered` (`/overworld/CI_StartBld`) |
| `Seraphim Hotel Life Chest 2` | Local AP **2001**. Keen `CI_SB_Exit_Chest_HealthChest` `overworld` r=260 L=1 obj=16 `Triggered` (`/overworld/CI_SB_Exit`). Different region than chest 1. |
| `Crossroads South Crater Chest` | AP 6007 Currency |
| `Crossroads West of Library Chest` | AP 6000 Health |
| `Crossroads Chest Blocked by Ice` | Renamed/removed upstream; consult the new catalog. |
| `Crossroads Subway Station Artifact` | AP 6009 Soldier Artifact |
| `Crossroads Subway Station Chest` | AP 6008 Currency |
| `Crossroads North Building Chest` | AP 6001 Currency |
| `Crossroads Back Alley Chest` | AP 6002 Health |
| `Crossroads Back Alley Downstairs Chest` | AP 6003 Currency |
| `Crossroads East Crater Chest` | AP 6011 Health |
| `Crossroads Secret Chest Destroy Fire Hydrants` | AP 6004 Currency |

Identify chests with two in-game save slots → dashboard **DIFF SAVES** ([DASHBOARD.md](DASHBOARD.md)). That is not a RAM watch.

Artifacts (and armor / cubes) write **no** save flag, so SAVE DIFF cannot identify them. Use **GAME DATA…** in the dashboard or `python -m tools identify --location NAME --kind artifact`, backed by a `game_data/` region dump (see [game_data/README.md](../game_data/README.md)). Each `save_object` records its `source`, and the `target_index` table in `darksiders_debug.db` tracks every row's stage (`open` / `identified` / `mapped`).

Historical local `0x0` templates (names and old IDs below are not the current AP contract; revalidate aliases): inventory `Beholder Key` (id 60), `Heart of the Chosen` (id 90), `Progressive Chaoseater` (id 100, cap 4), `Progressive Scythe` (id 110, cap 4), `Progressive Gauntlet` (id 113, cap 4), `Armageddon Blade Shards` (id 103), `Armageddon Blade` (id 102); stat `Soul_Count`; goal `Abaddon the Destroyer defeated`.
