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


if __name__ == "__main__":
    unittest.main()
