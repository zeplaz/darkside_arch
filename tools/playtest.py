"""Playtest evidence, independent of AP delivery and persisted mappings."""
import math
import subprocess
import threading
import time
from uuid import uuid4

from runtime.dll.host.confirm import _layer_context_exists
from tools.save_brief import load_save
from tools.save_diff import flatten_save
from tools.save_object import parse_save_object
from tools.targets import raw_targets, find_row
from tools.world_catalog import WORLD_ROOT, WORLD_DATA_DIR, load_catalog

_ram_lock = threading.Lock()
_ram_test = None


def chest_catalog():
    rows = raw_targets()
    return [dict(id=loc.slug, label=loc.name, region=loc.region, ap_id=loc.ap_id, in_ap=loc.in_ap,
                 identity=parse_save_object((find_row(loc.name, rows) or {}).get("save_object")))
            for loc in sorted(load_catalog(include_deferred=True), key=lambda x: (x.region, x.name))
            if loc.kind == "chest"]


def catalog_evidence():
    chests = chest_catalog()
    source = "bundled catalog"
    revision = None
    if WORLD_DATA_DIR.is_dir() and any(WORLD_DATA_DIR.glob("*.json")):
        source = "local Sacha world checkout"
        try:
            revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=WORLD_ROOT,
                                               text=True, stderr=subprocess.DEVNULL, timeout=3).strip()
        except (OSError, subprocess.SubprocessError):
            pass
    return dict(chests=chests, source=source, revision=revision,
                identified=sum(c["identity"] is not None for c in chests))


def _chest(target):
    for chest in chest_catalog():
        if chest["id"] == target:
            return chest
    raise ValueError("Select a chest from the world catalog.")


def _state(save, flat, identity):
    world, region, layer = (identity[k] for k in ("world", "region_id", "layer_id"))
    if not _layer_context_exists(save, world, region, layer):
        return "missing layer"
    key = ("object", world, str(region), str(layer), str(identity["object_id"]), identity["value_key"])
    return flat.get(key, "(absent)")


def compare(path, before, after, target="", expected="opened"):
    if path.suffix.lower() != ".sav" or before == after:
        raise ValueError("Choose a .sav and two different slots.")
    if expected not in {"opened", "unchanged"}:
        raise ValueError("Choose opening or no change.")
    chest = _chest(target)
    stamp = path.stat().st_mtime_ns
    a, b = load_save(path, before), load_save(path, after)
    if path.stat().st_mtime_ns != stamp:
        raise ValueError("Save changed during comparison. Retry after saving finishes.")
    left, right = flatten_save(a), flatten_save(b)
    flags = []
    for key in sorted(set(left) | set(right)):
        if key[0] != "object" or key[-1] != "Triggered":
            continue
        old, new = left.get(key, "(absent)"), right.get(key, "(absent)")
        if old == new:
            continue
        _, world, region, layer, obj, field = key
        contextual = all(_layer_context_exists(s, world, region, layer) for s in (a, b))
        flags.append(dict(world=world, region=region, layer=layer, object=obj, field=field,
                          before=old, after=new, layer_context=contextual))
    identity = chest["identity"]
    old = new = None
    observed = "unknown identity"
    verdict = "UNTESTED"
    if identity:
        old, new = _state(a, left, identity), _state(b, right, identity)
        closed = {"(absent)", "false"}
        valid = closed | {"true"}
        x, y = old.lower(), new.lower()
        if x in valid and y in valid:
            observed = ("opened" if x in closed and y == "true" else
                        "reversed" if x == "true" and y in closed else "unchanged")
            verdict = "MATCH" if observed == expected else "MISMATCH"
        else:
            observed = "missing or unsupported flag evidence"
    return dict(chest=chest, expected=expected, observed=observed, verdict=verdict,
                before=old, after=new, save=path.name, save_mtime_ns=stamp,
                slots=[before, after], flag_count=len(flags), flags=flags[:50],
                stats={k[-1]: [left[k], right.get(k)] for k in left if k[0] == "stat" and
                       k[-1] in {"Souls", "NumberOfChestsOpened", "SpawnRegion", "GameTime"}})


def ram_probe(target, phase, token=""):
    """One independent anchored RAM capture; never commits a mapping."""
    from tools.record import _find_processes
    from tools.snapshot import start_capture, describe

    global _ram_test
    if phase not in {"before", "after"}:
        raise ValueError("Invalid RAM phase.")
    chest = _chest(target)
    if not chest["identity"]:
        raise ValueError("No known chest identity. Save comparison can gather candidates first.")
    with _ram_lock:
        games = _find_processes()
        if len(games) != 1:
            raise ValueError("Start exactly one game.")
        game = games[0]
        session = str(game.pid) + "/" + str(game.create_time)
        if phase == "before":
            _ram_test = None
            capture = start_capture(chest["identity"])
            if capture.pid != game.pid or games != _find_processes():
                raise ValueError("Game restarted during baseline.")
            token = uuid4().hex
            _ram_test = (token, chest, game, capture, time.time())
            return dict(token=token, chest=chest, session=session, scope=describe(capture.stats),
                        stats=capture.stats, verdict="BASELINE")
        if not _ram_test or _ram_test[:3] != (token, chest, game):
            raise ValueError("Baseline missing, changed chest or game restarted. Capture again.")
        capture, started = _ram_test[3:]
        deltas = capture.after()
        if games != _find_processes():
            raise ValueError("Game restarted during comparison.")
        return dict(chest=chest, session=session, scope=describe(capture.stats),
                    elapsed_s=round(time.time()-started, 2), count=len(deltas),
                    candidates=[dict(address=f"0x{d.address:X}", section=d.section,
                                     rva=d.rva, before=d.old, after=d.new) for d in deltas[:50]],
                    verdict="CANDIDATES" if deltas else "NO CANDIDATES")


def sample():
    from tools.game import attach
    from tools.record import _find_processes, _load_soul_target, _read_candidate

    games = _find_processes()
    if len(games) != 1:
        raise ValueError("Start exactly one Warmastered x64 game and load a save.")
    target = _load_soul_target("Soul_Count")
    value = _read_candidate(target, games[0]) if target else None
    if value is not None and not math.isfinite(value):
        value = None
    # Second, independent route: the pointer path derived from the exe's own getters.
    try:
        with attach(games[0].pid) as game:
            symbol, symbol_error = game.snapshot(), None
    except (OSError, ValueError) as exc:
        symbol, symbol_error = None, str(exc)
    if games != _find_processes() or (value is None and symbol is None):
        raise ValueError("No stable reading. Wait for gameplay and retry.")
    return {"value": value, "symbol": symbol, "symbol_error": symbol_error, "session": str(games[0].pid) + "/" + str(games[0].create_time)}
