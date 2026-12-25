#!/usr/bin/env python3
"""Compare NES RAM from the MSX run with the reference 6502 run.

usage: compare.py ref_ram.bin msx_ram.bin [ref_chr.bin v9990_vram.bin]
With CHR (from ref6502.py) and a V9990 VRAM dump, the background patterns
are compared too: CHR RAM tiles as the runtime rebuilt them. For boards that
switch CHR ROM, the tiles that the cells of the first nametable show; this
reads game.lbl and mapper_ram.bin next to the VRAM dump.
The stack page ($0100-$01FF) is skipped. NMI frames hold the interrupted
PC, which translated code doesn't know. Unless the game uses TSX, JSR return
addresses live only on the Z80 stack.
"""
import os
import re
import sys

ref = open(sys.argv[1], "rb").read()
msx = open(sys.argv[2], "rb").read()
diffs = [a for a in range(0x800) if ref[a] != msx[a] and not 0x100 <= a < 0x200]
for a in diffs[:32]:
    print(f"  ${a:04X}: ref {ref[a]:02X}  msx {msx[a]:02X}")
print(f"{len(diffs)} differing bytes" if diffs else "RAM matches the reference")
bad = 0
if len(sys.argv) > 4:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from graphics import bg_vram
    want = bg_vram(open(sys.argv[3], "rb").read())
    vram = open(sys.argv[4], "rb").read()
    out = os.path.dirname(sys.argv[4])
    lbl = dict(re.findall(r"^(\w+):\s*equ \$([0-9a-fA-F]+)", open(out + "/game.lbl").read(), re.M))
    if "zone_first" in lbl:     # CHR ROM switched: patterns are where the map says (vid.asm)
        ram = open(out + "/mapper_ram.bin", "rb").read()
        page3 = next(ram[i:i + 0x4000] for i in range(0, len(ram), 0x4000) if ram[i:i + 0x800] == msx)
        nt, table = page3[0x800:0xC00], page3[int(lbl["ppu_ctrl"], 16) & 0x3FFF] >> 4 & 1
        at = lambda v, p: b"".join(v[p // 32 * 1024 + p % 32 * 4 + y * 128:][:4] for y in range(8))
        for c in range(2 * 32, 29 * 32):    # the rows on the screen; the others have no tiles
            e = 0x7C000 + c // 32 * 128 + c % 32 * 2
            p = vram[e] | (vram[e + 1] & 0x1F) << 8
            bad += at(vram, p) != at(want, table * 1024 + (p & 0x300) + nt[c])
        print(f"background: {bad} wrong cells" if bad else "background cells match the CHR")
    else:
        bad = sum(1 for i in range(0x10000) if want[i] != vram[i])
        print(f"background patterns: {bad} differing VRAM bytes" if bad else "background patterns match the CHR")
sys.exit(1 if diffs or bad else 0)
