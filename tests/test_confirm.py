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


if __name__ == "__main__":
    unittest.main()
