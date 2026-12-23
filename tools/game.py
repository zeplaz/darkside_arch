"""Typed, read-only access to the running game through the x64 symbol table.

The pointer chains come from ``docs/symbols_x64.json`` (see ``tools/symbols.py``),
so a rebuild after a game update refreshes them. Nothing here writes memory or
calls a game function. Reads fail with :class:`GameUnavailable` on an unknown
build, at the menu and while loading; they never return a guess.
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator, Optional

from runtime.mem import win32
from runtime.mem.models import PROCESS_NAME
from tools.symbols import DEFAULT_OUT, load_symbols

ReadMemory = Callable[[int, int], Optional[bytes]]
_FORMATS = {"float": "<f", "int32": "<i", "pointer": "<Q"}


class GameUnavailable(ValueError):
    """No trustworthy reading right now."""


class Game:
    def __init__(self, table: dict[str, Any], base: int, read: ReadMemory) -> None:
        self._live, self._base, self._read = table.get("live") or {}, base, read
        if "player" not in self._live:
            raise GameUnavailable("the symbol table has no player path; rerun `python -m tools symbols`")

    def _value(self, name: str) -> int | float:
        row = self._live.get(name)
        if row is None:
            raise GameUnavailable(f"{name} is not in the symbol table for this build")
        address = self._base
        *hops, last = (int(o, 16) for o in row["offsets"])
        for hop in hops:
            address = self._unpack("pointer", address + hop)
            if not address:
                raise GameUnavailable("no player loaded")
        return self._unpack(row["type"], address + last)

    def _unpack(self, kind: str, address: int) -> int | float:
        fmt = _FORMATS[kind]
        raw = self._read(address, struct.calcsize(fmt))
        if raw is None:
            raise GameUnavailable(f"cannot read 0x{address:X}")
        return struct.unpack(fmt, raw)[0]

    def player(self) -> int:
        """Address of the live Player, checked against the class's own vtable."""
        address = int(self._value("player"))
        if not address:
            raise GameUnavailable("no player loaded")
        vtable = self._unpack("pointer", address) - self._base
        if vtable not in {int(v, 16) for v in self._live["player"]["vtable_rvas"]}:
            raise GameUnavailable("the player pointer does not lead to a Player object")
        return address

    def snapshot(self) -> dict[str, int | float]:
        """Every known value, read while the same Player stayed loaded."""
        before = self.player()
        values = {name: self._value(name) for name in self._live if name != "player"}
        if self.player() != before:
            raise GameUnavailable("the player changed during the read")
        bad = [name for name, v in values.items() if not math.isfinite(v)]
        if bad:
            raise GameUnavailable(f"not a number: {', '.join(bad)}")
        return values


@contextmanager
def attach(pid: Optional[int] = None, table: Path = DEFAULT_OUT) -> Iterator[Game]:
    """Open the running game read-only, after checking its exe matches the table."""
    import psutil

    if pid is None:
        pids = [p.pid for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() == PROCESS_NAME.lower()]
        if len(pids) != 1:
            raise GameUnavailable("start exactly one game" if pids else "the game is not running")
        pid = pids[0]
    try:
        exe = Path(psutil.Process(pid).exe())
    except psutil.Error as exc:
        raise GameUnavailable(f"cannot identify the running exe: {exc}") from exc
    symbols = load_symbols(exe, table)
    handle = win32.open_process(pid, write=False)
    try:
        base = win32.get_module_base(handle, PROCESS_NAME)
        yield Game(symbols, base, lambda address, size: win32.read_memory(handle, address, size))
    finally:
        win32.close_handle(handle)


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools game", description="Read live player values (read-only).")
    ap.add_argument("--json", action="store_true", help="one JSON object per reading")
    ap.add_argument("--watch", action="store_true", help="repeat every second until Ctrl+C, printing changes")
    args = ap.parse_args(argv)
    last: Any = None
    try:
        while True:
            try:
                with attach() as game:
                    now: Any = game.snapshot()
            except (OSError, ValueError) as exc:
                now = {"error": str(exc)}
            if now != last:
                print(json.dumps(now) if args.json else "\n".join(f"{k:<20} {v}" for k, v in now.items()) + "\n", flush=True)
                last = now
            if not args.watch:
                return 2 if "error" in now else 0
            time.sleep(1.0)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
