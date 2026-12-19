"""Offline delivery tests: dedup, catalog-miss, reconnect, seed scoping.

Runs with stdlib unittest — no Archipelago server, no game, no websockets.

    python -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import unittest

from ap.reconcile import reconcile_checks
from ap.state import ApState, CHECK_CONFIRMED, CHECK_PENDING, CHECK_SENT
from ap.verdict import VALID_VERDICTS, overall_verdict, render_table, verdict_record
from runtime.dll.host.replay import (
    ReplayHarness,
    RecordingRuntime,
    _demo_records,
    hermetic_catalog,
    hermetic_identities,
    workspace_tmp_db,
)

CATALOG = hermetic_catalog()
IDENTITIES = hermetic_identities()
CHEST1 = dict(region_id=2, layer_id=6, object_id=342)  # "Hotel Chest 1" -> 2000
CHEST2 = dict(region_id=2, layer_id=6, object_id=343)  # "Hotel Chest 2" -> 2001
MISS = dict(region_id=2, layer_id=6, object_id=344)    # "Hotel Chest 3" -> absent


def make_harness() -> tuple[ApState, ReplayHarness]:
    st = ApState(":memory:")
    return st, ReplayHarness(CATALOG, IDENTITIES, st)


class TestCatalogMiss(unittest.TestCase):
    def test_miss_is_persisted_not_dropped(self) -> None:
        st, h = make_harness()
        rt, handler = h.attach()
        h.open(handler, **MISS)
        # The old code marked the key reported and dropped it forever.
        self.assertEqual(rt.checks, [], "catalog miss must not submit")
        self.assertEqual(
            st.unresolved_observations(),
            [("2/6/344/Triggered", "Hotel Chest 3")],
        )

    def test_miss_recovers_without_second_open(self) -> None:
        st, h = make_harness()
        rt, handler = h.attach()
        h.open(handler, **MISS)
        # Fix the catalog and flush — no second open event.
        handler.catalog = hermetic_catalog_fixed()
        handler.flush_observations()
        self.assertEqual(rt.checks, [[2002]])
        self.assertEqual(st.unresolved_observations(), [])


def hermetic_catalog_fixed():
    from ap.catalog import ApCatalog, CatalogEntry

    return ApCatalog(
        locations={
            "Hotel Chest 1": CatalogEntry("Hotel Chest 1", 2000),
            "Hotel Chest 2": CatalogEntry("Hotel Chest 2", 2001),
            "Hotel Chest 3": CatalogEntry("Hotel Chest 3", 2002),
        },
        items={},
    )


class TestDedup(unittest.TestCase):
    def test_repeated_observation_yields_one_check(self) -> None:
        st, h = make_harness()
        rt, handler = h.attach()
        for _ in range(3):
            h.open(handler, **CHEST1)
        self.assertEqual(rt.checks, [[2000]])
        self.assertEqual(st.unconfirmed_checks("SEED", 0, 0), [2000])
        self.assertEqual(st.checked_locations("SEED", 0, 0), [2000])

    def test_distinct_observations_are_distinct_checks(self) -> None:
        st, h = make_harness()
        rt, handler = h.attach()
        h.open(handler, **CHEST1)
        h.open(handler, **CHEST2)
        self.assertEqual(rt.checks, [[2000], [2001]])


class TestCandidate(unittest.TestCase):
    def test_candidate_is_not_a_check(self) -> None:
        st, h = make_harness()
        rt, handler = h.attach()
        h.open(handler, region_id=2, layer_id=6, object_id=342, confirmed=False)
        self.assertEqual(rt.checks, [])
        self.assertEqual(st.resolved_observations(), [])
        self.assertEqual(st.unresolved_observations(), [])

    def test_confirmed_open_still_submits(self) -> None:
        st, h = make_harness()
        rt, handler = h.attach()
        h.open(handler, region_id=2, layer_id=6, object_id=342, confirmed=True)
        self.assertEqual(rt.checks, [[2000]])


class TestAck(unittest.TestCase):
    def test_open_returns_ack_identity(self) -> None:
        st, h = make_harness()
        _, handler = h.attach()
        ack = handler.handle_line(
            json.dumps(
                {"op": "open", "region_id": 2, "layer_id": 6, "object_id": 342, "confirmed": True}
            )
        )
        self.assertEqual(ack, (2, 6, 342))

    def test_candidate_also_returns_ack(self) -> None:
        st, h = make_harness()
        _, handler = h.attach()
        ack = handler.handle_line(
            json.dumps(
                {"op": "open", "region_id": 2, "layer_id": 6, "object_id": 342, "confirmed": False}
            )
        )
        self.assertEqual(ack, (2, 6, 342))


class TestReconnect(unittest.TestCase):
    def test_disconnect_before_send_resends_once(self) -> None:
        st, h = make_harness()
        rt, handler = h.attach(connected=False)  # never Connected
        h.open(handler, **CHEST1)
        self.assertEqual(rt.pending, [2000])
        first = h.reconnect("SEED", 0, 0, server_checked=[], pending=list(rt.pending))
        second = h.reconnect("SEED", 0, 0, server_checked=[2000], pending=[])
        self.assertEqual(first, [2000])
        self.assertEqual(second, [])
        self.assertEqual(st.check_status("SEED", 0, 0, 2000), CHECK_CONFIRMED)

    def test_reconcile_marks_confirmed_from_server_list(self) -> None:
        st, h = make_harness()
        rt, handler = h.attach()
        h.open(handler, **CHEST1)
        h.open(handler, **CHEST2)
        # Server already knows 2000, so only 2001 should be (re)sent.
        to_send = h.reconnect("SEED", 0, 0, server_checked=[2000], pending=[])
        self.assertEqual(to_send, [2001])
        self.assertEqual(st.check_status("SEED", 0, 0, 2000), CHECK_CONFIRMED)
        self.assertEqual(st.check_status("SEED", 0, 0, 2001), CHECK_PENDING)


class TestScoping(unittest.TestCase):
    def test_same_identity_two_seeds_rearms(self) -> None:
        st, h = make_harness()
        _, ha = h.attach("SEED_A", 0, 0)
        h.open(ha, **CHEST1)
        h.reconnect("SEED_A", 0, 0, server_checked=[2000], pending=[])
        _, hb = h.attach("SEED_B", 1, 2)
        h.open(hb, **CHEST1)
        self.assertEqual(st.check_status("SEED_A", 0, 0, 2000), CHECK_CONFIRMED)
        self.assertEqual(st.check_status("SEED_B", 1, 2, 2000), CHECK_PENDING)
        self.assertEqual(st.unconfirmed_checks("SEED_B", 1, 2), [2000])


class TestRestart(unittest.TestCase):
    def test_process_restart_recovers_ledger(self) -> None:
        with workspace_tmp_db() as db:
            st1 = ApState(db)
            h1 = ReplayHarness(CATALOG, IDENTITIES, st1)
            _, handler1 = h1.attach()
            h1.open(handler1, **CHEST1)
            st1.close()

            st2 = ApState(db)
            h2 = ReplayHarness(CATALOG, IDENTITIES, st2)
            rt2, handler2 = h2.attach(connected=False)
            handler2.flush_observations()
            resent = h2.reconnect("SEED", 0, 0, server_checked=[], pending=list(rt2.pending))
            self.assertEqual(resent, [2000])
            st2.close()


class TestVerdict(unittest.TestCase):
    def test_exact_fields_and_order(self) -> None:
        rec = verdict_record(
            build="b", session="s", save_alias="sa", action="a", expected="e",
            observed="o", source="src", verdict="pass", timestamp="t",
        )
        self.assertEqual(
            list(rec.keys()),
            ["build", "session", "save", "action", "expected",
             "observed", "source", "timestamp", "verdict"],
        )

    def test_invalid_verdict_rejected(self) -> None:
        with self.assertRaises(ValueError):
            verdict_record(
                build="b", session="s", save_alias="sa", action="a", expected="e",
                observed="o", source="src", verdict="maybe",
            )

    def test_overall_and_table(self) -> None:
        recs = [
            verdict_record(build="b", session="s", save_alias="a1", action="x",
                           expected="e", observed="o", source="s", verdict="pass"),
            verdict_record(build="b", session="s", save_alias="a2", action="x",
                           expected="e", observed="o", source="s", verdict="untested"),
        ]
        self.assertEqual(overall_verdict(recs), "untested")
        table = render_table(recs)
        self.assertIn("save", table)
        self.assertIn("untested", table)

    def test_valid_verdict_set(self) -> None:
        self.assertEqual(VALID_VERDICTS, frozenset({"pass", "fail", "untested"}))


class TestDemo(unittest.TestCase):
    def test_demo_records_all_pass(self) -> None:
        recs = _demo_records()
        self.assertGreaterEqual(len(recs), 5)
        self.assertTrue(all(r["verdict"] == "pass" for r in recs), recs)


if __name__ == "__main__":
    unittest.main()
