"""Small PRG fixtures: wait loops, handlers behind RAM pointers, and boards
whose bank switch depends on more than the value written."""
import unittest
from types import SimpleNamespace

import nestrace
from artifacts import dmc_irq, handle_window, irq_wait
from nes2msxtr import Translator, ram_size
from rominfo import read_cartridge


def prg(parts, size=0x8000):
    """parts: {offset in the PRG: hex bytes}"""
    data = bytearray(size)
    for off, text in {size - 6: "00 c1 00 c0 00 c1", size - 0x3F00: "40", **parts}.items():
        raw = bytes.fromhex(text)
        data[off:off + len(raw)] = raw
    return data


def trace(parts, kind="nrom", size=0x8000):
    return nestrace.trace(prg(parts, size), kind, ())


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

    def test_counted_wait_under_an_mmc3_nmi(self): # JSR; LDY #$1D / CMP $8A / BNE out / DEY / BNE back / JMP back
        parts = {0x1c000: "4c 00 c0", 0x1c100: "20 00 c2 40", 0x1c200: "a0 1d c5 8a d0 06 88 d0 f9 4c 00 c2 60"}
        n = native(trace(parts, "mmc3", 0x20000))
        self.assertTrue(any("call idle_hnd" in lines for lines in n.values()))
        n = native(trace({a - 0x18000: b for a, b in parts.items()}))
        self.assertFalse(any("call idle_hnd" in lines for lines in n.values()))

    def test_wait_between_nmi_and_line_irq(self):   # main: LDA $10 / BNE back; the NMI clears $10, the IRQ sets it
        for irq, seen in (("85 10 40", True), ("85 11 40", False)):
            p = trace({0x1c000: "a5 10 d0 fc 4c 00 c0", 0x1c100: "85 10 40", 0x1c140: irq, 0x1fffe: "40 c1"}, "mmc3", 0x20000)
            t = Translator(p, False, force_faithful=True)
            self.assertEqual(irq_wait(p, t, SimpleNamespace(mmc3=True)), seen)


