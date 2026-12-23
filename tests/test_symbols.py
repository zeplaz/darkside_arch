import json
import struct
import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from tools import dashboard
from tools.symbols import (
    Image, _callers, add_manual, callers_payload, decode_getter, dumps, extract, load_symbols, main, scan_payload, search_payload, status_payload,
)

BASE = 0x140000000
TEXT, RDATA, DATA, PDATA = 0x1000, 0x2000, 0x3000, 0x4000
SECTION = 0x1000
REGISTRAR, NATIVE, CLEANUP, THUNK, REGISTRY_FN, IMPL = (TEXT + n for n in (0x100, 0x400, 0x500, 0x600, 0x700, 0x800))
REGISTRY_PTR = DATA + 0x800


def build_exe(*, native=NATIVE, class_name=b"Player", extra_native=False, machine=0x8664) -> bytes:
    """A tiny PE32+ with one registered method, Player.getSouls."""
    mem = bytearray(0x5000)

    def put(rva, blob):
        mem[rva:rva + len(blob)] = blob

    def rip(at, opcode, target):
        put(at, opcode + struct.pack("<i", target - (at + len(opcode) + 4)))
        return at + len(opcode) + 4

    put(RDATA + 0x800, class_name + b"\0")
    put(RDATA + 0x820, b"getSouls\0")

    at = rip(REGISTRAR, b"\x48\x8d\x15", RDATA + 0x800)
    at = rip(at, b"\x4c\x8d\x05", TEXT + 0x900)  # allocator callback: lea r8
    at = rip(at, b"\x48\x8b\x0d", REGISTRY_PTR)
    put(at, b"\x45\x33\xc9\x41\xb0\x01\x48\x8b\xd3")
    at = rip(at + 9, b"\xe8", REGISTRY_FN)
    at = rip(at, b"\x48\x8d\x15", RDATA + 0x820)
    at = rip(at, b"\x48\x8d\x05", native)
    if extra_native:
        at = rip(at, b"\x48\x8d\x05", NATIVE + 0x10)
    at = rip(at, b"\x48\x8d\x0d", CLEANUP)  # atexit handler: lea rcx; call
    end = rip(at, b"\xe8", TEXT + 0x900)
    put(THUNK, b"\x48\x8b\x01\xff\xa0" + struct.pack("<I", 8))
    put(PDATA, struct.pack("<III", REGISTRAR, end, 0))

    for i, (name, slots) in enumerate([
        (b".?AV_reg_gc_method_PlayergetSouls@@", [TEXT, REGISTRAR]),
        (b".?AVPlayer@gfc@@", [TEXT, IMPL]),
    ]):
        typ, col, vt = DATA + 0x100 * i, RDATA + 0x40 * i, RDATA + 0x200 + 0x40 * i
        put(typ + 16, name + b"\0")
        put(col, struct.pack("<6I", 1, 0, 0, typ, 0, col))
        put(vt, struct.pack(f"<{1 + len(slots)}Q", BASE + col, *(BASE + s for s in slots)))

    pe = 0x80
    put(0, b"MZ")
    put(0x3C, struct.pack("<I", pe))
    put(pe, b"PE\0\0" + struct.pack("<HHIIIHH", machine, 4, 1234, 0, 0, 240, 0))
    put(pe + 24, struct.pack("<H", 0x20B))
    put(pe + 48, struct.pack("<Q", BASE))
    for i, (name, rva) in enumerate([(b".text", TEXT), (b".rdata", RDATA), (b".data", DATA), (b".pdata", PDATA)]):
        put(pe + 24 + 240 + 40 * i, name.ljust(8, b"\0") + struct.pack("<IIII", SECTION, rva, SECTION, rva))
    return bytes(mem)


