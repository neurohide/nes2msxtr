"""Small PRG fixtures: wait loops, handlers behind RAM pointers, and boards
whose bank switch depends on more than the value written."""
import unittest
from types import SimpleNamespace

import nestrace
from artifacts import dmc_irq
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

    def test_sprite0_bit_in_carry(self):    # LDA $2002 / ASL / ASL / BCC back, BCS back
        for op, handler in (("90", "call io_r_2002_s0hit"), ("b0", "call io_r_2002_s0clr")):
            n = native(trace({0x4000: f"ad 02 20 0a 0a {op} f9 4c 00 c0"}))
            self.assertIn(handler, n[0xc000])

    def test_sprite0_wait_with_a_way_out(self):
        # LDA #$40 / BIT $2002 / Bxx out / DEX / BNE back / DEY / BNE back: BNE waits for the hit
        for op, handler in (("d0", "call io_r_2002_ahit"), ("f0", "call io_r_2002_aclr")):
            n = native(trace({0x4000: f"a9 40 2c 02 20 {op} 06 ca d0 f8 88 d0 f5 4c 00 c0"}))
            self.assertIn(handler, n[0xc002])

    def test_sprite0_wait_can_be_called_off(self):  # LDA $10 / BEQ out in the loop
        # LDA $10 / BEQ out / BIT $2002 / BVC back; and the flag at $C200 in ROM
        for body, handler in (("a5 10 f0 05 2c 02 20 50 f7 4c 00 c0", "call io_r_2002_s0hit"),
                              ("ad 00 c2 f0 05 2c 02 20 50 f6 4c 00 c0", "call io_r_2002")):
            lines = sum(native(trace({0x4000: body})).values(), [])
            self.assertEqual([l for l in lines if isinstance(l, str) and "io_r_2002" in l], [handler])

    def test_branch_to_second_pla(self):    # PHA / LDA $10 / BEQ +2 / PLA / PLA / PLA / RTS
        n = native(trace({0x4000: "20 00 c2 4c 00 c0", 0x4200: "20 10 c2 60", 0x4210: "48 a5 10 f0 02 68 68 68 60"}))
        self.assertIn("ld (s6_ptr),hl", n[0xc217])

    def test_vblank_check_in_a_load(self):  # LDA $2002 / BPL +3 / JSR / LDA ($12),Y / BEQ out / STA $2007 / JMP back
        load = "20 00 c2 4c 00 c0"
        n = native(trace({0x4000: load, 0x4200: "ad 02 20 10 03 20 40 c2 b1 12 f0 07 8d 07 20 4c 00 c2 60 60", 0x4240: "60"}))
        self.assertEqual(n[0xc203][-1], ("JP", 0xc208))
        # the write only when a vblank came: a wait, not a load
        n = native(trace({0x4000: load, 0x4200: "ad 02 20 10 06 20 40 c2 8d 07 20 a5 10 4c 00 c2", 0x4240: "60"}))
        self.assertNotIn(("JP", 0xc20b), n[0xc203])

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

    def test_ram_pointer_set_in_a_routine(self):    # LDX #lo / LDY #hi / JSR: STX $10 / STY $11 / RTS
        p = trace({0x4000: "a2 34 a0 c2 20 40 c2 4c 07 c0", 0x4100: "6c 10 00", 0x4234: "e6 20 40", 0x4240: "86 10 84 11 60"})
        self.assertEqual(p.ram_ptr_handlers, {0xc234})

    def test_dmc_irq(self):     # CLI, and an IRQ handler that writes $4010
        board = SimpleNamespace(mmc3=False, kind="nrom")
        for body, on in (("a9 80 8d 10 40 40", True), ("a9 00 8d 15 40 40", False), ("9a a9 80 8d 10 40 40", False)):
            p = trace({0x4000: "58 4c 01 c0", 0x4200: body, 0x7ffe: "00 c2"})
            self.assertEqual(dmc_irq(p, {0xc200: 0}, board), on)


class RamCode(unittest.TestCase):
    def test_routine_that_patches_itself(self):
        # LDX #$0F / LDA $C200,X / STA $0100,X / DEX / BPL back / JSR $0100, which is
        # STA $0104 / JSR $C300 / RTS: its first instruction sets the JSR's target
        copy = "a2 0f bd 00 c2 9d 00 01 ca 10 f7 20 00 01 4c 0e c0"
        for store, ram in (("8d 04 01", {}), ("8d 04 03", {0x100: 0xc200})):
            p = trace({0x4000: copy, 0x4200: store + " 20 00 c3 60", 0x4300: "60"})
            self.assertEqual(p.ramcode, ram)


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

    def test_mmc1_32k(self):
        # reset jumps to $8010, bank 0, before any switch; five STA $8000 of 0 there: 32K mode
        control = "a9 00 " + "8d 00 80 " * 5 + "4c 00 90"
        p = trace({0x4000: "4c 10 80", 0x10: control, 0x1000: "a9 07 4c 02 90"}, "mmc1")
        self.assertTrue(p.m1flat)
        self.assertFalse(p.m1mode)
        for a in (0x8010, 0x9000): self.assertIn(p.mem.banked(a, 0), p.code)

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
