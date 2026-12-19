"""Resumable soul-balance recorder (Track B) — live Windows glue.

Wires the pure logic in ``runtime.mem.recorder`` to the running game:

* keys every verdict by executable build (SHA-256 of ``darksiders1.exe``) and
  process start (``pid`` + ``create_time``),
* detects process exit, discards the old session's candidate state, and
  re-acquires a fresh session when the game relaunches,
* reads the Soul_Count candidate through the *hypothetical* pointer path in
  targets.json (treat type ``float`` and the offsets as hypotheses, not facts),
* compares each reading against an independent expected value you supply
  (``--expected``) or prompts for it — never selecting by list order,
* appends verdict rows to a JSONL file separate from targets.json.

    python -m tools record --item Soul_Count --save hotel --action reload --expected 300

Game-dependent: requires ``darksiders1.exe`` to be running and in-game. The
memory read, build fingerprint and process discovery all run here; everything
else is offline-tested in ``tests/test_recorder.py``.
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path
from typing import Optional

from runtime.mem.models import PROCESS_NAME, TARGETS_FILE, WatchTarget, load_targets
from runtime.mem.recorder import (
    DEFAULT_LOG_PATH,
    ProcessIdentity,
    Recorder,
    VerdictLog,
    build_key,
    failures_by_session,
    summarize,
)
from runtime.mem import win32

DEFAULT_EXE = (
    Path("C:/Program Files (x86)/Steam/steamapps/common/")
    / "Darksiders Warmastered Edition"
    / "darksiders1.exe"
)


def _find_processes() -> list[ProcessIdentity]:
    import psutil

    out: list[ProcessIdentity] = []
    for proc in psutil.process_iter(["pid", "name", "create_time"]):
        name = proc.info.get("name")
        if name and name.lower() == PROCESS_NAME.lower():
            try:
                out.append(ProcessIdentity(int(proc.info["pid"]), float(proc.info["create_time"])))
            except (KeyError, TypeError):
                continue
    return out


def _load_soul_target(item: str) -> Optional[WatchTarget]:
    _, targets = load_targets(TARGETS_FILE)
    for t in targets:
        if t.label == item or t.id == item:
            return t
    return None


def _read_candidate(target: WatchTarget, identity: ProcessIdentity) -> Optional[float]:
    """Resolve the hypothetical path and read it as a float (or None if
    unreadable / unresolvable)."""
    handle = win32.open_process(identity.pid, write=False)
    try:
        base = win32.get_module_base(handle, target.module)
        addr = win32.resolve_address(handle, base, target.offsets)
        if addr is None:
            return None
        raw = win32.read_memory(handle, addr, target.size)
        if raw is None:
            return None
        return float(target.unpacker.unpack_from(raw)[0])
    except OSError:
        return None
    finally:
        win32.close_handle(handle)


def _record_once(target: WatchTarget, build: str, log: VerdictLog, args) -> int:
    """Take ONE named sample immediately (retrying past loading screens) and
    exit. ``args.expected`` is bound to this sample only."""
    observed: Optional[float] = None
    for _ in range(max(1, args.retries)):
        procs = _find_processes()
        if len(procs) != 1:
            time.sleep(args.retry_delay)
            continue
        observed = _read_candidate(target, procs[0])
        if observed is not None and math.isfinite(observed):
            break
        time.sleep(args.retry_delay)

    def is_alive(pid: int) -> bool:
        import psutil

        return psutil.pid_exists(pid)

    def discover() -> Optional[ProcessIdentity]:
        procs = _find_processes()
        return procs[0] if len(procs) == 1 else None

    rec = Recorder(log, build=build, is_alive=is_alive, discover=discover, tolerance=args.tolerance)
    rec.tick()  # attach so the row carries the right session token (or stays blank)
    row = rec.record(
        save=args.save,
        action=args.action,
        expected=args.expected,
        observed=observed,
        source="hud" if args.expected is not None else "prompt-unverified",
    )
    print(f"[RECORD] {row.to_dict()}")
    print(f"[SUMMARY] {summarize(log.load())}")
    return 0


def run_record(args) -> int:
    if sys.platform != "win32":
        print("[ERROR] recorder requires Windows.")
        return 1

    target = _load_soul_target(args.item)
    if target is None:
        print(f"[ERROR] no mapped target labelled {args.item!r} in {TARGETS_FILE}")
        return 1
    if target.dtype != "float":
        print(
            f"[WARN] {target.label!r} is typed {target.dtype!r}; the recorder "
            "treats it as a hypothesis, but a non-float read may be a lifetime "
            "total or an animated display value, not the balance."
        )

    exe = Path(args.build)
    if not exe.exists():
        print(f"[ERROR] executable not found: {exe} (pass --build).")
        return 1
    build = build_key(exe).sha256
    print(f"[BUILD] {build}  ({exe})")

    log = VerdictLog(Path(args.log))
    if args.once:
        return _record_once(target, build, log, args)

    def is_alive(pid: int) -> bool:
        import psutil

        return psutil.pid_exists(pid)

    def discover() -> Optional[ProcessIdentity]:
        procs = _find_processes()
        if not procs:
            return None
        if len(procs) > 1:
            # Never pick by list order: refuse and ask the user.
            print(
                f"[ERROR] {len(procs)} {PROCESS_NAME} processes found: "
                f"{[p.pid for p in procs]}. Close the extras and retry."
            )
            return None
        return procs[0]

    rec = Recorder(
        log,
        build=build,
        is_alive=is_alive,
        discover=discover,
        tolerance=args.tolerance,
    )

    # A supplied --expected is bound to the FIRST sample only; later samples
    # (e.g. after a relaunch) prompt for their own HUD value instead of reusing
    # a stale number.
    expected_once = args.expected
    last_identity: Optional[ProcessIdentity] = None
    print(f"[INIT] recording {target.label!r} -> {log.path} (Ctrl+C to stop)")
    try:
        while True:
            for ev in rec.tick():
                if ev.kind in {"attached", "relaunched"} and ev.identity is not None:
                    print(f"[SESSION] {ev.kind} {ev.identity} session={ev.session}")
                elif ev.kind == "detached":
                    print(f"[SESSION] {ev.kind} session={ev.session} (state discarded)")

            if rec.phase.value == "attached" and rec.identity != last_identity:
                last_identity = rec.identity
                observed = _read_candidate(target, rec.identity)
                expected = expected_once
                expected_once = None

                # Prompt only when no verified reference was supplied.
                if expected is None and observed is not None:
                    raw = input(
                        f"[?] {target.label} HUD value now (Enter = record untested): "
                    ).strip()
                    if raw:
                        try:
                            expected = float(raw)
                        except ValueError:
                            print("[WARN] not a number; recording untested.")
                            expected = None

                row = rec.record(
                    save=args.save,
                    action=args.action,
                    expected=expected,
                    observed=observed,
                    source="hud" if expected is not None else "prompt-unverified",
                )
                print(f"[RECORD] {row.to_dict()}")

            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\n[STOP] recording stopped.")

    rows = log.load()
    print(f"[SUMMARY] {summarize(rows)}")
    fails = failures_by_session(rows)
    for session, bad in fails.items():
        print(f"[FAIL] session {session or '<none>'}: {len(bad)} non-pass row(s)")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    p = argparse.ArgumentParser(
        prog="python -m tools record",
        description="Resumable soul-balance recorder across process restarts.",
    )
    p.add_argument("--item", default="Soul_Count", help="targets.json label (default Soul_Count)")
    p.add_argument("--build", default=str(DEFAULT_EXE), help="path to darksiders1.exe (defaults to Steam)")
    p.add_argument("--log", default=str(DEFAULT_LOG_PATH), help="JSONL verdict log (separate from targets.json)")
    p.add_argument("--save", default="main", help="save alias recorded in each row")
    p.add_argument("--action", default="reload", help="action label (reload / earn / spend / idle / menu)")
    p.add_argument("--expected", type=float, default=None, help="independent expected value; prompt if omitted")
    p.add_argument("--tolerance", type=float, default=0.5, help="float match band (default 0.5)")
    p.add_argument("--interval", type=float, default=1.0, help="poll seconds (default 1.0)")
    p.add_argument(
        "--once",
        action="store_true",
        help="take one named sample immediately (with retry) and exit",
    )
    p.add_argument("--retries", type=int, default=5, help="read retries in --once mode (default 5)")
    p.add_argument(
        "--retry-delay", type=float, default=1.0, help="seconds between read retries (default 1.0)"
    )
    args = p.parse_args(argv)
    return run_record(args)


if __name__ == "__main__":
    raise SystemExit(main())
