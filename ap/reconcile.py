"""Reconcile local checks against the server's authoritative checked_locations.

Pure, side-effect-free-with-respect-to-network logic: it mutates ``ApState``
and returns the list of location ids that must be (re)sent. No websockets, no
game — directly unit-testable offline.
"""

from __future__ import annotations

from typing import Sequence

from ap.state import ApState


def reconcile_checks(
    state: ApState,
    seed_name: str,
    team: int,
    slot: int,
    *,
    server_checked: Sequence[int],
    pending: Sequence[int],
) -> list[int]:
    """Fold a Connected packet's state into the local ledger and return the
    location ids still needing delivery.

    ``server_checked`` is the Connected packet's ``checked_locations`` (what the
    server already knows). ``pending`` is the list of checks observed before the
    first Connected (``ApRuntime._pending_locations``).

    Returns every non-confirmed id; the caller sends exactly one LocationChecks
    packet for the result. Repeated calls therefore yield each id at most once
    (until the server drops it again, which re-arms it on the next reconnect).
    """
    # Persist newly observed checks (dedup happens via the primary key) and keep
    # the legacy checked_locations set in sync.
    state.add_checked_locations(seed_name, team, slot, list(pending) + list(server_checked))
    # The server's list is authoritative for "confirmed".
    state.confirm_checks(seed_name, team, slot, server_checked)
    return state.unconfirmed_checks(seed_name, team, slot)
