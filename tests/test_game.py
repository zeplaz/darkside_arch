import struct
from unittest import TestCase

from tools.game import Game, GameUnavailable

BASE, GAME, PLAYER, STATS = 0x140000000, 0x50000, 0x60000, 0x70000
SLOT, VTABLE = 0x1000, 0x2000
PATH = [hex(SLOT), "0x280"]
TABLE = {"live": {
    "player": {"type": "pointer", "offsets": PATH, "vtable_rvas": [hex(VTABLE)]},
    "game.pause_count": {"type": "int32", "offsets": [hex(SLOT), "0x168"]},
    "player.souls": {"type": "float", "offsets": [*PATH, "0x7B0"]},
    "player.wrath": {"type": "float", "offsets": [*PATH, "0x7A0", "0x4"]},
}}


class GameTests(TestCase):
    def setUp(self):
        self.memory = {
            BASE + SLOT: struct.pack("<Q", GAME),
            GAME + 0x168: struct.pack("<i", 1),
            GAME + 0x280: struct.pack("<Q", PLAYER),
            PLAYER: struct.pack("<Q", BASE + VTABLE),
            PLAYER + 0x7B0: struct.pack("<f", 350.0),
            PLAYER + 0x7A0: struct.pack("<Q", STATS),
            STATS + 4: struct.pack("<f", 12.5),
        }
        self.game = Game(TABLE, BASE, lambda address, size: self.memory.get(address))

    def test_snapshot_follows_the_chains(self):
        self.assertEqual(self.game.snapshot(), {"game.pause_count": 1, "player.souls": 350.0, "player.wrath": 12.5})

    def test_never_returns_a_guess(self):
        for address, value, message in [
            (BASE + SLOT, struct.pack("<Q", 0), "no player"),
            (GAME + 0x280, struct.pack("<Q", 0), "no player"),
            (PLAYER, struct.pack("<Q", BASE + 0x9999), "Player object"),
            (PLAYER + 0x7B0, None, "cannot read"),
            (PLAYER + 0x7B0, struct.pack("<f", float("nan")), "not a number"),
        ]:
            with self.subTest(address=hex(address), message=message):
                self.setUp()
                self.memory[address] = value
                with self.assertRaisesRegex(GameUnavailable, message):
                    self.game.snapshot()

    def test_player_swap_during_read_is_rejected(self):
        def read(address, size):
            if address == STATS + 4:  # a load screen replaces the player mid-read
                self.memory[GAME + 0x280] = struct.pack("<Q", PLAYER + 0x10000)
                self.memory[PLAYER + 0x10000] = struct.pack("<Q", BASE + VTABLE)
            return self.memory.get(address)

        with self.assertRaisesRegex(GameUnavailable, "changed"):
            Game(TABLE, BASE, read).snapshot()

    def test_table_without_a_player_path(self):
        with self.assertRaises(GameUnavailable):
            Game({"live": {}}, BASE, lambda *_: None)