class ExtractTests(TestCase):
    def test_native_not_cleanup_or_allocator(self):
        table = extract(build_exe())
        self.assertEqual(table["methods"], {"Player.getSouls": {"rva": NATIVE}})
        self.assertEqual(table["unresolved"], [])
        self.assertEqual(table["classes"]["Player"], [{"offset": 0, "rva": RDATA + 0x248, "slots": 2}])

    def test_class_lookup_is_inferred(self):
        inferred = extract(build_exe())["inferred"]
        self.assertEqual(inferred["ClassRegistry.classForName"]["rva"], REGISTRY_FN)
        self.assertEqual(inferred["ClassRegistry.instance_ptr"]["rva"], REGISTRY_PTR)

    def test_virtual_thunk_reports_slot_and_implementation(self):
        self.assertEqual(
            extract(build_exe(native=THUNK))["methods"]["Player.getSouls"],
            {"rva": THUNK, "virtual_slot": 1, "base_impl_rva": IMPL},
        )

    def test_ambiguous_or_mismatched_is_never_guessed(self):
        # The only registration is rejected, so extraction as a whole fails.
        for kwargs in ({"extra_native": True}, {"class_name": b"Horse"}):
            with self.subTest(**kwargs), self.assertRaisesRegex(ValueError, "registrations"):
                extract(build_exe(**kwargs))

    def test_rejects_other_files(self):
        for data in (b"", b"MZ", b"\0" * 4096, build_exe(machine=0x14C)):
            with self.subTest(size=len(data)), self.assertRaises(ValueError):
                extract(data)

    def test_callers(self):
        self.assertEqual(_callers(Image(build_exe()), REGISTRY_FN), {REGISTRAR: 1})


class TableTests(TestCase):
    def test_build_check_and_refuse_other_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe, out = Path(tmp, "game.exe"), Path(tmp, "symbols.json")
            exe.write_bytes(build_exe())
            args = ["--exe", str(exe), "--out", str(out)]
            self.assertEqual(main([*args, "--dry-run"]), 0)
            self.assertFalse(out.exists())
            self.assertEqual(main(args), 0)
            self.assertEqual(load_symbols(exe, out)["methods"]["Player.getSouls"]["rva"], hex(NATIVE))
            self.assertEqual(main([*args, "--check"]), 0)
            self.assertEqual(main([*args, "--find", "souls"]), 0)
            self.assertEqual(main([*args, "--find", "nothing"]), 1)
            self.assertEqual(main([*args, "--callers", "ClassRegistry.classForName"]), 0)

            exe.write_bytes(build_exe() + b"patched")
            for query in (["--check"], ["--find", "souls"], ["--callers", "0x1000"]):
                self.assertEqual(main([*args, *query]), 2)

    def test_output_is_valid_json(self):
        self.assertEqual(json.loads(dumps(extract(build_exe())))["build"]["image_base"], hex(BASE))


class DashboardTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.exe, self.out = Path(tmp.name, "game.exe"), Path(tmp.name, "symbols.json")

    def state(self):
        return status_payload(self.exe, self.out)["state"]

    def test_states_and_read_only_scan(self):
        self.assertEqual(self.state(), "no-exe")
        self.exe.write_bytes(build_exe())
        self.assertEqual(scan_payload(self.exe, write=False, table=self.out)["methods"], 1)
        self.assertEqual(self.state(), "no-table")
        scan_payload(self.exe, write=True, table=self.out)
        self.assertEqual(self.state(), "ready")
        self.exe.write_bytes(build_exe() + b"patched")
        self.assertEqual(self.state(), "stale")
        with self.assertRaisesRegex(ValueError, "rerun"):
            search_payload(self.exe, "souls", self.out)

    def test_search_and_callers(self):
        self.exe.write_bytes(build_exe())
        scan_payload(self.exe, write=True, table=self.out)
        found = search_payload(self.exe, "SOULS", self.out)
        self.assertEqual([m["name"] for m in found["methods"]], ["Player.getSouls"])
        self.assertEqual(search_payload(self.exe, "", self.out, limit=1)["method_total"], 3)
        self.assertEqual(
            callers_payload(self.exe, "ClassRegistry.classForName", self.out)["callers"],
            [{"rva": hex(REGISTRAR), "calls": 1, "name": None}],
        )
        with self.assertRaises(ValueError):
            callers_payload(self.exe, "Player.nope", self.out)

    def post(self, body):
        monitor = Mock()
        monitor.status.return_value = {"pid": None}
        kind = dashboard._make_handler(Path("unused.db"), monitor)
        handler = kind.__new__(kind)
        handler.path = "/api/symbols/scan"
        for name in ("send_response", "send_header", "end_headers", "wfile"):
            setattr(handler, name, Mock())
        with patch.object(dashboard, "_read_json", return_value=body), \
             patch("tools.symbols.scan_payload", return_value={}) as scan:
            handler.do_POST()
        handler.send_response.assert_called_once_with(200)
        return scan.call_args.kwargs["write"]

    def test_scan_route_writes_only_on_explicit_true(self):
        self.assertTrue(self.post({"write": True}))
        for body in ({}, {"write": False}, {"write": "false"}):
            self.assertFalse(self.post(body))