class JumpPointers(unittest.TestCase):
    """nestrace.ptr_tables: how a JMP (ptr)'s pointer is filled"""
    CODE = "a9 01 85 20 e6 21 60"       # LDA #1 / STA $20 / INC $21 / RTS

    def found(self, parts, kind="nrom", size=0x8000):
        return nestrace.ptr_tables(trace(parts, kind, size))

    def test_split_table(self):         # LDA lo,Y / STA $49 / LDA hi,Y / STA $4A / JMP ($0049)
        code = {0x4300 + 16 * i: self.CODE for i in range(3)}
        t = self.found({0x4000: "b9 00 c2 85 49 b9 03 c2 85 4a 6c 49 00", 0x4200: "00 10 20 c3 c3 c3", **code})
        self.assertLessEqual({0xc300, 0xc310, 0xc320}, t)

    def test_table_with_a_bank_column(self):    # LDA T,Y / STA $8000 / LDA T+1,Y / STA $99 / LDA T+2,Y / STA $9A
        parts = {0x1c000: "b9 00 c2 8d 00 80 b9 01 c2 85 99 b9 02 c2 85 9a 6c 99 00", 0x1c200: "01 00 81 02 10 82 03 20 83"}
        for b in (1, 2, 3): parts[b * 0x4000 + 0x100 * b + 0x10 * (b - 1)] = self.CODE
        t = self.found(parts, "uxrom", 0x20000)
        self.assertLessEqual({nestrace.Mem.banked(0x8000 + 0x100 * b + 0x10 * (b - 1), b) for b in (1, 2, 3)}, t)

    def test_registers_set_by_the_caller(self): # LDX #lo / LDY #hi / JMP S; S: STX $00 / STY $01 / JMP ($0000)
        t = self.found({0x4000: "a2 00 a0 c3 4c 00 c2", 0x4200: "86 00 84 01 6c 00 00", 0x4300: self.CODE})
        self.assertIn(0xc300, t)

    def test_row_of_jumps(self):        # JSR $C309 enters a row of ten JMPs
        row = " ".join(f"4c {16 * i:02x} c4" for i in range(10))
        t = self.found({0x4000: "20 09 c3 4c 00 c0", 0x4300: row, **{0x4400 + 16 * i: self.CODE for i in range(10)}})
        self.assertLessEqual({0xc300 + 3 * i for i in range(10)}, t)

    def test_mmc1_mode_written_in_a_loop(self): # LDX #4 / LDA #v / STA $9FFF / LSR / DEX / BPL
        for v, other in (("0a", True), ("0e", False)):
            p = trace({0x1c000: f"a2 04 a9 {v} 8d ff 9f 4a ca 10 f9 4c 0b c0"}, "mmc1", 0x20000)
            self.assertEqual(bool(p.m1mode), other)

    def test_table_run_picks_the_bank(self):   # two tasks in the fixed bank, then a list that only bank 1 has whole
        parts = {0x1c000: "a5 10 8d 00 80 b9 00 c2 85 49 b9 05 c2 85 4a 6c 49 00", 0x1c200: "00 10 00 10 20 c3 c3 81 81 81",
                 0x1c300: self.CODE, 0x1c310: self.CODE}
        for i, banks in enumerate(((1, 2, 3), (1, 3, 4), (1, 4, 2))):
            for b in banks: parts[b * 0x4000 + 0x100 + 16 * i] = self.CODE
        t = self.found(parts, "uxrom", 0x20000)
        self.assertEqual({v for v in t if v >> 16}, {nestrace.Mem.banked(0x8100 + 16 * i, 1) for i in range(3)})

    def test_inline_bank_and_address(self):    # JSR W / bank / address; W returns past the three bytes
        ret = "68 85 16 68 85 17 a5 16 18 69 03 a8 a5 17 69 00 48 98 48 60"
        for a, b in (("01 00 81", "02 10 82"), ("00 81 01", "10 82 02")):
            t = self.found({0x1c000: f"20 00 c2 {a} 20 00 c2 {b} 4c 0c c0", 0x1c200: ret,
                            0x4100: self.CODE, 0x8210: self.CODE}, "uxrom", 0x20000)
            self.assertLessEqual({nestrace.Mem.banked(0x8100, 1), nestrace.Mem.banked(0x8210, 2)}, t)

    def test_counted_inline_table(self):       # LDA $10 / JSR W / 4 / two words / the code they return to
        p = trace({0x4000: "a5 10 20 00 c2 04 00 c3 10 c3 4c 0a c0", 0x4300: self.CODE, 0x4310: self.CODE,
                   0x4200: "0a 69 02 85 12 84 13 68 85 14 68 85 15 a0 01 b1 14 38 65 14 a8 a5 15 69 00 48 98 48 a4 12 b1 14 "
                           "85 16 c8 b1 14 85 17 a4 13 6c 16 00"})
        self.assertIn(0xc00a, p.code)
        self.assertNotIn(0xc005, p.code)
        self.assertLessEqual({0xc300, 0xc310}, nestrace.ptr_tables(p))

    def test_jump_into_an_unrolled_loop(self): # LDA #lo / SBC $02 / STA $00 / LDA #hi / SBC $03 / STA $01 / JMP ($0000)
        t = self.found({0x4000: "38 a9 28 e5 02 85 00 a9 c3 e5 03 85 01 6c 00 00", 0x4300: "68 8d 07 20 " * 10 + "60"})
        self.assertLessEqual({0xc300 + 4 * i for i in range(10)}, t)

    def test_inline_bytes_read_one_by_one(self): # Wizardry $E161: four bytes, then LDA lo / CLC / ADC #5 / STA lo / JMP (lo)
        p = trace({0x4000: "20 00 c2 21 aa 0c 04 4c 07 c0", 0x4200: "68 85 0e 68 85 0f 84 0d a0 01 b1 0e 85 21 85 23 c8 b1 0e 85 20 c8 b1 0e 85 24 "
                   "c8 b1 0e 85 25 a9 00 85 26 a5 0e 18 69 05 85 0e 90 02 e6 0f a4 0d 6c 0e 00"})
        self.assertEqual(p.inline_cont, {0xc000: 0xc007})

    def test_inline_bytes_skipped_by_a_helper(self):    # Wizardry $EB01: PLA / STA $0E / PLA / JSR $C220 (adds 2) / PHA / LDA $0E / PHA
        p = trace({0x4000: "20 00 c2 ec 20 4c 05 c0", 0x4200: "85 36 68 85 0e 68 20 20 c2 48 a5 0e 48 a5 36 60",
                   0x4220: "85 0f a0 01 b1 0e 85 38 a9 02 18 65 0e 85 0e a5 0f 69 00 60"})
        self.assertEqual(p.inline_cont, {0xc000: 0xc005})

    def test_target_inside_an_instruction_of_one_bank(self):   # JSR $8106 with bank 1 or 2; in bank 1, JSR $8100 reaches a JSR at $8105
        code = "a5 10 f0 08 a9 01 8d f0 ff 4c 11 c0 a9 02 8d f0 ff 20 06 81 a9 01 8d f0 ff 20 00 81 4c 1c c0"
        p = trace({0x1c000: code, 0x1fff0: "ff", 0x4100: "a9 01 a9 02 ea 20 1d a9 60 60", 0x691d: "60", 0x8106: self.CODE}, "uxrom", 0x20000)
        self.assertEqual(p.xbank[0xc011], {1, 2})
        self.assertIn(nestrace.Mem.banked(0x8105, 1), p.code)
        self.assertIn(nestrace.Mem.banked(0x8106, 2), p.code)

    def test_bank_set_in_code_only_a_table_reaches(self):   # LDA lo,Y / ... / JMP ($0049) -> LDX #1 / STX $FFF0 / JMP $8100
        parts = {0x1c000: "b9 00 c2 85 49 b9 03 c2 85 4a 6c 49 00", 0x1c200: "00 10 20 c3 c3 c3", 0x1fff0: "ff", 0x4100: self.CODE,
                 0x1c300: "a2 01 8e f0 ff 4c 00 81", 0x1c310: self.CODE, 0x1c320: self.CODE}
        self.assertEqual(nestrace.trace_with_pointers(prg(parts, 0x20000), "uxrom", []).xbank, {0xc305: {1}})

    def test_call_that_an_nmi_ends(self):      # JSR $C200, a loop / LDX #1 / STX $FFF0 / JMP $8100
        p = trace({0x1c000: "20 00 c2 a2 01 8e f0 ff 4c 00 81", 0x1c200: "e6 1e 4c 00 c2", 0x1fff0: "ff", 0x4100: self.CODE}, "uxrom", 0x20000)
        self.assertEqual((p.xbank, p.xseen), ({0xc008: None}, {0xc008: {1}}))

    def test_inline_table_in_the_mapped_bank(self):        # LDX #1 / STX $FFF0 / JSR $C200, a dispatcher / $8100, a routine of 60 instructions
        p = trace({0x1c000: "a2 01 8e f0 ff 20 00 c2 00 81 00 82", 0x1c200: "0a a8 68 85 04 68 85 05 c8 b1 04 85 06 c8 b1 04 85 07 6c 06 00",
                   0x1fff0: "ff", 0x4100: "e6 20 " * 60 + "60", 0x4200: self.CODE}, "uxrom", 0x20000)
        self.assertEqual(p.tables[0xc005], [0x28100, 0x28200])

    def test_bank_after_a_call_that_an_nmi_ends(self):     # LDX #1 / STX $FFF0 / JSR $C200, a loop / JMP $8100: 1, or another
        p = trace({0x1c000: "a2 01 8e f0 ff 20 00 c2 4c 00 81", 0x1c200: "e6 1e 4c 00 c2", 0x1fff0: "ff", 0x4100: self.CODE}, "uxrom", 0x20000)
        self.assertEqual((p.xbank, p.xseen), ({0xc008: None}, {0xc008: {1}}))

    ENGINE = "0a a8 68 85 04 68 85 05 c8 b1 04 85 06 c8 b1 04 85 07 6c 06 00"

    def test_call_that_lands_in_an_inline_table(self):   # bank 0: a table of four at $8103; $8107 is a routine of the other bank, which the analysis takes for this one
        case = {a: self.CODE for a in (0x110, 0x118, 0x1a5, 0x128)}
        p = trace({0x1c000: "a2 00 8e f0 ff 20 00 81 20 07 81 4c 0b c0", 0x1c200: self.ENGINE, 0x1fff0: "ff",
                   0x100: "20 00 c2 10 81 18 81 a5 81 28 81 60", **case, 0x4107: self.CODE}, "uxrom", 0x20000)
        self.assertEqual(p.tables[0x18100], [0x18110, 0x18118, 0x181a5, 0x18128])

    def test_inline_table_with_a_bank_for_each_case(self):  # LDA $C100,Y / JSR SetBank / TYA / JSR W: banks 1 and 2
        p = trace({0x1c000: "b9 00 c1 20 80 c2 98 20 00 c2 00 81 00 82", 0x1c100: "01 02", 0x1c200: self.ENGINE, 0x1c280: "aa 8e f0 ff 60",
                   0x1fff0: "ff", 0x100: self.CODE, 0x200: self.CODE, 0x4100: "e6 20 " * 60 + "60", 0x8200: "e6 20 " * 60 + "60"}, "uxrom", 0x20000)
        self.assertEqual(p.tables[0xc007], [0x18100, 0x28100, 0x18200, 0x38200])

    def test_table_with_a_bank_in_each_row(self):   # Knight Rider: rows of six bytes: three, the bank, the address
        p = trace({0x1c000: "bd 13 c1 20 80 c2 bd 14 c1 85 02 bd 15 c1 85 03 6c 02 00", 0x1c110: "01 02 03 01 00 81 04 05 06 02 00 82 07 08 09 03 00 83",
                   0x1c280: "a8 99 f0 ff 60", 0x1fff0: "00 01 02 03", 0x4100: self.CODE, 0x8200: self.CODE, 0xc300: self.CODE}, "uxrom", 0x20000)
        self.assertLessEqual({0x28100, 0x38200, 0x48300}, nestrace.ptr_tables(p) | p.code.keys())

    def test_bank_restored_from_its_copy_in_ram(self):   # Rollerball: LDA $37 / PHA / another bank / PLA / JSR SetBank
        p = trace({0x1c000: "a9 01 20 00 c2 ad 80 02 20 20 c2 20 00 81 4c 0e c0", 0x1c200: "85 37 aa 8e f0 ff 60",
                   0x1c220: "a5 37 48 a9 02 20 00 c2 68 20 00 c2 60", 0x1fff0: "ff", 0x4100: self.CODE}, "uxrom", 0x20000)
        self.assertEqual(p.xbank, {0xc00b: {1}})

    def test_unknown_mmc1_bit(self):     # LDA $10 / five STA $E000; then LDA #1 and five more: bank 1
        five = "8d 00 e0 4a " * 4 + "8d 00 e0 60"
        p = trace({0x1c000: "a5 10 20 00 c2 a9 01 20 00 c2 20 00 81 4c 0d c0", 0x1c200: five, 0x4100: self.CODE}, "mmc1", 0x20000)
        self.assertEqual(p.xbank, {0xc00a: {1}})

    def test_helper_that_pulls_its_own_return(self):       # Rod Land: JSR $C200, which starts JSR $C220 / three bytes; $C220 skips them
        p = trace({0x4000: "20 00 c2 4c 03 c0", 0x4200: "20 20 c2 01 02 03 60", 0x4220: "68 18 85 0c 69 03 85 0e 68 85 0d 69 00 48 a5 0e 48 60"})
        self.assertEqual(p.inline_cont, {0xc200: 0xc206})
        self.assertIn(0xc003, p.code)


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

    def test_mmc3_code_into_the_other_slot(self):   # Rampart $9FFF: bank 14 goes on in bank 13
        def run(at, code):
            p = trace({0x1c000: "a9 06 8d 00 80 a9 02 8d 01 80 4c " + f"{at & 255:02x} {at >> 8:02x}",
                       0x4000 + (at & 0x1fff): code, 0x6000: "ea " * 16 + "60"}, "mmc3", 0x20000)
            self.assertIn(p.mem.banked(at, 2), p.code)
            return p, native(p)
        p, n = run(0x9ffd, "a9 01 ea")
        self.assertEqual(n[p.mem.banked(0x9fff, 2)][-2:], ["ld hl,40960", "jp dyn_jump"])
        p, n = run(0x9ffc, "f0 08 60")      # BEQ $A006
        self.assertEqual(n[p.mem.banked(0x9ffc, 2)][-2:], ["ld hl,40966", "jp dyn_jump"])
        p, n = run(0x9ffe, "ea 9d")         # the operand is in a bank nobody knows
        self.assertNotIn(p.mem.banked(0x9fff, 2), p.code)

    def test_code_left_out_for_ram(self):   # JSR $C010, JMP ($10) with a guessed target $C020
        parts = {0x4000: "20 10 c0 4c 00 c0", 0x4010: "a9 01 60", 0x4020: "a9 02 60"}
        p = nestrace.trace(prg(parts), "nrom", [0xc020])
        p.static = {0xc020}
        order = nestrace.by_certainty(p)
        self.assertEqual(set(order), set(p.code))
        self.assertEqual(order[-2:], [0xc020, 0xc022])          # guesses last
        window = handle_window(p)
        nestrace.drop(p, {0xc010, 0xc012, *range(window, window + 8)}, set())
        self.assertNotIn(0xc010, p.code)
        self.assertIn(0xc010, p.whole.code)
        self.assertEqual(handle_window(p), window)
        native(p)
        p.whole.code[window] = p.code[0xc000]                   # code left out runs there
        self.assertNotEqual(handle_window(p), window)

    def test_what_runs_most_is_kept(self):
        # RESET: JSR $C010 / JMP $C003, a main loop that calls $C020; the NMI at $C100 waits at $C103
        p = nestrace.trace(prg({0x4000: "20 10 c0 20 20 c0 4c 03 c0", 0x4010: "a9 01 f0 02 85 10 60", 0x4020: "a9 02 60",
                                0x4100: "a9 03 ea ad 02 20 10 fb 40"}), "nrom", [])
        at = nestrace.by_use(p).index
        self.assertLess(at(0xc103), at(0xc020))         # the wait
        self.assertLess(at(0xc100), at(0xc010))         # each frame, before once
        self.assertLess(at(0xc020), at(0xc010))         # in the main loop
        self.assertLess(at(0xc010), at(0xc014))         # half of the times
        self.assertLess(at(0xc000), at(0xc003))         # RESET runs once, but the runtime starts there
        self.assertEqual(sorted(nestrace.by_worth(p)), sorted(p.code))

    def test_back_from_code_left_out(self):     # the interpreter finds $C014 again after BNE and at the loop's next round
        p = nestrace.trace(prg({0x4000: "a5 10 d0 10 4c 00 c0", 0x4014: "a9 01 c6 11 d0 fc 4c 00 c0"}), "nrom", [])
        nestrace.drop(p, {0xc000, 0xc002, 0xc004}, set())
        self.assertLessEqual({0xc014, 0xc016}, nestrace.back_in(p))

    def test_delay_below_two_parts_left_out(self):      # $C040 waits for sprite 0, $C050 is the delay
        move = "a9 22 8d 06 20 8d 06 20 "
        for first, second, delays in (("", move, set(range(0xc050, 0xc059))), ("", "", set()), ("20 50 c0 ", move, set())):
            p = nestrace.trace(prg({0x4000: first + "20 40 c0 " + move + "20 50 c0 " + second + "4c 00 c0",
                                    0x4040: "2c 02 20 70 fb 2c 02 20 50 fb 60", 0x4050: "a2 10 ca d0 fd 88 d0 f8 60"}), "nrom", [])
            self.assertEqual(Translator(p, False, False, True, True).timed_delays(), delays & set(p.code))

    def test_ram_size(self):
        self.assertEqual(ram_size(400, 3), 512)
        self.assertEqual(ram_size(416, 12), 512)
        self.assertEqual(ram_size(448, 3), 512)
        self.assertEqual(ram_size(480, 3), 1024)
        self.assertEqual(ram_size(480, 1), 512)
        self.assertEqual(ram_size(400, 3, 1024), 1024)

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
