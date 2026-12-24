"""Profile interpreter misses, then test a native rebuild before saving entries."""
from collections import Counter
import csv
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from entry_store import entry_path
import nes2msxtr
from nestrace import MODES, OPS


def target(mem, bank, pc):
    if not 0x8000 <= pc <= 0xffff:
        return None
    address = pc
    if mem.slot(pc) is not None:
        if not 0 <= bank < mem.nbanks:
            return None
        address = mem.banked(pc, bank)
    if mem.rd(address) not in OPS or mem.rd(address) == 0:
        return None
    return address


def routine(mem, jsrs, address):
    """Entry of the JSR-called routine whose straight-line code reaches address
    (no RTS/RTI before it), or None. jsrs: 16-bit operands of every JSR in PRG."""
    for start in range(address, max(address - 0x100, address & ~0xffff | 0x8000 - 1), -1):
        if start & 0xffff not in jsrs:
            continue
        a = start
        while a < address:
            op = mem.rd(a)
            if op not in OPS or op in (0x00, 0x40, 0x60):
                break
            a += MODES[OPS[op][1]]
        if a == address:
            return start
    return None


def entry(address):
    bank = f"{(address >> 16) - 1:x}" if address >> 16 else "-"
    return f"{bank} {address & 0xffff:04x}"


def write_sites(out, labels):
    """Map Z80 breakpoints to NES sites, including cloned routines."""
    path = out / "jump-sites.txt"
    values = {k: int(v, 16) for k, v in labels.items()}
    if "interp_indirect" not in values: return None
    with path.open("w") as f:
        print(*(values[k] for k in ("cur_bank", "nes_bank", "nes_bank1", "PRG32", "MMC3")),
              int(any(values[k] for k in ("PRG32", "MMC3", "MMC1", "UXROM"))), file=f)
        print(values["interp_indirect"], values["INTERP_BANK"], -1, file=f)
        for label, pc in values.items():
            if label.startswith("edge_"):
                _, bank, site, *_ = label.split("_")
                print(pc, int(bank), int(site, 16), file=f)
    return path.resolve()


def save_edges(out, signature, runs):
    """Keep observed indirect and banked transfers separate from verified entries."""
    path = out / f"jumps.{signature}.csv"
    counts = Counter()
    if path.exists():
        with path.open(newline="") as f:
            for row in csv.DictReader(f):
                counts[tuple(int(row[k], 16) for k in ("bank", "site", "target_bank", "target"))] += int(row["hits"])
    observed = set()
    for i in range(runs):
        for line in (out / f".learn{i}" / "edges.txt").read_text().splitlines():
            src, site, bank, pc, hits = map(int, line.split())
            counts[src, site, bank, pc] += hits
            observed.add((max(0, bank), pc))
    with path.open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(("bank", "site", "target_bank", "target", "hits"))
        for key in sorted(counts):
            writer.writerow([*(f"{v:x}" for v in key), counts[key]])
    print(f"{len(counts)} observed jump edges in {path}")
    return observed


def measure(out, name, seconds, verify=None):
    labels = dict(re.findall(r"^(\w+):\s+equ \$([0-9a-fA-F]+)",
                             (out / "game.lbl").read_text(), re.M))
    hooks = " ".join(str(int(labels[k], 16)) for k in ("dj_miss", "dj_key", "crash"))
    sites = write_sites(out, labels)
    play = os.getenv("DISCOVER_PLAY") or "1"
    runs = [("0", ""), (play, "")]
    runs.extend((play, p) for p in os.getenv("DISCOVER_POKES", "").split(";") if p)
    if verify is not None and len(verify) != len(runs):
        sys.exit("Trial scenarios changed. Entries unchanged.")
    counts = []
    for i, (mode, poke) in enumerate(runs):
        folder = out / f".learn{i}"
        log = folder / "misses.txt"
        if log.exists(): log.unlink()
        previous = folder / "trial-misses.txt"
        if previous.exists(): previous.unlink()
        env = dict(os.environ, NES2MSX_LEARN=hooks, NES2MSX_PLAY=mode, NES2MSX_POKE=poke)
        env.pop("NES2MSX_VERIFY", None)
        pending = folder / "unverified.txt"
        pending.unlink(missing_ok=True)
        if verify and verify[i]:
            keys = " ".join(f"{bank} {pc}" for bank, pc in sorted(verify[i]))
            probes = []
            for label, value in labels.items():
                if label.startswith("probe_"):
                    _, code_bank, encoded = label.split("_")
                    address = int(encoded, 16)
                    key = (max(0, (address >> 16) - 1), address & 0xffff)
                    if key in verify[i]:
                        probes.append(f"{int(value, 16)} {code_bank} {key[0]} {key[1]}")
            env["NES2MSX_VERIFY"] = f"{{{keys}}} {{{' '.join(probes)}}}"
        if sites: env["NES2MSX_SITES"] = str(sites)
        subprocess.run([Path(__file__).parent / "omsx/run.sh", out / name, folder, seconds],
                       env=env, check=True)
        # A corrupt return can halt the CPU outside the runtime's crash
        # handler. The emulator still writes a complete-looking profile.
        emulator = folder / "omsx.log"
        if emulator.exists():
            log_text = emulator.read_text(errors="replace")
            if "DI; HALT detected" in log_text:
                sys.exit(f"CPU hang reported by openMSX in {folder}. Entries unchanged.")
            if "invalid command name" in log_text:
                sys.exit(f"Profiling command failed in {folder}. Entries unchanged.")
        lines = log.read_text().splitlines() if log.exists() else []
        if not lines or lines[-1] != "done 0":
            sys.exit(f"Runtime crash or incomplete profile in {folder}. Entries unchanged.")
        if verify and verify[i] and (not pending.exists() or pending.read_text().strip()):
            sys.exit(f"Native execution not confirmed in scenario {i}. Entries unchanged.")
        counts.append(Counter())
        for line in lines[:-1]:
            bank, pc, hits = map(int, line.split())
            counts[-1][bank, pc] += hits
    return counts


