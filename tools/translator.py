"""6502 to Z80 translation: the Translator class and its flag-liveness analysis."""
import os

import nestrace
from z80size import zsize

RAMB = 0xC000
SEG_BASE = 4                    # first mapper segment we use (0-3: system)
NZ_OPS = {"LDA", "LDX", "LDY", "ADC", "SBC", "AND", "ORA", "EOR", "CMP", "CPX", "CPY",
          "BIT", "INC", "DEC", "ASL", "LSR", "ROL", "ROR", "TAX", "TAY", "TXA", "TYA",
          "TSX", "INX", "INY", "DEX", "DEY", "PLA", "PLP"}
PPU_R = {2: "io_r_2002", 4: "io_r_2004", 7: "io_r_2007"}
PPU_W = {0: "io_w_2000", 1: "io_w_2001", 2: "io_nop", 3: "io_w_2003", 4: "io_w_2004",
         5: "io_w_2005", 6: "io_w_2006", 7: "io_w_2007"}

def lbl(a): return f"n_{a:04x}"     # banked addresses get 5 digits

def io_read_handler(a):
    if 0x2000 <= a < 0x4000: return PPU_R.get(a & 7, "io_r_open")
    return {0x4015: "io_r_4015", 0x4016: "io_r_4016", 0x4017: "io_r_open"}.get(a, "io_r_zero")

MMC3_W = ["mm_8000", "mm_8001", "mm_a000", None, "mm_c000", "mm_c001", "mm_e000", "mm_e001"]

def io_write_handler(a):
    if 0x2000 <= a < 0x4000: return PPU_W[a & 7]
    if a == 0x4014: return "io_w_4014"
    if a == 0x4016: return "io_w_4016"
    if 0x4000 <= a <= 0x4015: return f"apu_w_{a - 0x4000:02x}"
    return "io_nop"


NZ_READ = {"BEQ", "BNE", "BMI", "BPL", "PHP"}
NZ_WRITE = NZ_OPS
C_READ = {"ADC", "SBC", "ROL", "ROR", "BCC", "BCS", "PHP"}
C_WRITE = {"CLC", "SEC", "ADC", "SBC", "CMP", "CPX", "CPY", "ASL", "LSR", "ROL", "ROR", "PLP"}

def flag_liveness(P):
    """-> (nz_dead, c_dead): instructions whose N/Z or carry result no path
    reads before it is overwritten. Calls, returns, computed jumps and code
    with unknown successors count as reading both flags."""
    code = P.code
    succ, opaque = {}, set()
    for a, (n, m, mode, arg) in code.items():
        s = []
        if m in ("RTS", "RTI", "BRK") or (m == "JMP" and mode == "ind") or m == "JSR" or a in P.dispatch:
            opaque.add(a)
        if m == "JMP" and mode == "abs": s = [P.mem.at(a, arg)]
        elif mode == "rel":
            s = [nestrace.branch_target(a, arg)] + ([] if a in P.nofall else [nestrace.nxt(a, n)])
        elif m not in nestrace.ENDS_FLOW and not (m == "JSR" and P.mem.at(a, arg) in P.engines):
            s = [P.inline_cont.get(a, nestrace.nxt(a, n))]
        if a in P.resume or (P.mem.full and mode in ("izy", "izx") and m == "STA"):
            opaque.add(a)
        if any(t not in code for t in s): opaque.add(a)
        succ[a] = [t for t in s if t in code]

    def solve(reads, writes):
        live_in = {a: False for a in code}
        changed = True
        while changed:
            changed = False
            for a in sorted(code, reverse=True):
                m = code[a][1]
                out = any(live_in[t] for t in succ[a])
                v = a in opaque or m in reads or (out and m not in writes)
                if v != live_in[a]:
                    live_in[a] = v; changed = True
        return {a for a in code if code[a][1] in writes and a not in opaque
                and not any(live_in[t] for t in succ[a])}, live_in
    nz_dead, nz_live = solve(NZ_READ, NZ_WRITE)
    c_dead, _ = solve(C_READ, C_WRITE)
    return nz_dead, c_dead, nz_live, succ


