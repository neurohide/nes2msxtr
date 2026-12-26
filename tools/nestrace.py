"""Recursive-descent 6502 tracer for supported NES mapper images.

Addresses: NROM code has plain 16-bit addresses. The static bank model uses
MMC1 PRG mode 3 and MMC3 PRG mode 0; runtime dispatch handles other modes.
On UxROM, MMC1 (PRG mode 3, banked like UxROM) and MMC3 the
fixed last 16K ($C000-$FFFF) keeps plain addresses too, and code in the
switchable half is at the banked address (bank + 1) << 16 | addr (see
Mem), so the same NES address traced in two banks is two different
instructions. The switchable half is one 16K slot on UxROM and two 8K
slots ($8000, $A000: R6, R7) on MMC3, which stays in PRG mode 0. Calls
into a slot whose bank the caller doesn't fix are traced in every bank
the bank analysis (_bank_flow) finds mapped there at that call.

trace(prg, kind, extra) -> Program with (extra: more entry points, e.g.
targets of computed jumps that were only seen at run time):
  code      addr -> (len, mnemonic, mode, operand)
  labels    set of addresses that need a label (branch/jump/call targets)
  calls     JSR targets
  engines   dispatcher routines (pop return address, JMP (ind) through the
            inline .word table that follows each JSR to them)
  inline    routines that pop their return address, read the zero-terminated
            data that follows each JSR to them and JMP (ptr) past it
  inline_fixed  routine -> n: routines that advance the stacked return
            address past the n data bytes that follow each JSR to them
  inline_records  routine -> kind: routines returning past a sequence of PPU
            updates ("records"), past data ending at a byte >= $80 ("neg"), or
            past a 2-byte address and a zero-terminated string ("str2")
  inline_cont  JSR site -> where such a call continues (after the data)
  tables    JSR-site -> [case addresses]
  pushed    return addresses (+ 1) pushed by hand with LDA #imm / PHA
  dispatch  site -> [targets] for computed jumps found by pattern:
            PHA/PHA/RTS through address tables (RTS-trick) and JMP (ptr)
            after the pointer was loaded from a table
  depth     addr -> stack depth (bytes) relative to the current return frame
  xbank     site -> banks mapped in the slot it calls or jumps into, when
            that isn't its own (None: not known)
  nmi_body  code of the NMI handler itself (not the routines it calls)
  mem       the Mem of the image
  blocked_entries  untraced extra entries blocked by an instruction in their operand
  warnings  list of strings
"""
import copy
import zlib
from collections import deque


MODES = {"imp": 1, "acc": 1, "imm": 2, "zp": 2, "zpx": 2, "zpy": 2, "izx": 2, "izy": 2,
         "rel": 2, "abs": 3, "abx": 3, "aby": 3, "ind": 3}
OPS = {}
for _m, _codes in {
 "ADC": [(0x69, "imm"), (0x65, "zp"), (0x75, "zpx"), (0x6D, "abs"), (0x7D, "abx"), (0x79, "aby"), (0x61, "izx"), (0x71, "izy")],
 "AND": [(0x29, "imm"), (0x25, "zp"), (0x35, "zpx"), (0x2D, "abs"), (0x3D, "abx"), (0x39, "aby"), (0x21, "izx"), (0x31, "izy")],
 "ASL": [(0x0A, "acc"), (0x06, "zp"), (0x16, "zpx"), (0x0E, "abs"), (0x1E, "abx")],
 "BIT": [(0x24, "zp"), (0x2C, "abs")],
 "BPL": [(0x10, "rel")], "BMI": [(0x30, "rel")], "BVC": [(0x50, "rel")], "BVS": [(0x70, "rel")],
 "BCC": [(0x90, "rel")], "BCS": [(0xB0, "rel")], "BNE": [(0xD0, "rel")], "BEQ": [(0xF0, "rel")],
 "BRK": [(0x00, "imp")],
 "CMP": [(0xC9, "imm"), (0xC5, "zp"), (0xD5, "zpx"), (0xCD, "abs"), (0xDD, "abx"), (0xD9, "aby"), (0xC1, "izx"), (0xD1, "izy")],
 "CPX": [(0xE0, "imm"), (0xE4, "zp"), (0xEC, "abs")], "CPY": [(0xC0, "imm"), (0xC4, "zp"), (0xCC, "abs")],
 "DEC": [(0xC6, "zp"), (0xD6, "zpx"), (0xCE, "abs"), (0xDE, "abx")],
 "EOR": [(0x49, "imm"), (0x45, "zp"), (0x55, "zpx"), (0x4D, "abs"), (0x5D, "abx"), (0x59, "aby"), (0x41, "izx"), (0x51, "izy")],
 "CLC": [(0x18, "imp")], "SEC": [(0x38, "imp")], "CLI": [(0x58, "imp")], "SEI": [(0x78, "imp")],
 "CLV": [(0xB8, "imp")], "CLD": [(0xD8, "imp")], "SED": [(0xF8, "imp")],
 "INC": [(0xE6, "zp"), (0xF6, "zpx"), (0xEE, "abs"), (0xFE, "abx")],
 "JMP": [(0x4C, "abs"), (0x6C, "ind")], "JSR": [(0x20, "abs")],
 "LDA": [(0xA9, "imm"), (0xA5, "zp"), (0xB5, "zpx"), (0xAD, "abs"), (0xBD, "abx"), (0xB9, "aby"), (0xA1, "izx"), (0xB1, "izy")],
 "LDX": [(0xA2, "imm"), (0xA6, "zp"), (0xB6, "zpy"), (0xAE, "abs"), (0xBE, "aby")],
 "LDY": [(0xA0, "imm"), (0xA4, "zp"), (0xB4, "zpx"), (0xAC, "abs"), (0xBC, "abx")],
 "LSR": [(0x4A, "acc"), (0x46, "zp"), (0x56, "zpx"), (0x4E, "abs"), (0x5E, "abx")],
 "NOP": [(0xEA, "imp")],
 "ORA": [(0x09, "imm"), (0x05, "zp"), (0x15, "zpx"), (0x0D, "abs"), (0x1D, "abx"), (0x19, "aby"), (0x01, "izx"), (0x11, "izy")],
 "TAX": [(0xAA, "imp")], "TXA": [(0x8A, "imp")], "DEX": [(0xCA, "imp")], "INX": [(0xE8, "imp")],
 "TAY": [(0xA8, "imp")], "TYA": [(0x98, "imp")], "DEY": [(0x88, "imp")], "INY": [(0xC8, "imp")],
 "ROL": [(0x2A, "acc"), (0x26, "zp"), (0x36, "zpx"), (0x2E, "abs"), (0x3E, "abx")],
 "ROR": [(0x6A, "acc"), (0x66, "zp"), (0x76, "zpx"), (0x6E, "abs"), (0x7E, "abx")],
 "RTI": [(0x40, "imp")], "RTS": [(0x60, "imp")],
 "SBC": [(0xE9, "imm"), (0xE5, "zp"), (0xF5, "zpx"), (0xED, "abs"), (0xFD, "abx"), (0xF9, "aby"), (0xE1, "izx"), (0xF1, "izy")],
 "STA": [(0x85, "zp"), (0x95, "zpx"), (0x8D, "abs"), (0x9D, "abx"), (0x99, "aby"), (0x81, "izx"), (0x91, "izy")],
 "SHY": [(0x9C, "abx")],
 "TXS": [(0x9A, "imp")], "TSX": [(0xBA, "imp")], "PHA": [(0x48, "imp")], "PLA": [(0x68, "imp")],
 "PHP": [(0x08, "imp")], "PLP": [(0x28, "imp")],
 "STX": [(0x86, "zp"), (0x96, "zpy"), (0x8E, "abs")], "STY": [(0x84, "zp"), (0x94, "zpx"), (0x8C, "abs")],
}.items():
    for _c, _mode in _codes:
        OPS[_c] = (_m, _mode)
# unofficial: 2-byte NOPs (used to skip the next byte, like the BIT trick)
# and the SBC #imm duplicate. Only decoded where a branch jumps over just
# their opcode byte, or right after another of them, so data doesn't turn
# into code
UNOFFICIAL = (0x1A, 0x3A, 0x5A, 0x7A, 0x80, 0x82, 0x89, 0x93, 0xC2, 0xDA, 0xE2, 0xEB, 0xFA,
              0x1B, 0x1C, 0x3C, 0x5C, 0x7C, 0xDC, 0xFC,
              0x04, 0x0C, 0x14, 0x34, 0x44, 0x54, 0x64, 0x74, 0xD4, 0xF4,
              0x63, 0x67, 0x6F, 0x73, 0x77, 0x7B, 0x7F)
UNOFFICIAL_FLOW = (0x93, 0x9C)
JAM = (0x02, 0x12, 0x22, 0x32, 0x42, 0x52, 0x62, 0x72, 0x92, 0xB2, 0xD2, 0xF2)
for _c in (0x80, 0x82, 0x89, 0xC2, 0xE2): OPS[_c] = ("NOP", "imm")
for _c in (0x1A, 0x3A, 0x5A, 0x7A, 0xDA, 0xFA): OPS[_c] = ("NOP", "imp")
for _c in (0x1C, 0x3C, 0x5C, 0x7C, 0xDC, 0xFC): OPS[_c] = ("NOP", "abx")
OPS[0x0C] = ("NOP", "abs")
for _c in (0x04, 0x44, 0x64): OPS[_c] = ("NOP", "zp")
for _c in (0x14, 0x34, 0x54, 0x74, 0xD4, 0xF4): OPS[_c] = ("NOP", "zpx")
OPS[0x1B] = ("SLO", "aby")
for _c, _mode in ((0x63, "izx"), (0x67, "zp"), (0x6F, "abs"), (0x73, "izy"),
                  (0x77, "zpx"), (0x7B, "aby"), (0x7F, "abx")):
    OPS[_c] = ("RRA", _mode)
OPS[0x93] = ("AHX", "izy")
OPS[0xEB] = ("SBC", "imm")
SKIPS = ("BIT", "NOP")      # may hide the next instruction in their operand

ENDS_FLOW = ("RTS", "RTI", "BRK", "JMP")
OPPOSITE = {"BCC": "BCS", "BCS": "BCC", "BEQ": "BNE", "BNE": "BEQ",
            "BPL": "BMI", "BMI": "BPL", "BVC": "BVS", "BVS": "BVC"}


class Program:
    pass


_SLOT = 0x4000      # switchable slot size: 16K (UxROM) or 8K (MMC3); set by trace()
WTAG = 0x100        # bank tag of code in PRG RAM: WTAG << 16 | address


MAPPERS = {0: "nrom", 1: "mmc1", 2: "uxrom", 3: "cnrom", 4: "mmc3", 7: "axrom",
           11: "colordreams", 66: "gxrom", 71: "uxrom", 79: "nina", 144: "colordreams144"}
# 71 (Camerica): a UNROM clone; only Fire Hawk's one-screen mirroring at $9000 differs.
# Dumps whose header names the wrong mapper (CRC32 of PRG + CHR).
MAPPER_FIX = {0x5CAA3E61: 144}   # Death Race: Color Dreams, ROM D0 wins bus conflicts


def mapper_id(rom):
    fixed = MAPPER_FIX.get(zlib.crc32(rom[16 + (512 if rom[6] & 4 else 0):]))
    if fixed is not None: return fixed
    # Old dump tools wrote their signature over the upper mapper bits.
    if rom[7:16] in (b"DiskDude!", b"DisNi0330"): return rom[6] >> 4
    extended = (rom[8] & 15) << 8 if rom[7] & 12 == 8 else 0
    return extended | (rom[7] & 0xF0) | (rom[6] >> 4)


def jmp_high(ptr):
    """NMOS 6502 JMP (ptr) increments only the low byte."""
    return (ptr & ~0xFF) | ((ptr + 1) & 0xFF)


def canon(a):
    """A banked address that ran past $BFFF is in the fixed bank."""
    return a & 0xFFFF if _SLOT != 0x8000 and (a & 0xFFFF) >= 0xC000 else a


def mode_window(P, t):
    """Whether another supported PRG mode can remap CPU address t."""
    if P.mem.mmc1:
        return bool(P.m1mode) and 0xC000 <= t <= 0xFFFF
    if P.mem.mmc3:
        return bool(P.mode1 or P.mode1_unknown) and 0xC000 <= t < 0xE000
    return False


def nxt(a, n):
    """Address n bytes after instruction a. Banked code running from the
    $8000 slot into the $A000 one (MMC3) is assumed to continue in the
    next 8K bank, as with banks mapped in pairs."""
    t = canon(a + n)
    if t >> 16 and (t & 0xFFFF) // _SLOT != (a & 0xFFFF) // _SLOT:
        t += 0x10000
    return t


def crosses(a, t):
    """Whether t, reached from a, is in the other switchable 8K slot (MMC3): its
    bank is nxt's guess (Rampart runs bank 14 into bank 13 at $9FFF)."""
    return bool(t >> 16) and t >> 16 != a >> 16 and _SLOT == 0x2000


def branch_target(a, arg):
    t = canon((a & ~0xFFFF) | ((a + 2 + (arg - 256 if arg > 127 else arg)) & 0xFFFF))
    if t >> 16 and (t & 0xFFFF) // _SLOT != (a & 0xFFFF) // _SLOT:
        t += 0x10000 if t & 0xFFFF > a & 0xFFFF else -0x10000
    return t


class Mem:
    """The PRG image as seen through NROM, UxROM (16K banks, the last one
    fixed at $C000; MMC1 too) or MMC3 (8K banks in two slots, the last 16K
    fixed). kind: "nrom", "uxrom", "mmc1", "mmc3", or a 32K mapper."""
    def __init__(self, prg, kind):
        self.prg, self.kind = prg, kind
        self.full = kind in ("axrom", "colordreams", "colordreams144", "gxrom", "nina")
        self.d0rom = kind == "colordreams144"   # mapper 144: bit 0 written always comes from ROM
        self.ux = kind in ("uxrom", "firehawk", "mmc1", "mmc3")  # switchable 16K/8K slot, fixed upper half
        self.mmc3 = kind == "mmc3"
        self.mmc1 = kind == "mmc1"
        self.reg0 = 0xC000 if kind == "firehawk" else 0x8000     # lowest address that switches banks
        self.unit = 0x8000 if self.full else 0x2000 if self.mmc3 else 0x4000
        self.nslots = 2 if self.mmc3 else 1
        self.nbanks = len(prg) // self.unit
        # code the game copies from PRG into PRG RAM and runs there:
        # (RAM address, PRG address it came from, length)
        self.wram_code = None

    def slot(self, t):
        """switchable slot of 16-bit address t, or None"""
        if self.full and 0x8000 <= t <= 0xFFFF: return 0
        if not self.ux or not 0x8000 <= t < 0xC000: return None
        return (t - 0x8000) // self.unit

    def off(self, a):
        """address -> offset in prg, or None outside ROM / a plain
        switchable-half address (bank unknown)."""
        n = a & 0xFFFF
        if a >> 16 == WTAG and self.wram_code:
            dst, src, ln = self.wram_code
            return self.off(src + n - dst) if dst <= n < dst + ln else None
        if n < 0x8000: return None
        if self.full:
            b = self.bank(a)
            return b * 0x8000 + n - 0x8000 if 0 <= b < self.nbanks else None
        if not self.ux: return (n - 0x8000) & (len(self.prg) - 1)
        if n >= 0xC000: return len(self.prg) - 0x10000 + n
        b = (a >> 16) - 1
        return None if b < 0 else b * self.unit + (n & (self.unit - 1))

    def inrom(self, a): return self.off(a) is not None
    def rd(self, a): return self.prg[self.off(a)]
    def rw(self, a): return self.rd(a) | self.rd(canon(a + 1)) << 8
    def jmp_word(self, a): return self.rd(a) | self.rd(jmp_high(a)) << 8

    def at(self, site, t):
        """16-bit address t as code at site sees it, or None when it is in
        a switchable slot other than site's own."""
        if self.wram_code and 0x6000 <= t < 0x8000: return WTAG << 16 | t
        sl = self.slot(t)
        if sl is None: return t
        return (site & ~0xFFFF) | t if site >> 16 and self.slot(site & 0xFFFF) == sl else None

    @staticmethod
    def bank(a): return (a >> 16) - 1       # -1: fixed bank / NROM

    @staticmethod
    def banked(t, b): return (b + 1) << 16 | t


def _unofficial_fallthrough(a, previous, decode, mem):
    """Can a speculative linear walk enter this unofficial opcode?"""
    if previous is None or mem.rd(a) not in UNOFFICIAL: return True
    if mem.rd(previous) in UNOFFICIAL + UNOFFICIAL_FLOW: return True
    if decode(previous)[2:] == ("rel", 1): return True
    if OPS[mem.rd(a)][0] != "NOP": return False
    end = nxt(a, decode(a)[0])
    following = decode(end) if mem.inrom(end) else None
    return following is not None and following[1] in ("RTI", "RTS")


def _straight(mem, a, insn):
    """Single successor, without stack accesses or potential mapper writes."""
    _, op, mode, arg = insn
    if mem.rd(a) in UNOFFICIAL + UNOFFICIAL_FLOW or mode == "rel" or op in ENDS_FLOW: return False
    if op in ("JSR", "PHA", "PLA", "PHP", "PLP", "TSX", "TXS"): return False
    # Expansion space and optional cartridge RAM may be unmapped.
    if mode == "abs" and 0x4020 <= arg < 0x8000: return False
    if op in ("STA", "STX", "STY", "INC", "DEC", "ASL", "LSR", "ROL", "ROR"):
        return mode not in ("izx", "izy") and (arg is None or arg < 0x7F00)
    return True


def _return_body(code, mem, t):
    """Look through one direct JMP, up to four register saves and one
    LDA #n (then BNE if n != 0) into a shared body (Adventures of Lolo: $DA54)."""
    if t in code and code[t][1:3] == ("JMP", "abs"):
        t = mem.at(t, code[t][3])
    saves, joined = 0, False
    while t in code:
        _, m, mode, arg = code[t]
        b = nxt(t, 2)
        if not joined and (m, mode) == ("LDA", "imm"):
            # $DA60 falls into the body, $DA54 branches to it
            t, joined = (branch_target(b, code[b][3]) if arg and code.get(b, (0, ""))[1:3] == ("BNE", "rel")
                         else b), True
        elif saves < 4 and m in ("STA", "STX", "STY") and mode == "zp":
            t, saves = b, saves + 1
        else:
            break
    return t


def _ops(code, pc, count):
    """Read a short sequence of already decoded instructions."""
    seq = []
    for _ in range(count):
        if pc not in code: break
        n, op, mode, arg = code[pc]
        seq.append(op if mode == "imp" else (op, mode, arg))
        pc = nxt(pc, n)
    return seq


def _adjusted_return(code, start, mem):
    """Recognize a pulled JSR return PC pushed back as PC + constant."""
    # Demand the complete carry path and both pushes, including the
    # register or scratch byte used for L.
    seq = _ops(code, start, 15)
    if len(seq) < 11 or seq[0] != "PLA": return None

    def operand(i, op, mode):
        if i < len(seq) and seq[i][:2] == (op, mode): return seq[i][2]

    lo = operand(1, "STA", "zp")
    if lo is None or lo == 255: return None
    high = ("STA", "zp", lo + 1)
    # Bank selectors add to L while H is still on the stack. PLA
    # preserves carry. Require an actual read via the original PC,
    # either here or in the helper called after saving the old bank.
    size = operand(3, "ADC", "imm")
    # L kept in Y or X (Strider: JSR $C3C6 / 4 bytes, TAX/TXA)
    if size and seq[2] == "CLC" and seq[4:11] in ([
            "TAY", "PLA", high, ("ADC", "imm", 0), "PHA", "TYA", "PHA"], [
            "TAX", "PLA", high, ("ADC", "imm", 0), "PHA", "TXA", "PHA"]):
        if seq[11][:2] == ("LDY", "imm") and 1 <= seq[11][2] <= size and seq[12] == ("LDA", "izy", lo):
            return size
        reader = operand(13, "JSR", "abs")
        if reader is not None and operand(11, "LDA", "zp") is not None and seq[12] == "PHA":
            t = mem.at(start, reader)
            if _ops(code, t, 2) == [("LDY", "imm", size), ("LDA", "izy", lo)]:
                return size
    if seq[2:4] != ["PLA", high]: return None
    # Read the inline bytes through the pulled PC first, then add to it in
    # place (Adventures of Lolo: JSR $DA54 / .dw data).
    def reads(x):
        return x == "INY" or x[:2] == ("LDY", "imm") or x == ("LDA", "izy", lo) \
            or x[:2] == ("STA", "zp") and x[2] not in (lo, lo + 1)
    tail, i = _ops(code, start, 24), 4
    while i < len(tail) and reads(tail[i]):
        i += 1
    size = tail[i + 2][2] if i > 4 and len(tail) >= i + 10 and tail[i + 2][:2] == ("ADC", "imm") else None
    if size and tail[i:i + 10] == [("LDA", "zp", lo), "CLC", ("ADC", "imm", size), ("STA", "zp", lo),
                                   ("BCC", "rel", 2), ("INC", "zp", lo + 1), ("LDA", "zp", lo + 1),
                                   "PHA", ("LDA", "zp", lo), "PHA"]:
        return size
    size = operand(7, "ADC", "imm")
    if not size or seq[5:7] != [("LDA", "zp", lo), "CLC"]: return None
    # Save H in Y or zero page and increment it only on carry.
    if seq[4] == "TAY" and seq[8:15] == [
            "TAX", ("BCC", "rel", 1), "INY", "TYA", "PHA", "TXA", "PHA"]:
        return size
    h, l = operand(4, "STA", "zp"), operand(8, "STA", "zp")
    if h is None or l is None or len({lo, lo + 1, h, l}) != 4: return None
    if seq[9:15] == [("BCC", "rel", 2), ("INC", "zp", h), ("LDA", "zp", h),
                     "PHA", ("LDA", "zp", l), "PHA"]:
        return size


def _rts_dispatcher(code, mem, t):
    """JSR t / .word case-1, ...: t reads the word through its pulled return
    PC, pushes it and RTSes to the case (Strider $C003: JMP $C424). A zero
    high byte can leave by a BEQ instead."""
    if t in code and code[t][1:3] == ("JMP", "abs"): t = mem.at(t, code[t][3])
    s = _ops(code, t, 15)
    if len(s) < 14 or s[5][:2] != ("STA", "zp"): return False
    ptr = s[5][2]
    if s[9][:2] == ("BEQ", "rel"): s.pop(9)
    read = ("LDA", "izy", ptr)
    return s[:14] == [("ASL", "acc", None), "TAY", "INY", "INY", "PLA", ("STA", "zp", ptr), "PLA",
                      ("STA", "zp", ptr + 1), read, "PHA", "DEY", read, "PHA", "RTS"]


def _pushed_skip(code, mem, t, into=False):
    """n when routine t pulls its return PC and pushes PC + n, in any
    instruction order (Rod Land $DEE2, Guardian Legend $D5CC, Gun Nac
    $E649), or jumps to PC + n + 1 through zero page (Baseball Simulator
    $E7E0), else None. Follows one straight path; ("L", n) and ("H", n) are
    the bytes of PC + n, ("C", n) the carry of that addition, ("K", n) the
    constant n. into: through a routine it calls, too (Wizardry - The Knight
    of Diamonds $EB01: JSR $EBB1 adds the 2 between the PLAs and the PHAs)."""
    first, back = t, None
    stack, zp, reg, carry = [("H", 0), ("L", 0)], {}, {}, None
    for _ in range(80):
        if t not in code: return None
        n, m, mode, arg = code[t]
        a, after = reg.get("A"), nxt(t, n)
        if m in ("PLA", "PLP"):
            # a helper's first pull is its own return address (Rod Land $DEE2)
            if not stack or back and len(stack) <= back[1]: return None if into else _pushed_skip(code, mem, first, True)
            v = stack.pop()
            if m == "PLA": reg["A"] = v
        elif m in ("PHA", "PHP"): stack.append(a if m == "PHA" else None)
        elif m in ("LDA", "LDX", "LDY"):
            reg[m[2]] = zp.get(arg) if mode == "zp" else ("K", arg) if mode == "imm" else None
        elif m in ("STA", "STX", "STY"):
            if mode == "zp": zp[arg] = reg.get(m[2])
        elif m in ("TAX", "TAY", "TXA", "TYA"): reg[m[2]] = reg.get(m[1])
        elif m == "CLC": carry = 0
        elif m == "ADC":
            reg["A"] = None
            if a and a[0] == "K" and mode == "zp" and zp.get(arg): a, arg, mode = zp[arg], a[1], "imm"
            if a and mode == "imm":
                if a[0] == "L" and carry == 0:
                    reg["A"], carry = ("L", a[1] + arg), ("C", a[1] + arg)
                    a = None
                elif a == ("H", 0) and arg == 0 and carry: reg["A"] = ("H", carry[1])
            if a or mode != "imm": carry = None
        elif m == "BCC" and carry and after in code:     # over the INC of the high byte
            end = branch_target(t, arg)
            n, m, mode, arg = code[after]
            where, k = (zp, arg) if (m, mode) == ("INC", "zp") else (reg, m[2:])
            if m not in ("INC", "INX", "INY") or where.get(k) != ("H", 0) or nxt(after, n) != end: return None
            where[k], after = ("H", carry[1]), end
        elif m == "JMP" and mode == "abs" and mem.at(t, arg) is not None: after = mem.at(t, arg)
        elif mode == "rel":     # a loop may have changed the constants
            for d in reg, zp:
                for k in [k for k, v in d.items() if v and v[0] == "K"]: del d[k]
        elif m == "JMP" and mode == "ind" and not stack:
            lo = zp.get(arg)
            return lo[1] - 1 if lo and lo[0] == "L" and lo[1] > 1 and zp.get(arg + 1) == ("H", lo[1]) else None
        elif m == "JSR" and into and back is None and mem.at(t, arg) in code: back, after = (after, len(stack)), mem.at(t, arg)
        elif m == "JSR": reg, carry = {}, None
        elif m == "RTS" and back and back[1] == len(stack): after, back = back[0], None
        elif m in ENDS_FLOW: break
        elif m in ("INC", "DEC"): zp.pop(arg, None)
        elif m in ("INX", "DEX", "INY", "DEY"):
            v = reg.get(m[2])
            reg[m[2]] = ("K", v[1] + (1 if m[0] == "I" else -1)) if v and v[0] == "K" else None
        elif m in ("SEC", "CMP", "CPX", "CPY"): carry = None
        elif m in ("SBC", "AND", "ORA", "EOR", "ASL", "LSR", "ROL", "ROR"): reg["A"] = carry = None
        if not back and len(stack) > 1 and stack[1] and stack[1][0] == "L" and stack[1][1] and stack[0] == ("H", stack[1][1]):
            return stack[1][1]
        t = after
    return None if into else _pushed_skip(code, mem, first, True)


