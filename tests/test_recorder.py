"""Offline tests for runtime.mem.recorder (Track B — soul balance across restarts).

No game, no Windows memory, no PyMemoryEditor. Everything here is the pure
selection / keying / dedup / state-machine logic that the live tool wires to
``runtime.mem.win32``.

The sandbox grants file writes only to the workspace *root* (not subdirectories),
so every test fixture is a unique file directly under the repo root, cleaned up
afterwards.
"""

from __future__ import annotations

import os
import secrets
import unittest
from contextlib import contextmanager
from pathlib import Path

from runtime.mem.recorder import (
    VERDICT_FIELDS,
    VERDICT_VALUES,
    BuildFingerprint,
    Candidate,
    ProcessIdentity,
    Recorder,
    Verdict,
    VerdictLog,
    build_key,
    dedup,
    failures_by_session,
    select_candidate,
    session_token,
    summarize,
)

_REPO_ROOT = Path(__file__).resolve().parent.parent


@contextmanager
def _root_file(suffix: str = ""):
    """A unique file path directly under the workspace root (the sandbox grants
    write to the root, not to subdirectories)."""
    path = _REPO_ROOT / f"rec_{os.getpid()}_{secrets.token_hex(6)}{suffix}"
    try:
        yield path
    finally:
        try:
            path.unlink()
        except OSError:
            pass


def _recorder(log_path, *, alive=True, identities=None, now=None):
    """Build a Recorder over a fake process that only ever has one live PID."""
    state = {"identity": identities[0] if identities else None}

    def is_alive(pid: int) -> bool:
        if not alive:
            return False
        ident = state["identity"]
        return ident is not None and ident.pid == pid

    def discover():
        return state["identity"]

    rec = Recorder(
        VerdictLog(Path(log_path)),
        build="deadbeef" * 8,  # 64 hex chars
        is_alive=is_alive,
        discover=discover,
        now=now or (lambda: "2026-01-01T00:00:00+00:00"),
    )
    return rec, state


class TestSchema(unittest.TestCase):
    def test_fields_exactly_agreed(self):
        self.assertEqual(
            list(VERDICT_FIELDS),
            ["build", "session", "save", "action", "expected", "observed", "source", "timestamp", "verdict"],
        )
        self.assertEqual(VERDICT_VALUES, {"pass", "fail", "untested"})

    def test_from_dict_rejects_extra_field(self):
        good = {k: "x" for k in VERDICT_FIELDS}
        bad = {**good, "extra": "y"}
        with self.assertRaises(ValueError):
            Verdict.from_dict(bad)

    def test_from_dict_rejects_bad_verdict(self):
        good = {k: "x" for k in VERDICT_FIELDS}
        bad = {**good, "verdict": "maybe"}
        with self.assertRaises(ValueError):
            Verdict.from_dict(bad)

    def test_roundtrip(self):
        v = Verdict("b", "s", "hotel", "reload", "300.0", "300.0", "hud", "t", "pass")
        self.assertEqual(Verdict.from_dict(v.to_dict()), v)


class TestSelectCandidate(unittest.TestCase):
    def test_unique_match_is_not_list_order(self):
        # First candidate equals the OTHER value; the unique match is index 1.
        candidates = [
            Candidate("a", 500.0),
            Candidate("b", 300.0),
            Candidate("c", 500.0),
        ]
        sel = select_candidate(candidates, expected=300.0, tolerance=0.0)
        self.assertTrue(sel.ok)
        self.assertEqual(sel.matched.id, "b")
        self.assertEqual(sel.reason, "unique")

    def test_ambiguous_never_picks_candidates_zero(self):
        # Two candidates both agree; must refuse rather than take candidates[0].
        candidates = [
            Candidate("a", 500.0),
            Candidate("b", 300.0),
            Candidate("c", 500.0),
        ]
        sel = select_candidate(candidates, expected=500.0, tolerance=0.0)
        self.assertFalse(sel.ok)
        self.assertIsNone(sel.matched)
        self.assertEqual(sel.reason, "ambiguous")
        self.assertEqual({c.id for c in sel.matches}, {"a", "c"})

    def test_no_match(self):
        sel = select_candidate([Candidate("a", 500.0)], expected=999.0, tolerance=0.0)
        self.assertEqual(sel.reason, "none")
        self.assertIsNone(sel.matched)

    def test_all_unreadable(self):
        sel = select_candidate([Candidate("a", None), Candidate("b", None)], expected=1.0)
        self.assertEqual(sel.reason, "unreadable")

    def test_empty(self):
        sel = select_candidate([], expected=1.0)
        self.assertEqual(sel.reason, "empty")

    def test_tolerance_band(self):
        # HUD shows an integer; stored float is usually within +-0.5 of it.
        sel = select_candidate([Candidate("a", 300.4)], expected=300.0, tolerance=0.5)
        self.assertTrue(sel.ok)


class TestDedup(unittest.TestCase):
    def _row(self, build, session, save, action, observed):
        return Verdict(build, session, save, action, "0", observed, "hud", "t", "pass")

    def test_last_wins_by_key(self):
        rows = [
            self._row("b", "s1", "hotel", "reload", "1"),
            self._row("b", "s1", "hotel", "reload", "2"),  # duplicate -> wins
            self._row("b", "s2", "hotel", "reload", "3"),  # different session
        ]
        kept, dropped = dedup(rows)
        self.assertEqual(dropped, 1)
        self.assertEqual([r.observed for r in kept], ["2", "3"])