class Translator:
    def __init__(self, P, multibank, wram=False, interp=True, force_faithful=False):
        self.interp = interp
        self.P = P
        self.mem = P.mem
        self.multi = multibank
        self.wram = wram                # PRG RAM at $6000-$7FFF
        self.warn = list(P.warnings)
        self.recovered = set(P.data_paths)
        self.v_used = any(d[1] in ("BVC", "BVS") for d in P.code.values())
        self.engine_body = set()
        for e in P.engines | P.inline:
            a = e
            if e in P.engines and e in P.code and P.code[e][1:3] == ("JMP", "abs"):
                a = self.mem.at(e, P.code[e][3])
            while a in P.code:
                self.engine_body.add(a)
                n, m, mode, _ = P.code[a]
                if m == "JMP": break
                a = nestrace.nxt(a, n)
        # addresses with incoming control flow (flags are unknown there)
        self.entries = set(P.labels)
        # TSX reads the real stack: JSR/RTS then also keep 6502 return
        # addresses in the page-1 stack, not just on the Z80 stack. So does
        # a TXS inside a routine; the reset's LDX #$FF / TXS (depth 0) does
        # not (Blue Shadow stayed black in faithful mode)
        # MMC1 PRG modes 0-2, MMC3 PRG mode 1: the remapped code is untraced
        # and interpreted, its dispatchers read JSR frames (Goal!: JSR $88A1
        # in bank 0, Startropics 2: JSR $90ED)
        # A TXS in the NMI handler leaves the interrupted program or switches
        # stacks: the 6502 stack has to say where an RTS goes
        self.faithful = force_faithful or any(P.code[a][1] == "TXS" for a in P.nmi_body if a in P.code) or bool(P.inline_fixed or P.inline_records or getattr(P, "m1mode", None) or getattr(P, "mode1", None)) or any(
            d[1] == "TSX" or d[1] == "TXS" and P.depth.get(a, 0) != 0 for a, d in P.code.items())
        # An RTS behind a TXS or a learned entry finds its return only on the
        # 6502 stack (Monopoly, Ferrari, Widget), except one a JSR reaches too:
        # the entry was in the middle of a called routine (Monopoly $C804)
        if any(P.depth.get(a, 0) != 0 or a not in P.called_rts or a in P.txs_switch_rts for a in P.stack_switch_rts):
            self.faithful = True
        # Pulls from JSR frames require real bytes even without TSX.
        # So do ambiguous or unbalanced RTS sites.
        self.dynamic_returns = set()
        for a, (_, op, _, _) in P.code.items():
            depth = P.depth.get(a, 0)
            if op == "RTS" and not (a in P.nmi_body and depth <= -3) and (a in P.stack_conflicts or
                    (depth not in (0, 2) and (depth > 0 or depth % 2))):
                self.dynamic_returns.add(a)
            if op == "PLA" and depth <= 0 and a not in self.engine_body and a not in P.data_stack \
                    and a not in P.nmi_body and a not in P.shared_pulls \
                    and not (depth % 2 == 0 and P.code.get(a + 1, (0, ""))[1] == "PLA") \
                    and not (depth % 2 and P.code.get(a - 1, (0, ""))[1] == "PLA"):
                self.faithful = True
        # A join can reach the same pull with either a data byte or a
        # JSR byte on top. Both live in page 1 in faithful mode. Leave
        # paired frame drops alone: these also change the Z80 call stack.
        self.dynamic_pulls = set()
        for a in P.stack_conflicts:
            op = P.code[a][1]
            if op not in ("PLA", "PLP") or a in P.nmi_body or a in self.engine_body: continue
            if op == "PLA" and any(P.code.get(t, (0, ""))[1] == "PLA" for t in (a - 1, a + 1)):
                continue
            self.dynamic_pulls.add(a)
        if self.dynamic_returns or self.dynamic_pulls: self.faithful = True
        for a in self.dynamic_pulls:
            self.warn.remove(P.stack_conflicts[a])
            self.recovered.add(P.stack_conflicts[a] + " (pull via page 1)")
        for a in self.dynamic_returns:
            if a in P.stack_conflicts:
                self.warn.remove(P.stack_conflicts[a])
                self.recovered.add(P.stack_conflicts[a] + " (return via page 1)")
        self.recovered.update(m + " (loop pushing on every pass)" for m in P.stack_loops.values())
        self.bit_zero = set()
        self.nz_dead, self.c_dead, self.nz_live, self.succ = flag_liveness(P)
        # an NMI handler that pulls its interrupt frame and the bytes below
        # it, then RTS, returns from the routine it interrupted (a wait
        # loop): that RTS becomes nmi_rts and self-loops spin_wait
        self.unwind = set() if self.faithful else {a for a in P.nmi_body if P.code[a][1] == "RTS" and P.depth.get(a, 0) <= -3}
        self.polls, self.poll_exits = self.idle_loops()
        self.vbl_polls, e = self.vblank_loops() if self.faithful else (set(), set())
        self.poll_exits |= e - self.polls
        self.load_checks = {b for a in P.code if (b := self.load_check(a))} if self.faithful else set()
        self.irq_waits = {w for a, c in P.code.items() if c[1] == "CLI" and (w := self.cli_wait(a))} if self.faithful and P.mem.mmc3 else set()

    def timed_delays(self):
        """The delay routines to leave to the interpreter: see _timed_bands."""
        P = self.P
        return {b for a, c in P.code.items() if c[3] == 0x2002 and c[1] in ("LDA", "BIT") and a not in P.nmi_body
                for b in self._timed_bands(a)} if self.faithful and not P.mem.mmc3 else set()

    def _timed_bands(self, a):
        """a: the wait for sprite 0 above a picture in more than two parts, which moves
        by $2006 again after a call of a delay routine (Knight Rider $D875). The
        runtime shows two, and the last address would take the place of the first.
        -> the code of those delay routines: the interpreter takes longer over them, so
        the NMI comes before the last part and shows the first two. Not of one that is
        called elsewhere too: the game would be slower there (Indy Heat $FEE0)."""
        code, self.cur = self.P.code, a
        if self.io_rd(0x2002) != "io_r_2002_s0hit": return set()
        def delays(t):          # nested register loops
            loops, seen = 0, set()
            for _ in range(10):
                n, m, mode, arg = code.get(t, (0, None, None, None))
                if m == "RTS": return seen | {t} if loops > 1 else set()
                if mode == "rel": loops += nestrace.branch_target(t, arg) <= t
                elif m not in ("LDX", "LDY", "DEX", "DEY", "INX", "INY", "NOP"): return set()
                seen.add(t)
                t += n
            return set()
        x = a
        while x in code and code[x][1] != "RTS" and x < a + 24: x += code[x][0]
        starts = [a + code[a][0]]
        if code.get(x, (0, None))[1] == "RTS":      # a routine that only waits
            starts += [y + 3 for y, d in code.items() if d[1:3] == ("JSR", "abs") and 0 <= a - (self.mem.at(y, d[3]) or 0) < 16]
        found = set()
        for x in starts:
            moved, wait, here = False, set(), set()
            for _ in range(120):
                n, m, mode, arg = code.get(x, (0, None, None, None))
                if m in (None, "RTS", "RTI") or mode == "ind": break
                t = self.mem.at(x, arg) if m in ("JMP", "JSR") else None
                if m == "JSR": here.add(x)
                if m == "JSR" and moved and {y for y, d in code.items() if d[1] in ("JSR", "JMP") and d[2] == "abs"
                                             and self.mem.at(y, d[3]) == t} <= here: wait = wait | delays(t)
                if m == "STA" and arg == 0x2006:
                    if wait: found |= wait; break
                    moved = True
                if m == "JMP" and (t or 0) <= x: break
                x = t if m == "JMP" else self.P.inline_cont.get(x, x + n)
        return found

    POLL_OPS = {"LDA", "LDX", "LDY", "CMP", "CPX", "CPY", "BIT", "AND"}

    def idle_loops(self):
        """Heads of the main loop's waits for the NMI: a backward branch over
        at most 4 instructions that only read RAM, like LDA frame / CMP #2 /
        BCC back. Translated code calls idle_poll there
        and idle_end where the loop falls through (see io_w_4014). In an MMC3
        game a routine of the NMI handler may count the reads and leave at a
        change: it waits for the line IRQ (Gauntlet 2 $FFEF: CMP $8A / BNE out
        / DEY / BNE; self.counted). -> (heads, exits)"""
        code, heads, exits = self.P.code, set(), set()
        self.counted = set()
        for a, (n, m, mode, arg) in code.items():
            if mode != "rel" or a in self.P.nmi_body and not self.faithful: continue
            t = nestrace.branch_target(a, arg)
            if t is None or t > a or t not in code: continue
            b, k, ok = t, 0, True
            counted = self.faithful and self.P.mem.mmc3 and code[t][1] in self.POLL_OPS and code[t][2] == "zp"
            while b != a and ok:
                bn, bm, bmode, barg = code.get(b, (0, None, None, None))
                ok = bm in self.POLL_OPS and (bmode in ("imm", "zp") or (bmode == "abs" and barg < 0x800)) \
                    or counted and (bm in ("DEX", "DEY") and code[t][1] != "CP" + bm[2] or bm in ("BNE", "BEQ") and (nestrace.branch_target(b, barg) or 0) > a)
                k += 1; b = nestrace.nxt(b, bn)
                ok = ok and k <= 4 and b in code
            inner = [x for x in range(t, a) if x in code]
            leaves = {nestrace.branch_target(x, code[x][3]) for x in inner if code[x][2] == "rel"}
            if any(code[x][1] in ("DEX", "DEY") for x in inner) and not leaves: ok = False    # a delay
            if ok and t != a:
                heads.add(t)
                if leaves:
                    self.counted.add(t); exits |= leaves & code.keys()
                if a not in self.P.nofall: exits.add(nestrace.nxt(a, n))
        return heads, exits - heads

    def vblank_loops(self):
        """LDA $2002 / BPL back: with the NMI on, the NMI comes there, and only
        then the loop sees the flag (Greg Norman's Golf Power $DB66: its
        handler turns the NMI off for a load). -> (heads, exits)"""
        code, heads, exits = self.P.code, set(), set()
        for a, (n, m, mode, arg) in code.items():
            if m not in ("LDA", "LDX", "LDY", "BIT") or (mode, arg) != ("abs", 0x2002): continue
            b = nestrace.nxt(a, n)
            bn, bm, _, barg = code.get(b, (0, None, None, None))
            if bm != "BPL" or nestrace.branch_target(b, barg) != a: continue
            heads.add(a)
            if b not in self.P.nofall: exits.add(nestrace.nxt(b, bn))
        return heads, exits - heads

    def load_check(self, a):
        """a: LDA $2002 / BPL t / ... JSR ... / t: ... STA $2007 ... / JMP a: a
        load that sees to the sound when a vblank passes. Here the load takes
        frames where the NES needs less than one, and the sound driver's bank
        switch loses the bank the load goes back to (Bigfoot $EFAB). The
        branch is always taken there. -> its address, or None"""
        code = self.P.code
        n, m, mode, arg = code[a]
        if m not in ("LDA", "BIT") or (mode, arg) != ("abs", 0x2002): return None
        b = nestrace.nxt(a, n)
        bm, barg = code.get(b, (0, None, None, None))[1::2]
        t = nestrace.branch_target(b, barg) if bm == "BPL" else None
        if t is None or t <= b: return None
        at, ops = b, []
        for _ in range(40):
            n, m, mode, arg = code.get(at, (0, None, None, None))
            if m is None or m in ("RTS", "RTI"):
                n = 1           # the way out, in the middle of the loop
            elif m == "JMP" and mode == "abs":
                calls = any(o[1] == "JSR" for o in ops if o[0] < t)
                writes = [o[0] for o in ops if o[1] in ("STA", "STX", "STY") and o[2:] == ("abs", 0x2007)]
                if self.mem.at(at, arg) == a: return b if calls and writes and min(writes) >= t else None
            ops.append((at, m, mode, arg))
            at = nestrace.nxt(at, n)
        return None

    def cli_wait(self, a):
        """The delay loop of a full LDX/LDY #$FF after a CLI: in a scanline IRQ
        handler, the wait for the next IRQ (Jungle Book $E0EF)."""
        for _ in range(200):
            n, m, _, _ = self.P.code.get(a, (0, "RTS", None, None))
            if m in nestrace.ENDS_FLOW: return None
            a = nestrace.nxt(a, n)
            n, m, mode, arg = self.P.code.get(a, (0, "RTS", None, None))
            if m in ("LDX", "LDY") and (mode, arg) == ("imm", 0xFF):
                d = nestrace.nxt(a, n)
                b = nestrace.nxt(d, 1)
                bm, barg = self.P.code.get(b, (0, None, None, None))[1::2]
                if self.P.code.get(d, (0, None))[1] == "DE" + m[2] and bm == "BNE" and nestrace.branch_target(b, barg) == d: return a
        return None

    # -- operand addressing -------------------------------------------------
    def addr(self, mode, arg):
        """-> (lines, kind, value). kinds: imm, ram_abs (MSX addr),
        ram_hl, rom_hl, wram_hl, io (NES addr), gen_hl (HL = NES address)."""
        X = ["ex af,af'"]
        if mode == "imm": return [], "imm", arg
        if mode == "zp": return [], "ram_abs", RAMB + arg
        if mode in ("zpx", "zpy"):
            r = "c" if mode == "zpx" else "e"
            return X + [f"ld a,{r}", f"add a,{arg}", "ld l,a", f"ld h,{RAMB >> 8}"] + X, "ram_hl", None
        if mode == "abs":
            if arg < 0x2000: return [], "ram_abs", RAMB + (arg & 0x7FF)
            if arg < 0x4020: return [], "io", arg
            if arg >= 0x8000: return [f"ld hl,{arg}"], "rom_hl", arg
            if arg >= 0x6000 and self.wram: return [f"ld hl,{arg}"], "wram_hl", arg
            if arg >= 0x4100:
                # NINA-03/06 has write-only bank registers at odd $41xx-$5Fxx
                # pages. Other expansion-space accesses are open bus here.
                if not self.nina_register(arg):
                    self.recovered.add(f"access to ${arg:04X} (open bus: no device on this board)")
            else:
                self.warn.append(f"access to ${arg:04X} (no device there)")
            return [f"ld hl,{arg}"], "gen_hl", arg
        if mode in ("abx", "aby"):
            base = arg
            wrap = []
            if base < 0x2000 and (base & 0x7FF) + 0xFF < 0x800:
                b, kind = RAMB + (base & 0x7FF), "ram_hl"
            elif base < 0x2000:         # may cross into a RAM mirror: wrap at 2K
                b, kind = RAMB + (base & 0x7FF), "ram_hl"
                wrap = ["and $C7", "ld h,a"]   # A = H after the add
            elif base >= 0x8000 and base + 0xFF <= 0xFFFF:
                b, kind = base, "rom_hl"
            elif self.wram and base >= 0x6000 and base + 0xFF < 0x8000:
                b, kind = base, "wram_hl"
            else:
                b, kind = base, "gen_hl"
            if b & 0xFF == 0 and not wrap and kind != "gen_hl":
                # page-aligned table: the index is the low byte, no add needed
                return [f"ld l,{'c' if mode == 'abx' else 'e'}", f"ld h,{b >> 8}"], kind, None
            if mode == "abx":
                if wrap: return X + [f"ld hl,{b}", "add hl,bc", "ld a,h"] + wrap + X, kind, None
                return X + [f"ld hl,{b}", "add hl,bc"] + X, kind, None
            return X + ["ld a,e", f"add a,{b & 0xFF}", "ld l,a", f"adc a,{b >> 8}", "sub l", "ld h,a"] + wrap + X, kind, None
        if mode == "izx":
            return X + ["ld a,c", f"add a,{arg}", "ld l,a", f"ld h,{RAMB >> 8}",
                        "ld a,(hl)", "inc l", "ld h,(hl)", "ld l,a"] + X, "gen_hl", None
        if mode == "izy":
            if arg == 0xFF:
                ptr = ["ld a,($c0ff)", "ld l,a", "ld a,($c000)", "ld h,a"]
            else:
                ptr = [f"ld hl,({RAMB + arg})"]
            return X + ptr + ["ld a,e", "add a,l", "ld l,a", "adc a,h", "sub l", "ld h,a"] + X, "gen_hl", None
        raise ValueError(mode)

    def nina_register(self, arg):
        return self.mem.kind == "nina" and 0x4000 <= arg < 0x6000 and arg & 0x0100

    def read(self, mode, arg):
        """-> (lines, src operand string usable as Z80 r/(hl)/n)."""
        lines, kind, v = self.addr(mode, arg)
        if kind == "imm": return lines, str(v)
        if kind == "ram_abs": return [f"ld hl,{v}"], "(hl)"
        if kind == "ram_hl": return lines, "(hl)"
        if kind == "rom_hl":
            if mode == "abs":
                # a ROM address is a constant, unless it is in the
                # switchable half and this is fixed-bank code, or another
                # PRG mode can switch it (Startropics $E5CD: CMP $C000)
                v = self.mem.at(self.cur, arg)
                if v is not None and not self.mapper_dynamic(arg): return [], str(self.mem.rd(v))
                return lines + ["call rom_rd"], "l"
            if arg & 0xC000 == (arg + 0xFF) & 0xC000 and not (self.mem.mmc3 and (arg < 0xC000 or self.mapper_dynamic(arg))):
                # table within one 16K half: window address known now
                # (rom_rd0 reads the bank mapped in the switchable half)
                half = 1 if arg & 0x4000 else 0
                wb = (arg & 0x3FFF) | 0x8000
                return self.addr(mode, wb)[0] + [f"call rom_rd{half}"], "l"
            return lines + ["call rom_rd"], "l"
        if kind == "io": return [f"call {self.io_rd(v)}"], "l"
        if self.nina_register(arg):
            self.recovered.add(f"read from NINA mapper register ${arg:04X} (open bus)")
            return lines + ["call mem_rd"], "l"
        if kind == "wram_hl": return lines + ["call wram_rd"], "l"
        return lines + ["call mem_rd"], "l"

    def io_rd(self, v):
        """Read handler for I/O address v at the current instruction.

        There is no raster timing, so a sprite-0 polling loop on $2002
        (LDA/AND #$40/BNE|BEQ self, BIT/BVS|BVC self, LDA/ASL...) gets a handler
        that ends it: waiting for the flag to clear sees it clear, waiting
        for the hit sees the hit.
        """
        h = io_read_handler(v)
        if h != "io_r_2002": return h
        code, a = self.P.code, self.cur
        n, m, _, _ = code[a]
        b = a + n
        # AND #$C0: the hit or vblank (Shadowgate)
        if m == "LDA" and code.get(b, (0, None, None, None))[1:] in (("AND", "imm", 0x40), ("AND", "imm", 0xC0)):
            b += 2
            clr, hit = "BNE", "BEQ"
        elif m == "LDA" and code.get(b, (0, None))[1] == "ASL" and code[b][0] == 1:
            b += 1                  # bit 6 -> N (Blades of Steel)
            clr, hit = "BMI", "BPL"
            if code.get(b, (0, None, None))[1:3] == ("ASL", "acc"):
                b += 1              # bit 6 -> C (Heroes of the Lance)
                clr, hit = "BCS", "BCC"
        elif m == "BIT" and code.get(b, (0, None))[1] in ("BEQ", "BNE"):
            # LDA #$40 / BIT $2002 / BEQ back (Back to the Future $9886):
            # the handler looks at the mask in A
            h2 = self.s0_poll(a, b, "BNE", "BEQ")
            return h2.replace("_s0", "_a") if h2 else h
        elif m == "BIT":
            clr, hit = "BVS", "BVC"
        else:
            return h
        return self.s0_poll(a, b, clr, hit) or h

    def s0_poll(self, a, b, clr, hit):
        """Handler for the $2002 poll at a whose branch is at b, or None.

        The loop may carry a timeout counter (LDX #0 / INX / BEQ out / poll /
        BNE back, Castlevania): the branch goes back to a spot reached only
        through counter steps, branches and other polls. A forward branch out
        of such a loop (BNE out on the hit) is accepted when the next
        instruction is a poll that loops back, or when counter steps and a
        branch back to this poll follow.
        """
        code = self.P.code
        if b not in code: return None
        _, m2, mode2, arg2 = code[b]
        if mode2 != "rel": return None
        t = nestrace.branch_target(b, arg2)
        h = {clr: "io_r_2002_s0clr", hit: "io_r_2002_s0hit"}
        if t <= a:
            x = t
            while x < a:
                if x not in code: return None
                n, m, mode, arg = code[x]
                if not (m in ("INX", "INY", "DEX", "DEY", "NOP", "AND", "BIT") or mode == "rel"
                        or (m == "LDA" and mode == "abs" and arg == 0x2002)
                        # LDA flag / BEQ out: the wait can be called off (Fantasy Zone $D1F4)
                        or (m == "LDA" and mode in ("zp", "abs") and arg < 0x2000
                            and code.get(x + n, (0, 0, None))[2] == "rel")): return None
                x += n
            return h.get(m2) if x == a else None
        nxt = b + 2
        # BIT $2002 / BNE out / DEX / BNE back / DEY / BNE back: the loop goes
        # on after its way out (Challenge of the Dragon $8394)
        x = nxt
        while x < t and x in code:
            n, m, mode, arg = code[x]
            if mode == "rel" and nestrace.branch_target(x, arg) == a:
                return {clr: h[hit], hit: h[clr]}.get(m2)
            if m not in ("INX", "INY", "DEX", "DEY", "NOP"): break
            x += n
        n, m, mode, arg = code.get(nxt, (0, None, None, None))
        if m == "LDA" and mode == "abs" and arg == 0x2002 and m2 == clr \
                and code.get(nxt + 3, (0, None, None, None))[1:] == ("AND", "imm", 0x40):
            return self.s0_poll(nxt, nxt + 5, clr, hit) == h[hit] and h[hit] or None
        return None

    def jump(self, t):
        """JMP to NES address t from the current instruction"""
        v = self.mem.at(self.cur, t)
        # a jump to itself waits for the NMI, also inside a handler that never
        # returns (RC Pro-Am $A028, Hollywood Squares $D576)
        if v == self.cur and (self.unwind or self.faithful): return [f"ld hl,{t}", "jp spin_wait"]
        if t < 0x2000 and (t & 0x7FF) in self.P.ramcode: return [("JP", self.P.ramcode[t & 0x7FF])]
        if t < 0x2000:                                                     # code built in RAM
            # ram_jump hands what it cannot run to dyn_call, a frame per JMP:
            # chained JMP $04AA (JMP ($04AB) built at $CA0E, A Boy and His Blob) leak
            return [f"ld hl,{t & 0x7FF}", "jp dyn_jump" if self.interp or self.faithful else "jp ram_jump"]
        if self.mapper_dynamic(t): return [f"ld hl,{t}", "jp dyn_jump"]
        if t < 0x8000 and v not in self.P.code:
            return [f"ld hl,{t}", "jp dyn_jump"]                          # RAM or I/O code
        if v is not None: return [("JP", v)]
        return [f"ld hl,{t}", "jp dyn_jump"]     # into the bank mapped now

    def mapper_dynamic(self, t):
        """Whether control passing from the current instruction to t must look up
        the active PRG mode: t is in a window another mode remaps and the code is
        outside it. Inside, a mode change re-enters after the mapper write
        (P.mmctrl / P.m1ctrl); a lookup per instruction sent the whole window to
        the interpreter (Jackie Chan, Mission Impossible)."""
        return nestrace.mode_window(self.P, t) and not nestrace.mode_window(self.P, self.cur & 0xFFFF)

    # page-1 6502 stack, S in (s6_ptr). Pushes move S first so an NMI
    # arriving mid-sequence never lands on a live byte.
    @staticmethod
    def push_bytes(vals):
        """vals: Z80 operands, pushed in order (first = deepest)."""
        L = ["ld hl,(s6_ptr)"] + ["dec l"] * len(vals) + ["ld (s6_ptr),hl"]
        for v in reversed(vals): L += ["inc l", f"ld (hl),{v}"]
        return L

    def eng_marked(self):
        """Some dispatcher call is preceded by PHA/PHA (see eng_s6)."""
        if not hasattr(self, "_eng_marked"):
            c = self.P.code
            self._eng_marked = any(
                d[1] == "JSR" and self.mem.at(a, d[3]) in self.P.engines and self.pushed_before(a) >= 2
                for a, d in c.items())
        return self._eng_marked

    def pushed_before(self, a):
        return nestrace.pushed_before(self.P.code, a)

    @staticmethod
    def pull_a(k=1):
        """Pull k bytes; A = the last one."""
        return ["ld hl,(s6_ptr)"] + ["inc l"] * k + ["ld a,(hl)", "ld (s6_ptr),hl", "ld d,a"]

    def vcap(self):
        if not self.v_used: return []
        return ["push af", "push af", "pop hl", "ld a,l", "and 4", "ld (vflag),a", "pop af"]

    def cmp_fuses(self, a):
        """CMP at a is followed by an N/Z branch (not a jump target) and no
        path after that branch reads N/Z."""
        n = self.P.code[a][0]
        b = a + n
        d = self.P.code.get(b)
        if d is None or d[1] not in ("BEQ", "BNE", "BMI", "BPL") or b in self.entries:
            return False
        if b not in self.succ or len(self.succ[b]) != (1 if b in self.P.nofall else 2):
            return False
        return not any(self.nz_live[t] for t in self.succ[b])

    # -- BIT: which of N / Z do later branches look at? ------------------------
    def bit_needs(self, a):
        need, zero = set(), set()
        # Walk both arms of each branch: a BPL at a BVC target still reads
        # the BIT result (Shadow Warriors $82FD BIT / BVC / JMP, BPL at target).
        work, seen = [(a + self.P.code[a][0], True, 0)], set()
        while work:
            a, local, k = work.pop()
            while k < 16 and a in self.P.code and a not in seen:
                seen.add(a)
                n, m, mode, arg = self.P.code[a]
                # A and the saved BIT operand in D survive these stores.
                if a in self.entries or (mode != "rel" and m not in ("STA", "STX", "STY")):
                    local = False
                if m in ("BMI", "BPL"): need.add("N")
                elif m in ("BEQ", "BNE"):
                    need.add("Z")
                    zero.add(a if local else None)
                if m in NZ_OPS or m in ("JMP", "JSR", "RTS", "RTI"): break
                if mode == "rel":
                    # the taken arm may be reached from elsewhere: no Z rebuild there
                    work.append((nestrace.branch_target(a, arg), False, k + 1))
                a += n; k += 1
        # BIT takes N from the operand and Z from A & operand. In a
        # straight branch chain A is intact, so keep the operand in D
        # and reconstruct Z at each BEQ/BNE without disturbing carry.
        if need == {"N", "Z"} and None not in zero:
            self.bit_zero.update(zero)
            return {"N"}
        return need

    def ret_lines(self, a, m, d):
        """RTS / RTI at a, reached at stack depth d"""
        if a in self.P.data_rts:
            # S points at data (_saved_stack): a jump to the address in there;
            # rts_sw took it for the way out of the NMI (Tiny Toon 2 $CDC8)
            return ["push af", "push de", "ld hl,(s6_ptr)", "inc l", "ld e,(hl)", "inc l", "ld d,(hl)",
                    "ld (s6_ptr),hl", "ex de,hl", "inc hl", "pop de", "pop af", "jp dyn_jump"]
        if a in self.unwind and d <= -3:
            return ["; leaves the routine the NMI interrupted", "jp nmi_rts"]
        if m == "RTS" and self.faithful: return ["jp rts_sw"]
        if m == "RTS" and d == 0 and self.P.depth.get(a) == 0 and self.repushes_own(a):
            # PLA/PLA dropped the return, PHA/PHA pushed a new one (Aussie
            # $C632 bytecode exit): jump there, as PHA/PHA/RTS
            d = 2
        if m == "RTS" and d == 2:
            # a table entry points at the RTS itself, a "do nothing" case
            # (Princess Tomato $8965 sound commands): arriving there through
            # the lookup (label _d) is a plain return at depth 0
            tail = [("LABEL",)] + self.ret_lines(a, m, 0) if a in (self.P.dispatch.get(a) or ()) else []
            # PHA/PHA/RTS: jump to the pushed address + 1
            if a not in self.P.dispatch:
                if self.interp:
                    self.recovered.add(f"${a:04X}: RTS dispatch resolved at run time")
                else:
                    self.warn.append(f"${a:04X}: RTS dispatch with unknown targets (interpreter disabled)")
            # rts_sw: a path that reaches this RTS without the two pushes (a
            # range check skipping the table) returns through its own frame
            if self.multi and self.eng_marked() and self.pushed_before(a) < 2:
                # the two bytes come from the caller (a dispatcher case); when
                # it was reached by a plain JSR instead, nothing was pushed
                return ["jp rts_eng"] + tail
            return ["jp rts_sw"] + tail
        if m == "RTS" and (d > 0 or d % 2):     # -2k: k return frames dropped
            self.warn.append(f"${a:04X}: RTS at stack depth {d} not supported")
        if m == "RTI": return ["jp rti_rt"]
        if m == "RTS" and (a in self.P.neg_rts or d < 0 and d % 2 == 0) and self.multi and self.eng_marked():
            # this RTS pops the pair a dispatcher's caller pushed (eng_mark):
            # the Z80 RET returns for it, rts_pop discards the bytes
            return ["jp rts_pop"]
        # NES2MSX_RTSTRACE=1: a debugger breakpoint on rts_trace sees every plain RTS
        return (["call rts_trace"] if os.environ.get("NES2MSX_RTSTRACE") else []) + ["ret"]

    def rc_key(self, a):
        """What rts_sw checks before it returns to the code after the JSR at
        a without a lookup: 0 nothing, $FF always look up, $FE MMC3 in PRG
        mode 0, else the bank its window must hold + 1."""
        c = self.P.inline_cont.get(a, nestrace.nxt(a, self.P.code[a][0]))
        if getattr(self.P, "m1mode", None): return 0xFF
        b = self.mem.bank(c)
        if b >= 0: return min(b + 1, 0xFF) if b < 0xFD else 0xFF
        return 0xFE if nestrace.mode_window(self.P, c & 0xFFFF) else 0

    def pulls_own(self, a):
        """True when straight-line code before the RTS at a went below
        depth 0 with a PLA. False when the negative depth came in by a jump
        (Alfred Chicken PLA/PLA/JMP $8006): plain RET works there."""
        if not hasattr(self, "prev_insn"):
            self.prev_insn = {k + c[0]: k for k, c in self.P.code.items()}
        b = self.prev_insn.get(a)
        while b is not None and self.P.code[b][1] not in nestrace.ENDS_FLOW:
            if self.P.depth.get(b, 0) >= 0:
                return self.P.code[b][1] == "PLA"
            b = self.prev_insn.get(b)
        return False

    def repushes_own(self, a):
        """True when straight-line code before the RTS at a went below depth
        0 with a PLA, then pushed back up (PLA/PLA ... PHA/PHA/RTS). False for
        a balanced PHA ... PLA (Blue Shadow $EA26)."""
        self.pulls_own(a)                       # builds prev_insn
        b = self.prev_insn.get(a)
        while b is not None and self.P.code[b][1] not in nestrace.ENDS_FLOW:
            if self.P.depth.get(b, 0) < 0:
                return self.pulls_own(b)
            b = self.prev_insn.get(b)
        return False

    def rts_depth(self, a):
        """Stack depth the RTS at a is translated for: 2 when it dispatches
        (PHA/PHA/RTS), even if a plain return also jumps to it."""
        return 2 if a in self.P.dispatch or a in self.P.shared_returns else self.P.depth.get(a, 0)

    def rts_edge(self, a, t):
        """A branch at a to the RTS at t reaching it at another stack depth
        than the one t is translated for (one RTS shared by a return and a
        PHA/PHA/RTS dispatch): its own return code, else None."""
        d = self.P.depth.get(a)
        if d is None or self.P.code.get(t, (0, ""))[1] != "RTS" or t in self.P.shared_returns \
                or self.rts_depth(t) == d:
            return None
        return self.ret_lines(t, "RTS", d)

    # -- one instruction ---------------------------------------------------------
    def insn(self, a):
        """-> (list of lines / pseudo-ops, falls_through)"""
        n, m, mode, arg = self.P.code[a]
        self.cur = a
        L = []
        zs = self.zs
        self.zs = False
        def nz(r="a"):
            if a not in self.nz_dead: L.append(f"ld d,{r}")

        if m in ("LDA", "LDX", "LDY"):
            dst = {"LDA": "a", "LDX": "c", "LDY": "e"}[m]
            lines, kind, v = self.addr(mode, arg)
            if kind == "ram_abs" and dst == "a":
                L += [f"ld a,({v})"]
            else:
                lines, src = self.read(mode, arg)
                L += lines + [f"ld {dst},{src}"]
            nz(dst)
        elif m == "ADC":
            lines, src = self.read(mode, arg)
            L += lines + [f"adc a,{src}"] + self.vcap(); nz(); self.zs = not self.v_used
        elif m == "SBC":
            lines, src = self.read(mode, arg)
            L += lines + ["ccf", f"sbc a,{src}", "ccf"] + self.vcap(); nz(); self.zs = not self.v_used
        elif m in ("AND", "ORA", "EOR"):
            op = {"AND": "and", "ORA": "or", "EOR": "xor"}[m]
            lines, src = self.read(mode, arg)
            if a in self.c_dead:        # carry not read afterwards: no need to keep it
                L += lines + [f"{op} {src}"]; nz()
            else:
                L += lines + ["push af", f"{op} {src}", "ld d,a", "pop af", "ld a,d"]
        elif m in ("CMP", "CPX", "CPY") and self.cmp_fuses(a):
            # only the next branch looks at the result: Z80 flags are enough
            lines, src = self.read(mode, arg)
            if m == "CMP": L += lines + [f"cp {src}"]
            else: L += lines + ["ld d,a", f"ld a,{'c' if m == 'CPX' else 'e'}", f"cp {src}", "ld a,d"]
            if a not in self.c_dead: L.append("ccf")
            self.zs = True
        elif m in ("CMP", "CPX", "CPY"):
            lines, src = self.read(mode, arg)
            reg = {"CMP": None, "CPX": "c", "CPY": "e"}[m]
            L += lines + ["ld d,a"] + ([f"ld a,{reg}"] if reg else []) + \
                 [f"sub {src}", "ccf", "ld l,a", "ld a,d", "ld d,l"]
            self.zs = True
        elif m == "BIT":
            lines, kind, v = self.addr(mode, arg)
            if kind == "ram_abs": L += [f"ld hl,{v}", "ld l,(hl)"]
            elif kind == "io": L += [f"call {self.io_rd(v)}"]
            elif kind == "rom_hl": L += lines + ["call rom_rd"]
            elif kind == "wram_hl": L += lines + ["call wram_rd"]
            else: L += lines + ["call mem_rd"]
            need = self.bit_needs(a)
            if need == {"N", "Z"}:
                self.warn.append(f"${a:04X}: BIT result used for both N and Z; only Z kept")
            inner = []
            if "N" in need and "Z" not in need: L.append("ld d,l")
            else: inner += ["and l", "ld d,a"]
            if self.v_used: inner += ["ld a,l", "and $40", "ld (vflag),a"]
            if inner: L += ["push af"] + inner + ["pop af"]
        elif m == "AHX":
            lines, _, _ = self.addr(mode, arg)
            L += lines + ["push af", "ld b,a", "ld a,c", "and b", "ld b,a",
                          "ld a,h", "inc a", "and b", "ld (wr_val),a", "pop af", "call mem_wr_v"]
        elif m == "SLO":
            lines, kind, v = self.addr(mode, arg)
            if kind == "ram_abs": lines = [f"ld hl,{v}"]
            L += lines + ["push hl", "call mem_rd", "sla l", "ld d,l",
                          "ld (wr_val),hl", "pop hl", "call mem_wr_v",
                          "push af", "or d", "ld l,a", "pop af", "ld a,l", "ld d,a"]
            self.zs = True
        elif m == "RRA":
            lines, kind, v = self.addr(mode, arg)
            if kind == "ram_abs": lines = [f"ld hl,{v}"]
            L += lines + ["push hl", "call mem_rd", "rr l", "ld d,l", "ld (wr_val),hl",
                          "pop hl", "call mem_wr_v", "adc a,d"] + self.vcap(); nz(); self.zs = not self.v_used
        elif m in ("STA", "STX", "STY", "SHY"):
            reg = {"STA": "a", "STX": "c", "STY": "e", "SHY": "e"}[m]
            lines, kind, v = self.addr(mode, arg)
            if m == "SHY":
                L += ["push af", "ld a,e", f"and {(arg >> 8) + 1 & 0xFF}",
                      "ld (wr_val),a", "pop af"] + lines + ["call mem_wr_v"]
                return L, True
            if kind == "ram_abs":
                L += [f"ld ({v}),a"] if reg == "a" else [f"ld hl,{v}", f"ld (hl),{reg}"]
            elif kind == "ram_hl": L += lines + [f"ld (hl),{reg}"]
            elif kind == "wram_hl": L += lines + [f"call wram_w{reg}"]
            elif kind == "io": L += [f"ld l,{reg}", f"call {io_write_handler(v)}"]
            elif kind == "rom_hl" and self.mem.mmc1:      # indexed: the base's register
                L += [f"ld h,{arg >> 8}", f"ld l,{reg}", "call m1_wr"]
            elif kind == "rom_hl" and self.mem.mmc3:
                if mode == "abs":
                    h = MMC3_W[(arg >> 12 & 6) | (arg & 1)]
                    L += [f"ld l,{reg}", f"call {h}"] if h else [f"; MMC3 ${arg:04X} ignored"]
                else:
                    L += (["ld (wr_val),a"] if reg == "a" else ["push af", f"ld a,{reg}", "ld (wr_val),a", "pop af"]) \
                         + lines + ["call mapper_wa"]
            elif kind == "rom_hl" and self.mem.d0rom:     # mapper 144: (value | 1) & ROM byte
                rb = self.mem.at(a, arg) if mode == "abs" else None
                rb = self.mem.rd(rb) if rb is not None and self.mem.inrom(rb) else 0xFF
                # shortcut: indexed stores use $FF as the ROM byte; Death Race only writes STA $8000
                L += ["push af", f"ld a,{reg}", "or 1", f"and {rb}", "ld l,a", "pop af", "call mapper_w"]
            elif kind == "rom_hl" and self.mem.kind == "firehawk" and arg < 0xC000:
                L += [f"ld l,{reg}", "call fh_mir"] if arg >> 12 == 9 else [f"; write to ROM ${arg:04X} ignored"]
            elif kind == "rom_hl" and self.mem.kind != "nrom": L += [f"ld l,{reg}", "call mapper_w"]
            elif kind == "rom_hl": L += [f"; write to ROM ${arg:04X} ignored"]
            elif reg == "a": L += lines + ["call mem_wr_a"]
            else:
                L += ["push af", f"ld a,{reg}", "ld (wr_val),a", "pop af"] + lines + ["call mem_wr_v"]
        elif m in ("INC", "DEC", "ASL", "LSR", "ROL", "ROR"):
            op = {"INC": "inc", "DEC": "dec", "ASL": "sla", "LSR": "srl", "ROL": "rl", "ROR": "rr"}[m]
            if mode == "acc":
                L += ["add a,a" if m == "ASL" else f"{op} a"]; nz()
            else:
                lines, kind, v = self.addr(mode, arg)
                if kind in ("ram_abs", "ram_hl"):
                    L += ([f"ld hl,{v}"] if kind == "ram_abs" else lines) + [f"{op} (hl)"]
                    if a not in self.nz_dead: L.append("ld d,(hl)")
                else:
                    if kind == "io": lines = [f"ld hl,{v}"]
                    # MMC1 takes the first of the two writes, the old value
                    # (INC $FFFF at reset clears its shift register)
                    st = ["ld (wr_val),hl"]
                    old, new = (st, []) if self.mem.mmc1 and kind == "rom_hl" else ([], st)
                    L += lines + ["push hl", "call mem_rd"] + old + [f"{op} l", "ld d,l"] + new + ["pop hl", "call mem_wr_v"]
            self.zs = True
        elif m in ("TAX", "TAY", "TXA", "TYA"):
            src, dst = {"TAX": ("a", "c"), "TAY": ("a", "e"), "TXA": ("c", "a"), "TYA": ("e", "a")}[m]
            L += [f"ld {dst},{src}"]; nz(dst)
        elif m in ("INX", "DEX", "INY", "DEY"):
            r = "c" if m[2] == "X" else "e"
            L += [f"{'inc' if m[0] == 'I' else 'dec'} {r}"]; nz(r); self.zs = True
        elif m == "TSX":
            L += ["ld hl,(s6_ptr)", "ld c,l"] + (["ld (tx_sv),hl"] if self.faithful else []); nz("c")   # see txs_rt
        elif m == "TXS":
            L += ["call txs_rt"] if self.faithful else ["ld hl,s6_ptr", "ld (hl),c"]
            if not self.faithful and self.P.depth.get(a, 0) != 0 and a not in self.P.txs_restore:
                # TSX / STX save / LDX #$FF / TXS (Tiger-Heli's NMI): the
                # handler puts S back before its RTI, so its frames stay
                saved = any(self.P.code.get(a - 2 - k, (0, ""))[1] == "STX" and
                            self.P.code.get(a - 3 - k, (0, ""))[1] == "TSX" for k in (2, 3))
                if self.P.code.get(a - 2) == (2, "LDX", "imm", 0xFF) and not saved:
                    # LDX #$FF / TXS reached from inside a routine (a task
                    # scheduler's loop): the 6502 stack is empty again, so drop
                    # the Z80 frames and the bank stack too
                    L += ["ld sp,STACK_TOP", "ld hl,BSTK_TOP", "ld (bstk),hl"]
        elif m == "CLC": L += ["scf", "ccf"]
        elif m == "SEC": L += ["scf"]
        elif m == "CLV": L += ["push af", "xor a", "ld (vflag),a", "pop af"]
        elif m in ("CLI", "SEI", "CLD", "SED"):
            L += ["ld hl,p_id", f"{'set' if m[:2] == 'SE' else 'res'} {2 if m[2] == 'I' else 3},(hl)"]
        elif m == "NOP": pass
        elif m == "PHA": L += self.push_bytes(["a"])
        elif m == "PHP": L += ["call php_rt"]
        elif m == "PLP": L += ["call plp_rt"]
        elif m == "PLA":
            d = self.P.depth.get(a, 0)
            if a not in self.engine_body and (d <= 0 or a in self.P.shared_pulls) \
                    and a not in self.P.nmi_body and a not in self.P.data_stack:
                nxt = nestrace.nxt(a, 1)
                # (not if a branch goes to the second one: Ren & Stimpy $8731)
                if self.P.code.get(nxt, (0, ""))[1] == "PLA" and d % 2 == 0 and nxt not in self.entries:
                    L += ["; PLA/PLA: drop the return frame"]
                    if self.faithful: L += self.pull_a(2)
                    else: L += ["call drop_frame" if self.multi else "pop hl"]
                    self.skip_next = True
                    return L, True
                if not self.faithful:
                    self.warn.append(f"${a:04X}: PLA pops a return address byte; not supported")
                else:
                    self.recovered.add(f"${a:04X}: PLA reads page 1")
            L += self.pull_a()
        elif mode == "rel":
            t = nestrace.branch_target(a, arg)
            if a in self.load_checks: return L + [("JP", t)], False
            if m in ("BVC", "BVS"):
                L += ["ld hl,vflag", "inc (hl)", "dec (hl)",
                      ("JPCC", "z" if m == "BVC" else "nz", t)]
            else:
                cc = {"BCC": "nc", "BCS": "c", "BEQ": "z", "BNE": "nz", "BMI": "m", "BPL": "p"}[m]
                if a in self.bit_zero:
                    L += ["push af", "and d", "ld h,a", "pop af", "inc h", "dec h"]
                elif cc not in ("c", "nc"):
                    if not zs: L += ["inc d", "dec d"]
                    self.zs = True
                elif zs:
                    self.zs = True
                edge = [f"ld hl,{t & 0xFFFF}", "jp dyn_jump"] if nestrace.crosses(a, t) else self.rts_edge(a, t)
                if edge:
                    inv = {"z": "nz", "nz": "z", "c": "nc", "nc": "c", "m": "p", "p": "m"}[cc]
                    L += [f"jp {inv},$+{3 + sum(zsize(x) for x in edge)}"] + edge
                else:
                    if t == a and (self.unwind or self.faithful): L += [f"ld hl,{a & 0xFFFF}", f"jp {cc},spin_wait"]
                    else: L.append(("JPCC", cc, t))
        elif m == "JMP":
            if mode == "abs":
                edge = self.rts_edge(a, self.mem.at(a, arg))
                L += edge if edge else self.jump(arg); return L, False
            if arg < 0x2000:
                p = RAMB + (arg & 0x7FF)
                if arg & 0xFF == 0xFF:
                    L += ["ex af,af'", f"ld a,({p})", "ld l,a", f"ld a,({p - 0xFF})", "ld h,a", "ex af,af'"]
                else:
                    L += [f"ld hl,({p})"]
            elif arg >= 0x8000 and self.mem.at(a, arg) is not None and not self.mapper_dynamic(arg):
                target = self.mem.jmp_word(self.mem.at(a, arg))
                if a not in self.P.ind_call: return self.jump(target), False
                L += [f"ld hl,{target}"]
            elif arg >= 0x8000 or (arg >= 0x6000 and self.wram):
                read = "call rom_rd" if arg >= 0x8000 else "call wram_rd"
                L += [f"ld hl,{nestrace.jmp_high(arg)}", read, "ld b,l",
                      f"ld hl,{arg}", read, "ld h,b", "ld b,0"]
            else:
                # Read low first: mapped registers may have side effects.
                L += [f"ld hl,{arg}", "call mem_rd", "ld b,l",
                      f"ld hl,{nestrace.jmp_high(arg)}", "call mem_rd", "ld h,l", "ld l,b", "ld b,0"]
                if arg >= 0x4018:
                    self.warn.append(f"${a:04X}: JMP (${arg:04X}) through unmapped I/O")
            if self.faithful: return L + ["jp dyn_jump"], False
            if a in self.P.ind_call:    # PHA/PHA/JMP (ptr): a call, its RTS pops the pushed bytes
                cont = self.P.ind_call[a]
                here = cont == nestrace.nxt(a, n)
                back = [] if here else [("JP", cont)]
                return L + ["call dyn_call", "ld hl,s6_ptr", "inc (hl)", "inc (hl)"] + back, here
            return L + ["jp dyn_jump"], False
        elif m == "JSR":
            ret = (a + 2) & 0xFFFF
            t = self.mem.at(a, arg)
            u = t
            for _ in range(4):      # JSR to a JMP stub of a dispatcher (Flying Warriors $F00E -> $F118)
                if u is None or u in self.P.engines or u in self.P.inline: break
                c = self.P.code.get(u)
                if c is None or c[1] != "JMP" or c[2] != "abs": break
                u = self.mem.at(u, c[3])
            if u is not None and (u in self.P.engines or u in self.P.inline): t = u
            if t is not None and (t in self.P.engines or t in self.P.inline):
                if self.multi and not self.faithful and self.pushed_before(a) >= 2:
                    # the caller pushed the case's return address (PHA/PHA, then
                    # JSR dispatcher): a case's PLA/PLA pops these bytes, not a
                    # Z80 frame. drop_frame compares s6_ptr with this mark.
                    L += ["call eng_mark"]
                L += self.push_bytes([ret >> 8, ret & 0xFF]) + [("JP", t)]
                return L, False
            if self.faithful:
                L += self.push_bytes([ret >> 8, ret & 0xFF])
                back = a not in self.P.nofall
                if back: L += [("RC",)]
                if arg < 0x2000 and (arg & 0x7FF) in self.P.ramcode: L += [("JP", self.P.ramcode[arg & 0x7FF])]
                elif arg < 0x2000: L += [f"ld hl,{arg & 0x7FF}", "jp dyn_jump"]
                elif t is None or self.mapper_dynamic(arg) or arg < 0x8000 and t not in self.P.code:
                    L += [f"ld hl,{arg}", "jp dyn_jump"]
                else: L += [("JP", t)]
                if back: L += [("RCD", self.P.inline_cont.get(a, nestrace.nxt(a, n)), self.rc_key(a))]
                return L, back
            if t is None and a in self.P.inline_cont and arg >= 0x8000 and arg not in self.P.inline_fixed:
                # bank unknown, inline data after the JSR: the interpreted callee
                # returns past it through page 1 (rts_sw), a call frame would leak
                # and a later RET land in the data (Three Stooges $E040)
                return L + [f"ld hl,{arg}", "jp dyn_jump"], False
            # fixed bank into the switchable half: whatever bank is mapped
            if arg < 0x2000 and (arg & 0x7FF) in self.P.ramcode: L += [("CALL", self.P.ramcode[arg & 0x7FF])]
            elif arg < 0x2000: L += [f"ld hl,{arg & 0x7FF}", "call ram_jump"]   # code built in RAM
            elif self.mapper_dynamic(arg): L += [f"ld hl,{arg}", "call dyn_call"]
            elif t is not None and t in self.P.code: L += [("CALL", t)]
            elif arg < 0x8000: L += [f"ld hl,{arg}", "call dyn_call"]          # RAM or I/O code
            else: L += [("CALL", t)] if t is not None else [f"ld hl,{arg}", "call dyn_call"]
        elif m in ("RTS", "RTI"):
            r = self.ret_lines(a, m, self.rts_depth(a) if m == "RTS" else self.P.depth.get(a, 0))
            # the lookup table points at {label}_d (segments self_rts): give
            # every such RTS the label, an early ret_lines branch has none (Low G Man $8028)
            if a in (self.P.dispatch.get(a) or ()) and ("LABEL",) not in r: r = [("LABEL",)] + r
            L += r
            return L, False
        elif m == "BRK":
            if a in self.P.brk_services:
                # The matched prologue restores flags and immediately
                # overwrites A with the low PC byte. Enter after PLP.
                ret = (a + 2) & 0xFFFF
                return self.push_bytes([ret >> 8, ret & 255]) + [("JP", self.P.brk_services[a][0])], False
            irq = self.mem.at(a, self.mem.rw(self.mem.banked(0xFFFE, self.mem.bank(a))
                                              if self.mem.full else 0xFFFE))
            if irq is None or irq not in self.P.code or self.P.code[irq][1] == "BRK":
                self.warn.append(f"${a:04X}: BRK with unverified interrupt vector")
            return [f"ld hl,{(a + 2) & 0xFFFF}", "jp brk_go"], False
        else:
            raise RuntimeError(f"unhandled {m}")
        return L, True

    def translate(self):
        """-> list of (addr, lines, falls_through) in address order"""
        out = []
        self.zs = False
        self.skip_next = False
        prev_end = None
        order = sorted(self.P.code)
        after = dict(zip(order, order[1:] + [None]))
        for a in order:
            if self.skip_next:
                self.skip_next = False
                out.append((a, [], True))
                continue
            if a in self.entries or a != prev_end: self.zs = False
            lines, ft = self.insn(a)
            if a in self.polls: lines = [f"ld hl,{a & 0xFFFF}", "call idle_hnd" if a in self.P.nmi_body or a in self.counted else "call idle_poll"] + lines
            elif a in self.vbl_polls: lines = [f"ld hl,{a & 0xFFFF}", "call idle_vbl"] + lines
            elif a in self.irq_waits: lines = ["call cli_irq"] + lines
            elif a in self.poll_exits: lines = ["call idle_end"] + lines
            n = self.P.code[a][0]
            nd = n + 1 if self.skip_next else n     # fused PLA/PLA: on after the second PLA (T2 $CB65)
            pc = nestrace.nxt(a, n)
            if a in self.P.mmctrl and not pc & 0x2000 or a in self.P.m1ctrl or self.mem.mmc1 and a in self.P.resume:
                # The mapper write can remap the instruction stream itself
                # (MMC3: at $8000-$9FFF and $C000-$DFFF only).
                # Re-enter through the active-bank lookup at the next PC.
                lines += [f"ld hl,{pc & 0xFFFF}", "jp dyn_jump"]
                ft = False
            elif ft and (self.mapper_dynamic(self.P.inline_cont.get(a, nestrace.nxt(a, nd)) & 0xFFFF)
                         or nestrace.crosses(a, self.P.inline_cont.get(a, nestrace.nxt(a, nd)))):
                pc = self.P.inline_cont.get(a, nestrace.nxt(a, nd))
                lines += [f"ld hl,{pc & 0xFFFF}", "jp dyn_jump"]
                ft = False
            if self.mem.full and ft and ("call mapper_w" in lines or "call mem_wr_v" in lines
                                         or "call mem_wr_a" in lines or self.P.code[a][1] == "JSR" and not self.faithful):
                # A callee can return in a different 32K window. Check the
                # active bank before executing the translated continuation.
                pc = self.P.inline_cont.get(a, nestrace.nxt(a, n))
                lines += [f"ld hl,{pc & 0xFFFF}", f"ld b,{self.mem.bank(a)}", "call window_resume"]
                self.zs = False
            if a in self.P.skips:       # skip the alternate entry in the operand
                lines, ft = lines + [("JP", nestrace.nxt(a, n))], False
            elif ft and a not in self.P.nofall and self.P.inline_cont.get(a, nestrace.nxt(a, n)) != after[a]:
                # the next instruction isn't next in address order: into the
                # other 8K slot, overlapping code (2-byte NOP tricks), or
                # inline data after a JSR
                lines, ft = lines + [("JP", self.P.inline_cont.get(a, nestrace.nxt(a, n)))], False
            elif ft and a in self.P.nofall:
                # always taken, as far as the tracer knows: if it isn't, on at the
                # next PC and not in whatever follows here
                lines, ft = lines + [f"ld hl,{nestrace.nxt(a, n) & 0xFFFF}", "jp dyn_jump"], False
            out.append((a, lines, ft))
            prev_end = nestrace.nxt(a, self.P.code[a][0])
        if self.mem.mmc3: self.atomic_banks(out)
        return out

    def atomic_banks(self, out):
        """No NMI inside an MMC3 bank write whose number comes from RAM (load
        the select value / STA $8000 / LDA ram / STA $8001). The handler often
        runs the same routine on the same bytes, and int_run puts back the
        select register, not them (Sword Master $FFD1: R6 got R7's bank)."""
        def store(i, reg):
            _, op, mode, arg = self.P.code[out[i][0]]
            return op in ("STA", "STX", "STY") and mode == "abs" and arg & 0xE001 == reg
        def plain(i):       # falls into the next one, without leaving the code
            return out[i][2] and all(isinstance(x, str) and x.split()[0] not in ("call", "jp", "jr")
                                     for x in out[i][1])
        for i in range(len(out) - 1):
            if not (store(i, 0x8000) and out[i][2]): continue
            j, ram = i + 1, False
            while plain(j) and j < min(i + 4, len(out) - 1):
                _, op, mode, _ = self.P.code[out[j][0]]
                ram |= op[:2] == "LD" and mode != "imm"
                j += 1
            if not (ram and store(j, 0x8001) and "call mm_8001" in out[j][1]): continue
            k = i
            for b in range(i - 1, max(i - 5, -1), -1):
                if not plain(b): break
                if self.P.code[out[b][0]][1][:2] == "LD":
                    k = b
                    break
            out[k] = (out[k][0], ["di"] + out[k][1], out[k][2])
            n = out[j][1].index("call mm_8001") + 1
            out[j][1][n:n] = ["ei"]