def _mmc3_inline_jump(code, mem, t):
    """Return the indirect jump and optional saved-bank address for a
    fixed-bank routine reading bank, low, high after JSR."""
    start = _return_body(code, mem, t)
    if start is None or not 0xC000 <= start <= 0xFFFF: return None
    seq = _ops(code, start, 36)
    if len(seq) < 31 or _adjusted_return(code, start, mem) != 3: return None
    if seq[17][:2] != ("STA", "zp") or seq[20][:2] != ("STA", "zp"): return None
    lo, bank, ptr = seq[1][2], seq[17][2], seq[20][2]
    if len({lo, lo + 1, ptr, ptr + 1, bank}) != 5: return None
    if seq[15:24] != [
            ("LDY", "imm", 1), ("LDA", "izy", lo), ("STA", "zp", bank),
            "INY", ("LDA", "izy", lo), ("STA", "zp", ptr),
            "INY", ("LDA", "izy", lo), ("STA", "zp", ptr + 1)]:
        return None
    if seq[24][:2] != ("LDA", "abs") or seq[25:27] != ["PHA", ("LDA", "zp", bank)]: return None
    if seq[27][:2] != ("JSR", "abs") or seq[30][:2] != ("JSR", "abs"): return None
    if seq[28][:2] != ("LDY", "zp") or seq[29][:2] != ("LDA", "zp"): return None
    select, jump = seq[27][2], seq[30][2]
    if code.get(jump) != (3, "JMP", "ind", ptr): return None
    # Verify both MMC3 register writes before interpreting the bank
    # byte as a 16K pair. Some selectors also save R6 in RAM.
    ops = _ops(code, select, 12)
    if ops[:1] != [("LDY", "imm", 6)]: return None
    if len(ops) == 12 and ops[1][:2] == ("STY", "abs") and ops[1][2] < 0x800:
        scratch = ops[1][2]
        if scratch in (ptr, ptr + 1): return None
        if ops[9:] != [("LDA", "imm", 0), ("STA", "abs", scratch), "RTS"]: return None
        ops = ops[:1] + ops[2:9] + ["RTS"]
    if ops[1:9] == [("STY", "abs", 0x8000), ("ASL", "acc", None), ("STA", "abs", 0x8001),
                    ("ORA", "imm", 1), "INY", ("STY", "abs", 0x8000),
                    ("STA", "abs", 0x8001), "RTS"]:
        # Some games store the pair number in the ROM itself and
        # restore the previous pair through the same selector.
        restore = [("STA", "zp", bank), "PLA", ("JSR", "abs", select), ("LDA", "zp", bank), "RTS"]
        return jump, seq[24][2] if seq[31:] == restore else None


def _str_args(code, t):
    """PLA / STA p / PLA / STA p+1, PC += 3 past a 2-byte PPU address, a
    zero-terminated string, then PHA / PHA / RTS past the zero (Three Stooges
    $B3A3: JSR / .word $21EB / "Licensed by" / 0). -> 'str2' or None"""
    seq = _ops(code, t, 64)
    i = 0
    while i < 2 and i < len(seq) and (seq[i] == "INX" or seq[i][:2] == ("LDX", "zp")): i += 1
    if len(seq) < i + 4 or seq[i] != "PLA" or seq[i + 1][:2] != ("STA", "zp"): return None
    p = seq[i + 1][2]
    if seq[i + 2:i + 4] != ["PLA", ("STA", "zp", p + 1)]: return None
    adv = ["CLC", ("LDA", "zp", p), ("ADC", "imm", 3), ("STA", "zp", p), ("BCC", "rel", 2),
           ("INC", "zp", p + 1), ("LDY", "imm", 0), ("LDA", "izy", p)]
    tail = [("ADC", "zp", p), "TAY", ("LDA", "zp", p + 1), ("ADC", "imm", 0), "PHA", "TYA", "PHA", "RTS"]
    j = next((j for j in range(i + 4, len(seq)) if seq[j:j + len(adv)] == adv), None)
    if j is None or seq[j + len(adv)][:2] != ("BEQ", "rel"): return None
    k = next((k for k in range(j, len(seq)) if seq[k:k + len(tail)] == tail), None)
    # the pointer stays put between the advance and the exit
    if k is None or any(isinstance(x, tuple) and x[0] in ("STA", "INC", "DEC") and x[2] in (p, p + 1)
                        for x in seq[j + len(adv):k]): return None
    return "str2"


def _task_lib_args(mem, t):
    """The palette ("neg") and text ("str2") routines of the task library that
    eleven games share (Gauntlet 2 $FA76, $FB36): PLA / STA p / PLA / STA p+1 /
    LDY #1 / LDA (p),Y ..., out through PC = p + Y. -> kind or None"""
    b = bytes(mem.rd(t + i) if mem.inrom(t + i) else 0 for i in range(96))
    p = b[2]
    if b[:10] != bytes([0x68, 0x85, p, 0x68, 0x85, p + 1 & 255, 0xA0, 1, 0xB1, p]): return None
    end = b.find(bytes([0x98, 0x18, 0x65, p, 0xA8, 0xA5, p + 1 & 255, 0x69, 0, 0x48, 0x98, 0x48, 0x60]))
    if end < 0: return None
    # LDY #2, then bytes up to one with bit 7 set
    if bytes([0xA0, 2, 0xB1, p, 0x30]) in b[10:end] and b[end - 3:end - 1] == b"\xc8\xd0": return "neg"
    # LDY #3 / JSR to a loop that ends at a zero
    if b[end - 5:end - 2] != b"\xa0\x03\x20": return None
    v = mem.at(t, b[end - 2] | b[end - 1] << 8)
    return "str2" if v is not None and bytes(mem.rd(v + i) for i in range(3)) == bytes([0xB1, p, 0xF0]) else None


def _counted_words(mem, t):
    """A dispatcher whose JSR is followed by the length of its table, the table,
    and the code its cases return to (Wizardry - The Knight of Diamonds $EC15).
    -> "words" or None"""
    if not mem.inrom(t) or not mem.inrom(t + 31): return None
    b = [mem.rd(t + i) for i in range(32)]
    d, y, p, q = b[4], b[6], b[9], b[9] + 1
    return "words" if b == [0x0A, 0x69, 2, 0x85, d, 0x84, y, 0x68, 0x85, p, 0x68, 0x85, q, 0xA0, 1, 0xB1, p, 0x38, 0x65, p,
                            0xA8, 0xA5, q, 0x69, 0, 0x48, 0x98, 0x48, 0xA4, d, 0xB1, p] else None


def _ppu_args(code, t):
    """Recognise PPU update readers. Return 2 for an inline pointer,
    'records' for address/data records ending with $FE or $FF, or 'neg'
    for a parameter byte and data ending with a byte >= $80."""
    if t not in code: return None

    def reader(start):
        if code.get(start) != (1, "PLA", "imp", None): return None
        seq = _ops(code, start, 62)
        if len(seq) < 28 or seq[1][:2] != ("STA", "zp"): return None
        p = seq[1][2]
        if p == 255 or seq[2:5] != ["PLA", ("STA", "zp", p + 1), ("LDY", "imm", 1)]:
            return None
        load = ("LDA", "izy", p)
        # Y=1 reads a parameter, then a loop hands each byte to a helper up
        # to one with bit 7 set; the stacked PC moves past it (Dirty Harry
        # $F8CC palette strings). Nothing before the loop may branch or
        # touch the stack or the saved PC.
        i = next((i for i in range(6, 16) if seq[i] == ("LDY", "imm", 2)), None)
        escapes = lambda x: (x if isinstance(x, str) else x[0]) in ("PHA", "PLA", "PHP", "PLP", "RTS", "RTI", "TXS", "JMP") \
            or isinstance(x, tuple) and (x[1] == "rel" or x[0] in ("STA", "STX", "STY") and x[2] in (p, p + 1))
        if seq[5] == load and i and seq[i + 1:i + 3] == [load, ("BMI", "rel", 6)] \
                and seq[i + 3][:2] == ("JSR", "abs") and not any(map(escapes, seq[6:i])) \
                and seq[i + 4:i + 16] == ["INY", ("BNE", "rel", 0xF6), "TYA", "CLC", ("ADC", "zp", p), "TAY",
                                          ("LDA", "zp", p + 1), ("ADC", "imm", 0), "PHA", "TYA", "PHA", "RTS"]:
            return "neg"
        if seq[5] == load:
            # The data is elsewhere. Both bytes of the pointer are
            # read, and the stacked PC is advanced by exactly two.
            if seq[6][:2] != ("STA", "zp"): return None
            q = seq[6][2]
            if abs(q - p) < 2 or seq[7:10] != ["INY", load, ("STA", "zp", q + 1)]: return None
            tail = [("LDA", "zp", p), "CLC", ("ADC", "imm", 2), ("STA", "zp", p),
                    ("LDA", "zp", p + 1), ("ADC", "imm", 0), ("STA", "zp", p + 1),
                    ("LDA", "zp", p + 1), "PHA", ("LDA", "zp", p), "PHA", "RTS"]
            for i in (28, 46):
                if seq[i:i+12] != tail or ("LDA", "izy", q) not in seq[10:i]: continue
                # The copy loop may branch backwards, but may not
                # escape the reader or overwrite the saved PC.
                a, loop = start + 17, set()
                for _ in seq[10:i]:
                    if a not in code: return None
                    loop.add(a)
                    a = nxt(a, code[a][0])
                for pc in loop:
                    _, m, mode, arg = code[pc]
                    if m == "JMP" and mode == "abs" and (pc & ~0xFFFF | arg) in loop: continue
                    if m in ENDS_FLOW or m == "JSR" or m in ("PLP", "PHP", "TXS"): return None
                    if mode == "rel" and branch_target(pc, arg) not in loop: return None
                    if mode == "zp" and m in ("STA", "STX", "STY", "INC", "DEC") and arg in (p, p + 1): return None
                return 2
            return None

        # Direct PPU writes or queued writes to a RAM buffer. Verify
        # the two address reads, payload loop and both delimiters.
        if seq[5] == ("LDX", "abs", 0x2002):
            addr = ("STA", "abs", 0x2006)
            if seq[6:17] != ["INY", load, addr, "DEY", load, addr, "INY", "INY",
                             load, "INY", ("CMP", "imm", 0xFE)]: return None
            if seq[17:22] not in (
                    [("BCS", "rel", 5), ("STA", "abs", 0x2007), ("BCC", "rel", 0xF4),
                     ("CMP", "imm", 0xFF), ("BNE", "rel", 0xE2)],
                    [("BCS", "rel", 6), ("STA", "abs", 0x2007), ("JMP", "abs", (start + 25) & 0xFFFF),
                     ("CMP", "imm", 0xFF), ("BNE", "rel", 0xE1)]): return None
            i = 22
        elif seq[5][:2] == ("LDX", "zp") and seq[6][:2] == ("STX", "zp") and seq[9][:2] == ("STA", "abx"):
            index, saved, buf = seq[5][2], seq[6][2], seq[9][2] - 1
            if len({index, saved, p, p + 1}) != 4: return None
            if seq[7:34] != [
                    load, "INY", ("STA", "abx", buf + 1), load, "INY", ("STA", "abx", buf + 2),
                    load, "INY", ("CMP", "imm", 0xFE), ("BCS", "rel", 7),
                    ("STA", "abx", buf + 3), "INX", ("JMP", "abs", (start + 24) & 0xFFFF),
                    "PHA", "TXA", "SEC", ("SBC", "zp", saved), ("LDX", "zp", saved),
                    ("STA", "abx", buf), "CLC", ("ADC", "zp", saved), ("ADC", "imm", 3),
                    "TAX", "PLA", ("CMP", "imm", 0xFF), ("BNE", "rel", 0xCF), ("STX", "zp", index)]:
                return None
            i = 34
        else:
            return None
        if seq[i:i+11] == ["DEY", "TYA", "CLC", ("ADC", "zp", p), "TAY", ("LDA", "imm", 0),
                           ("ADC", "zp", p + 1), "PHA", "TYA", "PHA", "RTS"]:
            return "records"

    # A mode flag can select direct or buffered writes. Both paths
    # must agree on what follows the call.
    if code[t][1:3] == ("LDA", "zp") and code.get(t + 2) == (2, "BEQ", "rel", 3) and \
            code.get(t + 4, ())[1:3] == ("JMP", "abs"):
        size = reader(t + 7)
        other = code[t + 4][3]
        if size and other >= 0xC000 and reader(other) == size: return size
        return None
    return reader(t)


def _ppu_end(mem, site, kind="records"):
    # Y starts at 1 relative to the stacked PC (site+2). Do not
    # speculate across a switchable slot or an 8-bit index wrap.
    if kind == "words":
        a = site + 4 + mem.rd(site + 3)
        return a if mem.slot(site & 0xFFFF) == mem.slot(a & 0xFFFF) else None
    header = 2
    for y in range(1, 256):
        a = site + 2 + y
        if (site & 0xFFFF) + 3 + y > 0xFFFF or mem.slot(site & 0xFFFF) != mem.slot((a + 1) & 0xFFFF):
            return None
        if kind == "neg":
            if y >= 2 and mem.rd(a) & 0x80: return a + 1
        elif kind == "str2":
            if y > 2 and mem.rd(a) == 0: return a + 1
        elif header:
            header -= 1
        elif mem.rd(a) == 0xFE:
            header = 2
        elif mem.rd(a) == 0xFF:
            return a + 1


