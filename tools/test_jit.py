"""Exercise a cache hit and a bank change at the same UxROM PC."""
from pathlib import Path
import sys
import unittest

import nestrace


def cartridge():
    prg = bytearray(65536)
    def put(offset, code):
        data = bytes.fromhex(code)
        prg[offset:offset+len(data)] = data

    # Compute $8100 and enter it through a RAM pointer. Bank 0 runs
    # twice. The third visit must use bank 1 even though PC is unchanged.
    put(0xc000, "78 a2 ff 9a a2 00 86 10 a9 c1 49 40 85 11 38 6c 10 00")
    put(0xc100, "40")
    put(0xff00, "ff")
    put(0xfffa, "00 c1 00 c0 00 c1")
    put(0x0100, "e8 a9 42 85 20 8a 85 21 e0 02 d0 03 4c 30 c0 6c 10 00")
    put(0xc030, "a9 01 8d 00 ff 6c 10 00")
    # Warm up, compile, then hit the same slot. The next loop exercises
    # both index registers and preserves carry across a cache hit.
    put(0x4100, "a5 20 85 22 a9 37 85 23 e8 86 24 90 04 a9 55 85 25 e0 05 d0 eb 4c 20 81")
    put(0x4120, "a6 20 a4 23 84 26 86 27 90 03 4c 20 81 00")
    return b"NES\x1a" + bytes([4, 0, 0x20]) + bytes(9) + prg


class JitTest(unittest.TestCase):
    def test_not_statically_translated(self):
        p = nestrace.trace(cartridge()[16:], "uxrom")
        self.assertNotIn(0x18100, p.code)
        self.assertNotIn(0x28100, p.code)


def verify(folder):
    ram = (folder / "msx_ram.bin").read_bytes()
    if ram[0x20:0x28] != bytes.fromhex("42 02 42 37 05 55 37 42"):
        raise AssertionError(f"JIT register, carry or bank mismatch: {ram[32:40].hex()}")
    # Tag, valid marker, LDA $20, STA $22. Check generated Z80 bytes in mapper RAM
    # so a silent interpreter-only execution cannot pass this test.
    if bytes.fromhex("81 00 01 00 01 3a 20 c0 57 32 22 c0 00") not in (folder / "mapper_ram.bin").read_bytes():
        raise AssertionError("Missing compiled bank 1 block")
    if bytes.fromhex("81 20 01 00 01 21 20 c0 4e 51 21 23 c0 5e 53 21 26 c0 73 fd 21 26 81") not in (folder / "mapper_ram.bin").read_bytes():
        raise AssertionError("Missing compiled index-register block")


if __name__ == "__main__":
    if sys.argv[1] == "write": Path(sys.argv[2]).write_bytes(cartridge())
    else: verify(Path(sys.argv[2]))
