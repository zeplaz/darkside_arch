"""Read-only playtest probes. Never submit checks or update targets."""
import math

from runtime.dll.host.confirm import confirm_open
from tools.save_brief import load_save

HOTEL = ((2, 6, 342), (260, 1, 16))


def compare(path, before, after):
    if path.suffix.lower() != ".sav" or before == after:
        raise ValueError("Choose a .sav and two different slots.")
    stamp = path.stat().st_mtime_ns
    a, b = load_save(path, before), load_save(path, after)
    if path.stat().st_mtime_ns != stamp:
        raise ValueError("Save changed during comparison. Retry after saving finishes.")
    result = []
    for region, layer, obj in HOTEL:
        key = dict(world="overworld", region_id=region, layer_id=layer, object_id=obj)
        result.append("opened" if confirm_open(a, b, **key) else
                      "reversed" if confirm_open(b, a, **key) else "no transition")
    return {"chests": result}


def sample():
    from tools.record import _find_processes, _load_soul_target, _read_candidate

    games = _find_processes()
    if len(games) != 1:
        raise ValueError("Start exactly one Warmastered x64 game and load a save.")
    target = _load_soul_target("Soul_Count")
    if target is None:
        raise ValueError("Soul_Count unavailable. Report this to the developer.")
    value = _read_candidate(target, games[0])
    if games != _find_processes() or value is None or not math.isfinite(value):
        raise ValueError("No stable reading. Wait for gameplay and retry.")
    return {"value": value, "session": str(games[0].pid) + "/" + str(games[0].create_time)}
