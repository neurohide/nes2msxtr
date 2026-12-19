"""Small synthetic cartridge for the translated/interpreted code boundary."""
from pathlib import Path
import sys
import unittest

import nestrace
from interp_bank import INTERP_OPS
from translator import Translator


def cartridge():
    prg = bytearray(16384)

    def put(pc, code):
        data = bytes.fromhex(code)
        prg[pc - 0xc000:pc - 0xc000 + len(data)] = data

    # Initialize the stack and counters. The first JSR enters the
    # interpreter, the second reads the low byte of its own return PC.
    put(0xc000, "78 a2 ff 9a a9 00 85 14 a9 03 85 10 20 00 d0 85 11 86 12 "
                "20 00 c2 00 ea a9 5a 85 13 4c 1c c0")
    put(0xc100, "e6 14 40")
    put(0xc200, "68 85 16 48 a9 01 a2 77 38 20 00 d1 60")
    # LAX, SLO, SAX, SRE, ISC. Keep A and X for the native caller.
    put(0xd000, "a7 10 07 10 87 15 47 10 38 e7 10 48 8a 48 "
                "a9 ff 0b 82 85 17 6b ff 85 18 4b fe 85 19 "
                "a2 7f cb 10 86 1a 68 aa 68 60")
    # XAA and LXA with the $EE mask. Save S before TAS changes it.
    # SHX and SHY cross a page with different index registers. AHX
    # reads a pointer at $FF/$00 and also runs with absolute indexing.
    put(0xd100, "8b ff 85 1b ab ff 85 1c 86 1d 08 68 85 1e ba 86 20 "
                "a9 ff 85 ff a9 06 85 00 a2 03 a0 05 a9 82 38 "
                "9e ff 06 9c ff 06 93 ff 9f 10 06 08 68 85 1f "
                "a2 43 a9 c3 9b 20 04 ba 86 21 a6 20 9a 60")
    put(0xfffa, "02 c1 00 c0 00 c1")
    return b"NES\x1a" + bytes([1, 0]) + bytes(10) + prg


def verify(ram):
    # ANC -> $82 with carry, ARR -> $C1, ALR -> $60, AXS -> $50.
    expected = bytes.fromhex("04 00 03 5a 01 03 15 82 c1 60 50")
    if ram[16:27] != expected:
        raise AssertionError(f"RAM $10..$1A {ram[16:27].hex()} expected {expected.hex()}")
    expected_stores = {0x1b: 0x67, 0x1c: 0xef, 0x1d: 0xef, 0x21: 0x43,
                       0x304: 3, 0x502: 5, 0x204: 2, 0x615: 2, 0x425: 1}
    for addr, value in expected_stores.items():
        if ram[addr] != value:
            raise AssertionError(f"RAM ${addr:04X} got {ram[addr]:02X} expected {value:02X}")
    for status in ram[0x1e:0x20]:
        if status & 0x83 != 0x81:
            raise AssertionError(f"Expected N and C set, Z clear, got {status:02X}")


def inline_return_cartridge():
    prg = bytearray(16384)

    def put(pc, code):
        data = bytes.fromhex(code)
        prg[pc - 0xc000:pc - 0xc000 + len(data)] = data

    # SP wraps during the nested calls. The interpreted callee advances
    # its caller's return address over the inline JAM byte.
    put(0xc000, "78 a2 00 9a a9 00 85 30 85 31 "
                "20 00 c3 20 00 d0 e6 31 a5 31 c9 03 d0 f5 ba 86 33 "
                "a9 80 8d 00 20 4c 20 c0")
    put(0xc200, "20 00 d0 e6 34 40")
    put(0xc300, "ba 86 35 a2 f0 9a a6 35 9a 60")
    put(0xd000, "a7 10 20 00 c3 20 00 d1 02 e6 30 69 00 85 32 60")
    put(0xd100, "68 18 69 01 48 a9 a5 38 60")
    put(0xfffa, "00 c2 00 c0 20 c0")
    return b"NES\x1a" + bytes([1, 0]) + bytes(10) + prg


def verify_inline_return(ram):
    if ram[0x31:0x34] != bytes.fromhex("03 a6 00") or ram[0x34] < 40:
        raise AssertionError(f"Inline return/NMI RAM $30..$34: {ram[0x30:0x35].hex()}")


class Fallbacks(unittest.TestCase):
    def test_inline_return_fixture_reaches_translated_stack_switch(self):
        p = nestrace.trace(inline_return_cartridge()[16:], "nrom")
        instructions = {a: lines for a, lines, _ in Translator(p, False).translate()}
        self.assertIn("jp rts_sw", instructions[0xc309])
        self.assertNotIn(0xd000, instructions)

    def test_return_byte_and_interrupt(self):
        p = nestrace.trace(cartridge()[16:], "nrom")
        tr = Translator(p, False)
        instructions = {a: lines for a, lines, _ in tr.translate()}
        self.assertTrue(tr.faithful)
        self.assertIn("jp brk_go", instructions[0xc016])
        self.assertIn("jp rti_rt", instructions[0xc102])
        self.assertNotIn(0xd000, instructions)
        self.assertNotIn(0xd100, instructions)
        self.assertEqual(INTERP_OPS[0xa7], ("LAX", "zp"))

    def test_only_jam_opcodes_stop_the_interpreter(self):
        jams = {0x02, 0x12, 0x22, 0x32, 0x42, 0x52, 0x62, 0x72, 0x92, 0xb2, 0xd2, 0xf2}
        self.assertEqual(set(range(256)) - INTERP_OPS.keys(), jams)
        for op in (0x8b, 0xab, 0x9b, 0x9e, 0x9f):
            self.assertNotIn(op, nestrace.OPS)

    def test_unbalanced_return_uses_real_pc(self):
        prg = bytearray(cartridge()[16:])
        prg[:2] = bytes.fromhex("48 60")
        tr = Translator(nestrace.trace(prg), False)
        self.assertTrue(tr.faithful)
        self.assertEqual(tr.ret_lines(0xc001, "RTS", 1), ["jp rts_sw"])

    def test_padding_does_not_create_brk_chain(self):
        prg = bytearray(32768)
        prg[-6:] = bytes.fromhex("00 c1 00 c0 00 c1")
        prg[0x4100] = 0x40
        p = nestrace.trace(prg, "mmc1")
        self.assertIn(0xc000, p.code)
        self.assertNotIn(0xc002, p.code)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "write":
        Path(sys.argv[2]).write_bytes(cartridge())
    elif len(sys.argv) == 3 and sys.argv[1] == "verify":
        verify(Path(sys.argv[2]).read_bytes())
    elif len(sys.argv) == 3 and sys.argv[1] == "write-inline":
        Path(sys.argv[2]).write_bytes(inline_return_cartridge())
    elif len(sys.argv) == 3 and sys.argv[1] == "verify-inline":
        verify_inline_return(Path(sys.argv[2]).read_bytes())
    else:
        unittest.main()
