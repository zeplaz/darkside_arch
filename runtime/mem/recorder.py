"""Resumable soul-balance recording across process restarts (Track B).

This module is the *offline-testable* core of the cold-start stability harness.
Every function that reasons about builds, sessions, candidate selection, dedup
and the exit/relaunch state machine is pure and has no Windows or game
dependency. The live glue (``tools/record.py``) injects:

* ``is_alive(pid)``        -> whether a given PID still exists,
* ``discover()``           -> the current ``ProcessIdentity`` or ``None``,
* the executable build key (SHA-256 of ``darksiders1.exe``).

Design rules baked in here:

* Results are keyed by **executable build** and **process start**
  (``ProcessIdentity(pid, create_time)``), never by a bare PID (PIDs are
  reused after exit) and never by list order.
* Candidate selection (``select_candidate``) **never falls back to list
  order**: it returns a match only when exactly one candidate agrees with an
  independently supplied expected value; zero or >1 matches are reported as
  ``none`` / ``ambiguous`` and produce ``fail`` / ``untested`` verdicts.
* Verdict rows are recorded to a JSONL file **separate from targets.json** and
  carry exactly the agreed schema.

JSONL schema (agreed with tracks C/D)::

    build, session, save, action, expected, observed, source, timestamp, verdict

``save`` holds the save alias; ``verdict`` is one of ``pass``, ``fail``,
``untested``.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence

# Exactly the fields agreed with tracks C and D. Order is canonical.
VERDICT_FIELDS: tuple[str, ...] = (
    "build",
    "session",
    "save",
    "action",
    "expected",
    "observed",
    "source",
    "timestamp",
    "verdict",
)

VERDICT_VALUES: frozenset[str] = frozenset({"pass", "fail", "untested"})

DEFAULT_LOG_PATH = Path("recordings/verdicts.jsonl")


# --------------------------------------------------------------------------- #
# Verdict row (schema-baked)
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Verdict:
    build: str
    session: str
    save: str
    action: str
    expected: str
    observed: str
    source: str
    timestamp: str
    verdict: str

    def __post_init__(self) -> None:
        if self.verdict not in VERDICT_VALUES:
            raise ValueError(
                f"verdict must be one of {sorted(VERDICT_VALUES)}, got {self.verdict!r}"
            )

    def to_dict(self) -> dict[str, str]:
        return {k: getattr(self, k) for k in VERDICT_FIELDS}

    @classmethod
    def from_dict(cls, obj: object) -> "Verdict":
        if not isinstance(obj, dict):
            raise TypeError(f"verdict row must be a JSON object, got {type(obj).__name__}")
        if set(obj) != set(VERDICT_FIELDS):
            raise ValueError(
                f"verdict row fields must be exactly {list(VERDICT_FIELDS)}; "
                f"got {sorted(obj)}"
            )
        return cls(**{k: str(obj[k]) for k in VERDICT_FIELDS})


# --------------------------------------------------------------------------- #
# JSONL log (resumable append, dedup)
# --------------------------------------------------------------------------- #
class VerdictLog:
    """Append-only JSONL verdict store, separate from ``targets.json``."""

    def __init__(self, path: Path = DEFAULT_LOG_PATH) -> None:
        self.path = Path(path)

    def append(self, verdict: Verdict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(verdict.to_dict(), ensure_ascii=False) + "\n")

    def load_with_errors(self) -> tuple[list[Verdict], list[str]]:
        """Read all rows; a torn or malformed line is reported, not fatal."""
        if not self.path.exists():
            return [], []
        rows: list[Verdict] = []
        errors: list[str] = []
        for i, line in enumerate(
            self.path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(Verdict.from_dict(json.loads(line)))
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                errors.append(f"line {i}: {exc}")
        return rows, errors

    def load(self) -> list[Verdict]:
        return self.load_with_errors()[0]


def dedup_key(verdict: Verdict) -> tuple[str, str, str, str]:
    return (verdict.build, verdict.session, verdict.save, verdict.action)


def dedup(rows: Sequence[Verdict]) -> tuple[list[Verdict], int]:
    """Last-wins dedup by ``(build, session, save, action)``; returns
    ``(kept, dropped_count)``. Order of first appearance is preserved."""
    seen: dict[tuple[str, str, str, str], int] = {}
    kept: list[Verdict] = []
    dropped = 0
    for row in rows:
        key = dedup_key(row)
        if key in seen:
            kept[seen[key]] = row  # overwrite in place -> last wins
            dropped += 1
        else:
            seen[key] = len(kept)
            kept.append(row)
    return kept, dropped


# --------------------------------------------------------------------------- #
# Build fingerprint
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class BuildFingerprint:
    sha256: str
    path: str
    size: int

    @property
    def token(self) -> str:
        return self.sha256


def build_key(exe_path: Path, *, chunk: int = 64 * 1024 * 1024) -> BuildFingerprint:
    """SHA-256 over the executable image. The full file is hashed unless it is
    larger than ``chunk``, in which case the first ``chunk`` bytes plus the size
    are used (an exe that big has no meaningful content past its headers)."""
    path = Path(exe_path)
    size = path.stat().st_size
    h = hashlib.sha256()
    with path.open("rb") as fh:
        if size <= chunk:
            data = fh.read()
        else:
            data = fh.read(chunk)
        h.update(data)
    if size > chunk:
        h.update(str(size).encode("ascii"))
    return BuildFingerprint(sha256=h.hexdigest(), path=str(path), size=size)


# --------------------------------------------------------------------------- #
# Process identity / session keying
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class ProcessIdentity:
    pid: int
    create_time: float  # epoch seconds; distinguishes a recycled PID

    def __str__(self) -> str:
        return f"pid={self.pid} start={self.create_time:.3f}"


def session_token(build: str, identity: ProcessIdentity) -> str:
    """Stable, human-readable session id keyed by build + process start."""
    return f"{build[:12]}-{identity.pid}-{int(identity.create_time)}"


# --------------------------------------------------------------------------- #
# Candidate selection (NEVER by list order)
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Candidate:
    """A candidate read target: an id plus the observed value it resolves to,
    or ``None`` when it could not be read."""
    id: str
    observed: Optional[float]

    @property
    def readable(self) -> bool:
        return self.observed is not None


@dataclass(frozen=True)
class Selection:
    matched: Optional[Candidate]
    matches: tuple[Candidate, ...]
    reason: str  # unique | ambiguous | none | unreadable | empty

    @property
    def ok(self) -> bool:
        return self.reason == "unique"


def _approx(a: float, b: float, tolerance: float) -> bool:
    if tolerance == 0:
        return a == b
    return abs(a - b) <= tolerance


def select_candidate(
    candidates: Sequence[Candidate],
    expected: float,
    *,
    tolerance: float = 0.5,
) -> Selection:
    """Return the single candidate whose observed value agrees with the
    independent ``expected`` value. Deliberately never selects ``candidates[0]``
    on ambiguity — that is the failure mode of ``tools/stable.py``."""
    if not candidates:
        return Selection(None, (), "empty")
    unreadable = [c for c in candidates if not c.readable]
    readable = [c for c in candidates if c.readable]
    if not readable:
        return Selection(None, (), "unreadable")
    matches = tuple(c for c in readable if _approx(c.observed, expected, tolerance))
    if len(matches) == 1:
        return Selection(matches[0], matches, "unique")
    if not matches:
        return Selection(None, (), "none")
    return Selection(None, matches, "ambiguous")


# --------------------------------------------------------------------------- #
# Exit / relaunch state machine
# --------------------------------------------------------------------------- #
class Phase(str, Enum):
    DISCONNECTED = "disconnected"  # nothing seen yet
    ATTACHED = "attached"          # holding a live process + session state
    WAITING = "waiting"            # a process exited; waiting for relaunch


@dataclass(frozen=True)
class LifecycleEvent:
    kind: str  # attached | detached | relaunched
    identity: Optional[ProcessIdentity] = None
    session: Optional[str] = None


class Recorder:
    """Resumable recorder keyed by build + process start.

    ``is_alive(pid)`` and ``discover()`` are the only injected process
    primitives; ``now()`` is injected for deterministic timestamps.
    """

    def __init__(
        self,
        log: VerdictLog,
        *,
        build: str,
        is_alive: Callable[[int], bool],
        discover: Callable[[], Optional[ProcessIdentity]],
        now: Optional[Callable[[], str]] = None,
        tolerance: float = 0.5,
    ) -> None:
        self.log = log
        self.build = build
        self._is_alive = is_alive
        self._discover = discover
        self._now = now or (lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))
        self.tolerance = tolerance
        self._phase = Phase.DISCONNECTED
        self._identity: Optional[ProcessIdentity] = None
        self._session: Optional[str] = None
        self._candidates: dict[str, Candidate] = {}
        self._ever_attached = False

    # -- state ----------------------------------------------------------- #
    @property
    def phase(self) -> Phase:
        return self._phase

    @property
    def identity(self) -> Optional[ProcessIdentity]:
        return self._identity

    @property
    def session(self) -> Optional[str]:
        return self._session

    # -- lifecycle ------------------------------------------------------- #
    def tick(self) -> list[LifecycleEvent]:
        """Advance the state machine one step. Returns the lifecycle events that
        occurred so the caller can print / persist them."""
        events: list[LifecycleEvent] = []
        if self._phase is Phase.DISCONNECTED or self._phase is Phase.WAITING:
            identity = self._discover()
            if identity is not None:
                kind = "relaunched" if self._ever_attached else "attached"
                self._attach(identity)
                events.append(LifecycleEvent(kind, identity, self._session))
        elif self._phase is Phase.ATTACHED:
            assert self._identity is not None
            if not self._is_alive(self._identity.pid):
                events.append(self._detach())
        return events

    def _attach(self, identity: ProcessIdentity) -> None:
        self._identity = identity
        self._session = session_token(self.build, identity)
        self._candidates = {}
        self._phase = Phase.ATTACHED
        self._ever_attached = True

    def _detach(self) -> LifecycleEvent:
        old = LifecycleEvent("detached", self._identity, self._session)
        # Discard old process state: candidates, session and identity are gone.
        self._identity = None
        self._session = None
        self._candidates = {}
        self._phase = Phase.WAITING
        return old

    def force_detach(self) -> Optional[LifecycleEvent]:
        """Drop the current session even if the process is still alive (used to
        close out a recording run cleanly)."""
        if self._phase is not Phase.ATTACHED:
            return None
        return self._detach()

    # -- per-session candidate store (discarded on exit) ----------------- #
    def store_candidate(self, candidate: Candidate) -> None:
        self._candidates[candidate.id] = candidate

    def candidates(self) -> tuple[Candidate, ...]:
        return tuple(self._candidates.values())

    def clear_candidates(self) -> None:
        self._candidates = {}

    # -- recording ------------------------------------------------------- #
    def record(
        self,
        *,
        save: str,
        action: str,
        expected: Optional[float],
        observed: Optional[float],
        source: str,
        verdict: Optional[str] = None,
    ) -> Verdict:
        """Build, validate and append one verdict row.

        ``expected is None`` means no verified reference exists; the row is
        recorded as ``untested`` and the *caller* is responsible for prompting
        the user for an independent HUD value. When both expected and observed
        are numbers and no explicit verdict is given, ``pass``/``fail`` is
        derived from the tolerance band."""
        if expected is None:
            resolved_verdict = "untested"
        elif verdict is not None:
            resolved_verdict = verdict
        elif observed is None:
            resolved_verdict = "fail"
        else:
            resolved_verdict = (
                "pass" if _approx(observed, expected, self.tolerance) else "fail"
            )
        row = Verdict(
            build=self.build,
            session=self._session or "",
            save=save,
            action=action,
            expected="" if expected is None else repr(expected),
            observed="" if observed is None else repr(observed),
            source=source,
            timestamp=self._now(),
            verdict=resolved_verdict,
        )
        self.log.append(row)
        return row


# --------------------------------------------------------------------------- #
# Helpers for the live tool
# --------------------------------------------------------------------------- #
def summarize(rows: Sequence[Verdict]) -> dict[str, int]:
    """Counts by verdict, used for the per-session failure report."""
    counts = {"pass": 0, "fail": 0, "untested": 0}
    for row in rows:
        counts[row.verdict] = counts.get(row.verdict, 0) + 1
    return counts


def failures_by_session(rows: Sequence[Verdict]) -> dict[str, list[Verdict]]:
    """Map session -> rows whose verdict is not ``pass`` (the failure report)."""
    out: dict[str, list[Verdict]] = {}
    for row in rows:
        if row.verdict == "pass":
            continue
        out.setdefault(row.session, []).append(row)
    return out
