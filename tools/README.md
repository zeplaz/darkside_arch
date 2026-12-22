# tools

**Entry: `python -m tools dashboard`** → `http://127.0.0.1:8765/`

That browser is how you map. How to use it: [docs/DASHBOARD.md](../docs/DASHBOARD.md) and the [repo README](../README.md#mapping-dashboard). Commands below are CLI backups. They write the same [targets.json](../targets.json); [runtime.mem](../runtime/mem/README.md) hot-reloads it.

```powershell
python -m tools dashboard       # start here
python -m tools                 # this list
python -m tools <command> --help
```

| Run | Use |
|-----|-----|
| [`dashboard`](#dashboard) | **Main entry.** Identify (two save slots or `game_data`), then RAM DUMP. |
| [`capture`](#capture) | Same identify / RAM dump in the terminal. |
| [`scan`](#scan) | HUD numbers (souls, weapon levels). Add `--sav --slots` only for a chest identity. |
| [`stable`](#stable) | Find a pointer chain that survives save reloads (two-session scan). |
| [`identify`](#identify) | Identify a location from a `game_data` dump (Chests/Artifacts.json) — no save diff. |
| [`poke`](#poke) | Write a value (Souls / item count / raw address) into the running game. |
| [`locations`](#locations) | List checks: open / identified / mapped. |
| [`sync-world`](#sync-world) | Refresh `docs/world_*.json` from Sacha’s world package. |
| [`symbols`](#symbols) | Build / query the x64 symbol table from names left in `darksiders1.exe`. |
| [`export-docs`](#export-docs) | Rebuild `docs/memory_map.md`. |
| [`save-brief`](#save-brief) | Decode a slot and print spawn / chests / flags. |
| [`save-diff`](#save-diff) | Diff two slots (or JSON). `--location` writes the Keen identity. |
| [`save-patch`](#save-patch) | Set `.sav` UserId (war, autosave only). Then optional `--install`. |
| [`save-install`](#save-install) | JSON template UserId only. Not a playable `.sav`. |

Need `pip install -r requirements-dev.txt` once. Slots are `-1` autosave, `0`–`9` the list. Saves: [SAVES.md](../docs/SAVES.md). Names: [WORLD.md](../docs/WORLD.md).

**Rules**

- Pick AP names from the catalog. Never type them.
- Sacha’s `data/` = names, AP ids, vanilla loot. This repo = Keen identity + RAM offsets. No RVAs in the world package.
- `save_object` is the Keen id, not a live watch. RAM capture turns the row on. `["0x0"]` is ignored.

---

## `dashboard`

Full how-to: [docs/DASHBOARD.md](../docs/DASHBOARD.md).

```powershell
python -m tools dashboard                 # http://127.0.0.1:8765/
python -m tools dashboard --port 8765 --no-browser
```

`--host` (default `127.0.0.1`), `--port` (`8765`), `--db`, `--no-browser`.

**SAVE DIFF** → Keen `save_object` (identity, not a live watch). **RAM DUMP** → RAM offset (LocationChecks). **SAVES** → UserId encode / Steam install. **?** on the page repeats the guide.

---

## `capture`

Terminal version of dashboard SAVE DIFF / RAM DUMP.

```powershell
python -m tools capture --sav FILE.sav --slots 1 2 --location "Seraphim Hotel Life Chest 1"
python -m tools capture --location "Seraphim Hotel Life Chest 1"   # RAM; uses save_object if present
python -m tools capture --region "Crossroads" --next
python -m tools capture --sav FILE.sav --slots 1 2 --location "…" --dry-run
```

| Flag | |
|------|--|
| `--location NAME` | Exact catalog name or unique substring. Also recaptures a mapped row. |
| `--sav` `--slots BEFORE AFTER` | Closed then open. Writes `save_object`. |
| `--region` | Filter the picker. |
| `--next` | First unmapped check in `--region`, no menu. |
| `--dry-run` | Print; do not write `targets.json`. |

Without `--sav`, this is the RAM capture. It requires a `save_object` (identify first) and anchors on the heap around it — rows without an identity are refused, not diffed as `.data`.

---

## `scan`

HUD counts for item writes. Not a chest 0→1 unless you pass `--sav`.

```powershell
python -m tools scan                                          # souls (Soul_Count, float)
python -m tools scan --item Soul_Count --diff                 # find souls by how it changed (no exact number)
python -m tools scan --item "Progressive Chaoseater"          # weapon level 1..4
python -m tools scan --sav FILE.sav --slots 1 2 --item "Seraphim Hotel Life Chest 1"
python -m tools scan --item "Progressive Chaoseater" --type uint32 --dry-run
```

| Flag | |
|------|--|
| `--item NAME` | `targets.json` / catalog label. Default is souls. |
| `--type` | Override the row type (`float`, `uint8`, …). |
| `--diff` | Unknown-initial-value diff scan: change the value, then `+` increased / `-` decreased / `~` unchanged / `c` changed (or `= exact`). No exact HUD number needed. |
| `--sav` `--slots` | Chest identity (same as `save-diff --location`). Not a HUD scan. |
| `--dry-run` | Print; do not write. |

Dashboard **ITEM WRITES** shows the command for the selected row. Type the HUD number, change it in-game, type again. Heap hits become a pointer chain. Use `--diff` when the stored float does not match the HUD number bit-for-bit.

---

## `stable`

Find a **pointer chain that survives save reloads**. The normal `scan` auto-scan finds *a* path through whatever heap object is handy right now; that path usually goes stale after a reload. `stable` finds the stable path by scanning across two sessions and keeping only chains that resolve in both.

```powershell
python -m tools stable --item Soul_Count
```

| Flag | |
|------|--|
| `--item NAME` | `targets.json` label. Default `Soul_Count`. |
| `--type` | Override the row type. |
| `--dry-run` | Print; do not write. |

Flow: type the HUD value (session 1) → it enumerates pointer chains → **reload the save** → type the new HUD value (session 2) → it keeps the chains that resolve in both, and saves the shortest stable one. Run it for every heap pointer you actually rely on in live play.

---

## `identify`

Identify a location from a `game_data` object dump instead of a two-slot save diff. Used for armor / cubes (no save flag) or when you already know the Keen object. (Artifacts *can* be save-diffed — they persist a `Persisting` flag.)

```powershell
python -m tools identify --location "Crossroads Subway Station Artifact" --object Artifact_Pawn_01
python -m tools identify --location "Crossroads Subway Station Artifact" --kind artifact   # pick from a list
python -m tools identify --location NAME --object Artifact_Pawn_01 --dry-run
```

| Flag | |
|------|--|
| `--location NAME` | Exact catalog name or unique substring. |
| `--object NAME` | `game_data` object `Name` (e.g. `Artifact_Pawn_01`). Omit to pick from a list. |
| `--kind` | Filter the picker: `artifact` \| `chest` \| `door`. |
| `--dry-run` | Print; do not write. |

Writes the same `save_object` as SAVE IDENTITY, but records `source: "Artifacts.json"` / `"Chests.json"` so provenance is kept.

---

## `poke`

Write a value into the running game — the "it actually does something" proof.

```powershell
python -m tools poke --id soul_count --value 10000     # mapped row (Souls, float)
python -m tools poke --id soul_count --value 500       # spend / set
python -m tools poke --addr 0x1F7B2A56AC0 --type float --value 500   # raw address, no row
python -m tools poke --json --id soul_count --value 10000
```

| Flag | |
|------|--|
| `--id NAME` | `targets.json` id or label. Only **mapped** inventory/stat rows are pokable. |
| `--addr HEX` | Raw absolute address (session-only). Pair with `--type`. |
| `--value` | Required. Floats ok; hex ints with `0x`. |
| `--type` | For `--addr`: `float` (default), `uint8/16/32/64`, … |
| `--pid` | Game PID (auto-detected if omitted). |
| `--json` | Print one JSON result line. |

A row is pokable only after it has a real `offsets` value (map it with `python -m tools scan --item NAME`). Today `soul_count` is the only mapped one; the weapon / key rows become pokable once mapped.

**Poke is a test tool, not the end state.** You poke to confirm an offset is correct (HUD changes). In a real run you do **not** poke by hand — `python -m runtime.mem` / `python -m runtime.dll` write those same bytes automatically when Archipelago sends you the item. Keep the poke command (or the dashboard **TEST WRITE** box) for verifying offsets and debugging: map → poke → confirm the HUD → trust it for live play. The dashboard **ITEM WRITES** panel has a **TEST WRITE** box (dropdown auto-populates with mapped rows, **TEST** fills a sensible value, **WRITE** applies it), and **DLL LAB** has a DLL-path POKE (`--poke-dll`) for the in-process proof.

---

## `locations`

```powershell
python -m tools locations
python -m tools locations --region "Seraphim Hotel"
python -m tools locations --region "Crossroads" --todo
```

`--todo` = no RAM offset yet (identified-only rows still count as todo).

---

## `sync-world`

```powershell
python -m tools sync-world
```

Reads `worlds/darksiders/data/` and rewrites `docs/world_locations.json` + `docs/world_items.json`. Needs the Archipelago-Darksiders clone (see [WORLD.md](../docs/WORLD.md)). No flags.

---

## `symbols`

Function addresses without a PDB or manual lookups. The exe registers its script methods by name; this reads the class, method and native pointer back out of each registration, plus the vtable of every engine class RTTI names. Reads the exe file only; the game does not need to run.

```powershell
python -m tools symbols                          # writes docs/symbols_x64.json
python -m tools symbols --find souls
python -m tools symbols --callers Inventory.addItem
python -m tools symbols --check
```

| Flag | |
|------|--|
| `--exe` | Path to `darksiders1.exe`. Default is the Steam install. |
| `--out` | Table path. Default `docs/symbols_x64.json`. |
| `--dry-run` | Print the summary; do not write. |
| `--find TEXT` | Search methods and classes in the saved table. |
| `--callers NAME\|RVA` | Functions that directly call a symbol (virtual and indirect calls are not seen). |
| `--check` | Verify the saved table matches the exe. |

- Every address is an RVA for **one exact exe**. The table stores its SHA-256, and `--check`, `--find`, `--callers` and `load_symbols()` refuse any other build. Rerun after a game update.
- `virtual_slot` means `rva` is a small dispatch thunk. `base_impl_rva` is that class's own implementation; a subclass may override it.
- `inferred` entries come from a call pattern that every registration shares, not from a name.
- Methods the game never exposes to scripts (`Player::pickupItem`) are not in the table.
- Addresses come from static analysis. Confirm each one in the game before writing or calling through it.

---

## `export-docs`

```powershell
python -m tools export-docs
```

Rebuilds `docs/memory_map.md` from `targets.json`. Run after you trust a RAM offset. No flags.

---

## `save-brief`

Decode and summarize. Does not write identity or RAM.

```powershell
python -m tools save-brief --slot 1 FILE.sav
python -m tools save-brief --all FILE.sav
python -m tools save-brief --slot 1 --export FILE.sav          # JSON → saves/_scratch/slots/
python -m tools save-brief dump.json
```

| Flag | |
|------|--|
| `path` | `.sav` or Keen JSON. |
| `--slot N` | `-1` autosave, `0`–`9` list. Required for a `.sav` unless `--all`. |
| `--all` | Every occupied slot in a `.sav`. |
| `--export [JSON]` | Write decoded JSON (default under `saves/_scratch/slots/`). |

Prints spawn, chests opened, HP, and Triggered / Destroyed / Open counts.

---

## `save-diff`

```powershell
python -m tools save-diff --slots 1 2 FILE.sav
python -m tools save-diff --slots 1 2 --location "Seraphim Hotel Life Chest 1" FILE.sav
python -m tools save-diff BEFORE.json AFTER.json
python -m tools save-diff --include-tiles --slots 1 2 FILE.sav
```

| Flag | |
|------|--|
| `before` `[after]` | One `.sav` with `--slots`, or two JSON / `.sav` paths. |
| `--slots BEFORE AFTER` | Closed then open. Required for a single `.sav`. |
| `--location NAME` | Write the matching flag onto that catalog row (`save_object`). Chests stay on `Triggered`; breakables are filtered unless they are the only hit. |
| `--include-tiles` | Also print MapTileData (fog), not chests. |

`--location` is the CLI equivalent of dashboard SAVE IDENTITY.

---

## `save-patch`

Change `SaveGameInfo.UserId` with whatisaphone/war. Autosave slot only. Prefer this over poking dwords.

```powershell
python -m tools save-patch --sav FILE.sav --userid YOUR_STEAM_ID --out saves\edited\FILE.sav
python -m tools save-patch --sav saves\edited\FILE.sav --userid YOUR_STEAM_ID --install
```

| Flag | |
|------|--|
| `--sav` | Source `.sav` (not JSON). Required. |
| `--userid` | Steam `userdata` folder name. Required. |
| `--out` | Dest `.sav`. Default overwrites `--sav`. Put output in `saves/edited/`. |
| `--install` | Copy into Steam `remote\` and `remote\autocloud\save\` as both `svd_fmt_0_0.sav` and `keen_savegame_0_0.sav`. Quit the game first. |
| `--dest` | Extra copy folder. |
| `--war` | Path to `war` / `war-cli` if it is not on PATH. |

Dashboard SAVES tab is the same encode → INSTALL flow.

---

## `save-install`

JSON-side UserId rewrite for a Crossroads-after-Vulgrim AP template. Refuses a late-game bag unless `--force`. It does not encode a playable `.sav` — use `save-patch` for that.

```powershell
python -m tools save-install --json TEMPLATE.json --userid YOUR_STEAM_ID --out-json patched.json
python -m tools save-install --json TEMPLATE.json --sav TEMPLATE.sav --userid YOUR_STEAM_ID --install
```

| Flag | |
|------|--|
| `--json` / `--sav` | Template files (at least one). |
| `--userid` | Required. |
| `--old-userid` | Template author id (default: read from `--json`). |
| `--out-json` `--out-sav` | Dest paths. |
| `--install` / `--dest` | Copy patched `.sav` into Steam remote. |
| `--force` | Allow the late-game mapping bag. |

---

## `targets.json`

| Field | |
|-------|--|
| `id` | Stable key. Required. |
| `label` | Exact world name (join key with Sacha’s `data/*.json`). |
| `offsets` | Module-relative hex. `["0x0"]` = not a RAM watch. |
| `save_object` | Keen identity: `world`, `region_id`, `layer_id`, `object_id`, `value_key`, plus `source` provenance (`Chests.json` / `Artifacts.json` / `save-diff`). Not a live AP watch. |
| `type` | `bool`, `uint8/16/32/64`, `int8/16/32/64`, `float`, `double`. |
| `bitmask` | Optional; not on float / double. |
| `category` | `location_flag` \| `inventory` \| `stat` \| `misc`. |
| `event_type` | `LOCATION_CHECK` \| `MEMORY_STATE` (default) \| `GOAL`. |
| `enabled` | `false` keeps the row but skips it. Identify leaves this false. |
| `module` | Default `darksiders1.exe`. |

Never store absolute addresses (ASLR). To drop a row, delete it; SQLite and `memory_map.md` follow on the next sync.
