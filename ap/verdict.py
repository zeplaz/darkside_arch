"""Shared JSONL verdict schema and pass/fail/untested table renderer.

A verdict line is one JSON object per line with exactly these keys (order
stable, per docs/chest_pilot.md track D):

    build, session, save, action, expected, observed, source, timestamp,
    verdict

``verdict`` is one of ``pass`` | ``fail`` | ``untested``. A missing game or a
reboot is ``untested`` — the offline replay harness never needs the game, so it
emits pass/fail; a LIVE step that cannot run because the game/room is absent is
``untested``.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

VERDICT_FIELDS = [
    "build",
    "session",
    "save",
    "action",
    "expected",
    "observed",
    "source",
    "timestamp",
    "verdict",
]

VALID_VERDICTS = frozenset({"pass", "fail", "untested"})


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def verdict_record(
    *,
    build: str,
    session: str,
    save_alias: str,
    action: str,
    expected: str,
    observed: str,
    source: str,
    verdict: str,
    timestamp: Optional[str] = None,
) -> dict[str, Any]:
    """Build one verdict record with the exact field set/order."""
    if verdict not in VALID_VERDICTS:
        raise ValueError(f"verdict must be one of {sorted(VALID_VERDICTS)}, got {verdict!r}")
    return {
        "build": build,
        "session": session,
        "save": save_alias,
        "action": action,
        "expected": expected,
        "observed": observed,
        "source": source,
        "timestamp": timestamp or now_iso(),
        "verdict": verdict,
    }


def write_verdicts(path: Path, records: Iterable[dict[str, Any]]) -> Path:
    """Append verdict records as JSONL, enforcing the exact key order."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for rec in records:
            ordered = {k: rec[k] for k in VERDICT_FIELDS}
            fh.write(json.dumps(ordered, ensure_ascii=False) + "\n")
    return path


def load_verdicts(path: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        out.append(json.loads(line))
    return out


def overall_verdict(records: Iterable[dict[str, Any]]) -> str:
    """fail if any fail, else untested if any untested and no fail, else pass."""
    verdicts = [r["verdict"] for r in records]
    if "fail" in verdicts:
        return "fail"
    if "untested" in verdicts:
        return "untested"
    return "pass"


def render_table(records: Iterable[dict[str, Any]]) -> str:
    """Single pass/fail/untested Markdown table with the exact columns."""
    records = list(records)
    header = "| " + " | ".join(VERDICT_FIELDS) + " |"
    sep = "|" + "---|" * len(VERDICT_FIELDS)
    rows = [header, sep]
    for r in records:
        cells = [str(r.get(k, "")).replace("|", "\\|") for k in VERDICT_FIELDS]
        rows.append("| " + " | ".join(cells) + " |")
    tail = ""
    if records:
        tail = f"\n\n**Overall verdict:** `{overall_verdict(records)}`"
    return "\n".join(rows) + tail
