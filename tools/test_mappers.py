"""Small executable fixtures for CNROM, AxROM and Color Dreams."""
import unittest

import nestrace
from ref6502 import run


def fixture(mapper):
    banks = 1 if mapper == 3 else 2
    prg = bytearray(0x8000 * banks)
    chr_rom = b"" if mapper == 7 else bytes(8192) + bytes([0x5a]) * 8192
    header = b"NES\x1a" + bytes([2 * banks, len(chr_rom) // 8192, mapper << 4]) + bytes(9)

    def put(bank, addr, data):
        pos = bank * 32768 + addr - 0x8000
        prg[pos:pos + len(data)] = data

    for b in range(banks):
        put(b, 0xfffa, bytes([b, 0xe0, 0, 0xc0, b, 0xe0]))
        put(b, 0xe000 + b, bytes([0xa9, 0x30 + b, 0x85, 4, 0x40]))
        put(b, 0x8100, bytes([0x10 + b]))
        put(b, 0xc100, bytes([0x20 + b]))
    # Write $11, then fetch the very next instruction from the new bank.
    put(0, 0xc000, bytes.fromhex("a9 11 8d 00 90"))
    body = bytearray.fromhex("a2 00 bd 00 81 85 00 bd 00 c1 85 01")
    if mapper == 7:
        # Page 1 at $2000, page 0 at $2000, then read both via $2C00.
        body += bytes.fromhex("a9 20 8d 06 20 a9 00 8d 06 20 a9 5a 8d 07 20")
        body += bytes.fromhex("a9 01 8d 00 90 a9 20 8d 06 20 a9 00 8d 06 20 a9 66 8d 07 20")
        body += bytes.fromhex("a9 2c 8d 06 20 a9 00 8d 06 20 ad 07 20 ad 07 20 85 03 a9 11 8d 00 90")
    body += bytes([0xa9, 0x2c if mapper == 7 else 0])
    body += bytes.fromhex("8d 06 20 a9 00 8d 06 20 ad 07 20 ad 07 20 85 02 a9 80 8d 00 20")
    idle = 0xc005 + len(body)
    body += bytes([0x4c, idle & 255, idle >> 8])
    put(banks - 1, 0xc005, body)
    return header + prg + chr_rom


class Mappers(unittest.TestCase):
    def test_windows(self):
        for mapper in (3, 7, 11):
            with self.subTest(mapper=mapper):
                rom = fixture(mapper)
                bus, _ = run(rom, 1)
                b = int(mapper != 3)
                expected = bytes([0x10 + b, 0x20 + b, 0x5a, 0x66 if mapper == 7 else 0, 0x30 + b])
                self.assertEqual(bytes(bus.ram[:5]), expected)
                p = nestrace.trace(bus.prg, nestrace.MAPPERS[mapper])
                if b:
                    self.assertIn(0x2c005, p.resume[0x1c002])
                    self.assertIn(0x2e001, p.code)
                    self.assertEqual(p.mem.at(0x2c005, 0x8100), 0x28100)
                self.assertEqual(p.mem.rd(p.mem.at(p.vectors["RESET"], 0xc100)), 0x20)

    def test_headers(self):
        for sig in (b"DiskDude!", b"DisNi0330"):
            self.assertEqual(nestrace.mapper_id(fixture(3)[:7] + sig), 3)
        self.assertEqual(nestrace.mapper_id(fixture(7)[:7] + bytes([8, 1]) + bytes(7)), 263)

    def test_countdown_bank_select(self):
        # LDX #5 / LDA #0 / STX $8000 / STA $8001 / DEX / BPL: X is 5..0, mode 0
        code = {0xC000: (2, "LDX", "imm", 5), 0xC002: (2, "LDA", "imm", 0),
                0xC004: (3, "STX", "abs", 0x8000), 0xC007: (3, "STA", "abs", 0x8001),
                0xC00A: (1, "DEX", "imp", None), 0xC00B: (2, "BPL", "rel", 0xF7)}
        self.assertTrue(nestrace._countdown_store(code, 0xC004))
        self.assertFalse(nestrace._countdown_store({**code, 0xC000: (2, "LDX", "imm", 0x45)}, 0xC004))
        code[0xC00D] = (2, "BNE", "rel", 0xF7)      # another way into the loop
        self.assertFalse(nestrace._countdown_store(code, 0xC004))

    def test_dynamic_pla_pair_continues_after_both(self):
        from translator import Translator
        prg = bytearray(32768)
        prg[0x4000:0x4006] = bytes.fromhex("2010c0 4c00c0")   # $C000: JSR $C010 / JMP $C000
        prg[0x4010:0x4014] = bytes.fromhex("68 68 e8 60")     # $C010: PLA / PLA / INX / RTS
        prg[-4:-2] = b"\x00\xc0"
        tr = Translator(nestrace.trace(prg, "nrom"), False)
        tr.mapper_dynamic = lambda t: True                    # MMC3 PRG mode 1 code
        lines = {a: l for a, l, _ in tr.translate()}[0xC010]
        self.assertEqual(lines[-2:], ["ld hl,49170", "jp dyn_jump"])   # $C012, not the 2nd PLA

    def test_reset_prologue_empties_stack(self):
        code = {0xC5C7: (2, "LDX", "imm", 0), 0xC5C9: (3, "STX", "abs", 0x2000),
                0xC5CC: (3, "STX", "abs", 0x2001), 0xC5CF: (1, "DEX", "imp", None), 0xC5D0: (1, "TXS", "imp", None)}
        self.assertTrue(nestrace._empties_stack(code, 0xC5D0))
        self.assertTrue(nestrace._empties_stack({0xC000: (2, "LDX", "imm", 0xFF), 0xC002: (1, "TXS", "imp", None)}, 0xC002))
        self.assertFalse(nestrace._empties_stack({**code, 0xC5CF: (1, "INX", "imp", None)}, 0xC5D0))
        self.assertFalse(nestrace._empties_stack({0xC000: (2, "LDX", "zp", 0x10), 0xC002: (1, "TXS", "imp", None)}, 0xC002))
        # Wolverine $FF5A: LDX #3 / loop: BIT $2002 / BPL loop / DEX / BPL loop / TXS
        wait = {0xFF5A: (2, "LDX", "imm", 3), 0xFF5C: (3, "BIT", "abs", 0x2002), 0xFF5F: (2, "BPL", "rel", 0xFB),
                0xFF61: (1, "DEX", "imp", None), 0xFF62: (2, "BPL", "rel", 0xF8), 0xFF64: (1, "TXS", "imp", None)}
        self.assertTrue(nestrace._empties_stack(wait, 0xFF64))
        self.assertFalse(nestrace._empties_stack({**wait, 0xFF5F: (2, "INX", "imp", None)}, 0xFF64))
        # any fresh base: All-Pro Basketball $C11F LDX #$4F / TXS / LDX #0
        base = {0xC11F: (2, "LDX", "imm", 0x4F), 0xC121: (1, "TXS", "imp", None), 0xC122: (2, "LDX", "imm", 0)}
        self.assertTrue(nestrace._empties_stack(base, 0xC121))
        # but LDX #$F0 / TXS / RTS switches to a stack the code pulls from
        self.assertFalse(nestrace._empties_stack({**base, 0xC11F: (2, "LDX", "imm", 0xF0),
                                                  0xC122: (1, "RTS", "imp", None)}, 0xC121))
        # Shadow Warriors 2 $FB74: loop: ... DEX / BNE loop / DEX / TXS (X = $FF)
        sw2 = {0xFB74: (1, "DEX", "imp", None), 0xFB75: (2, "BNE", "rel", 0xFD),
               0xFB77: (1, "DEX", "imp", None), 0xFB78: (1, "TXS", "imp", None)}
        self.assertTrue(nestrace._empties_stack(sw2, 0xFB78))
        # Stack-Up $8102: LDX #0 / STX $2000 / STX $2001 / loop: LDA $2002 / BPL loop / DEX / TXS
        su = {0x8102: (2, "LDX", "imm", 0), 0x8104: (3, "STX", "abs", 0x2000), 0x8107: (3, "STX", "abs", 0x2001),
              0x810A: (3, "LDA", "abs", 0x2002), 0x810D: (2, "BPL", "rel", 0xFB),
              0x810F: (1, "DEX", "imp", None), 0x8110: (1, "TXS", "imp", None)}
        self.assertTrue(nestrace._empties_stack(su, 0x8110))
        self.assertFalse(nestrace._empties_stack({**su, 0x810A: (3, "LDX", "abs", 0x2002)}, 0x8110))

    def test_mode_window_only_from_outside(self):
        from types import SimpleNamespace
        from translator import Translator
        P = SimpleNamespace(mem=SimpleNamespace(mmc1=False, mmc3=True), mode1=set(), mode1_unknown={0xE037})
        dyn = lambda cur, t: Translator.mapper_dynamic(SimpleNamespace(P=P, cur=cur), t)
        self.assertTrue(dyn(0xE000, 0xC270))      # fixed $E000 bank into the R6/fixed window
        self.assertFalse(dyn(0xC26E, 0xC270))     # inside the window: plain fall-through / jump
        P.mode1_unknown = set()
        self.assertFalse(dyn(0xE000, 0xC270))     # mode 0 only: static


if __name__ == "__main__":
    unittest.main()
