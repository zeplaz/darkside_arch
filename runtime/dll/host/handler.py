"""Map DLL open events → Archipelago LocationChecks."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, Optional, Set

from ap.catalog import ApCatalog
from ap.state import ApState

from runtime.dll.host.targets_index import IdentityKey, LocationIdentity, load_location_identities

if TYPE_CHECKING:
    from ap.client import ApRuntime


def identity_key_str(key: IdentityKey) -> str:
    """Canonical string form of a region/layer/object/value_key identity."""
    return f"{key[0]}/{key[1]}/{key[2]}/{key[3]}"


class OpenHandler:
    def __init__(
        self,
        *,
        catalog: ApCatalog,
        runtime: Optional[Any],
        identities: Optional[dict[IdentityKey, LocationIdentity]] = None,
        overlay=None,
        state: Optional[ApState] = None,
    ) -> None:
        self.catalog = catalog
        self.runtime = runtime
        self.identities = identities if identities is not None else load_location_identities()
        self.overlay = overlay
        # Persistent observation/check ledger; falls back to runtime.state, then
        # to an in-memory set when neither is present (e.g. --no-ap).
        self.state = state if state is not None else (runtime.state if runtime is not None else None)
        self._reported: Set[IdentityKey] = set()
        self._connected = False
        self._watches = 0
        self._last_check = ""
        self._refresh_overlay()

    def _refresh_overlay(self) -> None:
        if self.overlay is None:
            return
        if not self._connected:
            self.overlay.set_text("DSH — waiting for injected DLL")
            return
        line = "DSH INJECTED ✓"
        if self._watches:
            line += f" · watching {self._watches} identities"
        if self._last_check:
            line += f" · CHECK {self._last_check}"
        self.overlay.set_text(line)

    def reload(self) -> int:
        self.identities = load_location_identities()
        self.flush_observations()
        return len(self.identities)

    def handle_line(self, line: str) -> Optional[tuple[int, int, int]]:
        line = line.strip()
        if not line or line.startswith("hello"):
            print(f"[dll/ipc] {line}")
            return
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            print(f"[dll/ipc] non-json: {line}")
            return
        op = msg.get("op")
        if op == "hello":
            print(f"[dll/ipc] dll hello {msg}")
            self._connected = True
            self._refresh_overlay()
            return
        if op == "log":
            text = str(msg.get("msg", msg))
            print(f"[dll] {text}")
            if text.startswith("watches="):
                try:
                    self._watches = int(text[len("watches="):].strip())
                    self._refresh_overlay()
                except ValueError:
                    pass
            return
        if op == "open":
            return self._on_open(msg)
        if op == "poke_result":
            ok = bool(msg.get("ok"))
            label = str(msg.get("label") or "")
            addr = msg.get("address")
            if ok:
                print(f"[dll/poke] OK {label} @ {addr} ({msg.get('n')} bytes) — the DLL wrote the game")
            else:
                print(f"[dll/poke] FAILED {label}: {msg.get('error')}")
            return
        print(f"[dll/ipc] unknown op: {msg}")

    def _on_open(self, msg: dict[str, Any]) -> Optional[tuple[int, int, int]]:
        try:
            region_id = int(msg["region_id"])
            layer_id = int(msg["layer_id"])
            object_id = int(msg["object_id"])
        except (KeyError, TypeError, ValueError) as exc:
            print(f"[dll] bad open payload {msg!r}: {exc}")
            return None
        ack = (region_id, layer_id, object_id)
        value_key = str(msg.get("value_key") or "Triggered")
        # Strict boolean: only the JSON literal `true` confirms. `bool(...)` would
        # treat the string "false" (and any other non-empty string) as true.
        confirmed = msg.get("confirmed", False) is True
        key: IdentityKey = (region_id, layer_id, object_id, value_key)
        ident = self.identities.get(key)
        if ident is None:
            # try any value_key for this triple
            for (r, l, o, _k), candidate in self.identities.items():
                if (r, l, o) == (region_id, layer_id, object_id):
                    ident = candidate
                    key = (r, l, o, candidate.value_key)
                    break
        if ident is None:
            print(
                f"[dll] open unmatched r={region_id} L={layer_id} obj={object_id} {value_key}"
            )
            return ack

        label = ident.label
        if not confirmed:
            # A nearby 0→1 is a candidate, not proof (see scan.rs). Log it but
            # never persist or submit it: only a save-diff-confirmed open
            # (confirmed: true) becomes a check.
            print(f"[dll] candidate {label} via {key} — unconfirmed, not a check")
            return ack

        # Resolve the catalog BEFORE any dedup/state mutation, so a miss is
        # recorded (not silently marked reported) and can be retried later.
        loc_id = self.catalog.location_id(label)
        is_new, resolved = self._observe(key, label, loc_id)

        if resolved is None:
            # Catalog miss: persisted (when state is available) as unresolved.
            # Do NOT mark it reported — it is recovered on reload/reconnect
            # without a second in-game opening.
            print(f"[dll] CHECK {label} catalog miss — pending, will retry on reload/reconnect")
            return ack
        if is_new:
            print(f"[dll] CHECK {label} (AP {resolved}) via {key}")
            self._last_check = label
            self._refresh_overlay()
        # Always submit; the durable per-(seed, team, slot, location_id) primary
        # key in ApState collapses repeated observations into one credited check,
        # while a different seed re-arms the same identity independently.
        if self.runtime is not None:
            self.runtime.submit_location_checks([resolved])
        return ack

    def _seed_scope(self) -> tuple[str, int, int]:
        """Current (seed, team, slot), or ("", 0, 0) before the first Connected."""
        if self.runtime is not None:
            ident = getattr(self.runtime, "identity", None)
            if ident is not None:
                return ident
        return ("", 0, 0)

    def _observe(
        self, key: IdentityKey, label: str, loc_id: Optional[int]
    ) -> tuple[bool, Optional[int]]:
        """Record one observation. Returns ``(is_new, resolved_id)``.

        ``is_new`` is True only the first time the identity is seen (used for
        logging); the ledger persists unresolved labels so a catalog miss can be
        recovered without a second in-game opening. Delivery dedup lives in
        ``ApState.add_checked_locations``, scoped by seed/team/slot.
        """
        if self.state is not None:
            seed_name, team, slot = self._seed_scope()
            return self.state.observe_location(
                identity_key_str(key), label, loc_id, seed_name, team, slot
            )
        # No persistent ledger (--no-ap): in-memory dedup for logging only. A
        # catalog miss is deliberately not added so a later corrected open can
        # still resolve.
        is_new = key not in self._reported
        if loc_id is not None:
            self._reported.add(key)
        return is_new, loc_id

    def flush_observations(
        self,
        seed_name: Optional[str] = None,
        team: Optional[int] = None,
        slot: Optional[int] = None,
    ) -> None:
        """Replay the persisted observation ledger for ONE seed scope.

        Catalog misses are re-resolved and every resolved observation is
        re-submitted (idempotent), but only for the given seed/team/slot. Legacy
        unscoped rows (empty seed) are quarantined: they are never replayed.
        With no seed yet (before the first Connected) this is a no-op, so replay
        is deferred to the Connected hook.
        """
        if self.state is None or self.runtime is None:
            return
        if seed_name is None:
            seed_name, team, slot = self._seed_scope()
        else:
            team = 0 if team is None else team
            slot = 0 if slot is None else slot
        if not seed_name:
            return
        for ikey, label in self.state.unresolved_observations(seed_name, team, slot):
            loc_id = self.catalog.location_id(label)
            if loc_id is not None:
                self.state.resolve_observation(ikey, loc_id)
                print(f"[dll] recovered catalog miss {label} (AP {loc_id})")
                self.runtime.submit_location_checks([loc_id])
        for ikey, label, loc_id in self.state.resolved_observations(seed_name, team, slot):
            self.runtime.submit_location_checks([loc_id])
