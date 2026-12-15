"""Small synthetic cartridge for the translated/interpreted code boundary."""
from pathlib import Path
import sys
import unittest

import nestrace
from nes2msxtr import INTERP_OPS, Translator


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
    put(0xc200, "68 85 16 48 60")
    # LAX, SLO, SAX, SRE, ISC. Keep A and X for the native caller.
    put(0xd000, "a7 10 07 10 87 15 47 10 38 e7 10 48 8a 48 "
                "a9 ff 0b 82 85 17 6b ff 85 18 4b fe 85 19 "
                "a2 7f cb 10 86 1a 68 aa 68 60")
    put(0xfffa, "02 c1 00 c0 00 c1")
    return b"NES\x1a" + bytes([1, 0]) + bytes(10) + prg


def verify(ram):
    # ANC -> $82 with carry, ARR -> $C1, ALR -> $60, AXS -> $50.
    expected = bytes.fromhex("04 00 03 5a 01 03 15 82 c1 60 50")
    if ram[16:27] != expected:
        raise AssertionError(f"RAM $10..$1A {ram[16:27].hex()} expected {expected.hex()}")


class Fallbacks(unittest.TestCase):
    def test_return_byte_and_interrupt(self):
        p = nestrace.trace(cartridge()[16:], "nrom")
        tr = Translator(p, False)
        instructions = {a: lines for a, lines, _ in tr.translate()}
        self.assertTrue(tr.faithful)
        self.assertIn("jp brk_go", instructions[0xc016])
        self.assertIn("jp rti_rt", instructions[0xc102])
        self.assertNotIn(0xd000, instructions)
        self.assertEqual(INTERP_OPS[0xa7], ("LAX", "zp"))
        self.assertNotIn(0x02, INTERP_OPS)  # JAM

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
    else:
        unittest.main()
