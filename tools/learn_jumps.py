"""Profile interpreter misses, then test a native rebuild before saving entries."""
from collections import Counter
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
from nestrace import OPS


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


def entry(address):
    bank = f"{(address >> 16) - 1:x}" if address >> 16 else "-"
    return f"{bank} {address & 0xffff:04x}"


def measure(out, name, seconds):
    labels = dict(re.findall(r"^(\w+):\s+equ \$([0-9a-fA-F]+)",
                             (out / "game.lbl").read_text(), re.M))
    hooks = " ".join(str(int(labels[k], 16)) for k in ("dj_miss", "dj_key", "crash"))
    play = os.getenv("DISCOVER_PLAY") or "1"
    runs = [("0", ""), (play, "")]
    runs.extend((play, p) for p in os.getenv("DISCOVER_POKES", "").split(";") if p)
    counts = []
    for i, (mode, poke) in enumerate(runs):
        folder = out / f".learn{i}"
        log = folder / "misses.txt"
        if log.exists(): log.unlink()
        previous = folder / "trial-misses.txt"
        if previous.exists(): previous.unlink()
        env = dict(os.environ, NES2MSX_LEARN=hooks, NES2MSX_PLAY=mode, NES2MSX_POKE=poke)
        subprocess.run([Path(__file__).parent / "omsx/run.sh", out / name, folder, seconds],
                       env=env, check=True)
        # A corrupt return can halt the CPU outside the runtime's crash
        # handler. The emulator still writes a complete-looking profile.
        emulator = folder / "omsx.log"
        if emulator.exists() and "DI; HALT detected" in emulator.read_text(errors="replace"):
            sys.exit(f"CPU hang reported by openMSX in {folder}. Entries unchanged.")
        lines = log.read_text().splitlines() if log.exists() else []
        if not lines or lines[-1] != "done 0":
            sys.exit(f"Runtime crash or incomplete profile in {folder}. Entries unchanged.")
        counts.append(Counter())
        for line in lines[:-1]:
            bank, pc, hits = map(int, line.split())
            counts[-1][bank, pc] += hits
    return counts


def main(rom, out, seconds="90"):
    path = entry_path(hashlib.sha1(rom.read_bytes()).hexdigest(), out)
    original = path.read_bytes() if path.exists() else b""
    name = rom.stem + ".rom"
    splash = os.getenv("DISCOVER_SPLASH", "")
    nes2msxtr.FORCE_FAITHFUL = bool(os.getenv("DISCOVER_FAITHFUL"))
    unresolved = set() if os.getenv("LEARN_UNRESOLVED") == "1" else None
    mem, native, warnings = nes2msxtr.build(rom, out, 16, 32, splash=splash, unresolved=unresolved)
    if unresolved is not None and not unresolved:
        print("No unresolved banked calls. Entries unchanged.")
        return
    if any(w.startswith(("MMC3 PRG mode 1", "MMC1 PRG mode other")) for w in warnings):
        sys.exit("Unsupported PRG mode makes bank attribution unreliable. Entries unchanged.")
    existing = set(nes2msxtr.read_entries(path, mem))
    before = measure(out, name, seconds)
    hits = sum(before, Counter())
    print(f"{sum(hits.values())} misses across {len(hits)} bank/address pairs")
    candidates = []
    for (bank, pc), count in hits.most_common():
        if unresolved is not None and pc not in unresolved:
            continue
        address = target(mem, bank, pc)
        if address is not None and address not in native and address not in existing and address not in candidates:
            candidates.append(address)
            if len(candidates) == 32: break
    if not candidates:
        print("No eligible PRG targets. Entries unchanged.")
        return
    with tempfile.TemporaryDirectory(dir=out) as folder:
        trial = Path(folder)
        if (out / "profile.txt").exists():
            shutil.copy(out / "profile.txt", trial)
        _, lookup, issues = nes2msxtr.build(rom, trial, 16, 32, splash=splash, candidates=candidates)
        if issues - warnings or not set(candidates) <= lookup or not native <= lookup:
            sys.exit("New warnings or missing native targets in trial build. Entries unchanged.")
        if unresolved is not None and not warnings - issues:
            sys.exit("No warnings resolved. Entries unchanged.")
        after = measure(trial, name, seconds)
        for i, (first, last) in enumerate(zip(before, after)):
            shutil.copy(trial / f".learn{i}/misses.txt", out / f".learn{i}/trial-misses.txt")
            print(f"Interpreter misses {sum(first.values())} -> {sum(last.values())}")
            if sum(last.values()) > sum(first.values()) or any(
                    target(mem, b, pc) in candidates for b, pc in last):
                sys.exit("Misses increased or a promoted target still missed. Entries unchanged.")
    if (path.read_bytes() if path.exists() else b"") != original:
        sys.exit("Entry file changed during profiling. Retry with the updated entries.")
    with path.open("ab") as f:
        if original and not original.endswith(b"\n"): f.write(b"\n")
        for address in candidates:
            f.write((entry(address) + "\n").encode())
    print(f"Added {len(candidates)} native targets to {path}")
    nes2msxtr.build(rom, out, 16, 32, splash=splash)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:])
