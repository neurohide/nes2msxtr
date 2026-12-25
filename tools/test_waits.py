"""Small PRG fixtures: wait loops, handlers behind RAM pointers, and boards
whose bank switch depends on more than the value written."""
import unittest

import nestrace
from nes2msxtr import Translator
from rominfo import read_cartridge


def trace(parts, kind="nrom", size=0x8000):
    """parts: {offset in the PRG: hex bytes}"""
    prg = bytearray(size)
    for off, text in {size - 6: "00 c1 00 c0 00 c1", size - 0x3F00: "40", **parts}.items():
        raw = bytes.fromhex(text)
        prg[off:off + len(raw)] = raw
    return nestrace.trace(prg, kind, ())


def native(p):
    return {a: lines for a, lines, _ in Translator(p, False, force_faithful=True).translate()}


class Waits(unittest.TestCase):
    def test_vblank_wait(self):         # LDA $2002 / BPL back
        n = native(trace({0x4000: "ad 02 20 10 fb 4c 00 c0"}))
        self.assertIn("call idle_vbl", n[0xc000])

    def test_sprite0_mask_in_a(self):   # LDA #$40 / BIT $2002 / BEQ back
        n = native(trace({0x4000: "a9 40 2c 02 20 f0 fb 4c 00 c0"}))
        self.assertTrue(any("_a" in l for l in n[0xc002] if isinstance(l, str) and "io_r_2002" in l), n[0xc002])

    def test_sprite0_wait_can_be_called_off(self):  # LDA $10 / BEQ out in the loop
        # LDA $10 / BEQ out / BIT $2002 / BVC back; and the flag at $C200 in ROM
        for body, handler in (("a5 10 f0 05 2c 02 20 50 f7 4c 00 c0", "call io_r_2002_s0hit"),
                              ("ad 00 c2 f0 05 2c 02 20 50 f6 4c 00 c0", "call io_r_2002")):
            lines = sum(native(trace({0x4000: body})).values(), [])
            self.assertEqual([l for l in lines if isinstance(l, str) and "io_r_2002" in l], [handler])

    def test_cli_wait_only_on_mmc3(self):   # CLI / LDX #$FF / DEX / BNE
        body = "58 a2 ff ca d0 fd 4c 00 c0"
        n = native(trace({0x1c000: body}, "mmc3", 0x20000))
        self.assertTrue(any("call cli_irq" in lines for lines in n.values()))
        n = native(trace({0x4000: body}))
        self.assertFalse(any("call cli_irq" in lines for lines in n.values()))


class Handlers(unittest.TestCase):
    def test_ram_pointer(self):         # NMI: JMP ($0010), set as LDA #lo / STA / LDA #hi / STA
        p = trace({0x4000: "a9 34 85 10 a9 c2 85 11 4c 08 c0", 0x4100: "6c 10 00", 0x4234: "e6 20 40"})
        self.assertEqual(p.ram_ptr_handlers, {0xc234})
        self.assertIn(0xc234, p.code)


class Boards(unittest.TestCase):
    def test_mmc1_switch_in_every_bank(self):
        # five STA $E000 at $8010 in each bank: the code after them is the new bank's
        stub = "8d 00 e0 4a 8d 00 e0 4a 8d 00 e0 4a 8d 00 e0 4a 8d 00 e0"
        size = 0x20000
        banks = range(size // 0x4000 - 1)
        parts = {b * 0x4000 + 0x10: stub + " a9 %02x 60" % b for b in banks}
        p = trace({size - 0x4000: "a9 01 20 10 80 4c 00 c0", **parts}, "mmc1", size)
        after = 0x8010 + 19
        for b in banks: self.assertIn(p.mem.banked(after, b), p.code)
        switch = [l for a, l in native(p).items() if a & 0xFFFF == 0x8020]
        self.assertTrue(switch and all("dyn_jump" in str(l) for l in switch), switch)

    def test_mmc1_nmi_in_even_bank(self):
        size = 0x20000
        for reset, live in (("00 c0", True), ("12 c0", False)):
            p = trace({size - 0x4000: "4c 00 c0", 0x3ffa: "05 c8 " + reset}, "mmc1", size)
            self.assertEqual(p.nmi_live, live)

    def test_fire_hawk(self):
        # $9000 selects the nametable, not a bank; other mapper 71 boards have no such write
        def cartridge(code):
            prg = bytearray(0x20000)
            prg[-6:] = bytes.fromhex("00 c1 00 c0 00 c1")
            prg[-0x3f00] = 0x40
            prg[-0x4000:-0x4000 + len(code)] = code
            return read_cartridge(b"NES\x1a\x08\x00\x70\x40" + bytes(8) + bytes(prg))
        c = cartridge(bytes.fromhex("a9 10 8d 00 90 a9 02 8d 02 c0 4c 0a c0"))
        self.assertEqual(c.kind, "firehawk")
        n = native(nestrace.trace(c.prg, c.kind))
        self.assertIn("call fh_mir", n[0xc002])
        self.assertIn("call mapper_w", n[0xc007])
        self.assertEqual(cartridge(bytes.fromhex("a9 02 8d 02 c0 4c 05 c0")).kind, "uxrom")


if __name__ == "__main__":
    unittest.main()
