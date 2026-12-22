"""Build an x64 symbol table from the names the shipped exe still carries.

No PDB ships with the current build, but two kinds of name survive in it:

* Every script-callable native method has a ``_reg_gc_method_<Class><method>``
  class whose second virtual registers it. That function loads the class name,
  the method name and the native function pointer, so all three can be read back.
* RTTI names every engine class that has a vtable.

Reads the file only; never touches the running game. All addresses are RVAs and
hold for one exact exe, so the table records its SHA-256 and :func:`load_symbols`
refuses any other build.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
from bisect import bisect_right
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple, Optional

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_EXE = Path(r"C:\Program Files (x86)\Steam\steamapps\common\Darksiders Warmastered Edition\darksiders1.exe")
DEFAULT_OUT = ROOT / "docs" / "symbols_x64.json"

_TYPE_NAME = re.compile(rb"\.\?A[VU][^\0]{1,400}@@\0")
_REGISTRAR = re.compile(r"\.\?A[VU]_reg_gc_method_(\w+)@@")
_GFC_CLASS = re.compile(r"\.\?A[VU](\w+)@gfc@@")
# mov rcx,[rip+registry]; xor r9d,r9d; mov r8b,1; mov rdx,rbx; call classForName
_CLASS_FOR_NAME = re.compile(rb"\x48\x8b\x0d(.{4})\x45\x33\xc9\x41\xb0\x01\x48\x8b\xd3\xe8(.{4})", re.S)


class Section(NamedTuple):
    name: str
    rva: int
    raw: int
    size: int


class Image:
    """Just enough of a PE32+ file to translate addresses and walk functions."""

    def __init__(self, data: bytes) -> None:
        self.data = data
        try:
            pe = struct.unpack_from("<I", data, 0x3C)[0]
            if data[:2] != b"MZ" or data[pe:pe + 4] != b"PE\0\0":
                raise ValueError("not a PE file")
            machine, count, self.timestamp = struct.unpack_from("<HHI", data, pe + 4)
            opt_size = struct.unpack_from("<H", data, pe + 20)[0]
            if machine != 0x8664:
                raise ValueError(f"not an x64 exe (machine 0x{machine:X})")
            self.base = struct.unpack_from("<Q", data, pe + 48)[0]
            self.sections: dict[str, Section] = {}
            for i in range(count):
                at = pe + 24 + opt_size + 40 * i
                vsize, rva, raw_size, raw = struct.unpack_from("<IIII", data, at + 8)
                name = data[at:at + 8].rstrip(b"\0").decode("latin1")
                self.sections[name] = Section(name, rva, raw, min(vsize, raw_size))
        except struct.error as exc:
            raise ValueError("truncated PE file") from exc
        missing = {".text", ".rdata", ".pdata"} - self.sections.keys()
        if missing:
            raise ValueError(f"exe has no {', '.join(sorted(missing))} section")
        self.text = self.sections[".text"]
        pdata = self.sections[".pdata"]
        self.func_end = {
            start: end
            for start, end, _ in struct.iter_unpack("<III", self.body(pdata, 12))
            if start
        }

    def body(self, sec: Section, unit: int = 1) -> bytes:
        return self.data[sec.raw:sec.raw + sec.size // unit * unit]

    def rva_of(self, offset: int) -> Optional[int]:
        return next((offset - s.raw + s.rva for s in self.sections.values() if s.raw <= offset < s.raw + s.size), None)

    def offset_of(self, rva: int) -> Optional[int]:
        return next((rva - s.rva + s.raw for s in self.sections.values() if s.rva <= rva < s.rva + s.size), None)

    def is_code(self, rva: int) -> bool:
        return self.text.rva <= rva < self.text.rva + self.text.size

    def function(self, rva: int) -> bytes:
        end, at = self.func_end.get(rva), self.offset_of(rva)
        return b"" if end is None or at is None else self.data[at:at + end - rva]

    def text_at(self, rva: int) -> Optional[str]:
        at = self.offset_of(rva)
        if at is None:
            return None
        raw = self.data[at:at + 128].split(b"\0", 1)[0]
        return raw.decode("ascii") if len(raw) > 1 and all(32 <= c < 127 for c in raw) else None


def _vtables(img: Image) -> list[tuple[str, int, int, list[int]]]:
    """``(type name, subobject offset, vtable rva, slot rvas)`` for each RTTI vtable."""
    types: dict[int, str] = {}
    for m in _TYPE_NAME.finditer(img.data):
        rva = img.rva_of(m.start())
        if rva is not None:
            types[rva - 16] = m.group()[:-1].decode("latin1")

    rdata = img.sections[".rdata"]
    # CompleteObjectLocator: signature=1, offset, cdOffset, type, hierarchy, self
    words = np.frombuffer(img.body(rdata, 4), dtype="<u4")
    if len(words) < 6:
        return []
    own_rva = rdata.rva + np.arange(len(words) - 5) * 4
    locators: dict[int, tuple[str, int]] = {}
    for i in np.nonzero((words[:-5] == 1) & (words[5:] == own_rva))[0]:
        name = types.get(int(words[i + 3]))
        if name:
            locators[img.base + int(own_rva[i])] = (name, int(words[i + 1]))

    quads = np.frombuffer(img.body(rdata, 8), dtype="<u8")
    out = []
    for i in np.nonzero(np.isin(quads, np.array(list(locators), dtype="<u8")))[0]:
        first = k = int(i) + 1
        while k < len(quads) and img.is_code(int(quads[k]) - img.base):
            k += 1
        name, offset = locators[int(quads[i])]
        out.append((name, offset, rdata.rva + first * 8, [int(q) - img.base for q in quads[first:k]]))
    return out


def _lea_targets(img: Image, rva: int) -> tuple[list[int], list[str]]:
    """Code pointers loaded by ``lea rax`` and strings loaded by any ``lea``.

    ``lea rcx, fn; call`` is the atexit cleanup handler and ``lea r8, fn`` the
    allocator callback, so only ``rax`` carries the native method.
    """
    code = img.function(rva)
    natives: list[int] = []
    strings: list[str] = []
    for i in range(len(code) - 6):
        if code[i] not in (0x48, 0x4C) or code[i + 1] != 0x8D or code[i + 2] & 0xC7 != 5:
            continue
        target = rva + i + 7 + struct.unpack_from("<i", code, i + 3)[0]
        if img.is_code(target):
            if code[i] == 0x48 and code[i + 2] == 0x05:
                natives.append(target)
        else:
            text = img.text_at(target)
            if text:
                strings.append(text)
    return natives, strings


def _virtual_slot(img: Image, rva: int) -> Optional[int]:
    """Slot index when the pointer is a ``mov rax,[rcx]; jmp [rax+n]`` thunk."""
    at = img.offset_of(rva)
    code = b"" if at is None else img.data[at:at + 10]
    if code[:5] == b"\x48\x8b\x01\xff\xa0" and len(code) >= 9:
        return struct.unpack_from("<I", code, 5)[0] // 8
    if code[:5] == b"\x48\x8b\x01\xff\x60" and len(code) >= 6:
        return code[5] // 8
    return 0 if code[:5] == b"\x48\x8b\x01\xff\x20" else None


def extract(data: bytes) -> dict[str, Any]:
    """Symbol table for one exe image. Raises ``ValueError`` on an unusable file."""
    img = Image(data)
    classes: dict[str, list[dict[str, int]]] = {}
    primary: dict[str, list[int]] = {}
    registrars: dict[str, int] = {}
    for name, offset, rva, slots in _vtables(img):
        reg, cls = _REGISTRAR.fullmatch(name), _GFC_CLASS.fullmatch(name)
        if reg and len(slots) > 1:
            registrars[reg[1]] = slots[1]
        elif cls:
            classes.setdefault(cls[1], []).append({"offset": offset, "rva": rva, "slots": len(slots)})
            if offset == 0:
                primary[cls[1]] = slots

    methods: dict[str, dict[str, int]] = {}
    unresolved: list[str] = []
    lookups: Counter[tuple[int, int]] = Counter()
    for joined, rva in sorted(registrars.items()):
        natives, strings = _lea_targets(img, rva)
        # The class suffix is "<Class><method>"; the two strings must rebuild it.
        if len(natives) != 1 or len(strings) < 2 or strings[0] + strings[1] != joined:
            unresolved.append(joined)
            continue
        entry = {"rva": natives[0]}
        slot = _virtual_slot(img, natives[0])
        if slot is not None:
            entry["virtual_slot"] = slot
            if slot < len(primary.get(strings[0], ())):
                entry["base_impl_rva"] = primary[strings[0]][slot]
        methods[f"{strings[0]}.{strings[1]}"] = entry

        m = _CLASS_FOR_NAME.search(img.function(rva))
        if m:
            at = rva + m.start()
            lookups[(at + 7 + struct.unpack("<i", m[1])[0], at + 21 + struct.unpack("<i", m[2])[0])] += 1
    if not methods:
        raise ValueError("no script-method registrations found; this exe's layout is not supported")

    inferred: dict[str, dict[str, int]] = {}
    # Only trust the lookup call when every registration agrees on it.
    if len(lookups) == 1:
        (registry, fn), votes = lookups.popitem()
        if img.is_code(fn):
            inferred["ClassRegistry.classForName"] = {"rva": fn, "seen_in": votes}
            inferred["ClassRegistry.instance_ptr"] = {"rva": registry, "seen_in": votes}

    return {
        "build": {
            "sha256": hashlib.sha256(data).hexdigest(),
            "size": len(data),
            "pe_timestamp": img.timestamp,
            "image_base": img.base,
        },
        "methods": dict(sorted(methods.items())),
        "inferred": inferred,
        "classes": dict(sorted(classes.items())),
        "unresolved": unresolved,
    }


def dumps(table: dict[str, Any]) -> str:
    """JSON with one symbol per line and hex RVAs, so rebuilds diff cleanly."""

    def tidy(value: Any, key: str = "") -> Any:
        if isinstance(value, dict):
            return {k: tidy(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [tidy(v) for v in value]
        return f"0x{value:X}" if key.endswith("rva") or key == "image_base" else value

    parts = []
    for section, body in tidy(table).items():
        if isinstance(body, dict) and body:
            rows = ",\n".join(f"    {json.dumps(k)}: {json.dumps(v)}" for k, v in body.items())
            parts.append(f"  {json.dumps(section)}: {{\n{rows}\n  }}")
        else:
            parts.append(f"  {json.dumps(section)}: {json.dumps(body)}")
    return "{\n" + ",\n".join(parts) + "\n}\n"


@lru_cache(maxsize=8)
def _sha256(path: Path, _size: int, _mtime_ns: int) -> str:
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def file_sha256(path: Path) -> str:
    """SHA-256 of the file, rehashed only when its size or mtime changes."""
    stat = path.stat()
    return _sha256(path, stat.st_size, stat.st_mtime_ns)


def load_symbols(exe: Path, table: Path = DEFAULT_OUT) -> dict[str, Any]:
    """The saved table, or ``ValueError`` if it was built from a different exe."""
    data = json.loads(table.read_text(encoding="utf-8"))
    want, got = data["build"]["sha256"], file_sha256(exe)
    if want != got:
        raise ValueError(f"{table.name} is for exe {want[:12]}, but {exe.name} is {got[:12]}; rerun `python -m tools symbols`")
    return data


def _callers(img: Image, target: int) -> dict[int, int]:
    """Functions containing a direct ``call target``, with call counts."""
    code = np.frombuffer(img.body(img.text), dtype=np.uint8)
    at = np.nonzero(code[:-4] == 0xE8)[0]
    rel = sum(code[at + 1 + i].astype(np.int64) << (8 * i) for i in range(4))
    rel = np.where(rel >= 2**31, rel - 2**32, rel)
    starts = sorted(img.func_end)
    found: Counter[int] = Counter()
    for site in (at[at + img.text.rva + 5 + rel == target] + img.text.rva).tolist():
        i = bisect_right(starts, site) - 1
        if i >= 0 and site < img.func_end[starts[i]]:
            found[starts[i]] += 1
    return dict(sorted(found.items()))


def _named(table: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {**table["methods"], **table["inferred"]}


def _counts(table: dict[str, Any]) -> dict[str, int]:
    return {k: len(table[k]) for k in ("methods", "classes", "unresolved")}


# ---- dashboard / playtest payloads ----


def status_payload(exe: Path, table: Path = DEFAULT_OUT) -> dict[str, Any]:
    """Whether the saved table applies to this exe. ``state`` is ready, stale, no-table or no-exe."""
    out: dict[str, Any] = {"exe": str(exe), "exe_sha256": None, "table_sha256": None}
    if table.is_file():
        data = json.loads(table.read_text(encoding="utf-8"))
        out.update(table_sha256=data["build"]["sha256"], **_counts(data))
    if exe.is_file():
        out["exe_sha256"] = file_sha256(exe)
    out["state"] = (
        "no-exe" if not out["exe_sha256"]
        else "no-table" if not out["table_sha256"]
        else "ready" if out["exe_sha256"] == out["table_sha256"]
        else "stale"
    )
    return out


def scan_payload(exe: Path, *, write: bool, table: Path = DEFAULT_OUT) -> dict[str, Any]:
    """Scan the exe; save the result only when ``write`` is set."""
    data = extract(exe.read_bytes())
    if write:
        table.write_text(dumps(data), encoding="utf-8", newline="\n")
    return {"exe_sha256": data["build"]["sha256"], "written": write, **_counts(data)}


def search_payload(exe: Path, text: str, table: Path = DEFAULT_OUT, limit: int = 200) -> dict[str, Any]:
    data, needle = load_symbols(exe, table), text.strip().lower()
    methods = [{"name": k, **v} for k, v in _named(data).items() if needle in k.lower()]
    classes = [{"name": k, "vtables": v} for k, v in data["classes"].items() if needle in k.lower()]
    return {
        "methods": methods[:limit], "method_total": len(methods),
        "classes": classes[:limit], "class_total": len(classes),
    }


def callers_payload(exe: Path, name: str, table: Path = DEFAULT_OUT) -> dict[str, Any]:
    named = _named(load_symbols(exe, table))
    if name not in named:
        raise ValueError(f"no symbol named {name!r}")
    known = {int(v["rva"], 16): k for k, v in named.items()}
    rva = int(named[name]["rva"], 16)
    return {
        "name": name,
        "callers": [
            {"rva": f"0x{fn:X}", "calls": n, "name": known.get(fn)}
            for fn, n in _callers(Image(exe.read_bytes()), rva).items()
        ],
    }


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tools symbols", description="Build or query the x64 symbol table (reads the exe file only).")
    ap.add_argument("--exe", type=Path, default=DEFAULT_EXE, help="darksiders1.exe (default: Steam install)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="table path (default: docs/symbols_x64.json)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="print the summary; do not write")
    mode.add_argument("--check", action="store_true", help="only verify the saved table matches the exe")
    mode.add_argument("--find", metavar="TEXT", help="search the saved table (exe must match)")
    mode.add_argument("--callers", metavar="NAME|RVA", help="functions that directly call a symbol or hex RVA")
    args = ap.parse_args(argv)
    try:
        if args.check or args.find or args.callers:
            table = load_symbols(args.exe, args.out)
            named = _named(table)
            if args.find:
                hits = {k: v for k, v in named.items() if args.find.lower() in k.lower()}
                for name, entry in hits.items():
                    print(name, " ".join(f"{k}={v}" for k, v in entry.items()))
                for name, tables in table["classes"].items():
                    if args.find.lower() in name.lower():
                        hits[name] = tables
                        print(f"class {name}", " ".join(f"vtable+{t['offset']}={t['rva']}[{t['slots']}]" for t in tables))
                if not hits:
                    print(f"[INFO] nothing matches {args.find!r}")
                return 0 if hits else 1
            if args.callers:
                rva = int(named[args.callers]["rva"] if args.callers in named else args.callers, 16)
                for fn, count in _callers(Image(args.exe.read_bytes()), rva).items():
                    print(f"0x{fn:X} calls={count}")
                return 0
            print(f"[OK] {args.out.name} matches {args.exe.name}")
            return 0

        table = extract(args.exe.read_bytes())
        print(f"exe {table['build']['sha256'][:12]}: {len(table['methods'])} methods, "
              f"{len(table['classes'])} classes, {len(table['unresolved'])} unresolved")
        for name in table["unresolved"]:
            print(f"[WARN] unresolved registration {name}")
        if not table["inferred"]:
            print("[WARN] classForName not found")
        if not args.dry_run:
            args.out.write_text(dumps(table), encoding="utf-8", newline="\n")
            print(f"[OK] wrote {args.out}")
        return 0
    except (OSError, ValueError, KeyError) as exc:
        print(f"[ERROR] {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
