#!/usr/bin/env python3
"""nes2msxtr: statically recompile a supported NES game into an MSX
turboR cartridge (ASCII16 megaROM) that renders on a V9990 (GFX9000).

usage: nes2msxtr.py game.nes out_dir [--crop N] [--bank-kb N] [--pad-kb N] [--splash PNG]

Only use this on games you have the rights to port.
"""
import argparse
import hashlib
import os
import sys
from itertools import accumulate

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import nestrace
from artifacts import assemble, write_config, write_dyn_tables, write_inputs, write_main, write_tables
from entry_store import entry_path
from fallbacks import classify_missing
from inputs import read_entries, read_profile
from layout import emit_banks, item_size, pack
from report import write_report
from rominfo import read_cartridge
from segments import plan_segments
from translator import Translator


def ram_size(fixed, banks, least=512):
    """The RAM (K) to fit a game in that needs fixed K besides its code banks: the
    smallest usual size, from least up, with room for all of them, or for two."""
    return next(k for k in (512, 1024, 2048, 4080) if k >= least and (k - fixed) // 32 >= min(banks, 2))


def build(rom_path, out_dir, crop, bank_kb, pad_kb=0, splash=None, interp=True, *,
          candidates=(), unresolved=None, jit=False, ram_kb=512):
    """Translate one ROM into out_dir and write its cartridge and report.
    Returns the memory map, the computed-jump targets and the warnings."""
    if jit and not interp: sys.exit("--jit requires the interpreter")
    rom = open(rom_path, "rb").read()
    signature = hashlib.sha1(rom).hexdigest()
    c = read_cartridge(rom)

    # 1. trace the 6502 code, starting from the saved and candidate entries
    extra = read_entries(entry_path(signature, out_dir), nestrace.Mem(c.prg, c.kind))
    extra.extend(candidates)
    P = nestrace.trace_with_pointers(c.prg, c.kind, extra, has_wram=c.wram_banks > 0)
    if not interp:
        required = []
        # (boards without bank switching have no such sets)
        if getattr(P, "m1mode", None): required.append("MMC1 PRG modes 0-2")
        if getattr(P, "mode1", None) or getattr(P, "mode1_unknown", None): required.append("MMC3 PRG mode 1")
        if required:
            sys.exit("--no-interp cannot be used with " + " or ".join(required))
    if unresolved is not None:
        unresolved.update(P.unresolved_calls)

    # 2. translate to Z80 and pack into code banks (one bank if it fits)
    cap = bank_kb * 1024 - 0x100
    profile = read_profile(os.path.join(out_dir, "profile.txt"))
    order, dropped = None, 0
    while True:
        for multi in ((True,) if bank_kb < 32 or c.ux else (False, True)):
            # Every return follows the 6502 stack: guessing which games never touch
            # it cost crashes. shortcut: the translator and the runtime still hold the
            # old mode (returns on the Z80 stack alone), for the unit tests only; take
            # it out when no game needs a comparison with it any more
            T = Translator(P, multi, c.wram_banks > 0, interp, True)
            if interp and (delays := T.timed_delays()):
                nestrace.drop(P, delays, T.polls)
                T = Translator(P, multi, c.wram_banks > 0, interp, True)
            if rom[7:16] in (b"DiskDude!", b"DisNi0330"):
                T.recovered.add(f"legacy header signature, assuming mapper {c.mapper} from byte 6 (bytes 7-15 ignored)")
            # multi-bank: leave room in each bank for copies of hot routines
            banks = pack(T.translate(), cap - cap // 10 if multi else 0x7F00, multi)
            if len(banks) == 1 or multi: break
        indirect = {a for a, d in P.code.items() if d[1:3] == ("JMP", "ind")}
        indirect.update(P.xbank)  # fixed-bank transfers resolved by the active mapper
        files, bank_of, missing = emit_banks(banks, multi, cap, profile, indirect, set(candidates))
        classify_missing(T, P, missing, len(c.prg), interp, c.wram_banks)

        # 3. lay out mapper RAM; the code that probably runs least stays out if it takes the
        # game to a larger RAM, and the interpreter runs it
        plan = plan_segments(c, P, bank_of, banks, interp, pad_kb)
        lookup = 16 * (len(plan.dyn_parts) - 1)     # shrinks with the code
        over = plan.ram_k - ram_size(plan.ram_k - lookup - 32 * len(banks), len(banks), ram_kb)
        if over <= 0 or not interp or len(banks) < 2: break
        if order is None:
            order, sizes = nestrace.by_worth(P), {it[0]: item_size(it, True) for b in banks for it in b}
        # fill the banks there is room for; still too much (jumps between banks, a larger
        # lookup table): a little less each time
        room = .97 * sum(sizes[a] for a in order)
        if not dropped: room = min(room, (len(banks) - max(1, -(-(over - lookup) // 32))) * (cap - cap // 10))
        keep = next(i for i, used in enumerate(accumulate(sizes[a] for a in order)) if used > room)
        dropped += len(order) - keep
        nestrace.drop(P, set(order[keep:]), T.polls)
        del order[keep:]
    w = write_inputs(c, files, out_dir, signature, splash)
    write_dyn_tables(bank_of, plan, w)
    write_config(P, T, bank_of, banks, crop, interp, jit, plan, splash, w, c)
    lut = write_tables(P, T, bank_of, interp, jit, multi, plan, w, c)
    write_main(banks, interp, lut, plan, splash, w, c)

    # 4. assemble and report
    blob_end, name, size = assemble(out_dir, rom_path, 0xF900 if c.chr_rom_switched else 0xFB00)
    if dropped: T.recovered.add(f"{dropped} instructions left to the interpreter to fit {plan.ram_k}K of RAM")
    write_report(P, T, banks, blob_end, jit, multi, name, plan, profile, rom_path, size, w, c)
    return P.mem, set(plan.dyn), T.raw_warn

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("rom")
    ap.add_argument("out")
    ap.add_argument("--crop", type=int, default=16, help="NES lines hidden at the top (212 of 240 shown)")
    ap.add_argument("--bank-kb", type=int, default=32, help="code bank size (forces multi-bank when small)")
    ap.add_argument("--pad-kb", type=int, default=0, help="unused RAM to add (testing RAM expansions)")
    ap.add_argument("--ram-kb", type=int, choices=(512, 1024, 2048, 4080), default=512,
                    help="mapper RAM of the MSX (default 512; a game that can't fit gets more): with 1024 "
                         "more code is translated and big games run faster")
    ap.add_argument("--splash", default=os.path.join(os.path.dirname(HERE), "assets", "0-nes-to-msx-turbor.png"),
                    help="picture shown for 3 s at boot (256 wide, up to 212 high, 16-colour PNG; '' for none)")
    ap.add_argument("--no-interp", action="store_true",
                    help="no 6502 interpreter bank: a jump to an untraced address stops (discover.py uses this)")
    ap.add_argument("--jit", action="store_true", help="(default) cache short Z80 blocks in the interpreter bank")
    ap.add_argument("--no-jit", action="store_true", help="leave the interpreter without the block cache")
    a = ap.parse_args()
    build(a.rom, a.out, a.crop, a.bank_kb, a.pad_kb, a.splash, not a.no_interp,
          jit=not (a.no_jit or a.no_interp), ram_kb=a.ram_kb)
