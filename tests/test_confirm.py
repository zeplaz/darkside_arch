"""Offline tests for save-diff confirmation (runtime.dll.host.confirm)."""

from __future__ import annotations

import unittest
from pathlib import Path

from runtime.dll.host.confirm import confirm_open
from tools.save_brief import load_save

ROOT = Path(__file__).resolve().parents[1]
SLOTS = ROOT / "saves" / "_scratch" / "slots"
NEWEST = ROOT / "saves" / "_scratch" / "sacha_newest"


def _load(path: Path) -> dict:
    return load_save(path)


class TestConfirmOpen(unittest.TestCase):
    def test_chest1_closed_to_open_confirms(self) -> None:
        before = _load(SLOTS / "slot_1.json")
        after = _load(SLOTS / "slot_2.json")
        self.assertTrue(
            confirm_open(
                before, after, world="overworld", region_id=2, layer_id=6, object_id=342
            )
        )

    def test_chest2_closed_to_open_confirms(self) -> None:
        before = _load(NEWEST / "slot_2.json")
        after = _load(NEWEST / "slot_3.json")
        self.assertTrue(
            confirm_open(
                before, after, world="overworld", region_id=260, layer_id=1, object_id=16
            )
        )

    def test_unrelated_object_does_not_confirm(self) -> None:
        before = _load(SLOTS / "slot_1.json")
        after = _load(SLOTS / "slot_2.json")
        self.assertFalse(
            confirm_open(
                before, after, world="overworld", region_id=2, layer_id=6, object_id=999
            )
        )

    def test_no_change_does_not_confirm(self) -> None:
        before = _load(SLOTS / "slot_1.json")
        self.assertFalse(
            confirm_open(
                before, before, world="overworld", region_id=2, layer_id=6, object_id=342
            )
        )

    def test_open_to_closed_does_not_confirm(self) -> None:
        before = _load(SLOTS / "slot_2.json")  # open
        after = _load(SLOTS / "slot_1.json")  # closed
        self.assertFalse(
            confirm_open(
                before, after, world="overworld", region_id=2, layer_id=6, object_id=342
            )
        )


def _save(world: str, region: int, layer: int, obj: int, triggered) -> dict:
    """Minimal, anonymized Keen save fragment with one WorldObject.

    ``triggered`` is None (flag absent), or the ``Triggered`` Value. Keyed by
    (world, region, layer, object) — never by a save slot number.
    """
    values_items = []
    if triggered is not None:
        values_items.append(
            {"properties": {"Key": {"value": "Triggered"}, "Value": {"value": triggered}}}
        )
    return {
        "properties": {
            "WorldData": {
                "items": [
                    {
                        "properties": {
                            "World": {"value": world},
                            "Regions": {
                                "items": [
                                    {
                                        "properties": {
                                            "RegionID": {"value": region},
                                            "Layers": {
                                                "items": [
                                                    {
                                                        "properties": {
                                                            "LayerID": {"value": layer},
                                                            "WorldObjects": {
                                                                "items": [
                                                                    {
                                                                        "properties": {
                                                                            "ObjectID": {"value": obj},
                                                                            "Values": {"items": values_items},
                                                                        }
                                                                    }
                                                                ]
                                                            },
                                                        }
                                                    }
                                                ]
                                            },
                                        }
                                    }
                                ]
                            },
                        }
                    }
                ]
            }
        }
    }


class TestAnonymizedFixtures(unittest.TestCase):
    """confirm_open over identity-keyed fixtures, covering the four flag states."""

    def _confirm(self, before_triggered, after_triggered) -> bool:
        before = _save("overworld", 2, 6, 342, before_triggered)
        after = _save("overworld", 2, 6, 342, after_triggered)
        return confirm_open(
            before, after, world="overworld", region_id=2, layer_id=6, object_id=342
        )

    def test_absent_to_true_confirms(self) -> None:
        self.assertTrue(self._confirm(None, "true"))
        self.assertTrue(self._confirm(None, True))

    def test_explicit_false_is_not_an_open(self) -> None:
        self.assertFalse(self._confirm(None, "false"))
        self.assertFalse(self._confirm(None, False))

    def test_absent_to_absent_is_no_transition(self) -> None:
        self.assertFalse(self._confirm(None, None))

    def test_true_to_absent_is_reversal_not_open(self) -> None:
        self.assertFalse(self._confirm("true", None))

    def test_true_to_true_is_no_transition(self) -> None:
        self.assertFalse(self._confirm("true", "true"))

    def test_missing_world_data_does_not_confirm(self) -> None:
        self.assertFalse(
            confirm_open(
                {"properties": {}},
                _save("overworld", 2, 6, 342, "true"),
                world="overworld",
                region_id=2,
                layer_id=6,
                object_id=342,
            )
        )


if __name__ == "__main__":
    unittest.main()
