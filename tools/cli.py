"""`python -m tools <command>` — each command owns its own argparse (`<command> --help`)."""

from __future__ import annotations

import importlib
import sys
from typing import Optional

# name -> (module:function, one-line help). Order is the order shown in --help.
COMMANDS: dict[str, tuple[str, str]] = {
    "dashboard": ("tools.dashboard:main", "Browser UI: two save slots -> DIFF SAVES, then live RAM watches"),
    "capture": ("tools.snapshot:main_capture", "Identify a location from two .sav slots (RAM dump last resort)"),
    "scan": ("tools.scanner:main", "HUD numbers (exact or --diff), or --sav/--slots for a chest identity"),
    "stable": ("tools.stable:main", "Find a pointer chain that survives save reloads (two-session scan)"),
    "record": ("tools.record:main", "Resumable soul-balance recorder keyed by build + process start (JSONL)"),
    "identify": ("tools.save_object:main_identify", "Identify a location from a game_data dump (Chests/Artifacts.json), no save diff"),
    "locations": ("tools.world_catalog:main_locations", "List location checks with todo/done status"),
    "sync-world": ("tools.world_catalog:main_sync_world", "Refresh docs/world_*.json from worlds/darksiders/data"),
    "symbols": ("tools.symbols:main", "Build/query the x64 symbol table from names left in darksiders1.exe"),
    "game": ("tools.game:main", "Read souls / health / wrath / chaos from the running game via the symbol table"),
    "export-docs": ("tools.export_docs:main", "Write docs/memory_map.md from targets.json"),
    "save-brief": ("tools.save_brief:main", "Summarize a Keen JSON dump or a .sav slot (war decode)"),
    "save-diff": ("tools.save_diff:main", "Diff two Keen slots or JSON dumps; --location writes save_object"),
    "save-install": ("tools.save_install:main", "Rewrite the Steam UserId on an AP template save"),
    "save-patch": ("tools.save_patch:main", "Change .sav UserId via whatisaphone/war decode-encode"),
    "save-to-svd": ("tools.save_to_svd:main", "Rebuild a .sav as svd_fmt_0_0.sav (all slots UserId-patched, 2026 save)"),
    "dll-inject": ("tools.dll_inject:main", "Inject darkside_arch.dll into a running darksiders1.exe"),
    "poke": ("tools.poke:main", "Write a value (Souls / item count / raw address) into the running game"),
    "dll-selftest": ("tools.dll_selftest:main", "Smoke-test darkside_arch.dll (load + IPC + poke) without the game"),
}


def _usage() -> str:
    width = max(map(len, COMMANDS))
    rows = "\n".join(f"  {name:<{width}}  {text}" for name, (_, text) in COMMANDS.items())
    return f"usage: python -m tools <command> [--help]\n\ncommands:\n{rows}\n"


def main(argv: Optional[list[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in {"-h", "--help", "help"}:
        print(_usage())
        return 0
    entry = COMMANDS.get(argv[0])
    if entry is None:
        print(f"[ERROR] unknown command {argv[0]!r}\n\n{_usage()}")
        return 2
    module, func = entry[0].split(":")
    return getattr(importlib.import_module(module), func)(argv[1:])
