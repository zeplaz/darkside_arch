from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace

from tools.playtest import compare, sample, ram_probe


IDENTITY = dict(world="overworld", region_id=2, layer_id=6, object_id=342, value_key="Triggered")
CHEST = dict(id="selected", label="Selected chest", region="Test", ap_id=10, identity=IDENTITY)


def save(flag=None, *, layer=True):
    def props(**fields):
        return {"properties": fields}
    def val(value):
        return {"value": value}
    items = [] if flag is None else [props(ObjectID=val(342), Values={"items": [
        props(Key=val("Triggered"), Value=val(flag))]})]
    layers = [props(LayerID=val(6), WorldObjects={"items": items})] if layer else []
    return props(WorldData={"items": [props(World=val("overworld"), Regions={"items": [
        props(RegionID=val(2), Layers={"items": layers})]})]})


class PlaytestTests(TestCase):
    def test_same_slot(self):
        with self.assertRaises(ValueError):
            compare(Path("example.sav"), 1, 1)

    def test_selected_chest_evidence(self):
        for before, after, expected, observed, verdict in [
            (save(), save(True), "opened", "opened", "MATCH"),
            (save(False), save(True), "opened", "opened", "MATCH"),
            (save(True), save(), "opened", "reversed", "MISMATCH"),
            (save(True), save(True), "unchanged", "unchanged", "MATCH"),
            (save(layer=False), save(True), "opened", "missing or unsupported flag evidence", "UNTESTED"),
        ]:
            with self.subTest(observed=observed), patch("tools.playtest.chest_catalog", return_value=[CHEST]), \
                 patch("tools.playtest.load_save", side_effect=[before, after]), \
                 patch.object(Path, "stat", return_value=SimpleNamespace(st_mtime_ns=42)):
                result = compare(Path("example.sav"), 1, 2, "selected", expected)
                self.assertEqual(result["verdict"], verdict)
                self.assertEqual(result["observed"], observed)
                self.assertEqual(result["chest"], CHEST)
                self.assertEqual(result["slots"], [1, 2])

    def test_unidentified_chest_reports_candidates_not_match(self):
        with patch("tools.playtest.chest_catalog", return_value=[{**CHEST, "identity": None}]), \
             patch("tools.playtest.load_save", side_effect=[save(), save(True)]), \
             patch.object(Path, "stat", return_value=SimpleNamespace(st_mtime_ns=42)):
            result = compare(Path("example.sav"), 1, 2, "selected")
        self.assertEqual(result["verdict"], "UNTESTED")
        self.assertEqual(result["flag_count"], 1)
        self.assertEqual(result["flags"][0]["object"], "342")

    def test_ram_rejects_restarted_process_even_if_pid_reused(self):
        a = SimpleNamespace(pid=12, create_time=10)
        b = SimpleNamespace(pid=12, create_time=30)
        capture = SimpleNamespace(pid=12, stats={})
        with patch("tools.playtest.chest_catalog", return_value=[CHEST]), \
             patch("tools.record._find_processes", side_effect=[[a], [a], [b]]), \
             patch("tools.snapshot.start_capture", return_value=capture):
            baseline = ram_probe("selected", "before")
            with self.assertRaisesRegex(ValueError, "game restarted"):
                ram_probe("selected", "after", baseline["token"])

    @patch("tools.record._find_processes")
    def test_no_game(self, games):
        games.return_value = []
        with self.assertRaises(ValueError):
            sample()

    @patch("tools.record._load_soul_target")
    @patch("tools.record._read_candidate")
    @patch("tools.record._find_processes", return_value=[SimpleNamespace(pid=12, create_time=10)])
    def test_symbol_reading_is_separate_evidence(self, games, read, target):
        with patch("tools.game.attach") as attach:
            attach.return_value.__enter__.return_value.snapshot.return_value = {"player.souls": 350.0}
            read.return_value = None  # the old pointer chain is dead
            result = sample()
            self.assertIsNone(result["value"])
            self.assertEqual(result["symbol"], {"player.souls": 350.0})
            attach.side_effect = ValueError("other build")
            read.return_value = 350.0
            result = sample()
            self.assertEqual((result["value"], result["symbol"], result["symbol_error"]), (350.0, None, "other build"))
            read.return_value = None
            with self.assertRaises(ValueError):
                sample()

    @patch("tools.game.attach", side_effect=ValueError("no game"))
    @patch("tools.record._load_soul_target")
    @patch("tools.record._read_candidate")
    @patch("tools.record._find_processes")
    def test_repeat_and_relaunch(self, games, read, target, _attach):
        a = [SimpleNamespace(pid=12, create_time=10)]
        b = [SimpleNamespace(pid=12, create_time=30)]
        games.side_effect = [a, a, a, a, a, b, b, b]
        read.side_effect = [0, 30, 31, 32]
        first = sample()
        self.assertEqual(first["value"], 0)
        self.assertEqual(sample()["value"], 30)
        with self.assertRaises(ValueError):
            sample()
        self.assertNotEqual(sample()["session"], first["session"])
