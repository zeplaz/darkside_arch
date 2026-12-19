"""Offline replay harness for AP location delivery.

Replays saved observation streams (the DLL's ``{"op":"open", ...}`` lines)
through the real catalog-resolution + delivery state machine, with a recording
client instead of a live websocket. No Archipelago server and no game process
are needed; the harness is the reproducible test bed for the dedup /
catalog-miss / reconnect cases in docs/chest_pilot.md track D.

Two halves:

- ``RecordingRuntime`` mirrors ``ApRuntime.submit_location_checks`` dedup and
  records what it would put on the wire.
- ``ReplayHarness`` ties a catalog + identities + ``ApState`` together and
  exposes ``open``/``reconnect``/``recover`` plus a CLI ``main()`` that emits a
  pass/fail/untested verdict table.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional

from ap.catalog import ApCatalog, CatalogEntry
from ap.reconcile import reconcile_checks
from ap.state import ApState
from ap.verdict import render_table, verdict_record, write_verdicts
from runtime.dll.host.handler import OpenHandler
from runtime.dll.host.targets_index import LocationIdentity, load_location_identities

REPO_ROOT = Path(__file__).resolve().parents[3]


@contextmanager
def workspace_tmp_db() -> Iterator[Path]:
    """A sqlite file at the workspace root — writable even where subdirectories
    are not (the DSH filesystem backend and the shell token differ)."""
    fd, name = tempfile.mkstemp(dir=str(REPO_ROOT), prefix="_dsh_replay_", suffix=".db")
    os.close(fd)
    try:
        yield Path(name)
    finally:
        for suffix in ("", "-wal", "-shm"):
            try:
                Path(name + suffix).unlink()
            except OSError:
                pass


@dataclass
class RecordingRuntime:
    """Recording stand-in for ApRuntime: dedups via ApState, records sends."""

    state: ApState
    checks: list[list[int]] = field(default_factory=list)
    goals: int = 0
    _identity: Optional[tuple[str, int, int]] = None
    pending: list[int] = field(default_factory=list)

    def set_identity(self, seed_name: str, team: int, slot: int) -> None:
        self._identity = (seed_name, team, slot)

    @property
    def identity(self) -> Optional[tuple[str, int, int]]:
        return self._identity

    def submit_location_checks(self, location_ids: list[int]) -> None:
        ids = [int(x) for x in location_ids]
        if not ids:
            return
        if self._identity is None:
            # Mirrors ApRuntime: held in-memory until the first Connected.
            self.pending.extend(ids)
            return
        new_ids = self.state.add_checked_locations(*self._identity, ids)
        if new_ids:
            self.checks.append(list(new_ids))

    def submit_goal(self) -> None:
        self.goals += 1


def hermetic_catalog() -> ApCatalog:
    # "Hotel Chest 3" is intentionally absent: it is the catalog-miss fixture.
    return ApCatalog(
        locations={
            "Hotel Chest 1": CatalogEntry("Hotel Chest 1", 2000),
            "Hotel Chest 2": CatalogEntry("Hotel Chest 2", 2001),
        },
        items={},
    )


def _with_location(catalog: ApCatalog, name: str, ap_id: int) -> ApCatalog:
    return ApCatalog(
        locations={**catalog._locations, name: CatalogEntry(name, ap_id)},
        items={},
    )


def hermetic_identities() -> dict:
    def ident(tid: str, label: str, region: int, layer: int, obj: int) -> LocationIdentity:
        return LocationIdentity(tid, label, region, layer, obj, "Triggered")

    return {
        (2, 6, 342, "Triggered"): ident("hotel_chest_1", "Hotel Chest 1", 2, 6, 342),
        (2, 6, 343, "Triggered"): ident("hotel_chest_2", "Hotel Chest 2", 2, 6, 343),
        # 344 is deliberately NOT in the hermetic catalog: the catalog-miss case.
        (2, 6, 344, "Triggered"): ident("hotel_chest_3_missing", "Hotel Chest 3", 2, 6, 344),
    }


class ReplayHarness:
    def __init__(
        self,
        catalog: ApCatalog,
        identities: dict,
        state: ApState,
    ) -> None:
        self.catalog = catalog
        self.identities = identities
        self.state = state

    def attach(
        self, seed: str = "SEED", team: int = 0, slot: int = 0, *, connected: bool = True
    ) -> tuple[RecordingRuntime, OpenHandler]:
        rt = RecordingRuntime(self.state)
        if connected:
            rt.set_identity(seed, team, slot)
        handler = OpenHandler(
            catalog=self.catalog,
            runtime=rt,
            identities=self.identities,
            state=self.state,
        )
        return rt, handler

    @staticmethod
    def open(
        handler: OpenHandler,
        *,
        region_id: int,
        layer_id: int,
        object_id: int,
        value_key: str = "Triggered",
        confirmed: bool = True,
    ) -> None:
        handler.handle_line(
            json.dumps(
                {
                    "op": "open",
                    "region_id": region_id,
                    "layer_id": layer_id,
                    "object_id": object_id,
                    "value_key": value_key,
                    "confirmed": confirmed,
                }
            )
        )

    def reconnect(
        self,
        seed: str,
        team: int,
        slot: int,
        *,
        server_checked: Iterable[int] = (),
        pending: Iterable[int] = (),
    ) -> list[int]:
        """Simulate a Connected packet; returns the LocationChecks payload."""
        return reconcile_checks(
            self.state,
            seed,
            team,
            slot,
            server_checked=list(server_checked),
            pending=list(pending),
        )

    def flush(self, handler: OpenHandler) -> None:
        handler.flush_observations()


def record_observations(path: Path, opens: Iterable[dict[str, Any]]) -> Path:
    """Append a saved observation stream (one ``op=open`` JSON object per line)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for o in opens:
            fh.write(json.dumps(o, ensure_ascii=False) + "\n")
    return path


