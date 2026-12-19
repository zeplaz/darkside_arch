"""Offline tests for tools.record's one-shot sampler (P1 recorder fix)."""

from __future__ import annotations

import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from runtime.mem.recorder import VerdictLog
from tools.record import _record_once


class RecordOnceTests(TestCase):
    @patch("tools.record._find_processes")
    @patch("tools.record._read_candidate")
    def test_retries_past_loading_screen(self, read, find) -> None:
        ident = SimpleNamespace(pid=12, create_time=10.0)
        find.return_value = [ident]
        # First read is unavailable (loading screen); the second succeeds.
        read.side_effect = [None, 350.0]

        target = SimpleNamespace(label="Soul_Count", id="soul_count")
        args = SimpleNamespace(
            save="hotel",
            action="earn",
            expected=350.0,
            retries=3,
            retry_delay=0.0,
            tolerance=0.5,
        )
        with tempfile.TemporaryDirectory() as tmp:
            rc = _record_once(target, "deadbeef" * 8, VerdictLog(Path(tmp) / "v.jsonl"), args)
            self.assertEqual(rc, 0)
            rows = VerdictLog(Path(tmp) / "v.jsonl").load()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].observed, "350.0")
            self.assertEqual(rows[0].verdict, "pass")

    @patch("tools.record._find_processes")
    @patch("tools.record._read_candidate")
    def test_never_available_records_untested(self, read, find) -> None:
        find.return_value = [SimpleNamespace(pid=12, create_time=10.0)]
        read.return_value = None  # every read fails

        target = SimpleNamespace(label="Soul_Count", id="soul_count")
        args = SimpleNamespace(
            save="hotel",
            action="idle",
            expected=None,
            retries=2,
            retry_delay=0.0,
            tolerance=0.5,
        )
        with tempfile.TemporaryDirectory() as tmp:
            _record_once(target, "deadbeef" * 8, VerdictLog(Path(tmp) / "v.jsonl"), args)
            rows = VerdictLog(Path(tmp) / "v.jsonl").load()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0].verdict, "untested")
            self.assertEqual(rows[0].observed, "")
