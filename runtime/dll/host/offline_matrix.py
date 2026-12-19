"""Consolidated offline verdict matrix (tracks C + D).

One pass/fail/untested table over every deterministic, offline scenario the
sprint can run without the game: save-diff confirmation (C) and AP delivery
reconciliation (D). B's soul recorder is covered by its 17 unit tests; its
verdict rows are live-only (HUD + reload + relaunch + reboot).

Run:  python -m runtime.dll.host.offline_matrix [--out verdicts.jsonl]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any, Optional

from ap.verdict import render_table, verdict_record, write_verdicts
from runtime.dll.host.confirm import confirm_open
from runtime.dll.host.replay import _demo_records
from tools.save_brief import load_save

REPO_ROOT = Path(__file__).resolve().parents[3]
SLOTS = REPO_ROOT / "saves" / "_scratch" / "slots"
NEWEST = REPO_ROOT / "saves" / "_scratch" / "sacha_newest"

BUILD = "ad419e8"


def _chest_records() -> list[dict[str, Any]]:
    slot1 = load_save(SLOTS / "slot_1.json")
    slot2 = load_save(SLOTS / "slot_2.json")
    s2 = load_save(NEWEST / "slot_2.json")
    s3 = load_save(NEWEST / "slot_3.json")

    cases = [
        (
            "hotel",
            "chest 1 closed->open (2,6,342)",
            confirm_open(slot1, slot2, world="overworld", region_id=2, layer_id=6, object_id=342),
            True,
        ),
        (
            "hotel",
            "chest 2 closed->open (260,1,16)",
            confirm_open(s2, s3, world="overworld", region_id=260, layer_id=1, object_id=16),
            True,
        ),
        (
            "hotel",
            "unrelated object 999 must not confirm",
            confirm_open(slot1, slot2, world="overworld", region_id=2, layer_id=6, object_id=999),
            False,
        ),
        (
            "hotel",
            "no change (same save) must not confirm",
            confirm_open(slot1, slot1, world="overworld", region_id=2, layer_id=6, object_id=342),
            False,
        ),
        (
            "hotel",
            "open->closed reversal must not confirm",
            confirm_open(slot2, slot1, world="overworld", region_id=2, layer_id=6, object_id=342),
            False,
        ),
    ]
    out: list[dict[str, Any]] = []
    for save, action, actual, expected in cases:
        out.append(
            verdict_record(
                build=BUILD,
                session="offline-fixtures",
                save_alias=save,
                action=action,
                expected=str(expected),
                observed=str(actual),
                source="runtime/dll/host/confirm.py",
                verdict="pass" if actual == expected else "fail",
            )
        )
    return out


def main(argv: Optional[list[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    p = argparse.ArgumentParser(prog="python -m runtime.dll.host.offline_matrix")
    p.add_argument("--out", type=Path, default=None, help="append the merged verdict JSONL here")
    args = p.parse_args(argv)

    records = _chest_records() + _demo_records()
    print(render_table(records))
    if args.out is not None:
        write_verdicts(args.out, records)
        print(f"\n[matrix] verdicts appended to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
