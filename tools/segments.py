"""Mapper RAM layout: code banks, PRG, sprites, lookup tables, and the computed-jump lookup."""
from types import SimpleNamespace
from translator import SEG_BASE
import nestrace
import sys


def plan_segments(c, P, bank_of, banks, interp, pad_kb):
    """Mapper RAM layout: code banks, PRG, sprites, lookup tables, and the computed-jump lookup."""
    chr_rom, chr_rom_switched, full, prg_n, wram_banks = c.chr_rom, c.chr_rom_switched, c.full, c.prg_n, c.wram_banks
    # logical segments: code banks (2 each), then data
    segs = []
    nbk = len(banks) + interp         # the interpreter is the last bank
    for i in range(nbk): segs += [f"bank{i}:lo", f"bank{i}:hi"]
    def add(name): segs.append(name); return SEG_BASE + len(segs) - 1
    # PRG: one segment per 16K bank; DSEG_PRG1 is the one at $C000
    d_prg0 = add("prg0")
    for i in range(1, prg_n): add(f"prg{i}")
    d_prg1 = d_prg0 + (1 if full else prg_n - 1)
    # sprite source tiles; boards that switch CHR ROM read them from the cartridge
    d_spr0 = 0 if chr_rom_switched else add("spr0")
    if d_spr0: add("spr1")
    d_vid = add("vid") if chr_rom_switched else 0
    d_misc = add("misc")
    for i in range((pad_kb + 15) // 16): add("pad")     # testing: more RAM
    d_wram = 0
    for i in range((wram_banks + 1) // 2):
        k = add("wram")
        d_wram = d_wram or k
    # computed-jump lookup (runtime dyn_find): every address a computed
    # jump, a call or a fixed-bank jump into the switchable half can reach
    nmi, reset = P.vectors["NMI"], P.vectors["RESET"]
    dyn = {t for tg in P.tables.values() for t in tg} | {t for tg in P.dispatch.values() for t in tg} \
        | set(P.calls) | {nmi, reset} | P.extra | P.pushed | set(P.inline_cont.values())
    # where each JSR continues: an RTS reached through a runtime-discovered
    # target returns through the 6502 stack (rts_jump)
    dyn |= {P.inline_cont.get(a, nestrace.nxt(a, n)) for a, (n, m, _, arg) in P.code.items()
            if m == "JSR" and P.mem.at(a, arg) not in P.engines}
    for site, bk in P.xbank.items():
        dyn |= {P.mem.banked(P.code[site][3], b) for b in bk or ()}
    for targets in P.resume.values(): dyn.update(targets)
    dyn.update(P.ind_call.values())
    dyn.update(P.nmis)
    for targets in P.brk_services.values(): dyn.update(targets)
    dyn.add(P.vectors["IRQ"])
    dyn |= {nestrace.nxt(a, P.code[a][0]) for a in P.mmctrl | P.m1ctrl}
    # JMP / JSR / fall-through into a window another PRG mode remaps
    # (Translator.mapper_dynamic): dyn_find picks the code for the active mode
    win = lambda t: nestrace.mode_window(P, t & 0xFFFF)
    for a, (n, m, mode, arg) in P.code.items():
        dyn |= {t for t in [P.inline_cont.get(a, nestrace.nxt(a, n))] + ([nestrace.branch_target(a, arg)] if mode == "rel" else [])
                if nestrace.crosses(a, t)}      # into the other 8K slot: whatever bank is there
        if win(a): continue
        if m in ("JMP", "JSR") and mode == "abs" and win(arg): dyn.add(P.mem.at(a, arg))
        if win(nestrace.nxt(a, n)): dyn.add(P.inline_cont.get(a, nestrace.nxt(a, n)))
    for site, (_, op, _, _) in P.code.items():
        if op != "BRK": continue
        vector = P.mem.banked(0xFFFE, P.mem.bank(site)) if full else 0xFFFE
        dyn.add(P.mem.at(site, P.mem.rw(vector)))
        continuation = nestrace.nxt(site, 2)
        # A run of zero padding can decode as thousands of BRKs. The
        # interpreter can execute another BRK without a native entry.
        if not interp or P.code.get(continuation, (0, ""))[1] != "BRK":
            dyn.add(continuation)
    dyn |= nestrace.back_in(P)
    # An interpreted JSR to a routine that pops its stacked return (inline
    # data, dispatch tables) must interpret it too: a native call resumes
    # right after the JSR, in the data
    if interp: dyn -= P.inline | P.engines | set(P.inline_fixed) | set(P.inline_records)
    dyn = [t for t in dyn if t in bank_of]
    key = lambda a: (a & 0xFF, (a >> 8) & 0xFF, max(0, P.mem.bank(a)) if a & 0xFFFF >= 0x8000 else 0)
    dyn.sort(key=key)
    dyn_size = 2 * 257 + 5 * len(dyn)
    d_dyn, dyn_org = (d_misc, 0xA000) if dyn_size <= 0x2000 else (add("dyn"), 0x8000)
    # too big for one segment: two or four, by the top bits of the low byte
    for bits in range(3):
        dyn_parts = [[a for a in dyn if (a & 0xFF) >> (8 - bits) == i] for i in range(1 << bits)]
        if max(2 * 257 + 5 * len(p) for p in dyn_parts) <= 0x4000: break
    else: sys.exit(f"{len(dyn)} computed-jump targets: lookup table too large")
    for i in range(1, len(dyn_parts)): add(f"dyn{i + 1}")
    nsegs = len(segs)               # copied into mapper RAM at boot
    # Switched CHR ROM stays in the cartridge (ROM bank = segment - SEG_BASE + 1).
    chr_bank0 = 1 + nsegs
    for i in range(len(chr_rom) // 0x4000 if chr_rom_switched else 0): segs.append(f"chr{i}")
    vchr_bank0 = 1 + len(segs)      # ... and the same as V9990 patterns
    for i in range(len(chr_rom) // 0x2000 if chr_rom_switched else 0): segs.append(f"vchr{i}")
    bg_bank = 1 + len(segs)
    ram_k = (SEG_BASE + nsegs) * 16
    if SEG_BASE + nsegs > 255:
        sys.exit(f"needs {ram_k}K of mapper RAM; at most 4080K is supported")
    return SimpleNamespace(
        bg_bank=bg_bank,
        chr_bank0=chr_bank0,
        d_dyn=d_dyn,
        d_misc=d_misc,
        d_prg0=d_prg0,
        d_prg1=d_prg1,
        d_spr0=d_spr0,
        d_vid=d_vid,
        d_wram=d_wram,
        dyn=dyn,
        dyn_org=dyn_org,
        dyn_parts=dyn_parts,
        self_rts={a for a, tg in P.dispatch.items() if tg and a in tg and P.code[a][1] == "RTS"},
        key=key,
        nbk=nbk,
        nmi=nmi,
        nsegs=nsegs,
        ram_k=ram_k,
        reset=reset,
        segs=segs,
        splash_bank=bg_bank + (0 if chr_rom_switched else 4),
        vchr_bank0=vchr_bank0)
