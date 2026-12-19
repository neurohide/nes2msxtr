"""The 6502 interpreter bank: opcode tables and the assembled bank."""
import os
import nestrace

RUNTIME = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runtime")

# Keep unofficial instructions out of speculative decoding. When a real
# jump reaches one, the interpreter can execute the original bytes.
INTERP_OPS = nestrace.OPS.copy()
INTERP_OPS.update({0x0B: ("ANC", "imm"), 0x2B: ("ANC", "imm"), 0x4B: ("ALR", "imm"),
                   0x6B: ("ARR", "imm"), 0xCB: ("AXS", "imm"), 0xBB: ("LAS", "aby"),
                   0x8B: ("XAA", "imm"), 0xAB: ("LXA", "imm"), 0x9B: ("TAS", "aby"),
                   0x9E: ("SHX", "aby"), 0x9F: ("AHX", "aby")})
for _base, _mn in ((0x00, "SLO"), (0x20, "RLA"), (0x40, "SRE"), (0x60, "RRA"),
                   (0xC0, "DCP"), (0xE0, "ISC")):
    for _off, _mode in zip((3, 7, 15, 19, 23, 27, 31), ("izx", "zp", "abs", "izy", "zpx", "aby", "abx")):
        INTERP_OPS[_base + _off] = (_mn, _mode)
for _op, _mode in zip((0xA3, 0xA7, 0xAF, 0xB3, 0xB7, 0xBF), ("izx", "zp", "abs", "izy", "zpy", "aby")):
    INTERP_OPS[_op] = ("LAX", _mode)
for _op, _mode in zip((0x83, 0x87, 0x8F, 0x97), ("izx", "zp", "abs", "zpy")):
    INTERP_OPS[_op] = ("SAX", _mode)


# Z80 opcode and trailing flag-result update, indexed by NES opcode.
# The runtime inserts the operand for immediate and zero-page forms.
JIT_OPS = {
    # LD HL,NES_RAM+zp then LD r,(HL) or LD (HL),r.
    0xa6: (0x21, 0x4e), 0xa4: (0x21, 0x5e),  # LDX/LDY zp
    0x86: (0x21, 0x71), 0x84: (0x21, 0x73),  # STX/STY zp
    0xa9: (0x3e, 0x57), 0xa2: (0x0e, 0x51), 0xa0: (0x1e, 0x53),  # LDA/LDX/LDY #
    0xa5: (0x3a, 0x57), 0x85: (0x32, 0x00),                       # LDA/STA zp
    0xe8: (0x0c, 0x51), 0xca: (0x0d, 0x51),                       # INX/DEX
    0xc8: (0x1c, 0x53), 0x88: (0x1d, 0x53),                       # INY/DEY
    0xaa: (0x4f, 0x57), 0xa8: (0x5f, 0x57),                       # TAX/TAY
    0x8a: (0x79, 0x57), 0x98: (0x7b, 0x57),                       # TXA/TYA
}


def interp_bank(T, jit=False):
    """Source of the interpreter bank (runtime/interp.asm): preamble, opcode table, stubs,
    and the dispatchers its JSR must enter as translated code does (see x_jsr)."""
    tab, stubs = [], []
    for op in range(256):
        m = INTERP_OPS.get(op)
        if m is None:
            tab.append("x_bad")
            continue
        mn, mode = m
        x = mn.lower()
        if mode in ("imp", "rel") or mn in ("JMP", "JSR"):
            tab.append("x_jmpi" if mode == "ind" else f"x_{x}")
        elif mode == "acc":
            tab.append(f"x_{x}_a")
        else:
            tab.append(f"s_{op:02x}")
            stubs += [f"s_{op:02x}:", f"        call am_{mode}",
                      f"        jp {'x_' + x if mn != 'NOP' else 'x_nop_m'}"]
    t = ["        dw " + ", ".join(tab[i:i + 8]) for i in range(0, 256, 8)]
    src = open(os.path.join(RUNTIME, "interp.asm")).read()
    pre = ["        org $0000", "        jp crash", "        defs $0038 - $, 0",
           "        jp isr", "        defs $0100 - $, 0"]
    P = T.P
    eng = sorted({e & 0xFFFF for e in P.engines | P.inline})
    sites = sorted({a & 0xFFFF for a, d in P.code.items() if d[1] == "JSR"
                    and P.mem.at(a, d[3]) in P.engines and T.multi and not T.faithful
                    and T.pushed_before(a) >= 2})
    words = lambda name, ws: [f"{name}:", f"        dw {len(ws)}"] + \
        [f"        dw {', '.join(f'${w:04X}' for w in ws[i:i + 8])}" for i in range(0, len(ws), 8)]
    body = src.replace(";@TABLE@", "\n".join(t + stubs + words("eng_tab", eng) + words("site_tab", sites)))
    if jit:
        ops = "\n".join("        db %d,%d" % JIT_OPS.get(i, (0, 0)) for i in range(256))
        cache = "\n".join(
            "        db $C3\n        dw il\n        defs 4,0\n        db 0\n        defs 24,0"
            for _ in range(128))
        with open(os.path.join(RUNTIME, "jit.asm")) as source:
            body += "\n" + source.read().replace(";@JIT_OPS@", ops).replace(";@JIT_CACHE@", cache)
    return "\n".join(pre) + "\n" + body + "\n        defs $8000 - $, $ff\n"
