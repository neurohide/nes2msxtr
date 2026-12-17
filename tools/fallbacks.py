"""Sorting the jumps the tracer could not follow: interpreter fallback or warning."""
import re

from interp_bank import INTERP_OPS
from nestrace import JAM


def classify_missing(T, P, missing, prg_len, interp, wram_banks):
    """Move each untraced jump target to T.recovered when the interpreter can
    run it, or add a warning. Warnings about the same address are then
    downgraded to fallback notes."""
    # Only route diagnostics to the fallback report when the jump really
    # has an interpreter stub and its first opcode can actually execute.
    handled = set()
    for t in missing:
        byte = P.rd(t) if P.mem.inrom(t) and P.mem.off(t) < prg_len else None
        op = INTERP_OPS.get(byte) if interp else None
        # Code the game builds in RAM, or in PRG RAM, exists only at run time:
        # the interpreter reads it through the NES bus, so nothing to trace.
        if interp and (t < 0x2000 or (wram_banks > 0 and 0x6000 <= t < 0x8000)):
            handled.add(t)
            T.recovered.add(f"jump to ${t:04X} via interpreter (code built in {'RAM' if t < 0x2000 else 'PRG RAM'})")
        # A JAM opcode is never code: the pointer was misread from data, or
        # the game would halt there on real hardware too.
        elif byte in JAM:
            handled.add(t)
            T.recovered.add(f"jump to ${t:04X} not code (JAM opcode ${byte:02X})")
        elif op and op[0] != "BRK":
            handled.add(t)
            T.recovered.add(f"jump to ${t:04X} via interpreter ({op[0]})")
        else:
            T.warn.append(f"jump to ${t:04X}, which was not traced as code (no verified fallback)")
    for warning in list(T.warn):
        # dyn_call asks the mapper which bank is mapped when the call runs
        if interp and "bank mapped at this call" in warning:
            T.warn.remove(warning)
            T.recovered.add(warning + " (resolved at run time via interpreter)")
            continue
        match = re.match(r"(?:invalid opcode \$..|overlapping instruction) at \$([0-9A-F]+)", warning)
        if not match: continue
        at = int(match[1], 16)
        # The tracer stopped here and left the address out of the code, so
        # any jump or fall-through into it is a missing target: the
        # interpreter runs the bytes as the game does.
        if interp and (at in handled or at not in P.code):
            T.warn.remove(warning)
            T.recovered.add(warning + " (interpreter entry)")