def iter_observations(path: Path) -> Iterable[dict[str, Any]]:
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            yield json.loads(line)


def replay_stream(
    path: Path,
    catalog: ApCatalog,
    identities: dict,
    state: ApState,
    *,
    seed: str = "SEED",
    team: int = 0,
    slot: int = 0,
) -> tuple[RecordingRuntime, OpenHandler]:
    """Replay a saved observation stream and return the recording runtime."""
    harness = ReplayHarness(catalog, identities, state)
    rt, handler = harness.attach(seed, team, slot)
    for o in iter_observations(path):
        if o.get("op") == "open":
            harness.open(
                handler,
                region_id=int(o["region_id"]),
                layer_id=int(o["layer_id"]),
                object_id=int(o["object_id"]),
                value_key=str(o.get("value_key") or "Triggered"),
            )
    return rt, handler


# --- self-contained scenario demo (offline, deterministic) ------------------


def _demo_records() -> list[dict[str, Any]]:
    build = "ad419e8"
    session = "offline-replay"
    records: list[dict[str, Any]] = []

    def add(save_alias: str, action: str, expected: str, observed: str, verdict: str) -> None:
        records.append(
            verdict_record(
                build=build,
                session=session,
                save_alias=save_alias,
                action=action,
                expected=expected,
                observed=observed,
                source="runtime/dll/host/replay.py",
                verdict=verdict,
            )
        )

    catalog = hermetic_catalog()
    identities = hermetic_identities()

    # 1. repeated observation -> exactly one credited check
    st = ApState(":memory:")
    h = ReplayHarness(catalog, identities, st)
    rt, handler = h.attach()
    for _ in range(3):
        h.open(handler, region_id=2, layer_id=6, object_id=342)
    add(
        "hotel_chest_1",
        "replay the same open 3x",
        "exactly 1 LocationChecks, loc 2000",
        f"submissions={rt.checks} unconfirmed={st.unconfirmed_checks('SEED', 0, 0)}",
        "pass" if rt.checks == [[2000]] and st.unconfirmed_checks("SEED", 0, 0) == [2000] else "fail",
    )

    # 2. catalog miss is persisted, not dropped, recovered without a 2nd open
    st = ApState(":memory:")
    h = ReplayHarness(catalog, identities, st)
    rt, handler = h.attach()
    h.open(handler, region_id=2, layer_id=6, object_id=344)  # not in catalog
    miss_persisted = st.unresolved_observations() == [("2/6/344/Triggered", "Hotel Chest 3")]
    # fix the catalog: now it resolves
    fixed = _with_location(catalog, "Hotel Chest 3", 2002)
    h.catalog = fixed
    handler.catalog = fixed
    handler.flush_observations()
    add(
        "hotel_chest_3",
        "open unknown label, then fix catalog + flush (no 2nd open)",
        "1 recovered check loc 2002, 0 unresolved",
        f"resolved={st.resolved_observations()} checks={rt.checks}",
        "pass"
        if miss_persisted and rt.checks == [[2002]] and st.unresolved_observations() == []
        else "fail",
    )

    # 3. disconnect before send -> resend on reconnect, confirmed on 2nd connect
    st = ApState(":memory:")
    h = ReplayHarness(catalog, identities, st)
    rt, handler = h.attach(connected=False)  # never connected
    h.open(handler, region_id=2, layer_id=6, object_id=342)
    held = list(rt.pending)
    first = h.reconnect("SEED", 0, 0, server_checked=[], pending=held)
    second = h.reconnect("SEED", 0, 0, server_checked=[2000], pending=[])
    add(
        "hotel_chest_1",
        "open before connect, then reconnect twice",
        "1st connect sends [2000]; 2nd connect (server has it) sends []",
        f"first={first} second={second} status={st.check_status('SEED', 0, 0, 2000)}",
        "pass"
        if first == [2000] and second == [] and st.check_status("SEED", 0, 0, 2000) == "confirmed"
        else "fail",
    )

    # 4. seed/team/slot scoping: same location, two seeds -> independent state
    st = ApState(":memory:")
    h = ReplayHarness(catalog, identities, st)
    _, handler_a = h.attach("SEED_A", 0, 0)
    h.open(handler_a, region_id=2, layer_id=6, object_id=342)
    h.reconnect("SEED_A", 0, 0, server_checked=[2000], pending=[])
    _, handler_b = h.attach("SEED_B", 1, 2)
    h.open(handler_b, region_id=2, layer_id=6, object_id=342)
    add(
        "hotel_chest_1",
        "same chest opened in two seeds",
        "seed A confirmed, seed B pending (not wrongly confirmed)",
        f"A={st.check_status('SEED_A',0,0,2000)} B={st.check_status('SEED_B',1,2,2000)}",
        "pass"
        if st.check_status("SEED_A", 0, 0, 2000) == "confirmed"
        and st.check_status("SEED_B", 1, 2, 2000) == "pending"
        else "fail",
    )

    # 5. process restart: a fresh ApState over the same db recovers the ledger
    with workspace_tmp_db() as db:
        st1 = ApState(db)
        h1 = ReplayHarness(catalog, identities, st1)
        _, handler1 = h1.attach()
        h1.open(handler1, region_id=2, layer_id=6, object_id=342)
        st1.close()
        st2 = ApState(db)
        h2 = ReplayHarness(catalog, identities, st2)
        rt2, handler2 = h2.attach(connected=False)
        handler2.flush_observations()
        held2 = list(rt2.pending)
        resent = h2.reconnect("SEED", 0, 0, server_checked=[], pending=held2)
        add(
            "hotel_chest_1",
            "restart process over the same ap_state.db",
            "ledger recovers the check and resends [2000]",
            f"resent={resent}",
            "pass" if resent == [2000] else "fail",
        )
        st2.close()

    # 6. a DLL candidate (confirmed=false) is never credited as a check
    st = ApState(":memory:")
    h = ReplayHarness(catalog, identities, st)
    rt, handler = h.attach()
    h.open(handler, region_id=2, layer_id=6, object_id=342, confirmed=False)
    add(
        "hotel_chest_1",
        "DLL candidate (confirmed=false)",
        "no LocationChecks, no persisted observation",
        f"submissions={rt.checks} unresolved={st.unresolved_observations()} resolved={st.resolved_observations()}",
        "pass"
        if rt.checks == [] and st.resolved_observations() == [] and st.unresolved_observations() == []
        else "fail",
    )

    return records


def main(argv: Optional[list[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    p = argparse.ArgumentParser(prog="python -m runtime.dll.host.replay")
    p.add_argument("--out", type=Path, default=None, help="append verdict JSONL here")
    args = p.parse_args(argv)

    records = _demo_records()
    print(render_table(records))
    if args.out is not None:
        write_verdicts(args.out, records)
        print(f"\n[replay] verdicts appended to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