def main(rom, out, seconds="90"):
    signature = hashlib.sha1(rom.read_bytes()).hexdigest()
    path = entry_path(signature, out)
    original = path.read_bytes() if path.exists() else b""
    name = rom.stem + ".rom"
    splash = os.getenv("DISCOVER_SPLASH", "")
    unresolved = set() if os.getenv("LEARN_UNRESOLVED") == "1" else None
    options = dict(splash=splash, jit=os.getenv("JIT") != "0")
    mem, native, warnings = nes2msxtr.build(rom, out, 16, 32, unresolved=unresolved, **options)
    if unresolved is not None and not unresolved:
        print("No unresolved banked calls. Entries unchanged.")
        return
    if any(w.startswith(("MMC3 PRG mode 1", "MMC1 PRG mode other")) for w in warnings):
        sys.exit("Unsupported PRG mode makes bank attribution unreliable. Entries unchanged.")
    existing = set(nes2msxtr.read_entries(path, mem))
    before = measure(out, name, seconds)
    observed = save_edges(out, signature, len(before))
    hits = sum(before, Counter())
    print(f"{sum(hits.values())} misses across {len(hits)} bank/address pairs")
    candidates, frequency = [], Counter()
    prg = mem.prg
    jsrs = {prg[i + 1] | prg[i + 2] << 8 for i in range(len(prg) - 2) if prg[i] == 0x20}
    # Prefer actual dispatch destinations to internal interpreter loops.
    for bank, pc in sorted(hits, key=lambda k: (k not in observed, -hits[k])):
        if unresolved is not None and pc not in unresolved:
            continue
        address = target(mem, bank, pc)
        if address is not None and unresolved is None:
            # Whole routines: a miss inside a called routine promotes its entry
            # (Barbie $DD18 -> $DCD8). Mid-routine entries ($9E34) gave red
            # screens; other destinations only when seen as a jump target.
            address = routine(mem, jsrs, address) or (
                address if (bank, pc) in observed else None)
        if address is not None and address not in native and address not in existing:
            frequency[address] += hits[bank, pc]
            if address not in candidates and len(candidates) < 32:
                candidates.append(address)
    if not candidates:
        print("No eligible PRG targets. Entries unchanged.")
        return
    def validate(batch):
        with tempfile.TemporaryDirectory(dir=out) as folder:
            check_trial(Path(folder), batch)

    def check_trial(trial, candidates):
        if (out / "profile.txt").exists():
            shutil.copy(out / "profile.txt", trial)
        _, lookup, issues = nes2msxtr.build(rom, trial, 16, 32, candidates=candidates, **options)
        if issues - warnings or not set(candidates) <= lookup or not native <= lookup:
            sys.exit("New warnings or missing native targets in trial build. Entries unchanged.")
        if unresolved is not None and not warnings - issues:
            sys.exit("No warnings resolved. Entries unchanged.")
        # A lower miss count can also mean the replay never reached the scene.
        # Demand native execution in the same bank in each affected run.
        verify = [{(b, pc) for b, pc in run if target(mem, b, pc) in candidates}
                  for run in before]
        after = measure(trial, name, seconds, verify=verify)
        for i, (first, last) in enumerate(zip(before, after)):
            print(f"Interpreter misses {sum(first.values())} -> {sum(last.values())}")
            if sum(last.values()) > sum(first.values()) or any(
                    target(mem, b, pc) in candidates for b, pc in last):
                sys.exit("Misses increased or a promoted target still missed. Entries unchanged.")
        for i in range(len(before)):
            shutil.copy(trial / f".learn{i}/misses.txt", out / f".learn{i}/trial-misses.txt")

    try:
        validate(candidates)
    except SystemExit as error:
        if len(candidates) < 2: raise
        # One bad target (data, or code the translator misreads) must not
        # discard the rest: test the busiest ones alone, keep those that pass.
        good = []
        for address in sorted(candidates, key=frequency.get, reverse=True)[:8]:
            try:
                validate([address])
                good.append(address)
            except SystemExit as single:
                print(f"{single} Dropped {entry(address)}.")
        if not good: raise error
        candidates = good
        print(f"{error} Keeping {', '.join(entry(a) for a in good)}.")
        if len(good) > 1: validate(candidates)
    if (path.read_bytes() if path.exists() else b"") != original:
        sys.exit("Entry file changed during profiling. Retry with the updated entries.")
    with path.open("ab") as f:
        if original and not original.endswith(b"\n"): f.write(b"\n")
        for address in candidates:
            f.write((entry(address) + "\n").encode())
    print(f"Added {len(candidates)} native targets to {path}")
    nes2msxtr.build(rom, out, 16, 32, **options)
    return True


if __name__ == "__main__":
    # usage: learn_jumps.py game.nes out_dir [seconds] [rounds]
    # Later rounds start from the entries the previous one saved; stop at the
    # first round that adds nothing.
    seconds = sys.argv[3] if len(sys.argv) > 3 else "90"
    rounds = int(sys.argv[4]) if len(sys.argv) > 4 else 1
    for n in range(rounds):
        try:
            if not main(Path(sys.argv[1]), Path(sys.argv[2]), seconds): break
        except SystemExit as stop:
            if n == 0: raise
            print(f"Round {n + 1}: {stop}")
            break
