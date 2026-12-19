"""Save-diff confirmation: turn a DLL candidate into a confirmed check.

A DLL open event is a *candidate* (a nearby 0→1 near a matching identity). A
check is *confirmed* only when persistent state corroborates it: the save's
WorldObject ``value_key`` (``Triggered`` for chests) goes absent→true across two
decoded saves. This is the offline, testable confirmation source behind the
``confirmed`` flag on the open message.
"""

from __future__ import annotations

from typing import Any

from tools.save_diff import flatten_save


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
    """
    a = flatten_save(before)
    b = flatten_save(after)
    key = ("object", world, str(region_id), str(layer_id), str(object_id), value_key)
    left = a.get(key, "(absent)")
    right = b.get(key, "(absent)")
    return left == "(absent)" and "true" in right.lower()
