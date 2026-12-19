from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from types import SimpleNamespace

from tools.playtest import compare, sample


class PlaytestTests(TestCase):
    def test_same_slot(self):
        with self.assertRaises(ValueError):
            compare(Path("example.sav"), 1, 1)

    @patch("tools.record._find_processes")
    def test_no_game(self, games):
        games.return_value = []
        with self.assertRaises(ValueError):
            sample()

    @patch("tools.record._load_soul_target")
    @patch("tools.record._read_candidate")
    @patch("tools.record._find_processes")
    def test_repeat_and_relaunch(self, games, read, target):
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
