"""Dedicated AP resync state. Not the mapper debug DB."""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional, Sequence

from ap.protocol import NetworkItem

# location_check_status.status values.
CHECK_PENDING = "pending"      # observed, not yet sent/confirmed
CHECK_SENT = "sent"            # queued on a socket, not yet server-confirmed
CHECK_CONFIRMED = "confirmed"  # present in the server's checked_locations

DB_FILE = Path("ap_state.db")


@dataclass(frozen=True)
class ReceivedRow:
    seed_name: str
    team: int
    slot: int
    idx: int
    item_id: int
    location: int
    player: int
    flags: int
    applied: int


class ApState:
    def __init__(self, db_path: Path = DB_FILE) -> None:
        self._path = db_path
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._conn.execute("PRAGMA synchronous=NORMAL;")
        self._init_schema()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _init_schema(self) -> None:
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS slot_state (
                seed_name TEXT NOT NULL,
                team INTEGER NOT NULL,
                slot INTEGER NOT NULL,
                last_ingested_index INTEGER NOT NULL DEFAULT 0,
                last_applied_index INTEGER NOT NULL DEFAULT 0,
                server_host TEXT,
                server_port INTEGER,
                blade_granted INTEGER NOT NULL DEFAULT 0,
                goal_sent INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (seed_name, team, slot)
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS received_items (
                seed_name TEXT NOT NULL,
                team INTEGER NOT NULL,
                slot INTEGER NOT NULL,
                idx INTEGER NOT NULL,
                item_id INTEGER NOT NULL,
                location INTEGER NOT NULL,
                player INTEGER NOT NULL,
                flags INTEGER NOT NULL DEFAULT 0,
                applied INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (seed_name, team, slot, idx)
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS checked_locations (
                seed_name TEXT NOT NULL,
                team INTEGER NOT NULL,
                slot INTEGER NOT NULL,
                location_id INTEGER NOT NULL,
                PRIMARY KEY (seed_name, team, slot, location_id)
            )
            """
        )
        # Raw observation ledger: one row per DLL identity (region/layer/object/
        # value_key), independent of seed/team/slot. `resolved=0` keeps a
        # catalog miss so it can be recovered without a second in-game opening.
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS location_observations (
                identity_key TEXT PRIMARY KEY,
                label TEXT NOT NULL,
                location_id INTEGER,
                resolved INTEGER NOT NULL DEFAULT 0,
                seed_name TEXT NOT NULL DEFAULT '',
                team INTEGER NOT NULL DEFAULT 0,
                slot INTEGER NOT NULL DEFAULT 0,
                first_seen TEXT NOT NULL DEFAULT '',
                last_seen TEXT NOT NULL DEFAULT ''
            )
            """
        )
        # Per-(seed, team, slot, location_id) delivery state: pending -> sent ->
        # confirmed. Reconnect resends every non-confirmed row exactly once.
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS location_check_status (
                seed_name TEXT NOT NULL,
                team INTEGER NOT NULL,
                slot INTEGER NOT NULL,
                location_id INTEGER NOT NULL,
                label TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                PRIMARY KEY (seed_name, team, slot, location_id)
            )
            """
        )
        self._ensure_observation_scope_columns()
        self._conn.commit()

    def _ensure_observation_scope_columns(self) -> None:
        """Migrate older DBs that predate seed-scoping on the observation ledger."""
        cols = {r[1] for r in self._conn.execute("PRAGMA table_info(location_observations)")}
        if "seed_name" not in cols:
            self._conn.execute(
                "ALTER TABLE location_observations ADD COLUMN seed_name TEXT NOT NULL DEFAULT ''"
            )
        if "team" not in cols:
            self._conn.execute(
                "ALTER TABLE location_observations ADD COLUMN team INTEGER NOT NULL DEFAULT 0"
            )
        if "slot" not in cols:
            self._conn.execute(
                "ALTER TABLE location_observations ADD COLUMN slot INTEGER NOT NULL DEFAULT 0"
            )

    def _ensure_slot(self, seed_name: str, team: int, slot: int) -> None:
        self._conn.execute(
            """
            INSERT OR IGNORE INTO slot_state (seed_name, team, slot)
            VALUES (?, ?, ?)
            """,
            (seed_name, team, slot),
        )

    def bind_server(
        self,
        seed_name: str,
        team: int,
        slot: int,
        host: str,
        port: int,
    ) -> None:
        with self._lock:
            self._ensure_slot(seed_name, team, slot)
            self._conn.execute(
                """
                UPDATE slot_state
                SET server_host = ?, server_port = ?
                WHERE seed_name = ? AND team = ? AND slot = ?
                """,
                (host, port, seed_name, team, slot),
            )
            self._conn.commit()

    def last_ingested_index(self, seed_name: str, team: int, slot: int) -> int:
        with self._lock:
            self._ensure_slot(seed_name, team, slot)
            row = self._conn.execute(
                """
                SELECT last_ingested_index FROM slot_state
                WHERE seed_name = ? AND team = ? AND slot = ?
                """,
                (seed_name, team, slot),
            ).fetchone()
            return int(row["last_ingested_index"]) if row else 0

    def ingest_received(
        self,
        seed_name: str,
        team: int,
        slot: int,
        start_index: int,
        items: Sequence[NetworkItem],
    ) -> list[ReceivedRow]:
        """Store ReceivedItems by absolute index. Replay does not clear applied flags.

        Returns rows that still need a RAM apply (new or previously unapplied).
        """
        pending: list[ReceivedRow] = []
        with self._lock:
            self._ensure_slot(seed_name, team, slot)
            max_idx = self._conn.execute(
                """
                SELECT last_ingested_index FROM slot_state
                WHERE seed_name = ? AND team = ? AND slot = ?
                """,
                (seed_name, team, slot),
            ).fetchone()
            ingested = int(max_idx["last_ingested_index"]) if max_idx else 0
            for offset, item in enumerate(items):
                idx = start_index + offset
                self._conn.execute(
                    """
                    INSERT OR IGNORE INTO received_items (
                        seed_name, team, slot, idx, item_id, location, player, flags, applied
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                    """,
                    (
                        seed_name,
                        team,
                        slot,
                        idx,
                        item.item,
                        item.location,
                        item.player,
                        item.flags,
                    ),
                )
                row = self._conn.execute(
                    """
                    SELECT * FROM received_items
                    WHERE seed_name = ? AND team = ? AND slot = ? AND idx = ?
                    """,
                    (seed_name, team, slot, idx),
                ).fetchone()
                if row is None:
                    continue
                rec = _row_to_received(row)
                if rec.applied == 0:
                    pending.append(rec)
                if idx + 1 > ingested:
                    ingested = idx + 1
            self._conn.execute(
                """
                UPDATE slot_state SET last_ingested_index = ?
                WHERE seed_name = ? AND team = ? AND slot = ?
                """,
                (ingested, seed_name, team, slot),
            )
            self._conn.commit()
        return pending

    def mark_applied(
        self, seed_name: str, team: int, slot: int, idx: int
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE received_items SET applied = 1
                WHERE seed_name = ? AND team = ? AND slot = ? AND idx = ?
                """,
                (seed_name, team, slot, idx),
            )
            self._conn.commit()

    def is_pending(self, seed_name: str, team: int, slot: int, idx: int) -> bool:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT applied FROM received_items
                WHERE seed_name = ? AND team = ? AND slot = ? AND idx = ?
                """,
                (seed_name, team, slot, idx),
            ).fetchone()
            return row is not None and not row["applied"]

    def pending_applies(
        self, seed_name: str, team: int, slot: int
    ) -> list[ReceivedRow]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM received_items
                WHERE seed_name = ? AND team = ? AND slot = ? AND applied = 0
                ORDER BY idx
                """,
                (seed_name, team, slot),
            ).fetchall()
            return [_row_to_received(r) for r in rows]

    def item_count(self, seed_name: str, team: int, slot: int, item_id: int) -> int:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT COUNT(*) AS n FROM received_items
                WHERE seed_name = ? AND team = ? AND slot = ? AND item_id = ?
                """,
                (seed_name, team, slot, item_id),
            ).fetchone()
            return int(row["n"]) if row else 0

    def add_checked_locations(
        self, seed_name: str, team: int, slot: int, location_ids: Iterable[int]
    ) -> list[int]:
        """Insert location ids. Returns ids that were new.

        Also records a ``pending`` row in ``location_check_status`` so the
        pending/sent/confirmed machine sees every decided check.
        """
        new_ids: list[int] = []
        with self._lock:
            self._ensure_slot(seed_name, team, slot)
            for loc in location_ids:
                loc_i = int(loc)
                cur = self._conn.execute(
                    """
                    INSERT OR IGNORE INTO checked_locations (
                        seed_name, team, slot, location_id
                    )
                    VALUES (?, ?, ?, ?)
                    """,
                    (seed_name, team, slot, loc_i),
                )
                if cur.rowcount:
                    new_ids.append(loc_i)
                # Idempotent: an already-confirmed row is never downgraded.
                self._conn.execute(
                    """
                    INSERT OR IGNORE INTO location_check_status (
                        seed_name, team, slot, location_id, label, status
                    )
                    VALUES (?, ?, ?, ?, '', ?)
                    """,
                    (seed_name, team, slot, loc_i, CHECK_PENDING),
                )
            self._conn.commit()
        return new_ids

    def checked_locations(
        self, seed_name: str, team: int, slot: int
    ) -> list[int]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT location_id FROM checked_locations
                WHERE seed_name = ? AND team = ? AND slot = ?
                ORDER BY location_id
                """,
                (seed_name, team, slot),
            ).fetchall()
            return [int(r["location_id"]) for r in rows]

    # --- observation ledger -------------------------------------------------

    def observe_location(
        self,
        identity_key: str,
        label: str,
        location_id: Optional[int] = None,
        seed_name: str = "",
        team: int = 0,
        slot: int = 0,
    ) -> tuple[bool, Optional[int]]:
        """Dedup + persist one raw observation.

        Returns ``(is_new, resolved_location_id)``. ``is_new`` is True only the
        first time this identity is seen; ``resolved_location_id`` is None while
        the label is not in the world catalog. A previously-unresolved
        observation is resolved in place when a later call supplies an id.
        """
        now = _now_iso()
        with self._lock:
            row = self._conn.execute(
                """
                SELECT location_id, resolved, seed_name FROM location_observations
                WHERE identity_key = ?
                """,
                (identity_key,),
            ).fetchone()
            if row is None:
                self._conn.execute(
                    """
                    INSERT INTO location_observations (
                        identity_key, label, location_id, resolved,
                        seed_name, team, slot, first_seen, last_seen
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        identity_key,
                        label,
                        location_id,
                        1 if location_id is not None else 0,
                        seed_name,
                        team,
                        slot,
                        now,
                        now,
                    ),
                )
                self._conn.commit()
                return True, location_id
            existing = int(row["location_id"]) if row["location_id"] is not None else None
            if not bool(row["resolved"]) and location_id is not None:
                # Resolve in place; adopt the new seed if the stored row was a
                # legacy (unscoped) row so it stops being quarantined.
                if not str(row["seed_name"]) and seed_name:
                    self._conn.execute(
                        """
                        UPDATE location_observations
                        SET location_id = ?, resolved = 1, seed_name = ?, team = ?, slot = ?,
                            last_seen = ?
                        WHERE identity_key = ?
                        """,
                        (location_id, seed_name, team, slot, now, identity_key),
                    )
                else:
                    self._conn.execute(
                        """
                        UPDATE location_observations
                        SET location_id = ?, resolved = 1, last_seen = ?
                        WHERE identity_key = ?
                        """,
                        (location_id, now, identity_key),
                    )
                self._conn.commit()
                return False, location_id
            self._conn.execute(
                """
                UPDATE location_observations SET last_seen = ?
                WHERE identity_key = ?
                """,
                (now, identity_key),
            )
            self._conn.commit()
            return False, existing

    def resolve_observation(self, identity_key: str, location_id: int) -> bool:
        """Resolve a previously-unresolved observation (catalog fix)."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT resolved, location_id FROM location_observations
                WHERE identity_key = ?
                """,
                (identity_key,),
            ).fetchone()
            if row is None:
                return False
            if bool(row["resolved"]) and row["location_id"] == int(location_id):
                return False
            self._conn.execute(
                """
                UPDATE location_observations SET location_id = ?, resolved = 1
                WHERE identity_key = ?
                """,
                (int(location_id), identity_key),
            )
            self._conn.commit()
            return True

    def unresolved_observations(
        self, seed_name: Optional[str] = None, team: int = 0, slot: int = 0
    ) -> list[tuple[str, str]]:
        with self._lock:
            if seed_name is None:
                rows = self._conn.execute(
                    """
                    SELECT identity_key, label FROM location_observations
                    WHERE resolved = 0 ORDER BY first_seen
                    """
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT identity_key, label FROM location_observations
                    WHERE resolved = 0 AND seed_name = ? AND team = ? AND slot = ?
                    ORDER BY first_seen
                    """,
                    (seed_name, team, slot),
                ).fetchall()
            return [(str(r["identity_key"]), str(r["label"])) for r in rows]

    def resolved_observations(
        self, seed_name: Optional[str] = None, team: int = 0, slot: int = 0
    ) -> list[tuple[str, str, int]]:
        with self._lock:
            if seed_name is None:
                rows = self._conn.execute(
                    """
                    SELECT identity_key, label, location_id FROM location_observations
                    WHERE resolved = 1 ORDER BY first_seen
                    """
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT identity_key, label, location_id FROM location_observations
                    WHERE resolved = 1 AND seed_name = ? AND team = ? AND slot = ?
                    ORDER BY first_seen
                    """,
                    (seed_name, team, slot),
                ).fetchall()
            return [
                (str(r["identity_key"]), str(r["label"]), int(r["location_id"]))
                for r in rows
            ]

    # --- pending / sent / confirmed machine --------------------------------

    def ensure_check(
        self, seed_name: str, team: int, slot: int, location_id: int, label: str = ""
    ) -> bool:
        """Insert a check as pending if absent. Returns True when new."""
        with self._lock:
            self._ensure_slot(seed_name, team, slot)
            cur = self._conn.execute(
                """
                INSERT OR IGNORE INTO location_check_status (
                    seed_name, team, slot, location_id, label, status
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (seed_name, team, slot, int(location_id), label, CHECK_PENDING),
            )
            self._conn.commit()
            return bool(cur.rowcount)

    def mark_checks_sent(
        self, seed_name: str, team: int, slot: int, location_ids: Iterable[int]
    ) -> None:
        with self._lock:
            for loc in location_ids:
                self._conn.execute(
                    """
                    UPDATE location_check_status SET status = ?
                    WHERE seed_name = ? AND team = ? AND slot = ?
                      AND location_id = ? AND status = ?
                    """,
                    (CHECK_SENT, seed_name, team, slot, int(loc), CHECK_PENDING),
                )
            self._conn.commit()

    def confirm_checks(
        self, seed_name: str, team: int, slot: int, location_ids: Iterable[int]
    ) -> None:
        """Mark the server-authoritative checked_locations as confirmed."""
        with self._lock:
            self._ensure_slot(seed_name, team, slot)
            for loc in location_ids:
                self._conn.execute(
                    """
                    INSERT INTO location_check_status (
                        seed_name, team, slot, location_id, label, status
                    )
                    VALUES (?, ?, ?, ?, '', ?)
                    ON CONFLICT(seed_name, team, slot, location_id)
                    DO UPDATE SET status = excluded.status
                    """,
                    (seed_name, team, slot, int(loc), CHECK_CONFIRMED),
                )
            self._conn.commit()

    def unconfirmed_checks(self, seed_name: str, team: int, slot: int) -> list[int]:
        """Location ids not yet server-confirmed (pending or sent)."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT location_id FROM location_check_status
                WHERE seed_name = ? AND team = ? AND slot = ?
                  AND status != ?
                ORDER BY location_id
                """,
                (seed_name, team, slot, CHECK_CONFIRMED),
            ).fetchall()
            return [int(r["location_id"]) for r in rows]

    def check_status(
        self, seed_name: str, team: int, slot: int, location_id: int
    ) -> Optional[str]:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT status FROM location_check_status
                WHERE seed_name = ? AND team = ? AND slot = ? AND location_id = ?
                """,
                (seed_name, team, slot, int(location_id)),
            ).fetchone()
            return str(row["status"]) if row else None

    def blade_granted(self, seed_name: str, team: int, slot: int) -> bool:
        with self._lock:
            self._ensure_slot(seed_name, team, slot)
            row = self._conn.execute(
                """
                SELECT blade_granted FROM slot_state
                WHERE seed_name = ? AND team = ? AND slot = ?
                """,
                (seed_name, team, slot),
            ).fetchone()
            return bool(row["blade_granted"]) if row else False

    def set_blade_granted(
        self, seed_name: str, team: int, slot: int, value: bool = True
    ) -> None:
        with self._lock:
            self._ensure_slot(seed_name, team, slot)
            self._conn.execute(
                """
                UPDATE slot_state SET blade_granted = ?
                WHERE seed_name = ? AND team = ? AND slot = ?
                """,
                (1 if value else 0, seed_name, team, slot),
            )
            self._conn.commit()

    def goal_sent(self, seed_name: str, team: int, slot: int) -> bool:
        with self._lock:
            self._ensure_slot(seed_name, team, slot)
            row = self._conn.execute(
                """
                SELECT goal_sent FROM slot_state
                WHERE seed_name = ? AND team = ? AND slot = ?
                """,
                (seed_name, team, slot),
            ).fetchone()
            return bool(row["goal_sent"]) if row else False

    def set_goal_sent(
        self, seed_name: str, team: int, slot: int, value: bool = True
    ) -> None:
        with self._lock:
            self._ensure_slot(seed_name, team, slot)
            self._conn.execute(
                """
                UPDATE slot_state SET goal_sent = ?
                WHERE seed_name = ? AND team = ? AND slot = ?
                """,
                (1 if value else 0, seed_name, team, slot),
            )
            self._conn.commit()


def _row_to_received(row: sqlite3.Row) -> ReceivedRow:
    return ReceivedRow(
        seed_name=str(row["seed_name"]),
        team=int(row["team"]),
        slot=int(row["slot"]),
        idx=int(row["idx"]),
        item_id=int(row["item_id"]),
        location=int(row["location"]),
        player=int(row["player"]),
        flags=int(row["flags"]),
        applied=int(row["applied"]),
    )


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def open_state(db_path: Path = DB_FILE) -> ApState:
    return ApState(db_path)
