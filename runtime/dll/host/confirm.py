"""Save-diff confirmation: turn a DLL candidate into a confirmed check.

A DLL open event is a *candidate* (a nearby 0→1 near a matching identity). A
check is *confirmed* only when persistent state corroborates it: the save's
WorldObject ``value_key`` (``Triggered`` for chests) goes absent→true across two
decoded saves. This is the offline, testable confirmation source behind the
``confirmed`` flag on the open message.
"""

from __future__ import annotations

from typing import Any

from tools.save_brief import _props, _val
from tools.save_diff import flatten_save


def _layer_context_exists(
    save: dict[str, Any], world: str, region_id: int, layer_id: int
) -> bool:
    """True when the save carries the world/region/layer, so a missing object
    flag means "genuinely absent" rather than "this area isn't in the save"."""
    root = _props(save)
    for wd in (root.get("WorldData") or {}).get("items", []):
        wp = _props(wd)
        if str(_val(wp.get("World"))) != world:
            continue
        for region in (wp.get("Regions") or {}).get("items", []):
            rp = _props(region)
            if str(_val(rp.get("RegionID"))) != str(region_id):
                continue
            for layer in (rp.get("Layers") or {}).get("items", []):
                lp = _props(layer)
                if str(_val(lp.get("LayerID"))) == str(layer_id):
                    return True
    return False


def confirm_open(
    before: dict[str, Any],
    after: dict[str, Any],
    *,
    world: str,
    region_id: int,
    layer_id: int,
    object_id: int,
    value_key: str = "Triggered",
) -> bool:
    """True iff the object's ``value_key`` went absent→true (a real open).

    ``before``/``after`` are decoded Keen saves (the JSON a ``.sav`` slot or a
    ``*_slot_N.json`` decodes to). The object is keyed by
    (world, region_id, layer_id, object_id); ObjectID alone is never global.
    A "before" save missing that world/region/layer is treated as missing
    evidence (never as a closed chest), so it does not confirm.
    """
    if not _layer_context_exists(before, world, region_id, layer_id):
        return False
    a = flatten_save(before)
    b = flatten_save(after)
    key = ("object", world, str(region_id), str(layer_id), str(object_id), value_key)
    left = a.get(key, "(absent)")
    right = b.get(key, "(absent)")
    return left == "(absent)" and "true" in right.lower()