class GetterTests(TestCase):
    def test_known_getter_shapes(self):
        for code, kind, offsets in [
            ("f30f1081b0070000c3", "float", [0x7B0]),
            ("488b81a0070000f30f104004c3", "float", [0x7A0, 4]),
            ("488b81a00700008b00c3", "int32", [0x7A0, 0]),
            ("488b81a00700008b401cc3", "int32", [0x7A0, 0x1C]),
            ("0fb68141010000c3", "uint8", [0x141]),
            ("4883ec18488b8180020000c70424000000004889024885c0", "object", [0x280]),
        ]:
            with self.subTest(code=code):
                self.assertEqual(decode_getter(bytes.fromhex(code)), {"type": kind, "offsets": offsets})

    def test_anything_more_than_a_getter_is_rejected(self):
        for code in ("", "c3", "f30f1081b0070000", "f30f1081b007000090c3", "f30f5889b0070000c3", "8b41fcc3", "8b42 04c3"):
            with self.subTest(code=code):
                self.assertIsNone(decode_getter(bytes.fromhex(code)))


class ManualTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.exe, self.out = Path(tmp.name, "game.exe"), Path(tmp.name, "symbols.json")
        self.exe.write_bytes(build_exe())
        scan_payload(self.exe, write=True, table=self.out)

    def add(self, rva=IMPL, name="Player.pickupItem", note="seen in Ghidra", **kwargs):
        return add_manual(self.exe, name, rva, note, table=self.out, **kwargs)

    def names(self):
        return [m["name"] for m in search_payload(self.exe, "pickup", self.out)["methods"]]

    def test_candidates_then_confirmed_survive_a_rebuild(self):
        self.add(IMPL)
        self.add(NATIVE)
        self.assertEqual(self.names(), [f"Player.pickupItem?0x{r:X}" for r in (NATIVE, IMPL)])
        self.add(IMPL, note="grant worked in game", confirmed=True)
        scan_payload(self.exe, write=True, table=self.out)
        self.assertEqual(self.names(), [f"Player.pickupItem?0x{NATIVE:X}", "Player.pickupItem"])
        with self.assertRaisesRegex(ValueError, "already confirmed"):
            self.add(NATIVE, confirmed=True)

    def test_bad_entries_are_refused(self):
        for kwargs in ({"rva": DATA}, {"rva": BASE + IMPL}, {"note": " "}, {"name": "Player.getSouls"}):
            with self.subTest(**kwargs), self.assertRaises(ValueError):
                self.add(**kwargs)
        self.assertEqual(self.names(), [])

    def test_entries_do_not_carry_over_to_another_build(self):
        self.add(confirmed=True)
        self.exe.write_bytes(build_exe() + b"patched")
        scan_payload(self.exe, write=True, table=self.out)
        self.assertEqual(self.names(), [])