def trace(prg, kind="nrom", extra=(), *, inferred=(), has_wram=False):
    """prg: NROM 16K/32K image mapped at $8000 (16K is mirrored), or a
    UxROM / MMC3 image."""
    global _SLOT
    mem = Mem(prg, kind)
    _SLOT = mem.unit
    uxrom = mem.ux
    rd, rw, inrom = mem.rd, mem.rw, mem.inrom

    def decode(a):
        o = rd(a)
        if o not in OPS: return None
        m, mode = OPS[o]
        n = MODES[mode]
        if (a & 0xFFFF) + n - 1 > 0xFFFF or not inrom(canon(a + n - 1)): return None
        if crosses(a, nxt(a, n - 1)): return None       # operand in an unknown bank
        arg = rd(canon(a + 1)) if n == 2 else rw(canon(a + 1)) if n == 3 else None
        return n, m, mode, arg

    def call_candidate(start, limit=48):
        """A conservative linear check for code at an unknown banked call."""
        a, seen, previous = start, set(), None
        for _ in range(limit):
            if a in seen or not inrom(a): return False
            seen.add(a)
            d = decode(a)
            if d is None or d[1] == "BRK": return False
            if not _unofficial_fallthrough(a, previous, decode, mem): return False
            n, m, mode, arg = d
            if m in ("RTS", "RTI") or (m == "JMP" and mode == "ind"): return True
            # a dispatcher call: an inline table follows, not code
            if m == "JSR" and mem.at(a, arg) in P.engines: return True
            if m == "JMP":
                previous = None
                a = mem.at(a, arg)
                if a is None: return False
            else:
                previous = a
                a = nxt(a, n)
        return False

    P = Program()
    P.mem = mem
    P.xbank, P.xseen, P.dbank, P.start = {}, {}, {}, {}
    P.mmctrl, P.m1ctrl = set(), set()
    P.cases = set()         # bytes of the inline jump tables: no guess starts there
    P.m1flat = False        # MMC1, 32K of PRG, all of it mapped at $8000
    P.ramcode = {}      # NES RAM address -> the ROM code copied there
    pair_hints = {}

    def targets(site, t):
        """JSR/JMP operand t at site -> addresses to trace"""
        if t < 0x2000:
            v = P.ramcode.get(t & 0x7FF)
            return [v] if v is not None else []
        v = mem.at(site, t)
        if v is not None: return [v] if inrom(v) else []
        bk = P.xbank.get(site)
        if bk is None:
            if site not in P.xbank: return []
            n = mem.nbanks - (2 if mem.mmc3 else 1)
            out = []
            for b in range(n):
                v = mem.banked(t, b)
                if call_candidate(v): out.append(v)
            leaf = pair_hints.get(site)
            if leaf is not None and leaf & 0xffff == t:
                # An absolute store to RAM followed by RTS can look like
                # JSR $60xx starting one byte late. Keep independent roots.
                out = [v for v in out if v in entries or not (
                    mem.bank(v) % 2 != mem.slot(t) and rd(v - 1) == 0x8d
                    and rd(v) == 0x20 and rd(v + 1) < 8 and rd(v + 2) == 0x60
                    and not inrom(mem.at(v, rw(v + 1))))]
                if leaf not in out: out.append(leaf)
            return out
        return [mem.banked(t, b) for b in sorted(bk)]
    P.nmis = []
    if mem.full:
        # Power up in bank zero. Every window has its own interrupt vectors.
        def vector(b, addr): return mem.banked(rw(mem.banked(addr, b)), b)
        P.vectors = {"NMI": vector(0, 0xFFFA), "RESET": vector(0, 0xFFFC), "IRQ": vector(0, 0xFFFE)}
        P.nmis = [vector(b, 0xFFFA) for b in range(mem.nbanks)]
        if not inrom(P.vectors["RESET"]): raise SystemExit("invalid RESET vector in PRG bank 0")
    else:
        P.vectors = {"NMI": rw(0xFFFA), "RESET": rw(0xFFFC), "IRQ": rw(0xFFFE)}
        if mem.mmc1 or kind == "uxrom":
            # mapper.asm initializes the switchable window to PRG bank 0.
            # An NMI can arrive later. For larger carts only bind that
            # vector if every bank has the same fixed-window trampoline.
            reset = P.vectors["RESET"]
            if mem.slot(reset) is not None:
                P.vectors["RESET"] = mem.banked(reset, 0)
            pc = P.vectors["NMI"]
            if mem.slot(pc) is not None:
                first = mem.banked(pc, 0)
                if (mem.mmc1 and mem.nbanks == 2) or (
                        pc <= 0xBFFD and rd(first) == 0x4C and rw(first + 1) >= 0xC000 and
                        all(rd(mem.banked(pc, b)) == 0x4C and rw(mem.banked(pc, b) + 1) == rw(first + 1)
                            for b in range(1, mem.nbanks))):
                    P.vectors["NMI"] = first

    # Recover zeroed vectors: scan for the SEI; CLD reset prologue
    if P.vectors["RESET"] == 0 or not inrom(P.vectors["RESET"]):
        for a in range(0xC000 if uxrom else 0x8000, 0x10000):
            if rd(a) == 0x78 and rd((a + 1) & 0xFFFF) == 0xD8:  # SEI; CLD
                P.vectors["RESET"] = a; break
    P.nmi_ram = P.nmi_window = None
    # MMC1 in 32K mode takes its vectors from the bank pair mapped then (Sesame
    # Street ABC: $FCEC in the first pair, $C45F in the last). With the first bank
    # fixed, from any bank (Tecmo World Wrestling: $C805 in bank 4): the even ones
    # count when they hold the same RESET vector.
    P.nmi_live = bool(mem.mmc1) and any(
        prg[i] | prg[i + 1] << 8 != rw(0xFFFA) and 0x8000 <= prg[i] | prg[i + 1] << 8 < 0xFFFA
        and (i & 0x4000 or prg[i + 2:i + 4] == prg[-4:-2])
        for i in range(0x3FFA, len(prg), 0x4000))
    if P.vectors["NMI"] == 0 or not inrom(P.vectors["NMI"]):
        if 0 < P.vectors["NMI"] & 0xFFFF < 0x2000:
            # a RAM trampoline (The Untouchables: JMP ($0082) at $0108): the
            # NMI calls it through dyn_call, the interpreter runs it
            P.nmi_ram = P.vectors["NMI"] & 0xFFFF
        elif P.vectors["NMI"] >= 0x8000:
            # a switchable window (Bases Loaded 2 $85F0, Xexyz $815A): the bank
            # mapped when the NMI comes decides, through dyn_call. The handler
            # is traced in the banks where the vector points at a PHA.
            P.nmi_window = P.vectors["NMI"]
            P.nmis = [a for a in (mem.banked(P.nmi_window, b) for b in range(mem.nbanks))
                      if inrom(a) and rd(a) == 0x48]
        P.vectors["NMI"] = P.nmis[0] if P.nmi_window and P.nmis else P.vectors["RESET"]

    P.engines, P.tables = set(), {}
    P.inline, P.inline_fixed, P.inline_cont = set(), {}, {}
    P.inline_records = {}
    streams = {}
    word_readers = set()
    pair_readers = {}

    def inline_callee(site, t):
        """JSR operand t at site -> the routine it calls; with the bank unknown
        there, the inline-records routine traced at t in some bank (Three
        Stooges $E040 JSR $B3A3: a 2-byte address and a string follow)"""
        v = mem.at(site, t)
        if v is not None or t < 0x8000: return v
        if t in P.inline_fixed: return t
        ts = [x for x in (mem.banked(t, b) for b in range(mem.nbanks)) if x in P.inline_records]
        return ts[0] if len({P.inline_records[x] for x in ts}) == 1 else None

    def data_end(site, target=None):
        """Return the continuation past fixed data or an inline command stream."""
        if target is None: target = mem.at(site, rw(site + 1))
        if target in word_readers: return canon(site + 5)
        if target in pair_readers: return canon(site + 6)
        if target in P.inline_records: return _ppu_end(mem, site, P.inline_records[target])
        n = P.inline_fixed.get(target)
        if n is not None: return canon(site + 3 + n)
        end, operands = streams.get(target, (0, ()))
        skip = False
        for k in range(3, 259):
            b = canon(site + k)
            if not inrom(b): return None
            if skip:
                skip = False
                continue
            if rd(b) == end: return canon(b + 1)
            skip = rd(b) in operands
        return None

    # Some 32K MMC1 programs use BRK as an inline command dispatcher.
    # The IRQ prologue tests B, restores P and consumes PC+2 as a pointer.
    # Each service returns its argument length in A. Only infer the
    # continuation when every traced exit returns the same length.
    def brk_table():
        irq = P.vectors["IRQ"]
        if not (mem.mmc1 and 0x8000 <= irq <= 0xBFBF): return None
        start = mem.banked(irq, 0)
        def block(i, size):
            return bytes(rd(start + j) for j in range(i, i + size))
        # Match the stacked PC adjustment, indexed JSR trampoline and
        # final JMP through the advanced pointer. Zero-page slots vary.
        ptr, dest = rd(start + 13), rd(start + 29)
        if max(ptr, dest) == 255 or abs(ptr - dest) < 2: return None
        table = rw(start + 26)
        if not 0xC000 <= table <= 0xFFFD: return None
        if block(0, 13) != bytes.fromhex("68 48 29 10 d0 01 40 28 68 38 e9 01 85"): return None
        if block(13, 13) != bytes([ptr, 0x68, 0xe9, 0, 0x85, ptr+1, 0xa0, 0,
                                    0xb1, ptr, 0x0a, 0xaa, 0xbd]): return None
        if block(28, 3) != bytes([0x85, dest, 0xbd]) or rw(start + 31) != table + 1: return None
        if block(33, 4) != bytes([0x85, dest+1, 0xc8, 0x20]) or rw(start + 37) != irq + 62: return None
        carry = bytes([0x85, ptr, 0x90, 2, 0xe6, ptr+1])
        if block(39, 26) != (bytes([0x18, 0x65, ptr]) + carry +
                             bytes([0xa5, ptr, 0x18, 0x69, 1]) + carry +
                             bytes([0x6c, ptr, 0, 0x6c, dest, 0])): return None
        if any(prg[i:i + 0x8000] != prg[:0x8000] for i in range(0x8000, len(prg), 0x8000)):
            return None
        # A repeated 32K image also has the same bank-zero NMI.
        nmi = rw(0xFFFA)
        if mem.slot(nmi) is not None: P.vectors["NMI"] = mem.banked(nmi, 0)
        return start + 8, table, ptr

    command = brk_table()

    def brk_service(a):
        if not command or (a & 0xFFFF) > 0xFFFB: return None
        entry, table, ptr = command
        word = table + (rd(canon(a + 1)) * 2 & 255)
        if word > 0xFFFE: return None
        pc = rw(word)
        if not 0x8000 <= pc <= 0xBFF4: return None
        service = mem.banked(pc, 0)
        # Follow bounded control flow until all exits agree on A.
        # Calls may clobber A. Reject indirect exits and unsupported code.
        pending, seen, lengths = [(service, None)], set(), set()
        while pending:
            site, length = pending.pop()
            if (site, length) in seen: continue
            if len(seen) >= 256 or not inrom(site): return None
            seen.add((site, length))
            d = decode(site)
            if not d: return None
            n, op, mode, arg = d
            if op == "RTS":
                if length is None: return None
                lengths.add(length)
                continue
            if op in ENDS_FLOW: return None
            if op == "LDA" and mode == "imm": length = arg
            elif op in ("LDA", "ADC", "SBC", "AND", "ORA", "EOR", "PLA", "TXA", "TYA",
                        "JSR", "RRA", "SLO") or mode == "acc": length = None
            if mode == "rel": pending.append((branch_target(site, arg), length))
            pending.append((nxt(site, n), length))
        if len(lengths) != 1: return None
        size = lengths.pop()
        if (a & 0xFFFF) + 2 + size > 0xFFFF: return None
        resume = canon(a + 2 + size)
        if not inrom(resume): return None
        targets = (entry, service, resume)
        # A service can install the inline word as the NMI callback.
        # Require both its stores and the handler's indirect call.
        nmi = P.vectors["NMI"]
        if size == 2 and inrom(nmi) and (nmi & 0xffff) <= 0xbff2:
            slot = rd(service + 3)
            install = bytes([0xb1, ptr, 0x85, slot, 0xc8, 0xb1, ptr, 0x85, (slot+1)&255])
            if slot < 255 and bytes(rd(service+i) for i in range(9)) == install and (
                    rd(nmi + 11) == 0x6c and rw(nmi + 12) == slot):
                callback = rd(canon(a + 2)) | rd(canon(a + 3)) << 8
                if callback >= 0x8000:
                    targets += (mem.banked(callback, 0) if callback < 0xc000 else callback,)
        return targets

    def run(entries, joins):
        code, labels, calls, warns = {}, set(joins), set(), []
        P.blocked_entries = {}
        P.data_paths = set()
        P.pointer_pairs = {}     # both starts already decoded, verify after stack analysis
        fallthrough = set()      # conflicts reached along a real instruction path
        P.inline_cont = {}
        P.brk_services = {}
        P.ind_call = {}     # JMP (ind) used as JSR -> where it returns: see below
        P.resume = {}
        soft = set()     # reached by falling through a skip's operand
        unoff = set()    # where an unofficial opcode may be decoded
        nofall = set()   # branches that are always taken
        chain = {}       # those because of the code before them -> the addresses
                         # since then: another path into one of them undoes it
        skips = set()    # instructions with another entry in their operand
        tbl = set()      # ROM addresses read as data (LDA table,Y ...)
        work = list(entries)
        entries = set(entries)
        spec, spec_starts = [], set()    # unknown-bank candidates are checked after known paths
        maybe = set()    # starts in one of several banks: what runs into one shows it is none

        def inside_routine(t):
            # A guessed JSR into the middle of a push/pop sequence would
            # turn a data pull into a pull of the caller's return address.
            if not any(b in code and b + code[b][0] == t and code[b][1] not in ENDS_FLOW
                       and b not in nofall for b in range(t - 3, t)): return False
            for _ in range(16):
                if t not in code: break
                n, m, mode, _ = code[t]
                if m in ("PLA", "PLP"): return True
                if m in ENDS_FLOW or mode == "rel" or m in ("PHA", "PHP", "TXS", "TSX"): break
                t = nxt(t, n)
            return False

        def operand(t):
            return any(b in code and b + code[b][0] > t and code[b][1] not in SKIPS
                       for b in (t - 1, t - 2))

        def reached_linearly(pc):
            # Two inferred starts alone aren't evidence. Walk back through
            # consecutive guesses to a separately traced predecessor.
            while pc in inferred:
                prev = [b for b in range(pc - 3, pc) if b in code and nxt(b, code[b][0]) == pc]
                if len(prev) != 1: return False
                pc = prev[0]
                if (pc in spec_starts or pc in nofall or operand(pc)
                        or not _straight(mem, pc, code[pc])): return False
            return True

        def joined_skip(a, insn, hidden):
            # For example, CD A9 01 is CMP $01A9 or LDA #1. Both paths
            # must reach exactly the same traced instruction. Table and
            # dispatch entries are added to labels only after run().
            t = nxt(a, 1)
            if hidden != [t] or a in spec_starts or t in spec_starts: return False
            # A guessed pointer can itself be in the middle of a third
            # instruction. Don't promote it into a new native path.
            if operand(a) or (a in P.extra and a not in calls): return False
            if t not in labels and t not in entries: return False
            end = nxt(a, insn[0])
            return (end in code and nxt(t, code[t][0]) == end
                    and _straight(mem, a, insn) and _straight(mem, t, code[t]))

        def weak_entry(t, call):
            # MMC3 can map the same physical bytes into either 8K slot.
            # An alias or padding NOP alone is weak evidence of a routine.
            if t not in code:
                return (t ^ 0x2000) in code or (rd(t) in UNOFFICIAL and OPS[rd(t)][0] == "NOP")
            return call and t not in calls and inside_routine(t)

        def nop_lands(a):
            # an unofficial NOP ending where traced code starts (padding run
            # into a routine, e.g. ahead of the NMI handler) is no data
            o = OPS.get(rd(a))
            return o is not None and o[0] == "NOP" and (nxt(a, MODES[o[1]]) in labels or nxt(a, MODES[o[1]]) in entries)

        def nop_before_return(a):
            # Keep pointer-table validation and tracing consistent for a
            # one-byte unofficial NOP immediately before an RTS/RTI.
            o = OPS.get(rd(a))
            if rd(a) not in UNOFFICIAL or o is None or o[0] != "NOP": return False
            end = nxt(a, MODES[o[1]])
            following = decode(end) if inrom(end) else None
            return following is not None and following[1] in ("RTI", "RTS")
        while work or spec:
            if not work:
                candidates, call, known = spec.pop()
                valid = [t for t in candidates if not operand(t)]
                if known:
                    maybe.update(t for t in valid if t not in labels)
                    labels.update(valid); work += valid
                    if call: calls.update(valid)
                    continue
                if mem.mmc3:
                    strong = [t for t in valid if not weak_entry(t, call)]
                    valid = strong or valid
                for t in valid:
                    if t in entries: continue
                    labels.add(t)
                    if call: calls.add(t)
                    spec_starts.add(t)
                    work.append(t)
                continue
            a = start = work.pop()
            imm = None
            prev, last = (), None
            since = ()       # addresses after the load behind imm
            after_skip = False
            while inrom(a) and a not in code:
                if a in labels: prev = ()
                d = decode(a) if rd(a) not in UNOFFICIAL or a in unoff or a in labels or a in entries \
                    or nop_lands(a) or nop_before_return(a) else None
                if d is None:
                    msg = f"invalid opcode ${rd(a):02X} at ${a:04X} (path from ${start:04X})"
                    # A JAM halts the CPU: no game runs into one on purpose,
                    # so the path ends in data. Noted, not a warning.
                    if rd(a) in JAM: P.data_paths.add(msg + " (JAM: data, not code)")
                    else: warns.append(msg)
                    break
                n, m, mode, arg = d
                # Nothing executes from the PPU, APU or expansion registers
                # ($2000-$5FFF): a JMP / JSR there means the path is data.
                if m in ("JMP", "JSR") and mode == "abs" and 0x2000 <= arg < 0x6000:
                    P.data_paths.add(f"{m} ${arg:04X} at ${a:04X} (path from ${start:04X}) (data, not code)")
                    break
                # LDA #0 / .byte $2C / LDA #1: a BIT (or a 2-byte NOP) whose
                # operand is the next instruction, used to skip it. Kept as
                # code; skips are collected below and the translator jumps
                # past them.
                inner = [canon(a + i) for i in range(1, n) if canon(a + i) in code]
                if inner and m not in SKIPS:
                    if a not in maybe:
                        for x in maybe.intersection(inner):
                            del code[x]
                            inner.remove(x); labels.discard(x); calls.discard(x)
                    conflict = next((x for x in inner if code[x][1] not in SKIPS and x not in soft), None)
                    if conflict is not None and not joined_skip(a, d, inner):
                        if a != start: fallthrough.add(a)
                        elif a in P.extra: P.blocked_entries[a] = conflict
                        if a != start or start not in spec_starts: warns.append(f"overlapping instruction at ${a:04X}")
                        break
                code[a] = d
                if mem.full and m in ("STA", "STX", "STY", "INC", "DEC", "ASL", "LSR", "ROL", "ROR") \
                        and mode in ("abs", "abx", "aby") and arg >= 0x8000:
                    # The next fetch can come from another window. Mirrored
                    # switch stubs often end right at the write instruction.
                    load = code.get(a - 2)
                    selected = None
                    if load and m in ("STA", "STX", "STY") and load[1:3] == ("LD" + m[-1], "imm"):
                        v = (load[3] | 1) & rd(mem.at(a, arg)) if mem.d0rom else load[3]
                        selected = v & (mem.nbanks - 1)
                    P.resume[a] = []
                    for bank in range(mem.nbanks):
                        t = mem.banked((a + n) & 0xFFFF, bank)
                        if inrom(t) and (bank in (selected, mem.bank(a)) or rd(t - n) == rd(a) or
                                         rd(t) in (0x4C, 0x20, 0x60, 0x6C)):
                            P.resume[a].append(t)
                            labels.add(t)
                            work.append(t)
                if mem.mmc1 and a >> 16 and a & 0x3FFF >= 16 and m == "STA" and mode == "abs" and arg >= 0xE000:
                    # The fifth serial write of a bank switch that every bank holds
                    # at the same place: the next fetch comes from the new bank
                    # (Stealth ATF $8004). RTS or a jump out is the same everywhere.
                    here, nd = a & 0xC000, decode(canon(a + n))
                    if nd and nd[1] not in ("RTS", "RTI") and not (
                            nd[1] == "JMP" and (nd[2] == "ind" or nd[3] & 0xC000 != here)):
                        stub = bytes(rd(canon(a - 16 + i)) for i in range(19))
                        copies = [mem.banked(a & 0xFFFF, b) for b in range(mem.nbanks - 1)]
                        if all(stub[i] == 0x8D and stub[i + 2] >= 0xE0 for i in range(0, 17, 4)) \
                                and stub[3:16:4] == b"JJJJ" and all(
                                bytes(rd(canon(c - 16 + i)) for i in range(19)) == stub for c in copies):
                            P.resume[a] = [canon(c + n) for c in copies]
                            labels.update(P.resume[a])
                            work += P.resume[a]
                if after_skip: soft.add(a)
                after_skip = m in SKIPS
                if rd(a) in UNOFFICIAL or rd(a) in UNOFFICIAL_FLOW: unoff.add(nxt(a, n))
                if mode == "rel" and branch_target(a, arg) == nxt(a, 3): unoff.add(nxt(a, 2))
                if mode == "rel":
                    t = branch_target(a, arg); labels.add(t); work.append(t)
                elif m in ("JMP", "JSR") and mode == "abs":
                    guess = mem.ux and mem.at(a, arg) is None and P.xbank.get(a) is None
                    candidates = targets(a, arg)
                    if mem.at(a, arg) is None: candidates = [t for t in candidates if t not in P.cases]
                    # one of several banks: after the known paths, too (Greg Norman's
                    # Golf Power $DC22: in one of them $A8E0 is in a JSR's operand)
                    several = not guess and len(candidates) > 1
                    if (guess or several) and candidates: spec.append((candidates, m == "JSR", several))
                    elif mem.ux and not mem.mmc3 and candidates and mem.at(a, arg) is None:
                        # banks often start with the same routines (Godzilla $8004): the
                        # others may be called from code that isn't found
                        spec.append(([t for t in (mem.banked(arg, b) for b in range(mem.nbanks - 1))
                                      if t not in candidates and t not in P.cases and call_candidate(t)], m == "JSR", False))
                    sure = [mem.banked(arg, b) for b in sorted({*P.start.get(a, ()), *P.xseen.get(a, ())})] if guess else []
                    for t in sure + [t for t in candidates if t not in sure]:
                        if (guess and t not in entries and t not in sure) or several: continue
                        labels.add(t)
                        work.append(t)
                        if m == "JSR": calls.add(t)
                if m == "BRK" and mem.mmc1:
                    service = brk_service(a)
                    if service:
                        P.brk_services[a] = service
                        labels.update(service)
                        work.extend(service)
                        break
                    # Do not generate a native interrupt and continuation
                    # for every pair of bytes in a zero-filled PRG region.
                    # Other explicit entry points still start their own walk.
                    if (a & 0xFFFF) <= 0xFFF8 and all(
                            inrom(canon(a + k)) and rd(canon(a + k)) == 0 for k in range(1, 8)):
                        break
                    # The MMC1 IRQ handler advances the stacked PC past the
                    # BRK signature byte before RTI, so continue after it.
                    t = canon(a + 2)
                    labels.add(t); work.append(t)
                    break
                # LDA #>ret / PHA / LDA #<ret / PHA / JMP (ptr) with ret + 1 the
                # next instruction: an indirect JSR. The code after it runs.
                if m == "JMP" and mode == "ind" and inrom(a - 6) \
                        and [rd(a - k) for k in (6, 4, 3, 1)] == [0xA9, 0x48, 0xA9, 0x48] \
                        and (rd(a - 5) << 8 | rd(a - 2)) + 1 == (a + 3) & 0xFFFF:
                    P.ind_call[a] = c = nxt(a, n); labels.add(c); work.append(c)
                # the same with the return address read from a word in ROM, here
                # the loop to go back to (Duck Tales 2 $8384: $8366)
                elif m == "JMP" and mode == "ind" and inrom(a - 8) \
                        and [rd(a - k) for k in (8, 5, 4, 1)] == [0xAD, 0x48, 0xAD, 0x48] \
                        and rw(a - 7) == rw(a - 3) + 1 and rw(a - 3) >= 0x8000:
                    w = mem.at(a, rw(a - 3))
                    c = mem.at(a, (rw(w) + 1) & 0xFFFF) if w is not None else None
                    if c is not None and inrom(c):
                        P.ind_call[a] = c; labels.add(c); work.append(c)
                if m in ENDS_FLOW: break
                # (its own edge into a branch to itself brings no other flags)
                own = (a,) if mode == "rel" and branch_target(a, arg) != a else ()
                # LDx #imm followed by a branch on Z/N is unconditional
                if mode == "rel" and imm is not None and a not in labels and a not in entries and (
                        (m == "BNE" and imm) or (m == "BEQ" and not imm) or
                        (m == "BPL" and imm < 0x80) or (m == "BMI" and imm >= 0x80)):
                    nofall.add(a); chain[a] = since + own; break
                # BCC x / BCS y (or any opposite pair, also with other
                # branches between: BMI / BEQ / BPL) never falls through
                if mode == "rel" and OPPOSITE[m] in [x for x, _ in prev]:
                    k = max(i for i, (x, _) in enumerate(prev) if x == OPPOSITE[m])
                    nofall.add(a); chain[a] = tuple(x for _, x in prev[k + 1:]) + own; break
                # nor a branch onto a table the code reads (LDA tbl,Y / BNE
                # back, with the table right after): it can't be code. A base
                # before the table (LDA tbl-1,X) can be the RTS after a loop,
                # or its tail (Gun Nac $89D4, 25 bytes before the notes).
                if mode == "rel" and nxt(a, n) in tbl and rd(nxt(a, n)) != 0x60 and not (
                        last in ("DEX", "DEY", "DEC") and rd(nxt(a, n)) not in UNOFFICIAL and decode(nxt(a, n))):
                    nofall.add(a); break
                if m in TBL_READS and mode in ("abx", "aby"):
                    t = mem.at(a, arg)
                    if t is not None and inrom(t): tbl.add(t)
                prev, last = prev + ((m, a),) if mode == "rel" else (), m
                # Stores leave the load's N and Z flags intact. Do not
                # propagate through a join with a different incoming value.
                if mode == "imm" and m in ("LDA", "LDX", "LDY"):
                    imm, since = arg, ()
                elif m not in ("STA", "STX", "STY") or a in labels or a in entries:
                    imm = None
                else: since += (a,)
                tgt = inline_callee(a, arg) if m == "JSR" else None
                if m == "JSR" and (tgt in P.inline or tgt in P.inline_fixed or tgt in P.inline_records):
                    c = data_end(a, tgt)
                    if c is not None:
                        P.inline_cont[a] = c; labels.add(c); work.append(c)
                    if c is not None or tgt not in P.inline_records: break
                a = nxt(a, n)
                if m == "JSR" and mem.at(a, arg) in P.engines: break   # inline table follows
        # Either path may have been traced first. Mark the join as an entry
        # so the translator cannot fuse flags across the alternate path.
        for a, (n, m, _, _) in code.items():
            hidden = [canon(a + i) for i in range(1, n) if canon(a + i) in code]
            if not hidden: continue
            if m in SKIPS or joined_skip(a, code[a], hidden):
                skips.add(a)
                labels.add(nxt(a, n))
            elif any(code[x][1] not in SKIPS and x not in soft for x in hidden):
                t = hidden[0]
                if (len(hidden) == 1 and not operand(a)
                        and a not in spec_starts and t not in spec_starts
                        and ((a in inferred and t not in P.extra and t in labels)
                             or (t in inferred and a not in P.extra)
                             or (a in inferred and t in inferred and reached_linearly(a)))):
                    P.pointer_pairs[a] = t
                else:
                    warns.append(f"overlapping instruction at ${a:04X}")
        for a in fallthrough: P.blocked_entries.pop(a, None)
        P.nofall, P.skips, P.chain = nofall, skips, chain
        return code, labels, calls, warns

    def command_stream(code, start, jump):
        """A reader advances the inline pointer. CMP #end / BNE skips
        the JMP (pointer) until the terminator is read. Command branches
        that call the reader again consume a literal operand."""
        ptr = code[jump][3]
        reader, operands = None, set()
        a = start
        while a < jump and a in code:
            n, m, mode, arg = code[a]
            if m == "JSR":
                r = mem.at(a, arg)
                if r in code and code[r] == (2, "LDY", "imm", 0) and \
                        code.get(r + 2) == (2, "LDA", "izy", ptr) and \
                        code.get(r + 4) == (2, "INC", "zp", ptr):
                    reader = code[a]
            if reader and (m, mode) == ("CMP", "imm") and a + 2 in code:
                _, branch, _, offset = code[a + 2]
                if branch == "BEQ" and code.get(branch_target(a + 2, offset)) == reader:
                    operands.add(arg)
                if branch == "BNE" and branch_target(a + 2, offset) == jump + 3:
                    return arg, operands
            a = nxt(a, n)

    def reads_inline_word(code, t):
        """Copy a literal word and jump to stacked PC + 3, not to the word."""
        seq = _ops(code, t, 20)
        if len(seq) != 20 or seq[0][:2] != ("STA", "abs"): return False
        if seq[2][:2] != ("STA", "zp") or seq[7][:2] != ("STA", "zp"): return False
        save, pc, dest = seq[0][2], seq[2][2], seq[7][2]
        if abs(pc - dest) < 2 or not 0x100 <= save < 0x200: return False
        return seq == [
            ("STA", "abs", save), "PLA", ("STA", "zp", pc), "PLA", ("STA", "zp", pc + 1),
            ("LDY", "imm", 1), ("LDA", "izy", pc), ("STA", "zp", dest), "INY",
            ("LDA", "izy", pc), ("STA", "zp", dest + 1),
            "SEC", "TYA", ("ADC", "zp", pc), ("STA", "zp", pc),
            ("LDA", "zp", pc + 1), ("ADC", "imm", 0), ("STA", "zp", pc + 1),
            ("LDA", "abs", save), ("JMP", "ind", pc)]

    def is_engine(code, t):
        if _rts_dispatcher(code, mem, t): return True
        stub = t
        # A fixed-bank JMP stub can forward the caller's stacked PC to
        # a word-table dispatcher. Verify the index and both pointer reads.
        if mem.mmc3 and t in code and code[t][1:3] == ("JMP", "abs"):
            body = _ops(code, mem.at(t, code[t][3]), 15)
            if len(body) < 14 or body[4][:2] != ("STA", "zp"): return False
            ptr = body[4][2]
            head = [("ASL", "acc", None), "TAY", "INY", "PLA", ("STA", "zp", ptr),
                    "PLA", ("STA", "zp", ptr + 1), ("LDA", "izy", ptr)]
            # Low byte kept on the stack (PHA/PLA) or in X (Adventure Island 3).
            return body == head + [
                "PHA", "INY", ("LDA", "izy", ptr), ("STA", "zp", ptr + 1), "PLA",
                ("STA", "zp", ptr), ("JMP", "ind", ptr)] or body[:14] == head + [
                "TAX", "INY", ("LDA", "izy", ptr), ("STA", "zp", ptr + 1),
                ("STX", "zp", ptr), ("JMP", "ind", ptr)]
        # Other boards: a vector table of JMPs (Bionic Commando $D6A0).
        if t in code and code[t][1:3] == ("JMP", "abs"): t = mem.at(t, code[t][3])
        a, pla, balance = t, 0, 0
        for i in range(36):
            if a not in code: return False
            n, m, mode, arg = code[a]
            if m == "PLA": pla += 1; balance += 1
            if m == "PHA": balance -= 1
            # Longer dispatchers can save and restore X/Y while fetching
            # the inline target. Require exactly one net return-address pull.
            if i >= 24 and (mode == "rel" or m == "JSR"): return False
            if m == "JMP" and mode == "ind" and pla >= 2:
                if i >= 24 and (balance != 2 or pla < 4): return False
                stream = command_stream(code, t, a)
                if stream is None: return True
                streams[stub] = stream
                return False
            if m in ENDS_FLOW: return False
            a = nxt(a, n)
        return False

    def is_inline(code, t):
        """PLA / STA p / PLA / STA p+1 (in either order), then a JMP (p)"""
        seq, a = [], t
        for _ in range(4):
            if a not in code: return False
            seq.append(code[a]); a = nxt(a, code[a][0])
        if [x[1:3] for x in seq] != [("PLA", "imp"), ("STA", "zp")] * 2 or abs(seq[1][3] - seq[3][3]) != 1:
            return False
        p = min(seq[1][3], seq[3][3])
        seen, work = set(), [t]
        while work and len(seen) < 64:
            a = work.pop()
            if a in seen or a not in code: continue
            seen.add(a)
            n, m, mode, arg = code[a]
            if m == "JMP" and mode == "ind" and arg == p: return True
            if mode == "rel": work.append(branch_target(a, arg))
            work.extend(P.resume.get(a, ()))
            if m == "JMP" and mode == "abs" and mem.at(a, arg) is not None: work.append(mem.at(a, arg))
            if m not in ENDS_FLOW: work.append(nxt(a, n))
        return False

    def inline_skip(code, t):
        """TSX, then LDA #n ... STA $0101,X (or $0103,X inside a helper the
        routine calls): the return address is moved past n inline bytes.
        -> n, or None"""
        # A routine can save registers in zero page before consuming
        # the caller's return PC. Don't look through branches or pushes.
        a = _return_body(code, mem, t)
        if a in code and code[a][1] == "PLA":
            size = _adjusted_return(code, a, mem)
            if size: return size
        # JSR to a helper that pulls its own return, then moves the one
        # under it: the bytes follow the JSR to t (Gauntlet 2 $FD94: JSR $FE40)
        j = t
        while code.get(j, (0, ""))[1:3] in (("STA", "zp"), ("STX", "zp"), ("STY", "zp")): j = nxt(j, 2)
        if code.get(j, (0, ""))[1] == "JSR":
            h = mem.at(j, code[j][3])
            s = _ops(code, h, 4)
            if len(s) == 4 and s[0] == s[2] == "PLA" and s[1][:2] == ("STA", "zp") \
                    and s[3] == ("STA", "zp", s[1][2] + 1):
                for _ in range(4): h = nxt(h, code[h][0])
                if h in code and code[h][1] == "PLA":
                    size = _adjusted_return(code, h, mem)
                    if size: return size
        # depth: bytes pushed since t; TSX / LDA $0101+depth,X ... CLC / ADC #n /
        # STA $0101+depth,X moves the return in place (Chip 'n Dale 2: JSR $F001
        # -> JSR $C576 / PHA / TSX / ADC #2 / STA $0104,X)
        # NES Open $D372: Y counts the bytes read, TYA / CLC / ADC zp / TSX / STA $0102,X
        a, tsx, imm, back, depth, sx, adc, av, yv = t, False, None, None, 0, None, None, None, None
        for _ in range(128):     # WCW $8011 moves it after two other calls
            if a not in code: return None
            n, m, mode, arg = code[a]
            # Pull the return PC into a zero-page pair, add a fixed
            # length with carry, and push the adjusted PC high byte first.
            if m == "PLA" and back is None and a - t <= 8:
                seq = [code.get(a + k, (0, "", "", None))[1:]
                       for k in (1, 3, 4, 6, 8, 9, 11, 12, 14, 16, 17, 18)]
                lo, skip = seq[0][2], seq[5][2]
                if lo is not None and skip and seq == [
                        ("STA", "zp", lo), ("PLA", "imp", None), ("STA", "zp", lo + 1),
                        ("LDA", "zp", lo), ("CLC", "imp", None), ("ADC", "imm", skip),
                        ("TAY", "imp", None), ("LDA", "zp", lo + 1), ("ADC", "imm", 0),
                        ("PHA", "imp", None), ("TYA", "imp", None), ("PHA", "imp", None)]:
                    return skip
            prev, adc = adc, None
            clc = code.get(a - 1, (0, ""))[1] == "CLC"
            if m == "TSX": tsx, sx, adc = True, depth, prev
            # X no longer S (Pacmania $EC5F: TSX / TXA / SBC #7 / TAX / STA $0101,X)
            elif m in ("TAX", "LDX", "INX", "DEX"): tsx = False
            elif m in ("PHA", "PHP"): depth += 1
            elif m in ("PLA", "PLP"): depth -= 1
            elif m == "ADC" and mode == "imm" and clc: adc = arg
            elif m == "ADC" and mode == "zp" and clc and av: adc = av
            if m == "LDY": yv = arg if mode == "imm" else None
            elif m in ("INY", "DEY") and yv is not None: yv += 1 if m == "INY" else -1
            elif m == "TAY": yv = None
            if m == "TYA": av = yv
            elif m == "LDA": av = arg if mode == "imm" else None
            elif m in ("PLA", "TXA", "ADC", "SBC", "AND", "ORA", "EOR", "ASL", "LSR", "ROL", "ROR"): av = None
            if m == "TSX": pass
            elif m == "LDA" and mode == "imm": imm = arg
            elif m == "STA" and mode == "abx" and tsx and prev and arg == 0x0101 + sx:
                return prev
            elif m == "STA" and mode == "abx" and tsx and imm and arg == (0x0103 if back else 0x0101):
                return imm
            # INC of the return low byte skips one inline byte (Dragon Warrior 2
            # $FE97: PHA / PHP / JSR $FF0E / TSX / INC $0105,X)
            # shortcut: counts one INC only, extend if a routine INCs twice for 2 bytes
            elif m == "INC" and mode == "abx" and tsx and arg == 0x0101 + sx:
                return 1
            elif m == "JSR" and back is None and mem.at(a, arg) is not None:
                back, a, depth = nxt(a, n), mem.at(a, arg), depth + 2
                continue
            elif m == "RTS" and back is not None:
                a, back, depth = back, None, depth - 2
                continue
            elif m == "JMP" and mode == "abs" and mem.at(a, arg) is not None:
                a = mem.at(a, arg)
                continue
            elif m in ENDS_FLOW: return None
            a = nxt(a, n)
        return None

    roots = [P.vectors["NMI"], P.vectors["RESET"]]
    roots.extend(t for t in P.nmis[1:] if inrom(t))
    if inrom(P.vectors["IRQ"]): roots.append(P.vectors["IRQ"])   # scanline IRQ / BRK
    P.roots = roots
    entries = roots + [a for a in extra if inrom(a)]
    P.extra = set(entries[len(roots):])
    P.dispatch = {}
    P.pushed = set()
    P.nmi_handlers = set()
    history = []
    while True:
        extra = [w for tg in P.tables.values() for w in tg]
        extra += [w for tg in P.dispatch.values() for w in tg]
        starts = entries + extra + sorted(P.pushed)
        joins = set()
        while True:
            code, labels, calls, warns = run(starts, joins)
            # A load traced first may have made a branch look unconditional
            # before the other path reached it. Recheck with the join known.
            retry = set()
            for a in P.skips:
                if code[a][1] in SKIPS: continue
                t = end = nxt(a, code[a][0])
                while t in code and code[t][1] in ("STA", "STX", "STY"):
                    t = nxt(t, code[t][0])
                if t in P.nofall: retry.add(end)
            # Little Samson $80A2: BEQ / BNE, and a BCC to the BNE traced later
            retry.update(x for c in P.chain.values() for x in c if x in labels)
            if retry <= joins: break
            joins.update(retry)
        # LDA #>ret / PHA / LDA #<ret / PHA: a return address pushed by hand
        # (JMP (ptr) as a call); the RTS that pulls it goes to ret + 1
        pushed = set()
        for a, d in code.items():
            seq, b = [], a
            for _ in range(4):
                if b not in code: break
                seq.append(code[b]); b = nxt(b, code[b][0])
            if len(seq) == 4 and [x[1:3] for x in seq] == [("LDA", "imm"), ("PHA", "imp")] * 2:
                v = mem.at(a, ((seq[0][3] << 8 | seq[2][3]) + 1) & 0xFFFF)
                if v is not None and inrom(v): pushed.add(v)
        if P.nmi_ram is not None:
            P.nmi_handlers |= _ram_vector_targets(code, mem, P.nmi_ram)
            pushed |= P.nmi_handlers
        P.ram_ptr_handlers = _ram_ptr_handlers(P, code)
        pushed |= P.ram_ptr_handlers
        ramcode = _ram_copies(code, mem)
        engines = P.engines | {t for t in calls if is_engine(code, t)}
        word_readers.update(t for t in engines if reads_inline_word(code, t))
        engines -= word_readers
        inline = P.inline | streams.keys() | word_readers | {
            t for t in calls if t not in engines and is_inline(code, t) and not _pushed_skip(code, mem, t)}
        pairs, helpers = _mmc3_pair_setters(code, mem) if mem.mmc3 else ({}, {})
        if helpers:
            for t in inline:
                reader = _mmc3_pair_reader(code, t, helpers)
                if reader: pair_readers[t] = reader
        inline_fixed = dict(P.inline_fixed)
        records = dict(P.inline_records)
        for t in calls:
            if t not in engines and t not in inline and t not in inline_fixed:
                n = _ppu_args(code, t) or _str_args(code, t) or _task_lib_args(mem, t) or _counted_words(mem, t)
                if n in ("records", "neg", "str2", "words"):
                    records[t] = n
                    continue
                n = n or inline_skip(code, t) or _pushed_skip(code, mem, t)
                if n: inline_fixed[t] = n
        # JSR with the bank unknown: when every bank traced at the operand
        # skips the same n bytes, the unbanked operand is the key (WCW $C91F:
        # JSR $8011 / .word $90D2, the helper $DF5D moves the return)
        for t in {d[3] for a, d in code.items() if d[1] == "JSR" and d[3] >= 0x8000 and mem.at(a, d[3]) is None}:
            sizes = {inline_skip(code, v) for v in (mem.banked(t, b) for b in range(mem.nbanks)) if v in code}
            if len(sizes) == 1 and None not in sizes: inline_fixed[t] = sizes.pop()
        # starts reached from their own view, not only by calls from another slot
        near = {*entries, *extra, *pushed}
        for a, (n, m, mode, arg) in code.items():
            if mode == "rel": near.add(branch_target(a, arg))
            elif m in ("JMP", "JSR") and mode == "abs": near.add(mem.at(a, arg))
            if m not in ENDS_FLOW: near.add(nxt(a, n))
        tables, cases = {}, set()
        for c in sorted(a for a, d in code.items() if d[1] == "JSR" and mem.at(a, d[3]) in engines):
            t, tg = nxt(c, 3), []
            if _rts_dispatcher(code, mem, mem.at(c, code[c][3])):
                # words are case - 1; $00xx (the BEQ) and $FFFF are unused cases
                while (t & 0xFFFF) <= 0xFFF9 and inrom(t) and t not in code \
                        and not any(t <= x < t + 2 for x in tg):
                    w = None if rw(t) < 0x100 or rw(t) == 0xFFFF else mem.at(c, rw(t) + 1)
                    if w is None and rw(t) >= 0x100 and rw(t) != 0xFFFF or w is not None and not inrom(w): break
                    if w is not None: tg.append(w)
                    t = canon(t + 2)
                tables[c] = tg
                continue
            # Some dispatchers push the continuation from a word immediately
            # after their inline cases. That word holds return PC minus one.
            stop = None
            for b in range(c - 12, c - 7):
                if b not in code or code[b][1:3] != ("LDA", "abs"): continue
                hi = code[b][3]
                if (hi >= 0x8001 and code.get(b + 3) == (1, "PHA", "imp", None) and
                        code.get(b + 4) == (3, "LDA", "abs", hi - 1) and
                        code.get(b + 7) == (1, "PHA", "imp", None)):
                    stop = mem.at(c, hi - 1)
            # A bounded table gives much stronger bank evidence than a
            # single plausible opcode. Score the distinct cases together.
            bank = None
            if mem.kind in ("uxrom", "firehawk") and c < 0x10000 and stop and t < stop <= min(t + 512, 0xFFFA) \
                    and (stop - t) % 2 == 0:
                cases = {rw(i) for i in range(t, stop, 2) if mem.slot(rw(i)) is not None}
                if len(cases) >= 4:
                    scores = [sum(call_candidate(mem.banked(w, b)) for w in cases)
                              for b in range(mem.nbanks - 1)]
                    best = max(scores, default=0)
                    if best * 2 > len(cases) and scores.count(best) == 1:
                        bank = scores.index(best)
            # the banks mapped at the call (Godzilla 2 $FE11: LDA #6 / JSR SetPRG)
            mapped = sorted(b for b, in P.dbank.get(c) or () if b is not None) if mem.ux and not mem.mmc3 else []
            # or a table with the bank of each case (Ski or Die $E562: LDA $E582,Y /
            # JSR SetPRG / TYA / JSR W)
            column = next((mem.at(b, code[b][3]) for b in range(c - 4, c - 10, -1) if b in code and code[b][1] == "LDA"
                           and code[b][2] in ("abx", "aby") and code.get(b + 3, (0, ""))[1] == "JSR"), None)
            while (t & 0xFFFF) <= 0xFFF9 and inrom(t):
                if tg and (t in code and t in near or t == stop): break
                w = mem.at(c, rw(t))
                # a call for another bank lands in the table (Metroid $8058), or the
                # table ends: not yet when its first case is further on
                if t in code and tg and not any(t < x < t + 256 for x in tg) \
                        and not (w is not None and inrom(w) and (w in code or call_candidate(w, 250))): break
                if w is None and bank is not None:
                    w = mem.banked(rw(t), bank)
                if w is None and mem.ux and not mem.mmc3 and mem.slot(rw(t)) is not None:
                    # a case in the switchable half, called from the fixed bank:
                    # its bank is only known at run time, so trace every bank
                    # where the address holds code (Castlevania's stage tables)
                    # (only the bank holding most of the traced code: the others
                    # collide with entries.txt code, e.g. the sound driver's bank)
                    cnt = {}
                    for x in code:
                        if x >> 16: cnt[(x >> 16) - 1] = cnt.get((x >> 16) - 1, 0) + 1
                    top = max(cnt.values(), default=0)
                    cand = [v for v in (mem.banked(rw(t), b) for b in range(mem.nbanks - 1) if cnt.get(b, 0) == top)
                            if call_candidate(v)]
                    # none there: the banks that hold code at that address (a
                    # mixed table: Castlevania's object cases at $E95C)
                    cand = cand or [v for v in (mem.banked(rw(t), b) for b in range(mem.nbanks - 1))
                                    if call_candidate(v)]
                    own = rd(column + (t - c - 3) // 2) if column is not None and inrom(column + 256) else mem.nbanks
                    if own < mem.nbanks and call_candidate(v := mem.banked(rw(t), own), 250): cand.append(v)
                    elif len(mapped) == 1: cand.append(mem.banked(rw(t), mapped[0]))
                    if not cand: break
                    tg += [v for v in dict.fromkeys(cand) if v not in tg]; t = canon(t + 2)
                    continue
                if w is None or not inrom(w) or c + 3 <= w < t + 2: break
                if tg and any(t <= x < t + 2 for x in tg): break
                tg.append(w); t = canon(t + 2)
            tables[c] = tg
            cases.update(range(c + 3, t))
        dispatch = _find_dispatch(code, engines, tables, decode, mem, P.dbank)
        paired = set()
        if mem.mmc3:
            jumps = {t: _mmc3_inline_jump(code, mem, t)
                     for t, size in P.inline_fixed.items() if size == 3}
            jumps.update(pair_readers)
            for site in sorted(P.inline_cont):
                helper = jumps.get(mem.at(site, code[site][3]))
                if helper is None or (site & 0x1FFF) > 0x1FFA: continue
                jump, saved = helper
                bank, addr = 2 * rd(site + 3), rw(site + 4)
                if bank + 1 >= mem.nbanks or mem.slot(addr) is None: continue
                if saved is not None and mem.slot(saved) is not None and \
                        rd(mem.banked(saved, bank + mem.slot(saved))) == bank // 2:
                    paired.add(bank)
                dest = mem.banked(addr, bank + mem.slot(addr))
                targets_at_jump = dispatch.setdefault(jump, [])
                if dest not in targets_at_jump: targets_at_jump.append(dest)
        # targets only accumulate: once traced, code can make a later walk
        # stop earlier, which must not drop what it found before
        for site, tg in P.dispatch.items():
            if site in code:
                dispatch[site] = tg + [t for t in dispatch.get(site, []) if t not in tg]
        xbank = _bank_flow(P, code, engines, tables, dispatch, paired) if uxrom else {}
        setters = _mmc3_bank_setters(code, mem, labels) if mem.mmc3 else {}
        if setters or pairs:
            # Only use a selector on the sole incoming path.
            for site, (_, op, mode, target) in code.items():
                if op not in ("JSR", "JMP") or mode != "abs" or site in labels or site in entries: continue
                if not 0xC003 <= site <= 0xFFFF or mem.slot(target) is None: continue
                prev = code.get(site - 3)
                if not prev or prev[1:3] != ("JSR", "abs"): continue
                effect = setters.get(prev[3])
                if prev[3] in pairs:
                    slot = mem.slot(target)
                    effect = (slot, pairs[prev[3]] + slot)
                if effect and effect[0] == mem.slot(target) and xbank.get(site) is None:
                    xbank[site] = frozenset({effect[1]})
        dbank = P.dbank_new if uxrom else {}
        start = {**P.start, **P.start_new} if uxrom else {}
        wram = _wram_copy(code, mem, P.izy_bank) if uxrom else None
        # bank sets only grow between rounds; "unknown" only if never known
        for new, old in ((xbank, P.xbank), (dbank, P.dbank)):
            for site, bk in old.items():
                if site not in code: continue
                n = new.get(site)
                new[site] = bk if n is None else n if bk is None else n | bk
        hints = _pair_leaves(code, labels.union(entries), pairs, mem, decode, xbank) if pairs else {}
        if hints == pair_hints and engines == P.engines and tables == P.tables and dispatch == P.dispatch \
                and xbank == P.xbank and dbank == P.dbank and start == P.start and pushed <= P.pushed \
                and ramcode == P.ramcode and inline == P.inline and inline_fixed == P.inline_fixed \
                and records == P.inline_records and (mem.wram_code or wram) == mem.wram_code: break
        # A guessed bank or inline case can expose code that invalidates
        # that very guess on the next pass. Stop on an exact cycle, keeping
        # the inputs used to trace this code rather than the next guesses.
        state = (engines, tables, dispatch, xbank, dbank, start, P.pushed | pushed,
                 ramcode, inline, inline_fixed, records, mem.wram_code or wram, hints)
        if state in history:
            warns.append("bank or jump-table analysis repeated a previous state; verify dynamic targets")
            break
        history.append(state)
        pair_hints = hints
        P.engines, P.tables, P.dispatch, P.xbank, P.dbank, P.start, P.cases = engines, tables, dispatch, xbank, dbank, start, cases
        P.pushed |= pushed
        P.ramcode, P.inline, P.inline_fixed = ramcode, inline, inline_fixed
        P.inline_records = records
        mem.wram_code = mem.wram_code or wram      # once found, kept

    for tg in P.tables.values(): labels.update(tg)
    for tg in P.dispatch.values(): labels.update(tg)
    labels.update(P.pushed)
    # Keep conflicts backed by actual control flow, even if an inferred
    # pointer also named the same address.
    P.blocked_entries = {a: t for a, t in P.blocked_entries.items()
                         if a not in code and a not in labels and a not in roots}
    labels.update(entries)
    P.code, P.labels, P.calls, P.warnings = code, labels, calls, warns
    P.rd, P.rw = rd, rw
    traced = {a & 0xFFFF for a in code if a >> 16}
    P.unresolved_calls = set()
    for site, bk in sorted(P.xbank.items()):
        # a target traced in some bank (entries.txt) is found at run time
        if bk is None and code[site][3] not in traced:
            P.unresolved_calls.add(code[site][3])
            warns.append(f"${site:04X}: bank mapped at this call into $8000-$BFFF not known; not traced")
    # the NMI handler's own code: the translator treats its pulls below the
    # interrupt frame as leaving the interrupted routine (see nes2msxtr)
    P.nmi_body, work = set(), [t for t in P.nmis if inrom(t)] or sorted(P.nmi_handlers) or [P.vectors["NMI"]]
    while work:
        a = work.pop()
        while a in code and a not in P.nmi_body:
            P.nmi_body.add(a)
            n, m, mode, arg = code[a]
            # A fresh stack abandons the interrupt frame: the main program from there on.
            if m == "TXS" and code.get(a - 2, ())[1:3] == ("LDX", "imm"): break
            if m == "JMP" and mode == "ind":
                work.extend(P.dispatch.get(a, ()))
                work.extend(_vector_handlers(P, a, arg))
                if arg < 0x2000: work.extend(_ram_vector_targets(code, mem, arg - 1))
            if mode == "rel": work.append(branch_target(a, arg))
            if m == "JMP" and mode == "abs" and mem.at(a, arg) is not None: work.append(mem.at(a, arg))
            if m in ENDS_FLOW or a in P.nofall or (m == "JSR" and mem.at(a, arg) in P.engines): break
            a = P.inline_cont.get(a, nxt(a, n))
    _stack_depth(P)
    P.alternates = {}
    for a, t in P.pointer_pairs.items():
        if _native_alternate(P, a, t, has_wram):
            P.alternates[a] = t
            # Only the operand and join acquire incoming edges. The outer
            # instruction may still fuse with its single predecessor.
            P.labels.update((t, nxt(a, code[a][0])))
            if code[a][1] != "JMP": P.skips.add(a)
        else:
            warns.append(f"overlapping instruction at ${a:04X}")
    return P


def _native_alternate(P, a, t, has_wram):
    """Check both decoded paths without adding speculative instructions."""
    def ordinary_entry(pc):
        return (pc in P.code and P.depth.get(pc) == 0 and pc not in P.stack_conflicts
                and pc not in P.nmi_body and pc not in P.dispatch)

    def returns_normally(target):
        # A JSR can skip an alternate entry in its operand only when
        # every path through this short fixed-ROM leaf returns normally.
        pending, seen = [target], set()
        while pending:
            pc = pending.pop()
            if pc in seen: continue
            if len(seen) >= 32 or not ordinary_entry(pc) or pc in P.nofall: return False
            seen.add(pc)
            n, op, mode, arg = P.code[pc]
            if op == "RTS":
                if pc in P.neg_rts or pc in P.shared_returns: return False
                continue
            if mode == "rel":
                dst = branch_target(pc, arg)
                if dst <= pc: return False
                pending.append(dst)
            elif mode not in ("imm", "acc", "imp", "zp") or not _straight(P.mem, pc, P.code[pc]):
                return False
            if pc + n > 0xffff: return False
            pending.append(pc + n)
        return True

    end = nxt(a, P.code[a][0])
    if nxt(t, P.code[t][0]) != end or not ordinary_entry(end): return False
    for pc in (a, t):
        if not ordinary_entry(pc) or pc in P.nofall: return False
        _, op, mode, arg = P.code[pc]
        if mode == "rel":
            if not ordinary_entry(branch_target(pc, arg)): return False
        elif op == "JMP" and mode == "abs":
            if not ordinary_entry(P.mem.at(pc, arg)): return False
        elif op == "JSR" and pc == a:
            if not (0xc000 <= pc < end <= 0xffff and arg >= 0xc000): return False
            if pc in P.inline_cont or not returns_normally(P.mem.at(pc, arg)): return False
        elif pc == t and op == "RTS":
            if pc in P.neg_rts or pc in P.shared_returns: return False
        elif op == "SBC" and mode == "imm":
            # Includes the already decoded $EB alias. Don't let it seed a trace.
            continue
        elif op in ("STA", "STX", "STY") and mode == "abs" and arg >= 0x4020:
            if has_wram and 0x6000 <= arg < 0x8000: continue
            if not P.mem.mmc3 or arg < 0x8000: return False
            # Mirroring and IRQ writes leave PRG alone. Bank registers
            # require a continuation in fixed code. $A001 is ignored.
            if 0xA000 <= arg < 0xC000 and arg & 1: return False
            if arg < 0xA000 and (P.mode1 or not 0xC000 <= pc < end <= 0xFFFF): return False
        elif not _straight(P.mem, pc, P.code[pc]): return False
    # An immediate load may already have pruned the other branch. Keep
    # the warning unless both continuations are still available.
    while end in P.code and P.code[end][1] in ("STA", "STX", "STY"):
        end = nxt(end, P.code[end][0])
    return end not in P.nofall


def _vector_handlers(P, site, ptr):
    """Follow an interrupt vector installed by a separate indexed word
    loader. Only use already traced targets visible in the handler bank."""
    code, mem = P.code, P.mem
    if ptr >= 0xFF: return
    for a, (_, m, mode, table) in code.items():
        if m != "LDA" or mode not in ("abx", "aby") or a >> 16 != site >> 16: continue
        if code.get(a + 3) != (2, "STA", "zp", ptr) or \
                code.get(a + 5) != (3, "LDA", mode, table + 1) or \
                code.get(a + 8) != (2, "STA", "zp", ptr + 1): continue
        for i in range(table, min(table + 256, 0xFFFF), 2):
            v = mem.at(a, i)
            if v is None or not mem.inrom(v) or not mem.inrom(canon(v + 1)): break
            target = mem.at(site, mem.rw(v))
            if target not in code: break
            yield target


def _ram_ptr_handlers(P, code):
    """ROM handlers behind an interrupt vector's JMP (ptr), ptr in RAM, that
    the game sets as LDA #lo / STA ptr / LDA #hi / STA ptr+1 (Back to the
    Future: $8461 JMP ($04DB); Snake Rattle'n Roll's is 18 instructions in)."""
    out = set()
    for a in {P.vectors["NMI"], P.vectors["IRQ"], *P.nmis}:
        for _ in range(24):
            if a not in code: break
            n, m, mode, arg = code[a]
            if m == "JMP" and mode == "ind" and arg < 0x2000: out |= _ram_vector_targets(code, P.mem, arg - 1)
            if m in ENDS_FLOW: break
            a = nxt(a, n)
    return out


def _ram_vector_targets(code, mem, vec):
    """ROM handlers a game installs as JMP abs in a RAM interrupt vector:
    LDx #lo / STx vec+1 and LDx #hi / STx vec+2 close together (Dudes With
    Attitude: $07FD JMP $80A5). Without them the whole handler stays
    interpreted. Both loads may come first, also before a JSR to the stores
    (Snake Rattle'n Roll: LDX #lo / LDY #hi / JSR $8128, STX $10 / STY $11)."""
    load = {"STA": "LDA", "STX": "LDX", "STY": "LDY"}
    lo, hi, subs = [], [], {}
    def loaded(a, reg):
        return next((p[3] for d in (2, 4) if (p := code.get(a - d)) and p[1] == reg and p[2] == "imm"), None)
    for a, (n, m, mode, arg) in code.items():
        if m not in load or mode not in ("abs", "zp") or arg not in (vec + 1, vec + 2): continue
        v = loaded(a, load[m])
        if v is not None: (lo if arg == vec + 1 else hi).append((a, v))
        for e in (a, a - n): subs.setdefault(e, {})[arg] = load[m]
    for a, (n, m, mode, arg) in code.items():
        regs = subs.get(mem.at(a, arg), ()) if m in ("JSR", "JMP") and mode == "abs" else ()
        if len(regs) == 2:
            v, w = loaded(a, regs[vec + 1]), loaded(a, regs[vec + 2])
            if v is not None and w is not None: lo.append((a, v)); hi.append((a, w))
    out = set()
    for a, low in lo:
        near = [(abs(b - a), h) for b, h in hi if b >> 16 == a >> 16 and abs(b - a) < 32]
        if near:
            t = mem.at(a, min(near)[1] << 8 | low)
            if t is not None and mem.inrom(t): out.add(t)
    return out


def _m1_loop_modes(code, mem):
    """MMC1 control writes in a loop (LDX #4 / LDA #v / loop: STA $9FFF / LSR A
    / DEX / BPL loop), which the bank analysis doesn't count: those that
    select a PRG mode other than 3 (Kid Niki $FFD6)."""
    out = set()
    for a, (n, m, mode, arg) in code.items():
        if m != "STA" or mode != "abs" or not 0x8000 <= arg < 0xA000: continue
        b, ops = a + n, []
        for _ in range(3):
            d = code.get(b, (0, None, None, None)); ops.append(d); b += d[0]
        if ops[0][1:3] != ("LSR", "acc") or ops[1][1] not in ("DEX", "DEY") or ops[2][1] not in ("BPL", "BNE") \
                or branch_target(b - ops[2][0], ops[2][3]) != a: continue
        v = next((d[3] for k in (2, 4) if (d := code.get(a - k)) and d[1:3] == ("LDA", "imm")), None)
        if v is not None and v & 0x0C != 0x0C and not (mem.nbanks == 2 and not v & 8): out.add(a)
    return out


def _copy_loops(code, mem):
    """[(site, RAM address, ROM address)] of LDA rom,X / STA ram,X (or ,Y)."""
    copies = []
    for a, (n, m, mode, arg) in code.items():
        if m != "LDA" or mode not in ("abx", "aby"): continue
        d = code.get(nxt(a, n))
        if d is None or d[1] != "STA" or d[2] not in (("zpx", "abx") if mode == "abx" else ("aby",)) \
                or d[3] >= 0x800:
            continue
        src = mem.at(a, arg)
        if src is not None and mem.inrom(src): copies.append((a, d[3], src))
    return copies


def _bank_thunks(P):
    """Targets called through a routine copied to RAM that puts A into its own
    JSR and maps bank X (Digger T. Rock: LDX #1 / LDA #$5A / JSR $0100, whose
    STA $010E sets the JSR $80xx at $010D)."""
    code, mem, out = P.code, P.mem, set()
    for _, dst, src in _copy_loops(code, mem):
        if mem.rd(src) != 0x8D: continue        # STA abs
        jsr = src + mem.rw(src + 1) - dst - 1
        if not src < jsr < src + 32 or not mem.inrom(jsr) or mem.rd(jsr) != 0x20: continue
        for a, (n, m, mode, arg) in code.items():
            if m != "JSR" or arg != dst: continue
            regs = {d[1]: d[3] for k in (4, 2) if (d := code.get(a - k)) and d[2] == "imm"}
            if regs.keys() >= {"LDA", "LDX"} and regs["LDX"] < mem.nbanks:
                out.add(mem.banked(mem.rd(jsr + 2) << 8 | regs["LDA"], regs["LDX"]))
    return {t for t in out if mem.inrom(t)}


def _ram_copies(code, mem):
    """RAM address -> ROM address, for code a game copies into RAM and
    calls there right away (like a timing loop): a LDA rom,X / STA ram,X
    (or ,Y) copy loop shortly before a JSR / JMP into what it copied."""
    copies = _copy_loops(code, mem)
    out = {}
    for a, (n, m, mode, arg) in code.items():
        if m not in ("JSR", "JMP") or mode != "abs" or arg >= 0x2000: continue
        t = arg & 0x7FF
        near = [(t - dst, src) for c, dst, src in copies
                if 0 <= t - dst < 0x100 and c >> 16 == a >> 16 and 0 < a - c < 0x40]
        if near:
            k, src = min(near)
            v = canon(src + k)
            if mem.inrom(v) and not _patches_itself(mem, v, t): out[t] = v
    return out


def _patches_itself(mem, v, t):
    """The ROM code at v, run from its copy at RAM address t, writes into that
    copy (Digger T. Rock: $0100 STA $010E sets the JSR at $010D). Its ROM
    text is not what runs."""
    a, writes = v, set()
    while a - v < 0x100 and mem.inrom(a) and mem.rd(a) in OPS:
        m, mode = OPS[mem.rd(a)]
        n = MODES[mode]
        if m in ("STA", "STX", "STY", "INC", "DEC") and mode in ("abs", "zp"):
            writes.add((mem.rw(a + 1) if n == 3 else mem.rd(a + 1)) & 0x7FF)
        a += n
        if m in ENDS_FLOW: break
    return any(t <= w < t + a - v for w in writes)


def _wram_copy(code, mem, izy_bank):
    """LDA (p),Y / STA (q),Y right after q is set to a PRG RAM address and p
    to a PRG one: the game copies PRG into PRG RAM (to run it there).
    -> (RAM address, PRG address it came from, length) or None."""
    pred = {}
    for a, (n, m, mode, arg) in code.items():
        if m not in ENDS_FLOW: pred[nxt(a, n)] = a
    for a, (n, m, mode, arg) in sorted(code.items()):
        if m != "LDA" or mode != "izy": continue
        d = code.get(nxt(a, n))
        if d is None or d[1:3] != ("STA", "izy"): continue
        seq, b = [], a
        while b in pred and len(seq) < 16:
            b = pred[b]; seq.append(b)
            if code[b][1] == "JSR": break
        A = X = None
        zp = {}
        for b in reversed(seq):
            _, m2, mode2, arg2 = code[b]
            if m2 == "LDA": A = arg2 if mode2 == "imm" else None
            elif m2 == "LDX": X = arg2 if mode2 == "imm" else None
            elif m2 == "STA" and mode2 == "zp": zp[arg2] = A
            elif m2 in ("JSR", "TXA", "TYA", "PLA") or m2 in _A_WRITERS: A = None
        v = [zp.get(x & 0xFF) for x in (d[3], d[3] + 1, arg, arg + 1)]
        if None in v: continue
        dst, src = v[0] | v[1] << 8, v[2] | v[3] << 8
        if not (0x6000 <= dst < 0x8000 and src >= 0x8000): continue
        sl = mem.slot(src)
        if sl is not None:
            bk = izy_bank.get(a)
            if not bk or len(bk) != 1 or next(iter(bk))[sl] is None: continue
            src = mem.banked(src, next(iter(bk))[sl])
        return dst, src, min(0x8000 - dst, (X or 0x20) * 0x100, 0x10000 - (src & 0xFFFF))
    return None


# A-register effects for the dispatch pattern scan
_KEEPS_A = {"TAX", "TAY", "LDX", "LDY", "STX", "STY", "INX", "INY", "DEX", "DEY", "CMP",
            "CPX", "CPY", "BIT", "CLC", "SEC", "CLV", "CLI", "SEI", "CLD", "SED", "NOP",
            "INC", "DEC", "TSX", "TXS"}


def _find_dispatch(code, engines, tables, decode, mem, dbank={}):
    """site -> targets for RTS-trick dispatch and JMP (ptr) through tables.

    Scans the straight-line code before each RTS / JMP (ind) and tracks where
    A came from (LDA table,X/Y or LDA #imm) through PHA and STA. The table is
    then walked entry by entry while each target looks like code.
    Follow bytes through X/Y transfers and direct RAM stores and reloads.
    ROM vectors are read directly, with the 6502 page-wrap rule.
    Two-level tables are found too: a pointer loaded from a table into zp,
    then LDA (zp),Y / INY / LDA (zp),Y into the jump pointer. Every table
    the first level points to is walked.
    UxROM / MMC3: tables and targets in a switchable slot other than the
    site's own are walked in each bank the bank analysis found mapped at
    the site (dbank), or, when that isn't known, in every bank, keeping the
    banks where the walk finds most targets that look like code.
    """
    rd, inrom = mem.rd, mem.inrom
    covered = {}
    for a, d in sorted(code.items(), key=lambda x: x[1][1] in SKIPS):
        for i in range(d[0]): covered.setdefault(canon(a + i), a)
    pred = {}
    for a, (n, m, mode, arg) in code.items():
        if m not in ENDS_FLOW and not (m == "JSR" and mem.at(a, arg) in engines):
            pred.setdefault(nxt(a, n), []).append(a)
        if mode == "rel":
            pred.setdefault(branch_target(a, arg), []).append(a)
        if m == "JMP" and mode == "abs":
            t = mem.at(a, arg)
            if t is not None: pred.setdefault(t, []).append(a)
        if m == "JSR" and mem.at(a, arg) in engines:
            # The dispatcher jumps to the inline case table after the call.
            # Treat those table entries as control-flow successors when
            # walking backward from an RTS trick inside a case.
            for t in tables.get(a, ()):
                pred.setdefault(t, []).append(a)

    def plausible(t):
        if t is None or not inrom(t) or covered.get(t, t) != t: return False
        a = t
        for _ in range(32):
            if a in code: return True
            if not inrom(a): return False
            d = decode(a)
            if d is None or d[1] == "BRK": return False
            if any(canon(a + i) in covered for i in range(d[0])): return False   # runs into code
            n, m, mode, arg = d
            if m in ("JMP", "JSR") and mode == "abs" and mem.at(a, arg) is not None \
                    and not inrom(mem.at(a, arg)): return False
            if m in ENDS_FLOW: return True
            a = nxt(a, n)
        return True

    def banks(site, every=False):
        """-> [(view, banks)]: how code at site sees 16-bit addresses"""
        if not mem.ux or site not in dbank: return [(lambda t: mem.at(site, t), None)]
        bk = None if every else dbank[site]
        if bk is None:
            n = mem.nbanks
            bk = [(b,) for b in range(n - 1)] if not mem.mmc3 else \
                [(b, None) for b in range(n)] + [(None, b) for b in range(n)]
        def view(t, tp):
            v = mem.at(site, t)
            if v is not None: return v
            b = tp[mem.slot(t)]
            return None if b is None else mem.banked(t, b)
        return [((lambda t, tp=tp: view(t, tp)), tp) for tp in sorted(bk, key=lambda tp: tuple(-1 if x is None else x for x in tp))]

    def per_bank(site, walk):
        found = [walk(view) for view, _ in banks(site)]
        if mem.ux and site in dbank and (dbank[site] is None or mem.mmc1):
            # the other banks too on the MMC1: the known ones may not be all
            sure = [] if dbank[site] is None else found
            if sure: found = [walk(view) for view, _ in banks(site, True)]
            best = max(map(len, found), default=0)
            found = sure + [f for f in found if len(f) >= max(4, best // 2)]
        out = []
        for f in found: out += [t for t in f if t not in out]
        return out

    def entries(lo, hi, plus, site):
        return per_bank(site, lambda view: entries1(lo, hi, plus, site, view))

    def table_byte(src, offset, view):
        if src[0] == "imm": return src[1]
        addr = src[1] + offset
        if addr > 0xFFFF: return None
        a = view(addr)
        if a is not None and inrom(a) and a not in covered: return rd(a)

    def entries1(lo, hi, plus, site, view):
        if lo is None or hi is None: return []
        if lo[0] not in ("imm", "tbl") or hi[0] not in ("imm", "tbl"): return []
        if lo[0] == "imm" and hi[0] == "imm":
            t = view(((hi[1] << 8 | lo[1]) + plus) & 0xFFFF)
            return [t] if plausible(t) else []
        stride, limit = 1, 256
        if lo[0] == "tbl" and hi[0] == "tbl":
            if hi[1] == lo[1] + 1: stride, limit = 2, 128
            elif hi[1] == lo[1]:        # LDA t,Y / INY / LDA t,Y: words in one table
                stride, limit, hi = 2, 128, ("tbl", lo[1] + 1)
            elif hi[1] != lo[1]: limit = min(256, abs(hi[1] - lo[1]))
        out = []
        for i in range(limit):
            low, high = table_byte(lo, i * stride, view), table_byte(hi, i * stride, view)
            if low is None or high is None: break
            addr = ((high << 8 | low) + plus) & 0xFFFF
            if i == 0 and addr == 0: continue    # unused first case
            t = view(addr)
            if not plausible(t): break
            out.append(t)
        return out

    def entries2(lo, hi, site, bound=None):
        return per_bank(site, lambda view: entries21(lo, hi, site, view, bound))

    def entries21(lo, hi, site, view, bound=None):
        """lo/hi: ("ptr", lo table, hi table, Y offset) -> targets;
        bound: entries in the outer table (CMP #n / BCS before the lookup)"""
        _, L, H, k = lo
        if hi[1:3] != (L, H) or hi[3] != k + 1: return []
        stride, limit = (2, 128) if H == L + 1 else (1, 256)
        if bound: limit = min(limit, bound)
        subs = []
        for i in range(limit):
            if max(L, H) + i * stride > 0xFFFF: break
            la, ha = view(L + i * stride), view(H + i * stride)
            if la is None or ha is None or not (inrom(la) and inrom(ha)): break
            if la in covered or ha in covered:
                if i == 0: continue     # entry 0 may share bytes with code
                break
            q = rd(ha) << 8 | rd(la)             # 16-bit: may sit just below ROM
            if not any(view((q + j) & 0xFFFF) is not None and inrom(view((q + j) & 0xFFFF))
                       for j in range(0, 10, 2)):
                if i == 0: continue     # a null entry 0 is common
                break
            subs.append(q)
        out = []
        for q in subs:
            # a sub-table ends where the next one starts, or at the code of
            # its own lowest target (routines often follow their table)
            end = min([r for r in subs if r > q] + [0x10000])
            got = 0
            for j in range(0, 256, 2):
                if q + j + k + 1 >= end: break
                a0, a1 = view((q + j + k) & 0xFFFF), view((q + j + k + 1) & 0xFFFF)
                if a0 is None or a1 is None or not (inrom(a0) and inrom(a1)):
                    if got or j >= 8: break
                    continue
                if a0 in covered or a1 in covered: break
                t = view(rd(a1) << 8 | rd(a0))
                if not plausible(t):
                    if got or j >= 8 or (t is not None and inrom(t)): break
                    continue            # unused entries (outside ROM) before the first
                got += 1
                if t not in out: out.append(t)
                if t >> 16 == a0 >> 16 and q + j + k < (t & 0xFFFF) < end: end = t & 0xFFFF
        return out

    def paths(site, limit=32, max_paths=64):
        """Bounded predecessor paths, including branches and inline tables."""
        todo, out = [(site, [], {site})], []
        while todo and len(out) < max_paths:
            cur, seq, seen = todo.pop()
            prev = [p for p in pred.get(cur, ()) if p not in seen]
            if len(seq) >= limit or not prev:
                out.append(seq)
                continue
            for p in prev:
                todo.append((p, seq + [p], seen | {p}))
        return out

    def loaded(mode, arg, stores, site):
        if mode == "imm": return ("imm", arg)
        if mode in ("abx", "aby") and arg >= 0x8000:
            # Resolve the CPU address in each candidate bank at the jump.
            return ("tbl", arg)
        if mode in ("zp", "abs"):
            if arg < 0x2000: return stores.get(arg & 0x7FF)
            v = mem.at(site, arg)
            if v is not None and inrom(v): return ("imm", rd(v))

    found = {}
    for site, (n, m, mode, arg) in code.items():
        if m == "JMP" and mode == "ind" and arg >= 0x8000:
            targets = []
            for view, _ in banks(site):
                p = view(arg)
                if p is None: continue
                t = view(mem.jmp_word(p))
                # Only a vector and destination both visible at the site
                # are certain. Validate candidates from unknown banks.
                known = mem.at(site, arg) is not None and t is not None and mem.at(site, t & 0xFFFF) == t
                if t is not None and inrom(t) and t not in targets and (known or plausible(t)):
                    targets.append(t)
            if targets: found[site] = targets
            continue
        if not (m == "RTS" or (m == "JMP" and mode == "ind" and arg < 0x2000)): continue
        targets = []
        for seq in paths(site):
            A, stack, stores, yoff = None, [], {}, None
            X = Y = None
            bound, doubled = None, False    # CMP #n / BCS: index range of the table
            ordered = list(reversed(seq))
            for i2, a in enumerate(ordered):
                _, m2, mode2, arg2 = code[a]
                if m2 == "ASL" and mode2 == "acc": doubled = True
                elif m2 == "LSR" and mode2 == "acc": doubled = False
                elif m2 == "CMP" and mode2 == "imm" and i2 + 1 < len(ordered) \
                        and code[ordered[i2 + 1]][1] == "BCS":
                    bound = arg2 >> doubled
                if m2 == "LDA" and mode2 == "izy":
                    lo, hi = stores.get(arg2), stores.get((arg2 + 1) & 0xFF)
                    A = ("ptr", lo[1], hi[1], yoff) if lo and hi and lo[0] == hi[0] == "tbl" \
                        and yoff is not None else None
                elif m2 == "LDA": A = loaded(mode2, arg2, stores, a)
                elif m2 == "LDX": X = loaded(mode2, arg2, stores, a)
                elif m2 == "LDY": Y, yoff = loaded(mode2, arg2, stores, a), 0
                elif m2 == "TAX": X = A
                elif m2 == "TAY": Y, yoff = A, 0
                elif m2 == "TXA": A = X
                elif m2 == "TYA": A = Y
                elif m2 in ("INX", "DEX", "TSX"): X = None
                elif m2 == "INY": Y, yoff = None, None if yoff is None else yoff + 1
                elif m2 == "DEY": Y = yoff = None
                if m2 in ("STA", "STX", "STY") and mode2 in ("zp", "abs") and arg2 < 0x2000:
                    stores[arg2 & 0x7FF] = {"STA": A, "STX": X, "STY": Y}[m2]
                elif m2 in ("INC", "DEC", "ASL", "LSR", "ROL", "ROR") and mode2 in ("zp", "abs"):
                    if arg2 < 0x2000: stores.pop(arg2 & 0x7FF, None)
                elif m2 in ("PHA", "PHP"): stack.append(A if m2 == "PHA" else None)
                elif m2 in ("LDA", "TXA", "TYA", "STA"): pass
                elif m2 in ("PLA", "PLP"):
                    v = stack.pop() if stack else None
                    if m2 == "PLA": A = v
                elif m2 == "JSR": A = X = Y = yoff = None      # a called routine leaves the stack as it was
                elif m2 not in _KEEPS_A and mode2 != "rel": A = None
            if m == "RTS":
                if len(stack) < 2: continue
                tg = entries(stack[-1], stack[-2], 1, site)
            else:
                lo, hi = stores.get(arg & 0x7FF), stores.get(jmp_high(arg) & 0x7FF)
                if lo and hi and lo[0] == hi[0] == "ptr": tg = entries2(lo, hi, site, bound)
                else: tg = entries(lo, hi, 0, site)
            targets.extend(t for t in tg if t not in targets)
        if targets: found[site] = targets
    return found


_A_WRITERS = {"ADC", "SBC", "AND", "ORA", "EOR", "PLA"}


def _mmc3_pair_reader(code, t, helpers):
    """JSR followed by a pair number and a target word. The helper
    saves the stacked PC, calls through the word, then resumes at PC + 4."""
    seq = _ops(code, t, 29)
    if len(seq) != 29 or seq[1][:2] != ("STA", "zp") or seq[9][:2] != ("STA", "zp"): return
    if any(seq[i][:2] != ("JSR", "abs") for i in (16, 17, 23, 26)): return
    select, jump, restore, add = (seq[i][2] for i in (16, 17, 23, 26))
    if select not in helpers: return
    pc, dst = seq[1][2], seq[9][2]
    if abs(pc - dst) < 2 or code.get(jump) != (3, "JMP", "ind", dst): return
    pull = ["PLA", ("STA", "zp", pc), "PLA", ("STA", "zp", pc + 1)]
    if seq != [*pull, "PHA", ("LDA", "zp", pc), "PHA", ("LDY", "imm", 2),
               ("LDA", "izy", pc), ("STA", "zp", dst), "INY", ("LDA", "izy", pc),
               ("STA", "zp", dst + 1), ("LDY", "imm", 1), ("LDA", "izy", pc), "TAY",
               ("JSR", "abs", select), ("JSR", "abs", jump), *pull, "PHP",
               ("JSR", "abs", restore), ("LDA", "imm", 4), ("LDX", "imm", pc),
               ("JSR", "abs", add), "PLP", ("JMP", "ind", pc)]: return
    if _ops(code, add, 6) == ["CLC", ("ADC", "zpx", 0), ("STA", "zpx", 0),
                              ("BCC", "rel", 2), ("INC", "zpx", 1), "RTS"]:
        return jump, 0x8000


def _mmc3_pair_setters(code, mem):
    """LDY #pair / BNE to a shared helper that writes consecutive R6/R7 banks."""
    pairs, helpers = {}, set()
    if mem.nbanks & (mem.nbanks - 1): return pairs, helpers
    for start, insn in code.items():
        if insn[1] != "TXA" or not 0xc000 <= start <= 0xffbf: continue
        # Save X and the previous pair, then transform Y into a PRG bank.
        seq = _ops(code, start, 32)
        if len(seq) != 32 or seq[:2] != ["TXA", "PHA"]: continue
        if any(seq[i][:2] != kind for i, kind in (
                (2, ("LDX", "imm")), (3, ("STX", "abs")), (4, ("INC", "zp")),
                (5, ("LDX", "zp")), (10, ("ORA", "imm")), (14, ("ORA", "zp")))): continue
        busy, shadow, lock, sp, mask, mode = (seq[i][2] for i in (2, 3, 4, 5, 10, 14))
        if mode in (lock, sp) or not 0x200 <= shadow < 0x800: continue
        write = [("STY", "abs", shadow), ("STY", "abs", 0x8000),
                 ("STX", "abs", 0x8001), ("STA", "abs", shadow)]
        if seq[6:] != [
                ("INC", "zp", sp), ("LDA", "abs", 0x8000), ("STA", "abx", 0x100),
                "TYA", ("ORA", "imm", mask), ("ASL", "acc", None), "TAX",
                ("LDA", "imm", 6), ("ORA", "zp", mode), "TAY", ("LDA", "imm", busy),
                *write, "INY", "INX", *write, ("LDA", "imm", 0), ("STA", "zp", lock),
                "PLA", "TAX", "RTS"]: continue
        # The mode shadow only toggles CHR inversion, leaving R6/R7 in mode 0.
        updates = [_ops(code, a - 4, 3) for a, (_, op, md, arg) in code.items()
                   if md in ("zp", "abs") and arg == mode and op in
                   ("STA", "STX", "STY", "INC", "DEC", "ASL", "LSR", "ROL", "ROR")]
        allowed = [[("LDA", "zp", mode), op, ("STA", "zp", mode)]
                   for op in (("AND", "imm", 127), ("ORA", "imm", 128))]
        if not updates or any(u not in allowed for u in updates): continue
        if not (mask * 2 & (mem.nbanks - 1)): helpers.add(start)
        for a, (_, op, md, y) in code.items():
            if not 0xc000 <= a < start or (op, md) != ("LDY", "imm") or not y: continue
            branch = code.get(a + 2)
            if branch and branch[1] == "BNE" and branch_target(a + 2, branch[3]) == start:
                bank = ((y | mask) << 1) & (mem.nbanks - 1)
                if mem.rd(mem.banked(0x8000, bank)) == y: pairs[a] = bank
    return pairs, helpers


def _pair_leaves(code, joins, pairs, mem, decode, xbank):
    """Suggest long leaf routines inside a balanced pair switch.

    Intervening calls may change banks. Never promote these hints to
    known mappings or remove other plausible runtime destinations.
    """
    hints = {}
    for pc, (_, op, _, target) in code.items():
        if op != "JSR" or target not in pairs or not 0xc000 <= pc <= 0xffff: continue
        selector = branch_target(target + 2, code[target + 2][3])
        prefix = _ops(code, selector, 6)
        sp = prefix[5][2]
        pending = {}
        pc += 3
        while pc in code and pc not in joins:
            size, op, mode, addr = code[pc]
            if op == "JSR" or op == "JMP":
                if mode != "abs": break
                if mem.slot(addr) is not None:
                    if op == "JSR" and pc in xbank and xbank[pc] is None:
                        leaf = mem.banked(addr, pairs[target] + mem.slot(addr))
                        if _closed_leaf(mem, decode, leaf): pending[pc] = leaf
                elif _ops(code, addr, 9) == prefix[:5] + [
                        ("DEC", "zp", sp), ("LDX", "zp", sp), ("LDY", "abx", 0x100),
                        ("JMP", "abs", selector + 19)]:
                    hints.update(pending)
                    break
                elif addr in pairs: break
                if op == "JMP": break
            elif not _straight(mem, pc, code[pc]): break
            pc += size
    return hints


def _closed_leaf(mem, decode, start):
    """Routine bounded by returns with every branch landing on an instruction."""
    if not start & 0x1fff or mem.rd(start - 1) != 0x60: return False
    pc, starts, branches = start, set(), set()
    for _ in range(96):
        if pc >> 13 != start >> 13 or (pc & 0x1fff) > 0x1ffd: return False
        insn = decode(pc)
        if not insn: return False
        size, op, mode, arg = insn
        starts.add(pc)
        if op == "RTS": return branches <= starts
        if mode == "rel": branches.add(branch_target(pc, arg))
        elif not _straight(mem, pc, insn): return False
        pc += size
    return False


def _mmc3_bank_setters(code, mem, labels):
    """Fixed-bank wrappers loading a bank into A and R6/R7 into X.

    The selector caches A in zero page, merges X with the mode bits
    and reloads the bank. Verify the mode byte has a single constant
    initialisation before trusting the wrapper's effect.
    """
    setters = {}
    for pc, insn in code.items():
        if insn != (3, "STA", "abs", 0x8001) or not 0xC00C <= pc < 0xFFFD: continue
        start = pc - 12
        ops = _ops(code, start, 8)
        if len(ops) != 8 or ops[0][:2] != ("STX", "zp") or ops[1][:2] != ("STA", "zpx"): continue
        if ops[2] != "TXA" or ops[3][:2] != ("ORA", "zp"): continue
        cache, mode = ops[1][2], ops[3][2]
        if mode in (ops[0][2], (cache + 6) & 255, (cache + 7) & 255): continue
        if ops[4:] != [("STA", "abs", 0x8000), ("LDA", "zpx", cache),
                       ("STA", "abs", 0x8001), "RTS"]: continue
        writes = [a for a, (_, op, md, arg) in code.items()
                  if md in ("zp", "abs") and arg == mode and op in
                  ("STA", "STX", "STY", "INC", "DEC", "ASL", "LSR", "ROL", "ROR")]
        if len(writes) != 1 or writes[0] in labels: continue
        init = _ops(code, writes[0] - 2, 3)
        if not init or init[0] not in (("LDA", "imm", 0), ("LDA", "imm", 0x80)): continue
        if init[1:] != [("STA", "zp", mode), ("STA", "abs", 0x8000)]: continue
        for a, d in code.items():
            if d != (3, "JMP", "abs", start) or not 0xC004 <= a <= 0xFFFD: continue
            pair = _ops(code, a - 4, 2)
            if len(pair) != 2 or pair[0][:2] != ("LDA", "imm"): continue
            if pair[1] in (("LDX", "imm", 6), ("LDX", "imm", 7)) and pair[0][2] < mem.nbanks:
                setters[a - 4] = (pair[1][2] - 6, pair[0][2])
    return setters


def _bank_mirrors(code, mem):
    """RAM addresses that hold the bank mapped at $8000: every store to one leads
    straight to the mapper write with the same register (Rollerball $DFE0: STA $037B,
    then five STA $FFF9). A routine that saves the bank and restores it reads one."""
    good, bad = set(), set()
    for a, (n, m, mode, arg) in code.items():
        if m not in ("STA", "STX", "STY") or mode not in ("zp", "abs") or arg >= 0x800: continue
        regs, b, writes = {m[2]}, a + n, 0
        for _ in range(24):
            d = code.get(b)
            if d is None: break
            n2, o, md, t = d
            if o in ("STA", "STX", "STY") and md in ("abs", "abx", "aby") and t >= mem.reg0:
                writes += o[2] in regs and (not mem.mmc1 or t >= 0xE000)
                if writes == (5 if mem.mmc1 else 1): break
            elif o in ("TAX", "TAY", "TXA", "TYA"): regs = regs | {o[2]} if o[1] in regs else regs - {o[2]}
            elif o in ("JSR", "JMP") and md == "abs" and mem.at(b, t) is not None: b = mem.at(b, t); continue
            elif o in ENDS_FLOW or md == "rel": break
            elif o in ("LDA", "LDX", "LDY"): regs = regs | {o[2]} if md == mode and t == arg else regs - {o[2]}
            elif o not in ("PHA", "PHP", "SEI", "NOP", "STA", "STX", "STY") and not (mem.mmc1 and o == "LSR"): regs = regs - {"A"}
            b += n2
        (good if writes == (5 if mem.mmc1 else 1) else bad).add(arg)
    return good - bad


def _bank_flow(P, code, engines, tables, dispatch, paired):
    """UxROM / MMC3: site -> frozenset of the banks that can be mapped in
    the slot it calls or jumps into (when that isn't its own slot), or None
    when that isn't known.

    Abstract interpretation from the vectors. The state is (A, X, Y, banks,
    RAM): a constant or None per register, the set of bank tuples (one bank
    per switchable slot, None in a tuple: that slot unknown; the set None:
    nothing known) that may be mapped, and the constants held by the few
    RAM bytes that the code leading to a bank switch loads. RAM also holds
    "sel" (the last MMC3 $8000 write) and "stk" (the bytes the routine
    pushed, so TSX / LDA $0101+k,X reads a caller's PHA). UxROM: a store to
    ROM selects bank value & (banks - 1), with the bus conflict applied when
    the ROM byte is known. MMC3: a $8001 store after selecting R6 / R7 sets
    that slot. A routine that switches banks or calls into another slot
    (itself or through its calls) is analysed once per entry state, so a
    switch routine like LDA bank_table,Y / STA bank_table,Y sees its
    caller's LDY #n; other routines are analysed with the registers
    unknown, and keep the caller's value of each register they never
    write. Banked code always runs with its own bank mapped.
    """
    mem = P.mem
    rd, nb = mem.rd, mem.nbanks

    # RAM worth tracking: loads in the few instructions leading to a store
    # to ROM, walking back through fall-through, branches, jumps and calls
    preds = {}
    for a, (n, m, mode, arg) in code.items():
        succ = []
        if mode == "rel":
            succ.append(branch_target(a, arg))
        if m in ("JMP", "JSR") and mode == "abs" and mem.at(a, arg) is not None:
            succ.append(mem.at(a, arg))
        if m not in ENDS_FLOW and m != "JSR" and a not in P.nofall:
            succ.append(nxt(a, n))
        if m == "JSR":      # the code after the call follows the code before it
            succ.append(P.inline_cont.get(a, nxt(a, n)))
        for t in succ: preds.setdefault(t, []).append(a)
    tracked, seen = set(), set()
    work = [(a, 0) for a, (n, m, mode, arg) in code.items()
            if m in ("STA", "STX", "STY") and mode in ("abs", "abx", "aby") and arg >= mem.reg0]
    while work:
        a, d = work.pop()
        if a in seen or d > 4: continue
        seen.add(a)
        n, m, mode, arg = code[a]
        if m in ("LDA", "LDX", "LDY") and (mode == "zp" or (mode == "abs" and arg < 0x2000)):
            tracked.add(arg & 0x7FF)
        work += [(b, d + 1) for b in preds.get(a, ())]
    tracked |= {"sel", "stk", "sr", "z"}

    # per routine entry: (switches banks or calls into the switchable half,
    # registers written), through everything it calls
    def uses(a):
        """registers (0 A, 1 X, 2 Y) an instruction reads, and writes"""
        n, m, mode, arg = code[a]
        u = {1} if mode in ("zpx", "abx", "izx") else {2} if mode in ("zpy", "aby", "izy") else set()
        d = set()
        if m in ("STA", "PHA", "CMP", "BIT", "TAX", "TAY") or m in ("ADC", "SBC", "AND", "ORA", "EOR") \
                or mode == "acc": u.add(0)
        if m in ("STX", "CPX", "TXA", "TXS", "INX", "DEX"): u.add(1)
        if m in ("STY", "CPY", "TYA", "INY", "DEY"): u.add(2)
        if m in ("LDA", "TXA", "TYA", "PLA", "ADC", "SBC", "AND", "ORA", "EOR") or mode == "acc": d.add(0)
        if m in ("LDX", "TAX", "TSX", "INX", "DEX"): d.add(1)
        if m in ("LDY", "TAY", "INY", "DEY"): d.add(2)
        return u, d

    def body(e):
        seen, work, calls = set(), [e], set()
        direct, regs = False, set()
        while work:
            a = work.pop()
            if a in seen or a not in code: continue
            seen.add(a)
            n, m, mode, arg = code[a]
            if m in ("STA", "STX", "STY") and mode in ("abs", "abx", "aby") and arg >= mem.reg0:
                direct = True
            if m in ("LDA", "TXA", "TYA", "PLA", "ADC", "SBC", "AND", "ORA", "EOR") or mode == "acc":
                regs.add(0)
            if m in ("LDX", "TAX", "TSX", "INX", "DEX"): regs.add(1)
            if m in ("LDY", "TAY", "INY", "DEY"): regs.add(2)
            if mode == "rel": work.append(branch_target(a, arg))
            if m in ("JMP", "JSR") and mode == "abs":
                v = mem.at(a, arg)
                if v is None: direct = True
                elif m == "JSR": calls.add(v)
                else: work.append(v)
            if m == "JMP" and mode == "ind": regs |= {0, 1, 2}
            if m == "JSR" and mem.at(a, arg) in engines: calls.update(tables.get(a, []))
            elif a in dispatch: calls.update(dispatch[a])
            if m not in ENDS_FLOW and a not in P.nofall and not (m == "JSR" and mem.at(a, arg) in engines):
                work.append(P.inline_cont.get(a, nxt(a, n)))
        return direct, regs, calls, seen

    summ = {}
    work = [*P.roots, *(P.extra & code.keys())]
    while work:
        e = work.pop()
        if e in summ: continue
        summ[e] = body(e)
        work += [c for c in summ[e][2] if c not in summ]
    rel = {e: d for e, (d, _, _, _) in summ.items()}
    wr = {e: set(r) for e, (_, r, _, _) in summ.items()}
    changed = True
    while changed:
        changed = False
        for e, (_, _, calls, _) in summ.items():
            r = rel[e] or any(rel.get(c, True) for c in calls)
            w = wr[e].union(*[wr.get(c, {0, 1, 2}) for c in calls])
            if r != rel[e] or w != wr[e]:
                rel[e], wr[e] = r, w; changed = True
    # registers whose value at an instruction can still be read (a call
    # reads what its callee reads, a computed jump reads everything)
    succ, pred = {}, {}
    for a, (n, m, mode, arg) in code.items():
        t = []
        if mode == "rel": t.append(branch_target(a, arg))
        if m == "JMP" and mode == "abs" and mem.at(a, arg) is not None: t.append(mem.at(a, arg))
        if m not in ENDS_FLOW and a not in P.nofall and not (m == "JSR" and mem.at(a, arg) in engines):
            t.append(P.inline_cont.get(a, nxt(a, n)))
        succ[a] = [x for x in t if x in code]
        for x in succ[a]: pred.setdefault(x, []).append(a)
        if m == "JSR" and mem.at(a, arg) in code: pred.setdefault(mem.at(a, arg), []).append(a)
    live = {a: set() for a in code}
    work = list(code)
    while work:
        a = work.pop()
        n, m, mode, arg = code[a]
        u, d = uses(a)
        if m == "JSR":
            v = mem.at(a, arg)
            u = u | (live.get(v, {0, 1, 2}) if v in code and v not in engines else {0, 1, 2})
        if (m == "JMP" and mode == "ind") or a in dispatch: u = {0, 1, 2}
        v = u | (set().union(*[live[t] for t in succ[a]]) - d)
        if v != live[a]:
            live[a] = v; work += pred.get(a, [])
    livein = {e: live.get(e, {0, 1, 2}) for e in summ}

    xbank, dbank, memo, active, ncontexts, passed, stuck = {}, {}, {}, set(), {}, set(), {}
    nsl = mem.nslots
    mirrors = _bank_mirrors(code, mem) if nsl == 1 else ()
    P.mode1 = set()         # MMC3 $8000 writes selecting PRG mode 1
    P.mode1_unknown = set() # MMC3 mode writes whose value is not statically known
    P.mmctrl = set()        # MMC3 $8000 writes can change the PRG mapping
    P.izy_bank = {}
    P.xseen = {}            # site -> the banks known on some path to it, where xbank is None too
    P.m1mode = set()        # MMC1 control writes selecting a PRG mode other than 3
    P.m1ctrl = set()        # completed MMC1 control-register writes

    def proj(bk, sl):
        """banks that may be in slot sl, or None"""
        if P.m1flat: return frozenset({0})
        if bk is None or any(tp[sl] is None for tp in bk): return None
        return frozenset(tp[sl] for tp in bk)

    def setb(bk, sl, b):
        """slot sl now holds bank b (None: unknown)"""
        base = {(None,) * nsl} if bk is None else bk
        return frozenset(tp[:sl] + (b,) + tp[sl + 1:] for tp in base)

    def fixb(bk, sl, b):
        """keep the tuples where slot sl can hold bank b. MMC3: an unknown
        other slot is assumed to hold the other half of b's 16K pair (as
        games that switch 16K at a time map them)."""
        r = None
        if bk is not None:
            r = frozenset(tp[:sl] + (b,) + tp[sl + 1:] for tp in bk if tp[sl] in (b, None))
        if not r: r = setb(None, sl, b)
        if nsl == 2:
            r = frozenset((tp[1] & ~1, tp[1]) if tp[0] is None and tp[1] is not None and tp[1] & 1 else
                          (tp[0], tp[0] | 1) if tp[1] is None and tp[0] is not None and not tp[0] & 1 else tp
                          for tp in r)
        return r

    def join(s, t):
        if s is None: return t
        if t is None: return s
        r = tuple(x if x == y else None for x, y in zip(s[:3], t[:3]))
        bk = None if s[3] is None or t[3] is None else s[3] | t[3]
        return r + (bk, s[4] & t[4])

    def havoc(s): return (None, None, None, s[3], s[4])

    def setm(s, addr, v):
        if addr not in tracked: return s
        if addr not in ("stk", "sr") and not isinstance(v, int): v = None
        ms = frozenset((k, x) for k, x in s[4] if k != addr)
        return s[:4] + ((ms | {(addr, v)}) if v is not None else ms,)

    def getm(s, addr): return next((x for k, x in s[4] if k == addr), None)

    def ram_addr(mode, arg, s):
        idx = s[1] if mode in ("zpx", "abx") else s[2] if mode in ("zpy", "aby") else 0
        if not isinstance(idx, int): return None
        if mode in ("zp", "zpx", "zpy"): return (arg + idx) & 0xFF
        if mode in ("abs", "abx", "aby") and arg + idx < 0x2000: return (arg + idx) & 0x7FF
        return None

    def rom_addr(site, mode, arg, s):
        idx = s[1] if mode == "abx" else s[2] if mode == "aby" else 0 if mode == "abs" else None
        if not isinstance(idx, int) or not 0x8000 <= arg + idx <= 0xFFFF: return None
        t = arg + idx
        v = mem.at(site, t)
        if v is None:
            bk = proj(s[3], mem.slot(t))
            if bk is not None and len(bk) == 1: v = mem.banked(t, next(iter(bk)))
        return v if v is not None and mem.inrom(v) else None

    def note(site, bk):
        old = xbank.get(site, frozenset())
        xbank[site] = None if bk is None or old is None else old | bk

    def call(site, t, s):
        """-> state after calling NES address t from site (None: no return)"""
        v = mem.at(site, t)
        if v is not None:
            if v not in code: return havoc(s)
            # a routine that never switches banks: analysed once for any
            # registers and banks, which it leaves as they were
            sw = rel.get(v, True)
            keep = livein.get(v, {0, 1, 2}) if sw else set()
            r = routine(v, tuple(s[i] if i in keep else None for i in range(3)) + (s[3] if sw else None, s[4]))
            if r is None: return None
            w = wr.get(v, {0, 1, 2})
            r = tuple(r[i] if r[i] is not None or i in w else s[i] for i in range(3)) + (r[3] if sw else s[3], r[4])
            return setm(r, "stk", getm(s, "stk"))
        sl = mem.slot(t)
        bks = proj(s[3], sl)
        # A nested call can lose the other slot's bank. Apply the same
        # pairing as fixb only for pairs selected by an inline helper.
        # Keep all explicitly observed mappings, including split pairs.
        if bks is None and paired and site >> 16:
            bank = mem.bank(site)
            if (bank & ~1) in paired and (bank & 1) == 1 - sl:
                bks = frozenset({bank ^ 1} | {tp[sl] for tp in s[3] or () if tp[sl] is not None})
        note(site, bks)
        if bks is None:
            some = {tp[sl] for tp in s[3] or () if tp[sl] is not None}
            for b in some: routine(mem.banked(t, b), s[:3] + (fixb(s[3], sl, b), s[4]))
            P.xseen.setdefault(site, set()).update(some)
            return havoc(s)
        P.xseen.setdefault(site, set()).update(bks)
        out = None
        for b in sorted(bks):
            v = mem.banked(t, b)
            if v in code:
                r = routine(v, s[:3] + (fixb(s[3], sl, b), s[4]))
                if r is not None: out = join(out, setm(r, "stk", getm(s, "stk")))
        return out

    def routine(entry, s):
        if entry not in code: return havoc(s)      # traced in the next round
        if entry >> 16 and mem.slot(entry & 0xFFFF) is not None:
            s = s[:3] + (fixb(s[3], mem.slot(entry & 0xFFFF), mem.bank(entry)), s[4])
        s = setm(s, "stk", ())
        key = (entry, s)
        if key in memo: return memo[key]
        if key in active: return havoc(s)
        k = ncontexts.get(entry, 0)
        # a routine that switches banks itself (like SetPRG with the bank in A or
        # in RAM, called from everywhere) without the banks on entry, on MMC1 first
        # (Greg Norman's Golf Power $F938: LDA $07B1), then without the RAM
        sl = mem.slot(entry & 0xFFFF) if entry >> 16 else None
        if k >= (24 if mem.mmc1 else 36) and summ.get(entry, (False,))[0] \
                and s[3] != (None if sl is None else fixb(None, sl, mem.bank(entry))):
            return routine(entry, s[:3] + (None, s[4]))
        if k >= (36 if mem.mmc1 else 24) and s[4] != frozenset({("stk", ())}):
            return routine(entry, s[:4] + (frozenset(),))
        if k >= 48 and s[:3] != (None, None, None):
            return routine(entry, havoc(s))
        ncontexts[entry] = k + 1
        active.add(key)
        exit_, state, work = None, {entry: s}, [entry]
        while work:
            a = work.pop()
            succ, ex = step(a, state[a])
            exit_ = join(exit_, ex)
            for t, s2 in succ:
                if t not in code:
                    exit_ = join(exit_, havoc(s2)); continue
                old = state.get(t)
                new = s2 if old is None else join(old, s2)
                if new != old:
                    state[t] = new; work.append(t)
        active.discard(key)
        memo[key] = exit_
        return exit_

    def each(tg, s):
        out = None
        for t in tg: out = join(out, routine(t, havoc(s)))
        return out

    def num(v): return v if isinstance(v, int) else None

    def step(a, s):
        """-> ([(successor, state)], exit state or None)"""
        n, m, mode, arg = code[a]
        A, X, Y, bk, ms = s
        passed.add(a)
        if (not a >> 16 or mem.mmc3) and (m == "JMP" and mode == "ind" or m == "RTS"):
            old = dbank.get(a, frozenset())     # banks mapped at a computed jump
            dbank[a] = None if bk is None or old is None else old | bk
        if m == "LDA" and mode == "izy":        # copy loops (see _wram_copy)
            old = P.izy_bank.get(a, frozenset())
            P.izy_bank[a] = None if bk is None or old is None else old | bk
        fall = nxt(a, n)
        stk = getm(s, "stk")
        if m in ("LDA", "LDX", "LDY"):
            if mode == "imm": v = arg
            elif mode == "abx" and isinstance(X, tuple) and 0x100 <= arg < 0x200:
                i = X[1] - (arg - 0x100)        # TSX / LDA $0100+k,X: a pushed byte
                v = stk[i] if stk is not None and 0 <= i < len(stk) else None
            else:
                r = ram_addr(mode, arg, s)
                if r is not None:
                    v = getm(s, r)
                    if v is None and r in mirrors and bk is not None and len(bk) == 1: (v,), = bk
                else:
                    ra = rom_addr(a, mode, arg, s)
                    v = rd(ra) if ra is not None else None
            s = ((v, X, Y) if m == "LDA" else (A, v, Y) if m == "LDX" else (A, X, v)) + (bk, ms)
        elif m in ("STA", "STX", "STY"):
            v = num(A if m == "STA" else X if m == "STX" else Y)
            if mode in ("abs", "abx", "aby") and arg >= mem.reg0:
                if mem.mmc3:
                    reg = arg & 0xE001
                    if reg == 0x8000:
                        P.mmctrl.add(a)
                        if v is None: P.mode1_unknown.add(a)
                        elif v & 0x40: P.mode1.add(a)
                        # mode 1: $8000 is fixed to the last bank but one
                        if v is not None and (v | (getm(s, "sel") or 0)) & 0x40:
                            s = (A, X, Y, setb(bk, 0, nb - 2 if v & 0x40 else None), ms)
                        s = setm(s, "sel", v)
                    elif reg == 0x8001:
                        sel = getm(s, "sel")
                        if sel is None: s = (A, X, Y, None, ms)
                        elif sel & 0x47 == 0x46: pass   # R6 at $C000
                        elif sel & 7 >= 6:
                            s = (A, X, Y, setb(bk, (sel & 7) - 6, None if v is None else v & (nb - 1)), ms)
                elif mem.mmc1:
                    # serial port: 5 writes of bit 0, bit 7 resets. "sr" =
                    # (bits so far or None, count); unknown: a fresh sequence
                    bits, cnt = getm(s, "sr") or (0, 0)
                    if v is not None and v & 0x80:
                        bits, cnt = 0, 0
                    else:       # an unknown value is a bit too: resets are immediates
                        bits = None if v is None or bits is None else bits | (v & 1) << cnt
                        cnt += 1
                    if cnt == 5:
                        reg = (arg >> 13) & 3
                        if reg == 3:
                            s = (A, X, Y, setb(None, 0, None if bits is None else bits & (nb - 1)), ms)
                        elif reg == 0:
                            P.m1ctrl.add(a)
                            if bits is not None and nb == 2 and not bits & 8:
                                P.m1flat = True         # 32K at $8000: mode 3 with bank 0 (m1_ctrl)
                            elif bits is None or bits & 0x0C != 0x0C:
                                P.m1mode.add(a)
                        bits, cnt = 0, 0
                    s = setm(s, "sr", (bits, cnt))
                else:
                    if v is not None:
                        ra = rom_addr(a, mode, arg, s)
                        if ra is not None: v = (v | mem.d0rom) & rd(ra)
                    s = (A, X, Y, setb(None, 0, None if v is None else v & (nb - 1)), ms)
            else:
                r = ram_addr(mode, arg, s)
                if r is not None: s = setm(s, r, v)
        elif m in ("TAX", "TAY", "TXA", "TYA"):
            src = {"TAX": A, "TAY": A, "TXA": num(X), "TYA": Y}[m]
            s = ((A, src, Y) if m == "TAX" else (A, X, src) if m == "TAY" else (src, X, Y)) + (bk, ms)
        elif m in ("INX", "DEX"):
            s = (A, None if num(X) is None else (X + (1 if m == "INX" else -1)) & 0xFF, Y, bk, ms)
        elif m in ("INY", "DEY"):
            s = (A, X, None if Y is None else (Y + (1 if m == "INY" else -1)) & 0xFF, bk, ms)
        elif m in ("PHA", "PHP"):
            if stk is not None: s = setm(s, "stk", stk + (A if m == "PHA" else None,))
        elif m in ("PLA", "PLP"):
            v = stk[-1] if stk else None
            s = setm(s, "stk", stk[:-1] if stk else None)
            if m == "PLA": s = (v,) + s[1:]
        elif m in ("AND", "ORA", "EOR") and mode == "imm" and A is not None:
            s = ({"AND": A & arg, "ORA": A | arg, "EOR": A ^ arg}[m], X, Y, bk, ms)
        elif m in ("ASL", "LSR") and mode == "acc" and A is not None:
            s = ((A << 1) & 0xFF if m == "ASL" else A >> 1, X, Y, bk, ms)
        elif m in _A_WRITERS or (mode == "acc"):
            s = (None, X, Y, bk, ms)
        elif m == "TSX":
            s = (A, ("S", len(stk)) if stk is not None else None, Y, bk, ms)
        elif m in ("INC", "DEC", "ASL", "LSR", "ROL", "ROR"):
            r = ram_addr(mode, arg, s)
            if r is not None: s = setm(s, r, None)

        # Z of the last instruction that set it, when its result is known:
        # a loop's exit branch can only go one way (LDX #n / DEX / BNE)
        reg = {"LDA": 0, "AND": 0, "ORA": 0, "EOR": 0, "TXA": 0, "TYA": 0, "PLA": 0,
               "LDX": 1, "INX": 1, "DEX": 1, "TAX": 1, "LDY": 2, "INY": 2, "DEY": 2, "TAY": 2}.get(m)
        if reg is not None:
            val = s[reg]
            s = setm(s, "z", int(val == 0) if isinstance(val, int) else None)
        elif m in ("CMP", "CPX", "CPY", "ADC", "SBC", "BIT", "ASL", "LSR", "ROL", "ROR",
                   "INC", "DEC", "PLP", "TSX"):
            s = setm(s, "z", None)
        if mode == "rel":
            z = getm(s, "z")
            go = [(branch_target(a, arg), s)]
            stay = [] if a in P.nofall else [(fall, s)]
            if z is not None and m in ("BEQ", "BNE"):
                return (go if (m == "BEQ") == bool(z) else stay), None
            return go + stay, None
        if m == "JSR":
            if mem.at(a, arg) in engines:
                if not a >> 16 and nsl == 1:    # the bank of the table's cases
                    old = dbank.get(a, frozenset())
                    dbank[a] = None if bk is None or old is None else old | bk
                return [], each(tables.get(a, []), s)
            r, after = call(a, arg, s), P.inline_cont.get(a, fall)
            if r is None:
                # the NMI handler may have switched banks (Hillsfar)
                if after in code: stuck[after, (None, None, None, bk and bk | {(None,) * nsl}, frozenset())] = True
                return [], None
            return [(after, r)], None
        if m == "JMP":
            if a in dispatch: return [], each(dispatch[a], s)
            t = arg
            if mode == "ind":
                p = mem.at(a, arg) if arg >= 0x8000 else None
                if p is None or not mem.inrom(p): return [], havoc(s)
                t = mem.jmp_word(p)
            v = mem.at(a, t)
            if v is not None: return [(v, s)], None
            return [], call(a, t, s)         # tail call into another slot
        if m == "RTS":
            return [], (each(dispatch[a], s) if a in dispatch else s)
        if m in ("RTI", "BRK"): return [], None
        return [(fall, s)], None

    import sys
    sys.setrecursionlimit(max(sys.getrecursionlimit(), 20000))
    # Bank 0 at power-on, as the runtime starts (Snake Rattle'n Roll's reset jumps
    # to $8251 before any switch). Trusted for the reset code's own calls only:
    # further on, an NMI may have switched banks (Metroid). A set without bank 0
    # may be incomplete, from a recursive switch routine (Elite $C0AE). Added to
    # the guesses, which find the other 32K banks' code (Bases Loaded).
    reset, start = P.vectors["RESET"], {}
    if nsl == 1 and reset in code:
        routine(reset, (None, None, None, frozenset({(0,)}), frozenset()))
        start = {a: xbank[a] for a in summ[reset][3] if 0 in (xbank.get(a) or ())}
        for d in (xbank, dbank, memo, ncontexts, P.izy_bank, passed, stuck): d.clear()
    unknown = (None, None, None, None, frozenset())
    for v in P.roots:
        if v in code: routine(v, unknown)
    # then what only a pointer table or a guess reaches, and what follows a call
    # that seems endless, as an NMI ends it (Wizardry - The Knight of Diamonds
    # $FCB8: TSX / STX $1B / a loop; the NMI: LDX $1B / TXS / RTS). It adds the banks its
    # calls select, and takes nothing back from what the vectors showed: it may
    # be no code (Wizardry $F89D: LDX #7 / JSR / JMP $8000)
    modes = [getattr(P, k) for k in ("mode1", "mode1_unknown", "mmctrl", "m1mode", "m1ctrl")]
    before, sure, flat = [set(x) for x in modes], [(d, dict(d)) for d in (xbank, dbank, P.izy_bank)], P.m1flat
    done = set(passed)
    for v in sorted(P.extra & code.keys()):
        if v not in passed: routine(v, unknown)
    while work := [k for k, new in stuck.items() if new and k[0] not in done]:
        for k in work:
            stuck[k] = False
            routine(*k)
    for d, old in sure: d.update((a, bk) for a, bk in old.items() if bk is not None and d[a] is None)
    # what only this pass showed may not be all: the banks are in xseen, and the
    # others are still tried (Magic Johnson's Fast Break: a sound driver in four)
    for a in xbank.keys() - sure[0][1].keys(): xbank[a] = None
    for x, old in zip(modes, before): x &= old
    P.m1flat = flat
    P.start_new = {a: bk for a, bk in start.items() if xbank.get(a, ()) is None}
    P.mode1_unknown = {a for a in P.mode1_unknown if not _countdown_store(code, a)}
    if mem.mmc1:
        loops = _m1_loop_modes(code, mem)
        P.m1mode |= loops; P.m1ctrl |= loops
    P.dbank_new = dbank
    return xbank


_WRITES = {"X": {"LDX", "TAX", "TSX", "INX", "DEX"}, "Y": {"LDY", "TAY", "INY", "DEY"}}


def _empties_stack(code, a):
    """TXS at a with a constant X >= $40 from a straight run back to an LDX #imm: LDX #$FF /
    TXS, or LDX #0 / STX $2000 / STX $2001 / DEX / TXS (Alfred Chicken $C5C7),
    or a vblank countdown LDX #n / loop: ... DEX / BPL loop / TXS that exits at
    X = $FF (Wolverine $FF5A)."""
    pre = [p for p in code if p + code[p][0] == a]
    if len(pre) == 1 and code[pre[0]][1] == "BPL":
        loop = branch_target(pre[0], code[pre[0]][3])
        dex = [p for p in code if p + code[p][0] == pre[0]]
        ldx = [p for p in code if p + code[p][0] == loop]
        if len(dex) == 1 and code[dex[0]][1] == "DEX" and len(ldx) == 1 \
                and code[ldx[0]][1:3] == ("LDX", "imm") and code[ldx[0]][3] < 0x80 \
                and loop <= dex[0] and not any(loop <= p < dex[0] and code[p][1] in _WRITES["X"]
                                               for p in code):
            return True
    run, b = [], a
    for _ in range(8):
        pre = [p for p in code if p + code[p][0] == b]
        if len(pre) != 1: return False
        b = pre[0]; n, m, mode, arg = code[b]
        # DEX / BNE falls through at X = 0 (Shadow Warriors 2 $FB78)
        dec = m == "BNE" and [code[p][1] for p in code if p + code[p][0] == b] in (["DEX"], ["INX"])
        if (m, mode) == ("LDX", "imm") or dec:
            x = 0 if dec else arg
            for m in reversed(run): x = (x + (m == "INX") - (m == "DEX")) & 0xFF
            # any fresh base, not only $FF: LDX #$4F / TXS (All-Pro Basketball
            # $C121), #$7F (Hook $FF6F), #$FE (Spy vs Spy $8013), unless the
            # code pulls from it before pushing: LDX #$F0 / TXS / RTS switches
            return x == 0xFF or x >= 0x40 and not _pulls_first(code, a)
        # a vblank wait loop between them keeps X (Stack-Up $810A: LDX #0 /
        # STX $2000 / STX $2001 / LDA $2002 / BPL / DEX / TXS)
        if mode == "rel" and not dec:
            t = branch_target(b, arg)
            if t < b and not any(t <= p < b and code[p][1] in _WRITES["X"] | {"JSR", "TXS"} for p in code):
                b = t
                continue
        if m in _WRITES["X"] - {"INX", "DEX"} or mode == "rel" or m in ("JSR", "JMP", "RTS", "RTI", "BRK"): return False
        run.append(m)
    return False


def _pulls_first(code, a):
    """The straight run after a reaches a pull or a return before any push."""
    for _ in range(32):
        a += code[a][0]
        m = code.get(a, (0, None))[1]
        if m in ("PLA", "PLP", "RTS", "RTI"): return True
        if m is None or m in ("PHA", "PHP", "JSR", "JMP", "BRK") or code[a][2] == "rel": return False
    return False


def _countdown_store(code, a):
    """STX/STY at a in LDr #k (k < $40) / [up to 3 others] / t: ... / DEr /
    BPL t: the register only holds k..0, so the MMC3 PRG mode bit stays clear
    (Dragon Spirit $CEB8: LDX #5 / STX $8000 / ... / DEX / BPL)."""
    r = {"STX": "X", "STY": "Y"}.get(code[a][1])
    if r is None: return False
    b, k = a, 0
    while k < 12 and b in code and code[b][1] != "BPL":
        b += code[b][0]; k += 1
    if b not in code or code[b][1] != "BPL": return False
    t = branch_target(b, code[b][3])
    if not t <= a: return False
    ld = t
    for _ in range(4):
        pre = [p for p in code if p + code[p][0] == ld]
        if len(pre) != 1: return False
        ld = pre[0]
        n, m, mode, arg = code[ld]
        if (m, mode) == ("LD" + r, "imm"): break
        if m in _WRITES[r] or mode == "rel" or m in ("JSR", "JMP", "RTS", "RTI", "BRK"): return False
    else: return False
    if code[ld][3] >= 0x40: return False
    c, last = t, None
    while c != b:
        if c not in code: return False
        m = code[c][1]
        if m in ("JSR", "JMP", "RTS", "RTI", "BRK") or (m in _WRITES[r] and c + code[c][0] != b): return False
        last, c = m, c + code[c][0]
    if last != "DE" + r: return False

    def into(p):
        n, m, mode, arg = code[p]
        if mode == "rel": v = branch_target(p, arg)
        elif m in ("JMP", "JSR") and mode == "abs": v = arg
        else: return False
        return ld & 0xFFFF < v & 0xFFFF <= b & 0xFFFF
    # only the LDr falls into the loop from outside it
    return not any(not ld <= p <= b and into(p) for p in code)


TBL_READS = {"LDA", "LDX", "LDY", "CMP", "CPX", "CPY", "ADC", "SBC", "AND", "ORA", "EOR", "BIT"}


def pushed_before(code, a):
    """PHAs (minus PLAs) in the straight-line code just before a."""
    n = 0
    for _ in range(8):
        for k in (1, 2, 3):
            if code.get(a - k, (0,))[0] == k: break
        else: break
        a -= k
        m = code[a][1]
        if m == "PHA": n += 1
        elif m == "PLA": n -= 1
        elif m in ENDS_FLOW or m in ("JSR", "BRK") or code[a][2] == "rel": break
    return n


def _indexed_saves(P):
    """Prove paired LDX/DEX/BPL saves and LDX/INX/CPX restores.

    The loop headers see many different data depths, but the pair has
    no net effect on the return frame. Require a single entry and exit.
    """
    code = P.code
    for start, (size, op, mode, base) in code.items():
        if op != "LDA" or mode not in ("zpx", "abx"): continue
        init = code.get(start - 2)
        if not init or init[1:3] != ("LDX", "imm") or init[3] >= 128: continue
        count = init[3] + 1
        push = start + size
        if code.get(push, (0, ""))[1] != "PHA" or code.get(push + 1, (0, ""))[1] != "DEX": continue
        if code.get(push + 2) != (2, "BPL", "rel", 256 - size - 4): continue
        # Allow ordinary calls and balanced temporary data above the save.
        b, depth, pull = push + 4, 0, None
        while b in code and b < start + 160:
            if not depth and code[b] == (2, "LDX", "imm", 0) and code.get(b + 2, (0, ""))[1] == "PLA":
                pull = b + 2
                break
            n, m, md, _ = code[b]
            if m in ENDS_FLOW or md == "rel" or m in ("TXS", "TSX") or b in P.nofall \
                    or b in P.inline_cont or b in P.tables or b in P.resume: break
            if m in ("PHA", "PHP"): depth += 1
            if m in ("PLA", "PLP"): depth -= 1
            if depth < 0: break
            b += n
        if pull is None: continue
        if code.get(pull + 1) != (size, "STA", mode, base): continue
        inc = pull + 1 + size
        if code.get(inc, (0, ""))[1] != "INX" or code.get(inc + 1) != (2, "CPX", "imm", count): continue
        branch = code.get(inc + 3)
        if not branch or branch[1] not in ("BNE", "BCC") or branch_target(inc + 3, branch[3]) != pull: continue
        if any(a in P.labels for a in range(start, inc + 5) if a not in (start, pull)): continue
        # The two back edges already make both heads labels. Check for
        # additional entries that would bypass either counter setup.
        heads = {start, pull}
        if heads.intersection(P.roots) or heads & (P.extra | P.calls | P.pushed): continue
        if any(heads.intersection(ts) for ts in (*P.tables.values(), *P.dispatch.values(), *P.resume.values())): continue
        if any((md == "rel" and a not in (push + 2, inc + 3) and branch_target(a, arg) in heads)
               or (m == "JMP" and md == "abs" and arg in (start & 0xffff, pull & 0xffff))
               for a, (_, m, md, arg) in code.items()): continue
        yield push
        yield pull


def _conditional_saves(P):
    """Conditional or nested data saves need not have a fixed depth at
    loop joins. Match contiguous LDA/PHA groups with reverse PLA/STA
    groups guarded by a branch. Keep these bytes on the real data stack
    but count neither group towards the static return-frame depth."""
    code = P.code
    data = set(_indexed_saves(P))
    # Bulk transfers push X bytes, then consume two per iteration of
    # a second loop. Neither loop has a fixed depth at its back edge.
    for a, (_, op, mode, count) in code.items():
        if op != "LDX" or mode != "imm" or not count or count % 2: continue
        if code.get(a + 2, ())[1:3] != ("LDA", "aby"): continue
        if [code.get(a + k, (0, ""))[1] for k in (5, 6, 7)] != ["PHA", "DEY", "DEX"]: continue
        if code.get(a + 8) != (2, "BNE", "rel", 0xF8): continue
        b = a + 10
        while b in code and code[b][1] in ("LDA", "STA") and b < a + 40:
            b += code[b][0]
        if code.get(b - 4) != (2, "LDA", "imm", count // 2): continue
        counter = code[b - 2][3] if code.get(b - 2, ())[1:3] == ("STA", "zp") else None
        if counter is None or code.get(b, (0, ""))[1] != "PLA": continue
        if code.get(b + 1, ())[1:3] != ("STA", "zp") or code[b + 1][3] == counter: continue
        if code.get(b + 3, (0, ""))[1] != "PLA": continue
        c = b + 4
        while c in code and c < b + 48:
            n, m, mode, arg = code[c]
            if (m, mode, arg) == ("DEC", "zp", counter):
                end = code.get(c + n)
                if end and end[1] == "BNE" and branch_target(c + n, end[3]) == b:
                    data.update((a + 5, b, b + 3))
                break
            if m not in ("JSR", "LDY", "LDA", "STA", "INY", "BNE"): break
            if m == "BNE" and not b + 4 <= branch_target(c, arg) < c: break
            if m == "STA" and arg == counter: break
            c += n
    for branch, (_, op, mode, offset) in code.items():
        if op != "BEQ": continue
        start = branch + 2
        if code.get(start, (0, ""))[1] != "PLA": continue
        restores, a = [], start
        while code.get(a, (0, ""))[1] == "PLA" and a + 1 in code:
            n, m, mode, dst = code[a + 1]
            if m != "STA" or mode not in ("abs", "zp") or dst >= 0x800: break
            restores.append((a, n, mode, dst))
            a += n + 1
        if len(restores) < 2 or branch_target(branch, offset) < a: continue
        # Both ends must test the same flag, or increment/decrement
        # the same nesting counter. Proximity alone is not enough.
        candidates = set()
        for size in (2, 3):
            guard = code.get(branch - size)
            if not guard or guard[0] != size or guard[2] not in ("abs", "zp"): continue
            for site in range(branch - 128, branch + 129):
                if site >> 16 != branch >> 16: continue
                if guard[1] == "DEC" and code.get(site) == (size, "INC", *guard[2:]):
                    candidates.add(site + size)
                if guard[1] == "LDA" and code.get(site) == guard:
                    check = code.get(site + size)
                    if check and check[1] == "BNE":
                        candidates.add(branch_target(site + size, check[3]))
                    if check and check[1] == "BEQ" and branch_target(site + size, check[3]) == branch - size:
                        candidates.add(site + size + 2)
        for b in sorted(candidates):
            pushes = []
            for _, n, mode, dst in reversed(restores):
                if code.get(b) != (n, "LDA", mode, dst) or code.get(b + n) != (1, "PHA", "imp", None):
                    break
                pushes.append(b + n)
                b += n + 1
            else:
                data.update(pushes)
                data.update(r[0] for r in restores)
                break
    return data


def _saved_stack(code, mem, extra=()):
    """A routine that borrows S to pull data: TSX / STX m / LDX #n / TXS ...
    LDX m / TXS, with no call and no other write to m in between (Konami's
    VRAM buffer in page 1: Zen $CD33, Parodius $DACB, Tiny Toon 2 $CCDB).
    -> ({TXS that puts S back: its TSX}, RTS in between: jumps through the
    data). Taken for a task switch, they dropped every Z80 frame."""
    out, held, jumps = {}, set(), set()
    def walk(a, var, borrowed):
        seen, work = set(), [(a, borrowed)]
        while work:
            a, b = work.pop()
            while a in code and (a, b) not in seen:
                seen.add((a, b))
                n, m, mode, arg = code[a]
                if m == "TSX" or var is None and (m == "TXS" or a in held): break
                if m == "TXS": b = True
                if mode in ("zp", "abs") and arg == var:
                    if m == "LDX" and code.get(nxt(a, n), (0, ""))[1] == "TXS": out[nxt(a, n)] = tsx
                    if m not in ("LDA", "LDY", "CPX", "CMP"): break
                if mode == "rel": work.append((branch_target(a, arg), b))
                if m == "JMP" and mode == "abs" and mem.at(a, arg) is not None: work.append((mem.at(a, arg), b))
                if m == "JSR" or m in ENDS_FLOW: break
                a = nxt(a, n)
        return seen
    for tsx in [p for p, c in code.items() if c[1] == "TSX"]:
        n, m, mode, var = code.get(tsx + 1, (0, "", "", None))
        if m != "STX" or mode not in ("zp", "abs"): continue
        known, seen = len(out), walk(tsx + 1 + n, var, False)
        if len(out) > known: held |= {a for a, b in seen if b}
    # a target such an RTS reaches, found at run time, that goes back in there
    for t in extra:
        seen = {a for a, b in walk(t, None, True)}
        if seen & held: jumps |= seen
    return out, {a for a in held | jumps if code[a][1] == "RTS"}


def _stack_depth(P):
    """Depth (bytes pushed since the current routine was entered) per address.

    A PLA at depth <= 0 pops the routine's own return address; two of them in
    a row outside a dispatcher is the 'drop return frame' idiom.
    TXS after TSX in the same flow restores the depth TSX saw (P.txs_restore).
    """
    code = P.code
    depth, P.txs_restore, P.stack_switch_rts = {}, set(), set()
    P.txs_switch_rts = set()    # the subset reached after a real TXS (switched == 2)
    P.neg_rts = set()       # RTS walked at a negative depth on some path (see rts_pop)
    P.shared_pulls = set()
    P.shared_returns = set()
    P.data_stack = _conditional_saves(P)
    marked = any(pushed_before(code, site) >= 2 for site in P.tables)
    P.stack_switch_code = set()
    yielders = getattr(P, "yielders", set())
    saved, P.data_rts = _saved_stack(code, P.mem, P.extra)
    # TXS that only empties the stack (LDX #$FF / TXS) switches to nothing
    tsx = any(c[1] == "TSX" or c[1] == "TXS" and not _empties_stack(code, a) for a, c in code.items())
    sw_seen = set()
    # z = (Z flag, Z saved by the last PHP), each 1 / 0 / None (unknown):
    # LDA #0 / PHP / JSR / PLP / BNE takes the branch on one path into the
    # code and not on another, which arrives at another depth
    Z0 = (None, None)
    work = [(r, 0, None, False, Z0) for r in P.roots]
    work += [(t, 0, None, False, Z0) for t in P.calls]
    # Runtime-discovered targets have no translated Z80 CALL frame. They
    # return through the emulated 6502 stack even when the target is reached
    # after an earlier stack switch.
    mem = P.mem
    # ... unless a JSR calls them (dyn_call keeps a Z80 frame): task entries
    # pushed as data and reached by RTS are the switched ones
    # Without TSX there's no saved stack to switch to, and the 6502 stack
    # holds no return addresses (see the translator's faithful mode).
    called = {c[3] for c in code.values() if c[1] == "JSR"}
    # a JMP table slot is reached through JSR / JMP (ind) (Ivan Ironman bank
    # trampoline JSR $8000: JMP ($22) to $8060 JMP $B376), not as a task entry
    def slot(t): return all(code.get(t + k, (0, ""))[1:3] == ("JMP", "abs") for k in (0, -3)) \
        or all(code.get(t + k, (0, ""))[1:3] == ("JMP", "abs") for k in (0, 3))
    work += [(t, 0, None, tsx and (t & 0xFFFF) not in called and not slot(t), Z0) for t in sorted(P.extra)]
    alt = {}        # address -> other depths it was walked at
    zs = {}         # address -> z states it was walked with
    P.stack_conflicts = {}

    P.stack_loops = {}

    def conflict(a, d):
        msg = f"inconsistent stack depth at ${a:04X} ({depth[a]} vs {d})"
        # Only returns, pulls and TXS translate differently per depth. Any
        # other instruction that sees many depths sits in a loop that pushes
        # on every pass (copying page 1 to the stack): nothing to resolve.
        if code[a][1] not in ("RTS", "RTI", "TXS", "PLA", "PLP"):
            P.stack_loops.setdefault(a, msg)
        elif a not in P.stack_conflicts:
            P.stack_conflicts[a] = msg
    while work:
        a, d, sx, switched, (zk, pz) = work.pop()
        while a in code:
            if a in saved and sx is None: break     # walked from its TSX
            other = False
            if a in depth:
                if switched:
                    P.stack_switch_code.add(a)
                shared_dispatch_rts = a in P.dispatch and code[a][1] == "RTS" \
                    and {depth[a], d} == {0, 2}
                # 0 vs -2: a tail jump after PLA/PLA dropped the return frame
                # runs in the caller's frame, translated the same way
                if depth[a] != d and not shared_dispatch_rts \
                        and not (abs(depth[a] - d) == 2 and max(depth[a], d) <= 0) \
                        and not switched and a not in P.stack_switch_code:
                    # walk on at this depth too: the paths may meet again
                    # (see z); only where the depth changes the translation
                    # is it a conflict
                    seen = alt.setdefault(a, set())
                    if d in seen: break
                    if len(seen) >= 4: conflict(a, d); break
                    seen.add(d); other = True
                # first reached unswitched, now switched: walk on so its RTS is
                # marked. Known Z prunes branches: walk again with other flags
                elif (not switched or a in sw_seen) and (
                        (None, None) in zs.get(a, ()) or (zk, pz) in zs.get(a, ())): break
            else: depth[a] = d
            zs.setdefault(a, set()).add((zk, pz))
            if switched:
                sw_seen.add(a)
                P.stack_switch_code.add(a)
            n, m, mode, arg = code[a]
            if m == "RTS" and d < 0 and d % 2 == 0: P.neg_rts.add(a)
            # where the depth changes the translation: returns, TXS, pulls of
            # the return address
            if other and (m == "RTS" or m in ("PLA", "PLP") and min(depth[a], d) <= 0):
                # The same pair can discard either a dispatcher mark or
                # a normal JSR frame. drop_frame distinguishes them at run time.
                if m == "RTS" and marked and {depth[a], d} == {0, 2} and not tsx and mem.ux:
                    P.shared_returns.add(a)
                    break
                if m == "PLA" and {depth[a], d} == {0, 2} and code.get(a + 1, (0, ""))[1] == "PLA" and marked:
                    P.shared_pulls.add(a)
                    break
                conflict(a, d); break
            if a in P.data_stack: pass
            elif m in ("PHA", "PHP"): d += 1
            elif m in ("PLA", "PLP"): d -= 1
            elif m == "TSX":
                sx = d
                work += [(t, d, d, switched, Z0) for t, p in saved.items() if p == a]
            elif m == "TXS":
                if sx is not None:
                    d = sx; P.txs_restore.add(a)
                else:
                    # TXS has selected a separate 6502 stack. Its current
                    # height is unrelated to the caller's tracked frame.
                    d = 0
                    # LDX #$FF / TXS only empties the stack (the RESET
                    # prologue): the same stack, not a task switch, so the
                    # code after it keeps plain Z80 return frames
                    if not _empties_stack(code, a):
                        switched = 2
            elif m in ("TAX", "INX", "DEX", "LDX", "PLX"):
                sx = None
            if m == "RTS" and switched:
                P.stack_switch_rts.add(a)
                if switched == 2: P.txs_switch_rts.add(a)
            if m == "PHP": pz = zk
            elif m == "PLP": zk = pz
            elif m in ("LDA", "LDX", "LDY") and mode == "imm": zk = int(arg == 0)
            elif m == "ORA" and mode == "imm" and arg: zk = 0
            elif m not in ("STA", "STX", "STY", "PHA", "CLC", "SEC", "CLI", "SEI", "CLD", "SED",
                           "CLV", "NOP", "TXS") and mode != "rel": zk = None
            if mode == "rel":
                # A normal branch can borrow the final RTS of an NMI
                # unwind. rts_edge emits its return at the branch site.
                target = branch_target(a, arg)
                if a not in P.nmi_body and target in P.nmi_body and code[target][1] == "RTS" and d == 0:
                    a = nxt(a, n)
                    continue
                if m in ("BNE", "BEQ"):
                    zt = int(m == "BEQ")        # Z when taken
                    if zk is None or zk == zt:
                        work.append((branch_target(a, arg), d, sx, switched, (zt, pz)))
                    if zk == zt: break          # always taken
                    zk = 1 - zt
                else:
                    work.append((branch_target(a, arg), d, sx, switched, (zk, pz)))
            if m == "JMP" and mode == "abs":
                v = mem.at(a, arg)
                tg = [v] if v is not None else [mem.banked(arg, b) for b in P.xbank.get(a) or ()]
                work += [(t, d, sx, switched, (zk, pz)) for t in tg]
            if a in P.dispatch:
                # RTS-trick: the two pushed bytes are consumed by the jump
                work += [(t, d - 2 if m == "RTS" or a in P.ind_call else d, None, False, Z0) for t in P.dispatch[a]]
            if a in P.resume:
                work += [(t, d, sx, switched, (zk, pz)) for t in P.resume[a] if t != nxt(a, n)]
            if a in P.ind_call:     # the targets' RTS pops the pushed return
                work.append((P.ind_call[a], d - 2, sx, switched, Z0))
            if m == "BRK" and mem.mmc1:
                if a in P.brk_services:
                    entry, service, resume, *callbacks = P.brk_services[a]
                    work.extend((t, 0, None, False, Z0) for t in callbacks)
                    work.extend([(entry, 2, None, False, Z0), (service, 0, None, False, Z0)])
                else:
                    resume = canon(a + 2)
                work.append((resume, d, sx, switched, Z0))
                break
            if m in ENDS_FLOW or a in P.nofall: break
            if m == "JSR" and mem.at(a, arg) in P.engines:
                # cases run at the dispatch site's depth (the engine pops its own
                # return); after PHA/PHA their RTS returns through the pushed
                # pair, whatever depth the caller ran at (Castlevania $E959,
                # in a routine entered at -2): depth 2, as a dispatch RTS
                cd = 2 if pushed_before(code, a) >= 2 else d
                work += [(t, cd, None, False, Z0) for t in P.tables.get(a, [])]
                break
            if a in P.inline_cont:
                work.append((P.inline_cont[a], d, sx, switched, Z0))
                break
            # a routine that yields to another 6502 task: when it returns, the
            # Z80 stack holds another task's frames, so what follows is switched
            if m == "JSR" and mem.at(a, arg) in yielders: switched = True
            a = nxt(a, n)
    P.depth = depth
    if not yielders:
        P.yielders = _yielders(P)
        if P.yielders: return _stack_depth(P)
    P.called_rts = _called_returns(P)
    # Only the final traversal knows which calls can switch stacks. The
    # translator must see exactly one diagnostic per final conflict so it
    # can account for page-1 recovery without leaving a stale warning.
    P.warnings.extend(P.stack_conflicts.values())


def _called_returns(P):
    """RTS that a JSR-called routine reaches on its caller's stack."""
    code, seen, out, work = P.code, set(), set(), list(P.calls)
    while work:
        a = work.pop()
        while a in code and a not in seen:
            seen.add(a)
            n, m, mode, arg = code[a]
            if m == "RTS" and a not in P.dispatch: out.add(a)
            if m == "TXS" and not _empties_stack(code, a): break
            if mode == "rel": work.append(branch_target(a, arg))
            if m == "JMP" and mode == "abs" and P.mem.at(a, arg) is not None: work.append(P.mem.at(a, arg))
            if m == "JSR" and P.mem.at(a, arg) in P.yielders | P.engines: break
            if m in ENDS_FLOW or a in P.nofall: break
            a = P.inline_cont.get(a, nxt(a, n))
    return out


def _yielders(P):
    """Entry addresses of routines that (transitively) reach a TXS that
    selects another stack: the cooperative-task switchers and their callers."""
    code, mem = P.code, P.mem
    # LDX #$FF / TXS only empties the stack (RESET, soft reset): no task switch
    txs = {a for a, c in code.items() if c[1] == "TXS" and a not in P.txs_restore
           and not _empties_stack(code, a)}
    calls, hit = {}, {}
    def scan(t):
        if t in calls: return
        seen, st, js, tx = set(), [t], set(), False
        while st:
            a = st.pop()
            while a in code and a not in seen:
                seen.add(a)
                n, m, mode, arg = code[a]
                if a in txs: tx = True
                if m == "JSR" and mem.at(a, arg) is not None: js.add(mem.at(a, arg))
                if mode == "rel": st.append(branch_target(a, arg))
                if m == "JMP" and mode == "abs":
                    v = mem.at(a, arg)
                    if v is not None: st.append(v)
                if m in ENDS_FLOW or a in P.nofall: break
                a = nxt(a, n)
        calls[t], hit[t] = js, tx
        for j in js: scan(j)
    for t in set(P.roots) | set(P.calls): scan(t)
    ys = {t for t, h in hit.items() if h}
    while True:
        add = {t for t, js in calls.items() if t not in ys and js & ys}
        if not add: return ys
        ys |= add


def trace_with_pointers(prg, kind, extra, *, has_wram=False):
    """Discover pointer targets, keeping supplied and observed entries authoritative."""
    entries = list(extra)
    P = trace(prg, kind, entries, has_wram=has_wram)
    static = set()
    for _ in range(8):
        found = ptr_tables(P) - set(P.code) - set(entries)
        if not found: break
        static.update(found)
        entries.extend(sorted(found))
        P = trace(prg, kind, entries, inferred=static, has_wram=has_wram)

    # Candidates from the same round were tested against the previous
    # code map. One can now overlap a routine reached by another. Retry
    # without the blocked guesses, preserving order and all native paths.
    blocked = static.intersection(P.blocked_entries)
    rejected = {}
    while blocked:
        trial = trace(prg, kind, [a for a in entries if a not in blocked],
                      inferred=static - blocked, has_wram=has_wram)
        # Removing a guess can change bank inference and make it viable
        # again. Keep those entries and retry only the shrinking remainder.
        supported = blocked.intersection(ptr_tables(trial))
        if supported:
            blocked.difference_update(supported)
            continue
        if (trial.code == P.code and trial.labels == P.labels - blocked
                and trial.tables == P.tables and trial.dispatch == P.dispatch
                and trial.xbank == P.xbank and trial.calls == P.calls
                and trial.nofall == P.nofall and trial.skips == P.skips
                and trial.alternates == P.alternates
                and set(trial.warnings) <= set(P.warnings)):
            rejected = {a: P.blocked_entries[a] for a in blocked}
            static.difference_update(blocked)
            P = trial
        break
    P.static, P.rejected_pointers = static, rejected
    return P


WAIT_OPS = {"LDA", "LDX", "LDY", "CMP", "CPX", "CPY", "BIT", "AND", "DEX", "DEY", "INX", "INY", "NOP"}


def by_use(P):
    """The traced code, what probably runs most first. How often is estimated from the
    vectors down, an NMI handler 10 times for each reset: a backward branch is mostly
    taken, another one half of the time, and a jump table or one of several banks
    shares it out. What nothing known leads to counts little, a guessed pointer target
    least. Short loops that only wait come first: a few bytes that run all the time."""
    code, mem, guessed = P.code, P.mem, getattr(P, "static", set())
    after = {}                                  # address -> [(what runs next, share)]
    for a, (n, m, mode, arg) in code.items():
        to, on = [], P.inline_cont.get(a, nxt(a, n))
        if mode == "rel":
            t = branch_target(a, arg)
            p = .8 if t <= a else .5
            to += [(t, p), (on, 1 - p)]
        else:
            if m in ("JMP", "JSR") and mode == "abs":
                t = mem.at(a, arg)
                if t is not None: to.append((t, .8 if m == "JMP" and t <= a else 1))
                else:
                    ts = {mem.banked(arg, b) for b in P.xbank.get(a) or P.xseen.get(a) or range(mem.nbanks)} & code.keys()
                    to += [(t, 1 / len(ts)) for t in sorted(ts)]
            for found in P.tables, P.dispatch:
                ts = found.get(a, ())
                to += [(t, 1 / len(ts)) for t in ts]
            if m not in ENDS_FLOW: to.append((on, 1))
        after[a] = [(t, p) for t, p in to if t in code]

    start, order, seen = {}, [], set()
    def visit(entry, weight):                   # order: a routine's code after what leads to it
        if entry not in code: return
        start.setdefault(entry, weight)
        if entry in seen: return
        seen.add(entry)
        stack = [(entry, iter(after[entry]))]
        while stack:
            a, rest = stack[-1]
            t = next((t for t, _ in rest if t not in seen), None)
            if t is None: order.append(a); stack.pop()
            else: seen.add(t); stack.append((t, iter(after[t])))
    led_to = {t for to in after.values() for t, _ in to}
    visit(P.vectors["RESET"], 1)
    for a in (*P.roots, *sorted(P.nmis)): visit(a, 10)
    for a in sorted(a for a in code if a in P.extra or a not in led_to): visit(a, .05 if a in guessed else .1)
    for a in sorted(code):
        if a not in seen: visit(a, .05)
    order.reverse()

    before = {a: [] for a in order}
    for a, to in after.items():
        for t, p in to: before[t].append((a, p))
    use = dict.fromkeys(order, 0)
    for _ in range(20):                         # loops settle; recursion only grows to the limit
        for a in order:
            use[a] = min(start.get(a, 0) + sum(use[b] * p for b, p in before[a]), 1e6)
    for a, (n, m, mode, arg) in code.items():
        t = branch_target(a, arg) if mode == "rel" else mem.at(a, arg) if (m, mode) == ("JMP", "abs") else None
        if t is None or not 0 <= a - t <= 24: continue
        loop = [b for b in range(t, a + 1) if b in code]
        if all(b == a or code[b][2] == "rel" or code[b][1] in WAIT_OPS for b in loop): use.update(dict.fromkeys(loop, 1e6))
    use.update((a, 1e6) for a in {*P.vectors.values(), *P.roots, *P.nmis} & use.keys())     # the runtime starts there
    return sorted(order, key=lambda a: -use[a])


def by_certainty(P):
    """The traced code, surest first: what the vectors reach
    through targets in a known bank, routine by routine from the main loop and
    the handlers outwards, then what hangs on a guess (one of several banks, a
    pointer table)."""
    code, mem, order = P.code, P.mem, []
    guessed = getattr(P, "static", set())
    heaps = [deque(), deque(), deque()]         # this routine, further ones, guesses
    heaps[1].extend([*P.roots, *sorted(P.nmis), *sorted(P.extra - guessed)])
    late, seen = deque([*sorted(guessed), *sorted(P.calls), *sorted(P.labels), *sorted(code)]), set()
    while True:
        q = next((h for h in (*heaps, late) if h), None)
        if q is None: return order
        a = q.popleft()
        if a in seen or a not in code: continue
        seen.add(a); order.append(a)
        n, m, mode, arg = code[a]
        here, calls, guesses = heaps
        if mode == "rel": here.append(branch_target(a, arg))
        if m in ("JMP", "JSR") and mode == "abs":
            t = mem.at(a, arg)
            banks = P.xbank.get(a) or P.xseen.get(a, ())
            if t is not None: (here if m == "JMP" else calls).append(t)
            else: (calls if len(banks) == 1 and P.xbank.get(a) else guesses).extend(mem.banked(arg, b) for b in sorted(banks))
        for found in P.tables, P.dispatch: calls.extend(found.get(a, ()))
        if m not in ENDS_FLOW: here.append(P.inline_cont.get(a, nxt(a, n)))


def by_worth(P):
    """The traced code in the order to keep it: 7 parts by_use, 3 by_certainty. Each
    puts code that runs all the time last in some games, seldom both in the same one."""
    use, sure = ({a: i for i, a in enumerate(order(P))} for order in (by_use, by_certainty))
    return sorted(use, key=lambda a: min(use[a] / .7, sure[a] / .3))


def drop(P, gone, polls):
    """Leave the code at the addresses in gone to the interpreter. P.whole: P before
    that, for what depends on all the code that runs."""
    if not hasattr(P, "whole"):
        whole = copy.copy(P)
        P.whole, whole.polls = whole, polls
    for name, v in list(vars(P).items()):
        if isinstance(v, dict): setattr(P, name, {k: x for k, x in v.items() if k not in gone})
        elif isinstance(v, set): setattr(P, name, v - gone)


def back_in(P):
    """Where the code drop left out goes on in translated code. The interpreter looks
    for it at a jump and a taken branch only: their targets, and the heads of loops for
    what it falls into."""
    back = set()
    for a, (n, m, mode, arg) in P.whole.code.items() if hasattr(P, "whole") else ():
        t = branch_target(a, arg) if mode == "rel" else P.mem.at(a, arg) if (m, mode) == ("JMP", "abs") else None
        if t in P.code and t in P.labels and (a not in P.code or t <= a): back.add(t)
    return back


def _keeps_inline_word(P, w):
    """Routine w has a helper fetch the word after its call, pulls it and only
    stores it. One that reads through it or calls on takes a data pointer."""
    a, pulls, helper = w, 0, 0
    for _ in range(24):
        d = P.code.get(a)
        if d is None: return False
        n, m, mode, arg = d
        if m == "JSR":
            if helper: return pulls == 2 and arg < 0x100
            helper = arg
        if m == "PLA": pulls += 1
        if mode == "izy": return False
        if mode == "rel" or m in ENDS_FLOW: break
        a = nxt(a, n)
    return pulls >= 2


def _pointer_values(P):
    """What the code writes into each RAM pointer a JMP (ptr) reads, followed
    back from the two stores: immediates, a table each for the low and high
    bytes (Hunt for Red October $EE12), registers set by the callers (Digger
    T. Rock $8197), another pointer (Conan $D859).
    -> set of (site, low, high); low, high: ("imm", v) or ("tab", address)"""
    code, prev, callers, stores = P.code, {}, {}, {}
    for a, (n, m, mode, arg) in code.items():
        if m not in ENDS_FLOW: prev[nxt(a, n)] = a
        if m in ("JSR", "JMP") and mode == "abs":
            v = P.mem.at(a, arg)
            if v is not None: callers.setdefault(v, []).append(a)
        if m in ("STA", "STX", "STY") and mode in ("zp", "abs") and arg < 0x800: stores.setdefault(arg, []).append(a)

    def values(r, a, depth=0):
        """[(call sites passed, value)] of register r at a"""
        out = []
        for _ in range(16):
            if depth < 2:
                for c in callers.get(a, ()): out += [((c,) + path, v) for path, v in values(r, c, depth + 1)]
            a = prev.get(a)
            if a is None: break
            _, m, mode, arg = code[a]
            if m == "LD" + r:
                kind = "imm" if mode == "imm" else "ram" if mode in ("zp", "abs") and arg < 0x800 else \
                    "tab" if mode in ("abx", "aby") and arg >= 0x8000 else None
                if kind: out.append(((), (kind, arg)))
                break
            if m in ("TXA", "TYA", "TAX", "TAY") and m[2] == r: r = m[1]
            elif m == "JSR" or r == "A" and (m in ("ADC", "SBC", "AND", "ORA", "EOR", "PLA") or mode == "acc") \
                    or r != "A" and m in ("IN" + r, "DE" + r, "TS" + r) or m == "LAX" or a in P.nofall: break
        return out

    out, done = set(), set()
    work = {arg for n, m, mode, arg in code.values() if m == "JMP" and mode == "ind" and arg < 0x800}
    while work:
        p = work.pop(); done.add(p)
        for lo in stores.get(p, ()):
            hi = min(stores.get(jmp_high(p), ()), key=lambda s: abs(s - lo), default=None)
            if hi is None or abs(hi - lo) > 32: continue
            ls, hs = (values(code[s][1][2], s) for s in (lo, hi))
            for path, l in ls:
                for q, h in hs:
                    if q != path or h[0] != l[0]: continue
                    if l[0] != "ram": out.add((path[-1] if path else lo, l, h))
                    elif h[1] == l[1] + 1 and l[1] not in done: work.add(l[1])
    return out


def ptr_tables(P, dbg=None):
    """Code the tracer has no path to, found statically:
    - targets of word tables the traced code reads as pointers (LDA tab,Y /
      LDA tab+1,Y, or tab twice with INY between) but the dispatch analysis
      didn't follow: tables copied into RAM and jumped through later (a
      task scheduler's handlers), or read a routine away from the JMP (ptr).
      JMP-style targets or RTS-trick ones (target - 1); a table of pointers
      to such tables too (two levels);
    - a pointer stored as two immediates into a zero-page pair that a
      JMP (zp) reads (LDA #<t / STA zp / LDA #>t / STA zp+1), and what
      _pointer_values finds;
    - JSR / JMP from the fixed bank to the start of a switchable slot (a
      vector at $8000 of each bank): the target in every bank where it
      looks like code, when the bank analysis couldn't tell the bank or
      the target it found is untraced.
    -> set of banked addresses, to be traced like entries.txt lines.
    dbg: a list that gets (site, table, rts, ok, entries, targets) per table."""
    mem, code = P.mem, P.code
    rd, rw, inrom = mem.rd, mem.rw, mem.inrom
    covered = {}
    for a, d in code.items():
        for i in range(d[0]): covered.setdefault(canon(a + i), a)

    def decode(a):
        o = rd(a)
        if o not in OPS: return None
        m, mode = OPS[o]
        n = MODES[mode]
        if (a & 0xFFFF) + n - 1 > 0xFFFF or not inrom(canon(a + n - 1)): return None
        if crosses(a, nxt(a, n - 1)): return None       # operand in an unknown bank
        arg = rd(canon(a + 1)) if n == 2 else rw(canon(a + 1)) if n == 3 else None
        return n, m, mode, arg

    dense = set()
    packed = set()

    def packed_branch(t, pending):
        """Check the first backward branch without following a bank switch."""
        branch = t + 3 if rd(t) == 0x20 else t
        if not inrom(branch) or rd(branch) & 0x1f != 0x10: return False
        start = mem.off(branch)
        if not inrom(branch + 63) or mem.off(branch + 63) != start + 63: return False
        data = mem.prg[start:start + 64]
        if data[1] < 128 or len(set(data)) > 3: return False
        dst = branch_target(branch, data[1])
        if (dst, None) not in pending or dst in code or not inrom(dst): return False
        if mem.off(dst) != start + 2 + data[1] - 256: return False
        if mem.slot(dst & 0xffff) != mem.slot(branch & 0xffff): return False
        # A JAM or a transfer into PPU registers cannot start a routine.
        op = rd(dst)
        return (op & 15 == 2 and op not in OPS) or (
            op in (0x20, 0x4c) and 0x2000 <= rw(dst + 1) < 0x4000)

    def plausible(t, *, complete=False, verify_dense=False):
        """t decodes as code: 64 instructions along its branches without an
        invalid opcode, a BRK, a jump out of ROM or running into the middle
        of a traced instruction"""
        if t is None or not inrom(t) or covered.get(t, t) != t: return False
        seen, work = set(), [(t, None)]
        occupied, exit_found = set(), False
        limit = 256 if complete or verify_dense else 64
        while work and len(seen) < limit:
            a, previous = work.pop()
            if a in seen: continue
            if a in code:
                exit_found = True
                continue
            if complete and (a >> 16 != t >> 16 or mem.slot(a & 0xffff) != mem.slot(t & 0xffff)):
                return False
            if not inrom(a): return False
            d = decode(a)
            if d is None or d[1] == "BRK": return False
            if not _unofficial_fallthrough(a, previous, decode, mem): return False
            if any(canon(a + i) in covered for i in range(d[0])): return False
            seen.add(a)
            n, m, mode, arg = d
            if complete:
                if rd(a) in UNOFFICIAL or m in ("RTI", "TXS") or (m == "JMP" and mode == "ind"):
                    return False
                for i in range(n):
                    if a + i in occupied or mem.slot((a+i) & 0xffff) != mem.slot(t & 0xffff):
                        return False
                    occupied.add(a + i)
                if m == "RTS": exit_found = True
            if m in ("JMP", "JSR") and mode == "abs":
                v = mem.at(a, arg)
                if complete:
                    if v is None or v in P.engines or v in P.inline or v in P.inline_fixed: return False
                    if m == "JSR": work.append((v, None))
                if v is not None and not inrom(v): return False
                if m == "JMP" and v is not None: work.append((v, None))
                if v in P.inline or v in P.inline_fixed or v in P.inline_records: continue     # data follows
            if mode == "rel": work.append((branch_target(a, arg), None))
            if m not in ENDS_FLOW: work.append((nxt(a, n), a))
        if verify_dense: return not work
        if not complete and len(seen) == 64 and len(work) > 16 and packed_branch(t, work):
            packed.add(t)
        # Packed data can decode as a long run of two-byte instructions.
        # Fallthrough runs first, leaving the branches unchecked. Only
        # recheck fixed ROM: a longer walk cannot assume a switchable
        # bank remains mapped across a call or mapper write.
        if (not complete and len(seen) == 64 and len(work) > 16
                and t <= 0xffff and mem.slot(t) is None
                and mem.off(a) == mem.off(t) + 126
                and all(MODES[OPS[rd(pc)][1]] == 2 for pc in seen)):
            dense.add(t)
        return not complete or (not work and exit_found)

    nsw = mem.nbanks - 0x4000 // mem.unit          # switchable banks

    def views(site, t):
        """how code at site may see 16-bit address t: [banked addresses],
        from the bank analysis where it knows the banks mapped at site"""
        v = mem.at(site, t)
        if v is not None: return [v]
        bk = P.dbank.get(site)
        if bk is None: return [mem.banked(t, b) for b in range(nsw)]
        return sorted({mem.banked(t, tp[mem.slot(t)]) for tp in bk if tp[mem.slot(t)] is not None})

    refs = {}       # table address -> sites that index it
    for a, (n, m, mode, arg) in code.items():
        if m in ("LDA", "LDX", "LDY") and mode in ("abx", "aby") and arg >= 0x8000:
            refs.setdefault(arg, set()).add(a)

    def word(tv, site, i):
        """the i-th word of the table at tv as code at site sees it"""
        t = canon(tv + 2 * i)
        if not inrom(t) or not inrom(canon(t + 1)): return None
        w = mem.at(site, rw(t))
        if w is None and tv >> 16:
            # a switchable-slot target read from the fixed bank: in the
            # table's own bank
            w = mem.banked(rw(t), mem.bank(tv))
        return w

    def words(tv, site):
        """the table at tv: its words as code at site sees them, up to
        traced code, the first of its own targets or 128 entries"""
        out, end = [], None       # end: the nearest word pointing past tv
        for i in range(128):
            t = canon(tv + 2 * i)
            if i and (t in code or t == end): break
            w = word(tv, site, i)
            if w is None: break
            out.append(w)
            if tv < w < (end or 1 << 32): end = w
        return out

    def walk(ws, plus):
        """-> (targets, entries, code entries): the words ws, plus added,
        while they look like code; the table ends at two entries in a row
        that don't. A lone entry that doesn't look like code is skipped."""
        tg, ent, ok, bad = [], 0, 0, 0
        for i, w in enumerate(ws):
            w = canon(w + plus)
            if w in code or plausible(w):
                ent, ok, bad = i + 1, ok + 1, 0
                if w not in tg: tg.append(w)
            elif bad: break
            else: bad = 1
        return tg, ent, ok

    def table(tv, site, depth=0):
        """targets of the code pointer table at tv, or of the tables of
        code pointers its words point to (two levels), or []"""
        ws = words(tv, site)
        # JMP-style or RTS-trick: whichever gives more code
        d, de, dk = walk(ws, 0)
        r, re_, rk = walk(ws, 1)
        tg, ent, ok, rts = (d, de, dk, False) if dk >= rk else (r, re_, rk, True)
        if len(tg) >= 2 and ok * 4 >= ent * 3 and (ok == ent or not depth):
            # Keep the original table extent and direct vs RTS vote. One
            # bad guess must not shift all the other destinations by one.
            tg = [t for t in tg if t not in packed and (t not in dense or plausible(t, verify_dense=True))]
            if dbg is not None: dbg.append((site, tv, rts, ok, ent, tg))
            return tg
        if depth: return []
        # a table of pointers to such tables (all of whose words are code):
        # most of its words, up to the first outside ROM, must be one
        ws = ws[:[inrom(w) for w in ws + [0]].index(False)]
        sub = [table(w, site, 1) for w in ws]
        if sum(1 for t in sub if t) * 2 < len(ws): return []
        return [t for tg in sub for t in tg]

    out = set()
    done = set()
    # Full-window bank gateways: JMP (zp) at $8000 selects one of the
    # consecutive absolute JMP stubs in the same page. Include each stub
    # itself in dynamic lookup, not just its destination.
    if mem.full:
        for bank in range(mem.nbanks):
            base = mem.banked(0x8000, bank)
            if rd(base) != 0x6C or rw(base + 1) >= 0x100: continue
            stubs = []
            for a in range(base + 3, base + 256, 3):
                if rd(a) != 0x4C or rw(a + 1) < 0x8000: break
                stubs.append(a)
            if len(stubs) >= 3 and base in code:
                # The stub is executable evidence. Its destination may
                # itself call an inline reader not yet known to plausible().
                out.update(a for a in stubs if covered.get(a, a) == a)
    for tab in sorted(refs):
        sites = refs[tab]
        # read as a word: tab and tab + 1, or tab twice close by (INY between)
        if tab + 1 not in refs and not (len(sites) > 1 and max(sites) - min(sites) <= 16): continue
        if tab - 1 in done: continue        # the high bytes of that table
        site = min(sites)
        for tv in views(site, tab):
            if inrom(tv):
                tg = table(tv, site)
                if tg: out.update(tg); done.add(tab)
    # JSR W / .word t, where W keeps t as code to run later: a task, or a
    # handler behind a RAM vector (Gauntlet 2: JSR $FD94 / .word $C15C)
    keep = {w for w, n in P.inline_fixed.items() if n == 2 and _keeps_inline_word(P, w)}
    for a, (n, m, mode, arg) in code.items():
        if m != "JSR" or mem.at(a, arg) not in keep: continue
        t = rw(a + 3)
        if t < 0x8000: continue         # 0: none
        v = mem.at(a, t)
        if v is not None:
            if inrom(v) and covered.get(v, v) == v: out.add(v)
            continue
        out.update(v for v in (mem.banked(t, b) for b in range(nsw))
                   if plausible(v) and v not in dense and v not in packed)
    # LDA #lo / STA zp / LDA #hi / STA zp+1 (either order) for a JMP (zp)
    ind = {arg for n, m, mode, arg in code.values() if m == "JMP" and mode == "ind" and arg < 0x100}
    for a, (n, m, mode, arg) in code.items():
        if m != "LDA" or mode != "imm": continue
        s1 = code.get(nxt(a, n))
        if not s1 or s1[1] != "STA" or s1[2] != "zp": continue
        b = nxt(nxt(a, n), s1[0])
        l2, s2 = code.get(b), code.get(nxt(b, 2))
        if not l2 or l2[1:3] != ("LDA", "imm") or not s2 or s2[1] != "STA" or s2[2] != "zp": continue
        z1, z2 = s1[3], s2[3]
        if z2 == jmp_high(z1) and z1 in ind: t = l2[3] << 8 | arg
        elif z1 == jmp_high(z2) and z2 in ind: t = arg << 8 | l2[3]
        else: continue
        t = mem.at(a, t)
        if t is not None and (t in code or plausible(t)): out.add(t)
    good = lambda v: v in code or plausible(v) and v not in dense and v not in packed
    out.update(v for v in _bank_thunks(P) if covered.get(v, v) == v)
    # a row of JMPs that traced code enters: other banks' code enters the rest
    # (Kid Niki $8026-$80BC, Digger T. Rock $8051)
    for a in [a for a, d in code.items() if d[1:3] == ("JMP", "abs") and a - 3 not in code]:
        row = [a]
        for step in (3, -3):
            b = a + step
            while inrom(b) and rd(b) == 0x4C and rw(b + 1) >= 0x8000 and covered.get(b, b) == b:
                v = mem.at(b, rw(b + 1))
                if v is not None and not good(v): break
                row.append(b); b += step
        if len(row) >= 8: out.update(row)
    # JSR W / three bytes: a bank and an address, or an address and a bank,
    # whichever is code after every call (Wizardry $F8DF)
    for w in [w for w, n in P.inline_fixed.items() if n == 3]:
        at = [a for a, d in code.items() if d[1] == "JSR" and mem.at(a, d[3]) == w]
        for bank, word in ((3, 4), (5, 3)):
            tg = [mem.at(a, v) if mem.slot(v) is None else mem.banked(v, rd(a + bank) % mem.nbanks)
                  for a in at if (v := rw(a + word)) >= 0x8000]
            if len(tg) == len(at) > 1 and all(v is not None and good(v) for v in tg):
                out.update(tg)
                break
    for a, d in code.items():
        if d[1] == "JSR" and P.inline_records.get(mem.at(a, d[3])) == "words":
            out.update(v for b in range(a + 4, a + 4 + rd(a + 3), 2) if (v := mem.at(a, rw(b))) is not None and good(v))
    # LDA #lo / SBC a / STA zp / LDA #hi / SBC b / STA zp+1 / JMP (zp): so many
    # copies of an unrolled loop's body before hi:lo (Wizardry $FBAE)
    for a, d in code.items():
        if d[1:3] != ("JMP", "ind") or d[3] > 0xFE or not inrom(a - 12): continue
        b = [rd(a - 12 + i) for i in range(12)]
        if b[::2] != [0xA9, 0xE5, 0x85, 0xA9, 0xE5, 0x85] or (b[5], b[11]) != (d[3], d[3] + 1): continue
        end = mem.at(a, b[7] << 8 | b[1])
        body = lambda e, k: [rd(e - k + i) for i in range(k)] if inrom(e - k) else None
        k = end and next((k for k in range(2, 9) if body(end, k) == body(end - k, k) == body(end - 2 * k, k)), None)
        unit = k and body(end, k)
        while unit and body(end, k) == unit: end -= k; out.add(end)
    # any other way to fill a JMP (ptr)'s pointer
    for site, (kind, lo), (_, hi) in _pointer_values(P):
        if kind == "imm":
            if hi >= 0x80: out.update(v for v in views(site, hi << 8 | lo) if good(v))
            continue
        # a table read next to them may hold the target's bank: a third column
        # (Hunt for Red October $E06D: bank, low, high), or a table of its own
        near = {code[a][3] for a in range(site - 40, site + 40) if a in code and code[a][1] in ("LDA", "LDX", "LDY")
                and code[a][2] in ("abx", "aby") and code[a][3] >= 0x8000} - {lo, hi}
        forms = [(2, None)] + [(3, c) for c in near if c in (lo - 1, hi + 1)] + [(n, lo - 1) for n in (4, 5, 6, 8) if lo - 1 in near] if hi - lo == 1 else [(1, None)] + [(1, c) for c in near]
        best = []
        # from 0, from $80: script commands with bit 7 set (Hunt for Red October
        # $8C62), or from what the index is compared with (Wizardry $A25D)
        cmp = {code[a][3] for a in range(site - 24, site) if a in code and code[a][1:3] == ("CMP", "imm")} - {0, 0x80}
        for first, (step, col) in [(first, f) for first in (0, 0x80, *sorted(cmp)) for f in forms]:
            if first and best: break
            for tl, th, tb in zip(views(site, lo), views(site, hi), views(site, col or lo)):
                tg, more, bad, row, runs = [], [], 0, 0, [[]]  # up to two in a row that are no code
                for i in range(0, min(abs(hi - lo) if step == 1 else 128, 128) * step, step):
                    cells = [canon(t + first + i) for t in (tl, th, tb)]
                    if not all(map(inrom, cells)) or any(c in covered for c in cells): break
                    w = rd(cells[0]) | rd(cells[1]) << 8
                    v = mem.at(site, w) if w >= 0x8000 else None
                    if v is None and w >= 0x8000 and (col or tl >> 16):
                        v = mem.banked(w, rd(cells[2]) % mem.nbanks if col else mem.bank(tl))
                    # bank unknown: wherever it is code, if that is in few banks
                    # (Hammerin' Harry $C030: the task's bank is in a table by task)
                    some = [v for v in (mem.banked(w, b) for b in range(nsw)) if good(v)] if v is None and w >= 0x8000 else []
                    if v is not None and good(v): tg.append(v); row = 0
                    elif some:
                        row = 0; more += some if len(some) <= 2 else []
                        if runs[-1] and (w <= runs[-1][-1][0] or mem.slot(w) != mem.slot(runs[-1][-1][0])): runs.append([])
                        runs[-1].append((w, some))
                    elif w:
                        bad += 1; row += 1
                        if row == 2: bad -= 2; break
                # addresses that go up are one bank's list: the only bank where
                # all of them are code
                for one in runs:
                    top = set.intersection(*({mem.bank(v) for v in some} for _, some in one)) if len(one) > 2 else ()
                    if len(top) == 1: more += [mem.banked(w, b) for b in top for w, _ in one]
                if len(tg + more) >= (4 if first in cmp else 2) and len(tg) >= 2 and bad * 4 <= len(tg) and len(set(tg + more)) > len(set(best)): best = tg + more
            out.update(best)
    # calls into a switchable slot from code that doesn't know the bank
    guesses = set()
    traced = {a & 0xFFFF for a in code if a >> 16}
    # A long routine may branch to a shared return before the entry
    # instead of ending in a linear RTS. Require an unambiguous bank
    # across the slot and a nearby call into that same bank. Keep the
    # dynamic dispatch: the actual mapper register still selects the key.
    if P.unresolved_calls:
        banks = {}
        for t in P.calls | P.extra:
            if t >> 16 and t in code:
                banks.setdefault(t & 0xffff, set()).add(mem.bank(t))
        for site, bk in P.xbank.items():
            pc = code[site][3]
            if bk is not None or pc not in P.unresolved_calls: continue
            anchors = set()
            for delta in (-6, -3, 3, 6):
                other = code.get(site + delta)
                if not other or other[1:3] != ("JSR", "abs"): continue
                if abs(delta) == 6 and code.get(site + delta // 2, (0, ""))[1] != "JSR": continue
                if mem.slot(other[3]) == mem.slot(pc) and len(banks.get(other[3], ())) == 1:
                    anchors.update(banks[other[3]])
            if len(anchors) != 1: continue
            bank = anchors.pop()
            candidate = mem.banked(pc, bank)
            if bank >= nsw or not plausible(candidate, complete=True): continue
            if any(plausible(mem.banked(pc, b)) for b in range(nsw) if b != bank): continue
            guesses.add(candidate)
    for a, seen in getattr(P, "xseen", {}).items():
        if P.xbank.get(a) is None: guesses.update(v for v in (mem.banked(code[a][3], b) for b in seen) if v not in code and plausible(v))
    for a, (n, m, mode, arg) in code.items():
        if m in ("JSR", "JMP") and mode == "abs" and mem.at(a, arg) is None \
                and arg & 0x1FFF < 0x40 and (mem.mmc1 or P.xbank.get(a) is None or arg not in traced):
            guesses.update(w for w in (mem.banked(arg, b) for b in range(nsw)) if plausible(w))
        # $8000 in the MMC3's PRG mode 1
        if getattr(P, "mode1", None) and m in ("JSR", "JMP") and mode == "abs" and 0x8000 <= arg < 0xA000 and P.xbank.get(a) is None \
                and mem.at(a, arg) is None and plausible(mem.banked(arg, mem.nbanks - 2)):
            guesses.add(mem.banked(arg, mem.nbanks - 2))
        # and in the MMC1's mode 2
        if mem.mmc1 and getattr(P, "m1mode", None) and m in ("JSR", "JMP") and mode == "abs" and 0x8000 <= arg < 0xC000 \
                and P.xbank.get(a) is None and mem.at(a, arg) is None and plausible(mem.banked(arg, 0)):
            guesses.add(mem.banked(arg, 0))
    # Different banks can expose JMP slots at the same three-byte stride.
    # In a bank with ordinary code there instead, a later speculative
    # slot can land inside the preceding slot's straight-line instructions.
    # Never discard explicit entries or targets backed by a pointer table.
    operands = set()
    for start in sorted(guesses):
        if start in operands: continue
        out.add(start)
        a = start
        while a < start + 0x40 and a not in code and inrom(a):
            d = decode(a)
            if not d: break
            n, m, mode, arg = d
            if m not in SKIPS: operands.update(range(a + 1, a + n))
            if m in ENDS_FLOW or m == "JSR" or mode == "rel": break
            a += n
    return out - P.cases