class TestStateMachine(unittest.TestCase):
    def test_attach_detach_relaunch_discards_state(self):
        ident_a = ProcessIdentity(pid=100, create_time=1000.0)
        ident_b = ProcessIdentity(pid=101, create_time=2000.0)
        with _root_file(".jsonl") as log_path:
            rec, state = _recorder(log_path, identities=[ident_a], alive=True)

            # initial: disconnected -> discover -> attach
            events = rec.tick()
            self.assertEqual(rec.phase.value, "attached")
            self.assertEqual([e.kind for e in events], ["attached"])
            self.assertEqual(rec.session, session_token(rec.build, ident_a))
            self.assertEqual(rec.identity, ident_a)

            # store per-session candidate state
            rec.store_candidate(Candidate("a", 300.0))
            self.assertEqual(len(rec.candidates()), 1)

            # process exits -> detach discards identity, session, candidates
            state["identity"] = None  # discover() now returns None
            events = rec.tick()
            self.assertEqual(rec.phase.value, "waiting")
            self.assertEqual([e.kind for e in events], ["detached"])
            self.assertIsNone(rec.identity)
            self.assertIsNone(rec.session)
            self.assertEqual(len(rec.candidates()), 0)

            # relaunch as a NEW process start -> fresh session, new token
            state["identity"] = ident_b
            events = rec.tick()
            self.assertEqual(rec.phase.value, "attached")
            self.assertEqual([e.kind for e in events], ["relaunched"])
            self.assertEqual(rec.session, session_token(rec.build, ident_b))
            self.assertNotEqual(rec.session, session_token(rec.build, ident_a))

    def test_pid_reuse_is_a_new_session(self):
        # Same PID, different create_time -> must NOT be treated as the same
        # process start (PIDs get recycled after exit).
        a = ProcessIdentity(pid=7, create_time=1000.0)
        b = ProcessIdentity(pid=7, create_time=5000.0)
        self.assertNotEqual(session_token("deadbeef" * 8, a), session_token("deadbeef" * 8, b))


class TestRecord(unittest.TestCase):
    def test_pass_fail_untested_derivation(self):
        with _root_file(".jsonl") as log_path:
            rec, _ = _recorder(log_path, identities=[ProcessIdentity(1, 1.0)], alive=True)
            rec.tick()
            r_pass = rec.record(save="hotel", action="reload", expected=300.0, observed=300.0, source="hud")
            r_fail = rec.record(save="hotel", action="reload", expected=300.0, observed=999.0, source="hud")
            r_untested = rec.record(save="hotel", action="reload", expected=None, observed=300.0, source="hud")
            r_unreadable = rec.record(save="hotel", action="reload", expected=300.0, observed=None, source="hud")

            self.assertEqual(r_pass.verdict, "pass")
            self.assertEqual(r_fail.verdict, "fail")
            self.assertEqual(r_untested.verdict, "untested")
            self.assertEqual(r_unreadable.verdict, "fail")

            rows, errors = rec.log.load_with_errors()
            self.assertEqual(errors, [])
            self.assertEqual(len(rows), 4)
            self.assertEqual(rows[0].verdict, "pass")

    def test_log_persists_and_dedups_across_restarts(self):
        with _root_file(".jsonl") as log_path:
            rec, _ = _recorder(log_path)
            rec.tick()
            rec.record(save="hotel", action="reload", expected=300.0, observed=300.0, source="hud")

            # A brand-new recorder over the SAME log file resumes it.
            rec2, _ = _recorder(log_path, identities=[ProcessIdentity(2, 2.0)], alive=True)
            rec2.tick()
            rec2.record(save="hotel", action="reload", expected=300.0, observed=300.0, source="hud")

            rows = VerdictLog(log_path).load()
            self.assertEqual(len(rows), 2)
            kept, dropped = dedup(rows)
            # Same build/save/action but different sessions -> not a duplicate.
            self.assertEqual(dropped, 0)
            self.assertEqual(len(kept), 2)

    def test_summary_and_failures_by_session(self):
        rows = [
            Verdict("b", "s1", "hotel", "reload", "300", "300", "hud", "t", "pass"),
            Verdict("b", "s1", "hotel", "earn", "301", "301", "hud", "t", "pass"),
            Verdict("b", "s2", "hotel", "reload", "300", "999", "hud", "t", "fail"),
            Verdict("b", "s2", "hotel", "reload", "300", "300", "hud", "t", "untested"),
        ]
        self.assertEqual(summarize(rows), {"pass": 2, "fail": 1, "untested": 1})
        self.assertEqual(set(failures_by_session(rows)), {"s2"})


class TestBuildKey(unittest.TestCase):
    def test_build_key_stable_and_detects_change(self):
        with _root_file(".exe") as exe:
            exe.write_bytes(b"MZ" + b"\x00" * 1024 + b"payload-A")
            k1 = build_key(exe)
            k2 = build_key(exe)
            self.assertEqual(k1.sha256, k2.sha256)
            self.assertEqual(k1.size, 2 + 1024 + len(b"payload-A"))

            exe.write_bytes(b"MZ" + b"\x00" * 1024 + b"payload-B")
            k3 = build_key(exe)
            self.assertNotEqual(k1.sha256, k3.sha256)
            self.assertIsInstance(k3, BuildFingerprint)


if __name__ == "__main__":
    unittest.main()
