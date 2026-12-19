"""Check every .nes under sourcerom without touching build/ or published/."""
import argparse
from collections import Counter
from concurrent.futures import as_completed, ThreadPoolExecutor
import csv
from functools import partial
import hashlib
import html
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import quote

import nes_ref
import nestrace
from interp_bank import INTERP_OPS
from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "sourcerom"
SIMILAR = 0.28  # Mesen shots, 859 ROMs: same screen 0.28-0.7, other game >= 0.30 in 5% of 3431 pairs
START = "<!-- batch-results:start -->"
END = "<!-- batch-results:end -->"


def check(path, capture_dir=None, reference_dir=None, resume=False, skip_intro=False,
          reuse_dir=None, previous=None):
    data = path.read_bytes()
    valid = len(data) >= 16 and data.startswith(b"NES\x1a")
    row = dict(name=path.relative_to(SOURCE).as_posix(), sha=hashlib.sha1(data).hexdigest(),
               mapper=nestrace.mapper_id(data) if valid else None, err="", warnings=[], fallbacks=[])
    if not valid:
        row["err"] = "not an iNES file"
        return row
    old = previous.get(row["name"]) if previous else None
    if old and old["sha"] == row["sha"] and not old["err"] and capture_dir is not None:
        old_dir = reuse_dir / path.relative_to(SOURCE)
        cartridge, report = old_dir / (path.stem + ".rom"), old_dir / "report.txt"
        if cartridge.is_file() and cartridge.stat().st_size and report.is_file():
            row["warnings"], row["fallbacks"] = old["warnings"], old.get("fallbacks", [])
            capture(row, path, cartridge, report, capture_dir, reference_dir, resume=resume,
                    skip_intro=skip_intro)
            return row
    with tempfile.TemporaryDirectory() as tmp:
        try:
            result = subprocess.run([sys.executable, str(ROOT / "tools/nes2msxtr.py"), str(path), tmp],
                                    capture_output=True, text=True, timeout=180)
        except subprocess.TimeoutExpired:
            row["err"] = "timeout"
            return row
        if result.returncode:
            error = (result.stderr or result.stdout).strip()
            row["err"] = "\n".join(line.rstrip() for line in error.splitlines())[-1000:] or f"exit {result.returncode}"
            return row
        cartridge = Path(tmp) / (path.stem + ".rom")
        report = Path(tmp) / "report.txt"
        if not cartridge.is_file() or not cartridge.stat().st_size or not report.is_file():
            row["err"] = "missing cartridge or report"
            return row
        fallback_file = Path(tmp) / "fallbacks.txt"
        if fallback_file.exists():
            row["fallbacks"] = fallback_file.read_text().splitlines()
        lines = report.read_text().splitlines()
        for i, line in enumerate(lines):
            match = re.fullmatch(r"warnings \((\d+)\):", line)
            if match:
                warnings = [s.strip() for s in lines[i + 1:] if s.strip()]
                if len(warnings) == int(match[1]):
                    row["warnings"] = warnings
                    if capture_dir is not None:
                        capture(row, path, cartridge, report, capture_dir, reference_dir, resume=resume,
                                skip_intro=skip_intro)
                    return row
        row["err"] = "incomplete warning report"
        return row


def capture(row, path, cartridge, report, capture_dir, reference_dir, *, resume=False, skip_intro=False):
    dest = capture_dir / path.relative_to(SOURCE)
    dest.mkdir(parents=True, exist_ok=resume)
    if resume:
        for name in ("screen-6s.png", "screen-12s.png", "screen-20s.png", "screen-30s.png",
                     "screen.png", "omsx.pid"):
            (dest / name).unlink(missing_ok=True)
    shutil.copy2(cartridge, dest / cartridge.name)
    shutil.copy2(report, dest / report.name)
    labels = cartridge.parent / "game.lbl"
    if labels.is_file():
        shutil.copy2(labels, dest / labels.name)       # crash check, and --reuse-from reruns
    env = os.environ.copy()
    times = (12, 20, 30, 45) if skip_intro else (6, 12, 20, 30)
    env["NES2MSX_SCREEN_TIMES"] = ",".join(map(str, times[:-1]))
    if skip_intro:
        env["NES2MSX_PLAY"] = "1"
    if sys.platform == "darwin":
        env["NES2MSX_HIDDEN"] = "1"
    try:
        result = subprocess.run([str(ROOT / "tools/omsx/run.sh"), str(dest / cartridge.name),
                                 str(dest), str(times[-1])], env=env, capture_output=True, text=True, timeout=135)
    except subprocess.TimeoutExpired:
        row.update(screen="Timeout", intro="Not checked")
        return
    images = [dest / f"screen-{t}s.png" for t in times[:-1]] + [dest / "screen.png"]
    try:
        for image in images:
            with Image.open(image) as im:
                im.verify()
    except (OSError, ValueError) as exc:
        row.update(screen=f"Capture error: {exc}", intro="Not checked")
        return
    if result.returncode:
        row.update(screen=f"Emulator error: {result.stderr or result.stdout}", intro="Not checked")
        return
    row["screen_path"] = images[-1].relative_to(ROOT).as_posix()
    row["screen_times"] = times
    screen_quality(row)
    # Both versions are kept in the project: the MSX shots of this run, and the
    # Mesen (or FCEUX) ones, taken once and reused by every later run.
    shots = ROOT / "screenshots" / ("skip-intro" if skip_intro else "intro") / path.relative_to(SOURCE)
    shots.mkdir(parents=True, exist_ok=True)
    for t, image in zip(times, images):
        shutil.copy2(image, shots / f"msx-{t}s.png")
    if crashed(dest):
        row["intro"] = "Crash"      # the red crash screen must not score as a picture
        return
    # Reference: the user's PNG (Nestopia, any emulator) or FCEUX run on the same ROM.
    reference = reference_dir / path.relative_to(SOURCE).with_suffix(".png") if reference_dir else None
    refs = [reference] if reference is not None and reference.is_file() else \
        nes_shots(path, shots, times, skip_intro)
    if not refs:
        row["intro"] = "No reference"
        return
    try:
        best = max(similarity(image, ref) for image in images for ref in refs)
    except (OSError, ValueError) as exc:
        row["intro"] = f"Reference error: {exc}"
        return
    row["intro"] = f"Similar ({best:.2f})" if best >= SIMILAR else f"Different ({best:.2f}, review)"


def crashed(dest):
    """The Z80 stopped in the runtime's crash loop (crash .. crash_l: halt / jr crash_l),
    or the last shot shows its backdrop. Only `crash` sets pure red (255,0,0): no
    game frame in the 1089-ROM batch has any, crash frames 15-100% (layers stay on)."""
    try:
        with Image.open(dest / "screen.png") as im:
            px = im.convert("RGB").resize((160, 120), Image.NEAREST).getcolors(160 * 120)
        if dict((c, n) for n, c in px).get((255, 0, 0), 0) >= 0.1 * 160 * 120:
            return True
    except OSError:
        pass
    try:
        lbl = dict(re.findall(r"^(crash|crash_l):\tequ \$([0-9a-fA-F]+)$", (dest / "game.lbl").read_text(), re.M))
        pc = int(re.match(r"pc=(\d+)", (dest / "cpu.txt").read_text())[1])
    except (OSError, TypeError):
        return False
    return len(lbl) == 2 and int(lbl["crash"], 16) <= pc <= int(lbl["crash_l"], 16) + 2


def nes_shots(path, shots, times, play):
    """FCEUX shots in shots/ as nes-<t>s.png, taken only when some are missing."""
    saved = [shots / f"nes-{t}s.png" for t in times]
    if not all(p.is_file() for p in saved):
        for p in map(Path, nes_ref.capture(path, shots, times, play=play)):
            p.replace(shots / p.name.replace("ref-", "nes-"))
    return [p for p in saved if p.is_file()]


def similarity(msx, ref):
    """Chance-corrected agreement (Cohen's kappa) of the non-background pixels
    of an MSX screenshot and a NES one: 0 for unrelated pictures, 1 for the
    same layout. Plain overlap scored dense screens of two different games up
    to 0.7.

    The two machines differ in palette, aspect and visible lines, so colours
    are ignored: only where the picture departs from its most common colour
    counts. Both are area-averaged to 128x106 so thin text survives the
    1280- vs 256-pixel widths. The NES shot is cropped to the MSX view (lines
    16-227 of 240): a 240-line Mesen image, or a 224-line FCEUX one (lines 8-231).
    A blank picture on either side scores 0."""
    def mask(path, nes):
        with Image.open(path) as im:
            im = im.convert("RGB")
        if nes and im.size == (256, 224): im = im.crop((0, 8, 256, 220))
        if nes and im.size == (256, 240): im = im.crop((0, 16, 256, 228))
        small = im.resize((128, 106), Image.BOX)
        px = list(getattr(small, "get_flattened_data", small.getdata)())
        background = Counter(px).most_common(1)[0][0]
        return [sum(abs(x - y) for x, y in zip(p, background)) > 48 for p in px]
    a, b = mask(msx, False), mask(ref, True)
    n, pa, pb = len(a), sum(a) / len(a), sum(b) / len(b)
    chance = pa * pb + (1 - pa) * (1 - pb)
    if chance >= 0.999:
        return 0.0
    agree = sum(x == y for x, y in zip(a, b)) / n
    return (agree - chance) / (1 - chance)


def screen_quality(row):
    """Flag near-uniform snapshots for review, without judging gameplay."""
    dest = (ROOT / row["screen_path"]).parent
    low_detail = []
    times = row.get("screen_times", (6, 12, 20, 30))
    for i, t in enumerate(times):
        label = str(t)
        name = f"screen-{t}s.png" if i < len(times) - 1 else "screen.png"
        with Image.open(dest / name) as im:
            if im.convert("RGB").getcolors(maxcolors=4) is not None:
                low_detail.append(label)
    row["screen"] = "Captured (" + ", ".join(map(str, times)) + " s)"
    if low_detail:
        row["screen"] += "; low detail at " + ", ".join(low_detail) + " s (review)"


def category(row):
    if row["mapper"] is None: return "Invalid header"
    if row["mapper"] not in nestrace.MAPPERS: return "Unsupported mapper"
    err = row["err"]
    if err == "timeout": return "Timeout"
    if "vector $" in err: return "Untraced vector"
    if "PRG" in err or "CHR" in err: return "Unsupported PRG or CHR layout"
    return "Conversion error"


def family(warning):
    message = re.sub(r"^\$[0-9A-F]+: ", "", warning)
    for prefix, label in (
        ("jump to", "Untraced jump target"),
        ("invalid opcode", "Invalid opcode"),
        ("overlapping instruction", "Overlapping instructions"),
        ("inconsistent stack depth", "Inconsistent stack depth"),
        ("RTS dispatch", "RTS targets resolved at runtime"),
        ("RTS at stack depth", "Unsupported RTS stack depth"),
        ("PLA pops", "Pull from return address"),
        ("TXS inside", "Stack change inside routine"),
        ("bank mapped", "Unknown call bank"),
        ("access to", "Unmapped I/O"),
        ("BIT result", "BIT flags"),
        ("legacy header", "Legacy header"),
        ("MMC1 PRG", "Unsupported MMC1 mode"),
        ("MMC3 PRG", "Unsupported MMC3 mode"),
        ("BRK", "BRK"),
        ("bank or jump-table analysis", "Unstable trace"),
        ("JMP (", "Indirect jump through I/O"),
    ):
        if message.startswith(prefix): return label
    return "Other"


def limits(row):
    """Known limitations the report keeps out of the warning list (see report.py)."""
    return sum(f.startswith("limitation:") for f in row.get("fallbacks", []))


def folder(row):
    return row["name"].rpartition("/")[0] or "Top level"


def markdown(rows):
    built = [r for r in rows if not r["err"]]
    clean = sum(not r["warnings"] for r in built)
    assisted = sum(not r["warnings"] and bool(r.get("fallbacks")) for r in built)
    lines = [f"**{len(built):,} of {len(rows):,} files built** across {len({r['sha'] for r in rows}):,} "
             f"distinct input hashes. {clean:,} built without warnings, {len(built)-clean:,} built with "
             f"warnings and {len(rows)-len(built):,} failed. Warnings are about I/O only; "
             f"{sum(not r['warnings'] and not limits(r) for r in built):,} builds also have no recorded limitation.", "",
             f"Of the warning-free builds, {assisted:,} use runtime fallbacks. Counts include each "
             "diagnostic separately, so a jump and the opcode at its destination can appear together. "
             "Interpreter coverage of an entry instruction does not guarantee that the entire path will run.", "",
             "Each successful conversion produced a nonempty ASCII16 cartridge and a complete report "
             "using the default translator settings and saved jump targets. "
             "Screenshots are snapshots, not proof of correct gameplay or of reaching every screen.",
             "", "| Mapper | Tested | Built | Warning-free | No limitations | Failed |", "|---|---:|---:|---:|---:|---:|"]
    titles = {2: "UxROM", 7: "AxROM", 11: "Color Dreams"}
    for mapper, name in sorted(nestrace.MAPPERS.items()):
        group = [r for r in rows if r["mapper"] == mapper]
        if not group: continue
        ok = [r for r in group if not r["err"]]
        lines.append(f"| {mapper} · {titles.get(mapper, name.upper())} | {len(group)} | {len(ok)} | "
                     f"{sum(not r['warnings'] for r in ok)} | {sum(not r['warnings'] and not limits(r) for r in ok)} | "
                     f"{len(group)-len(ok)} |")
    other = sum(r["mapper"] not in nestrace.MAPPERS for r in rows)
    if other: lines.append(f"| Other | {other} | 0 | 0 | 0 | {other} |")
    return lines


def update_readme(rows, readme):
    before, start, tail = readme.read_text().partition(START)
    _, end, after = tail.partition(END)
    if not start or not end: raise ValueError("Missing README batch markers")
    lines = markdown(rows) + ["", "#### Successful conversions by folder", "",
             "Run `python3 tools/batch_check.py` to refresh these tables from your own `sourcerom/` folder. "
             "The command writes detailed results to `sourcerom/batch-summary.md` and CSV files alongside it. "
             "Use `--capture-dir build/batch-run` to retain cartridges and screenshots."]
    for name in sorted(set(map(folder, rows)), key=lambda s: (s != "Top level", s)):
        group = [r for r in rows if not r["err"] and folder(r) == name]
        if not group: continue
        lines += ["", f"<details><summary>{name} ({len(group)} built)</summary>", "",
                  '<table><thead><tr><th>ROM file</th><th>Mapper</th><th>Warnings</th><th>Limitations</th>'
                  '<th>Fallback diagnostics</th><th>Screen</th><th>Intro check</th><th>SHA1</th></tr></thead><tbody>']
        for r in group:
            title = html.escape(r["name"].split("/")[-1])
            warnings = len(r["warnings"])
            color = "#d9ead3" if warnings == 0 else "#fff2cc" if warnings < 5 else ""
            style = f' style="background-color:{color}"' if color else ""
            screen = html.escape(r.get("screen", "Not captured"))
            if r.get("screen_path"):
                screen = f'<a href="{quote(r["screen_path"], safe="/")}">{screen}</a>'
            lines.append(f'<tr{style}><td><code>{title}</code></td><td>{r["mapper"]}</td>'
                         f'<td>{warnings}</td><td>{limits(r)}</td>'
                         f'<td>{len(r.get("fallbacks", [])) - limits(r)}</td><td>{screen}</td>'
                         f'<td>{html.escape(r.get("intro", "Not checked"))}</td><td><code>{r["sha"]}</code></td></tr>')
        lines += ["</tbody></table>", "", "</details>"]
    readme.write_text(before + START + "\n" + "\n".join(lines) + "\n" + END + after)


def opcode_diagnostics(warnings):
    """Keep distinct trace paths but match jumps by full banked address."""
    jumps = {int(m[1], 16) for w in warnings if (m := re.match(r"jump to \$([0-9A-F]+),", w))}
    for w in warnings:
        m = re.fullmatch(r"invalid opcode (\$[0-9A-F]{2}) at (\$[0-9A-F]+) \(path from (\$[0-9A-F]+)\)", w)
        if not m: continue
        byte, addr, start = m.groups()
        op, pc = int(byte[1:], 16), int(addr[1:], 16)
        mnemonic, mode = INTERP_OPS.get(op, ("JAM", None))
        if mode is None:
            reason = "CPU halt"
        elif (pc & 0xffff) + nestrace.MODES[mode] > 0x10000:
            reason = "Instruction crosses $FFFF"
        elif op not in nestrace.OPS:
            reason = "Interpreter-only opcode"
        elif op in nestrace.UNOFFICIAL:
            reason = "Guarded unofficial opcode"
        else:
            reason = "Check address mapping"
        yield addr, start, byte, mnemonic, reason, "yes" if pc in jumps else "no"


def reports(results):
    rows = sorted(results, key=lambda r: r["name"].casefold())
    if not rows: raise ValueError("No .nes files found")
    def table(name, header, records):
        with (SOURCE / (name + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f, lineterminator="\n")
            writer.writerow(header.split(",") if isinstance(header, str) else header)
            writer.writerows(records)

    failures, marked, warnings, results = [], [], [], []
    fallbacks = []
    missing = Counter()
    for r in rows:
        path, mapper = r["name"], r["mapper"]
        with (SOURCE / path).open("rb") as f:
            h = f.read(16)
        raw = ((h[7] & 240) | (h[6] >> 4)) if mapper is not None else None
        status = "Failed" if r["err"] else "OK"
        results.append((path, mapper, status, "" if r["err"] else len(r["warnings"]),
                        "" if r["err"] else len(r.get("fallbacks", [])), r["sha"],
                        r.get("screen", "Not captured"), r.get("screen_path", ""), r.get("intro", "Not checked")))
        if h[7:16] in (b"DiskDude!", b"DisNi0330"):
            marked.append((path, h[7:16].decode(), raw, mapper, status))
        if r["err"]:
            failures.append((path, raw, mapper, category(r), r["err"], r["sha"]))
            if category(r) == "Unsupported mapper": missing[mapper] += 1
        warnings.extend((path, mapper, family(w), w) for w in r["warnings"])
        fallbacks.extend((path, mapper, w) for w in r.get("fallbacks", []))
    table("mapper-builds", "ROM,Mapper ID,Build result,Warnings,Fallback diagnostics,SHA1,Screen,Screen path,Intro check", results)
    table("batch-fallbacks", "ROM,Mapper ID,Diagnostic", fallbacks)
    table("batch-errors", "ROM,Raw mapper,Translator mapper,Category,Error,SHA1", failures)
    counts = Counter(w[2] for w in warnings)
    affected = Counter(label for _, label in {(w[0], w[2]) for w in warnings})
    categories = sorted(counts, key=lambda label: (-counts[label], label))
    summary = [(label, counts[label], affected[label]) for label in categories]
    table("warnings-by-type", "Category,Warnings,ROM files", summary)
    warnings.sort(key=lambda w: (-counts[w[2]], w[2]))
    table("batch-warnings", "ROM,Mapper ID,Category,Warning", warnings)
    opcodes = [(r["name"], r["mapper"], *detail) for r in rows
               for detail in opcode_diagnostics(r["warnings"])]
    table("opcode-diagnostics", "ROM,Mapper ID,Address,Path start,Byte,Mnemonic,Reason,Untraced jump", opcodes)
    table("marked-headers", "ROM,Signature,Raw mapper,Estimated mapper,Build result", marked)
    folders = sorted(set(map(folder, rows)), key=lambda s: (s != "Top level", s))
    missing_rows = []
    for m, n in sorted(missing.items(), key=lambda item: (-item[1], item[0])):
        counts = Counter(folder(r) for r in rows if r["mapper"] == m)
        missing_rows.append([m, n, *(counts[f] for f in folders), sum(r[3] == m for r in marked)])
    table("unsupported-mappers", ["Mapper ID", "ROM files", *folders, "Estimated from marked header"],
          missing_rows)
    lines = ["# NES batch results", ""] + markdown(rows) + [
        "", "[All builds](mapper-builds.csv) · [Errors](batch-errors.csv) · [Warnings](batch-warnings.csv) · "
        "[Runtime fallbacks](batch-fallbacks.csv) · [Unsupported mappers](unsupported-mappers.csv) · [Marked headers](marked-headers.csv)",
        "", "## Failed conversions", "", "| Reason | Files |", "|---|---:|"]
    for reason, count in Counter(r[3] for r in failures).most_common():
        lines.append(f"| {reason} | {count} |")
    lines += ["", "## Warnings", "", f"{len(warnings):,} diagnostics. Each file can appear in multiple categories.",
              "", "[Counts by type](warnings-by-type.csv) · [Details grouped by type](batch-warnings.csv)",
              "", "| Category | Warnings | Files |", "|---|---:|---:|"]
    for label, count, files in summary:
        lines.append(f"| {label} | {count} | {files} |")
    if opcodes:
        shared = {(row[0], row[2]) for row in opcodes if row[-1] == "yes"}
        lines += ["", "## Invalid opcodes", "",
                  f"[Trace paths](opcode-diagnostics.csv) share {len(shared)} distinct ROM and address pairs "
                  "with untraced jumps. Check the source of each jump and the active bank first. "
                  "A byte may be data even when it has an instruction mnemonic. "
                  "Interpreter support alone does not confirm execution.", "",
                  "| Reason | Warnings |", "|---|---:|"]
        for reason, count in Counter(row[-2] for row in opcodes).most_common():
            lines.append(f"| {reason} | {count} |")
    lines += ["", "## Runtime fallbacks", "",
              f"{len(fallbacks):,} diagnostics across {len({r[0] for r in fallbacks}):,} builds. "
              "The translator records the original addresses in `fallbacks.txt` alongside each build report. "
              "Page-1 returns use the emulated stack to resolve the destination. An interpreter entry only "
              "confirms that the first opcode has a handler.", "", "## How to interpret the warnings", "",
              "- Check invalid opcodes and overlapping instructions against the active PRG bank. "
              "A speculative target can lead into data and produce several follow-on warnings.",
              "- Untraced jumps can use the interpreter. RTS dispatches may resolve at runtime. "
              "Exercise the affected scene in openMSX before relying on either path.",
              "- Stack conflicts, BRK instructions and unsupported mapper modes can interrupt gameplay. "
              "Prioritize those addresses when reproducing a crash.",
              "- Verify the mapper against a clean dump when the header contains a legacy signature."]
    (SOURCE / "batch-summary.md").write_text("\n".join(lines) + "\n")
    update_readme(rows, ROOT / "README.md")
    print(lines[2])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-j", type=int, default=os.cpu_count() or 4, help="parallel conversions")
    parser.add_argument("--capture-dir", type=Path, help="new directory under the project root for ROMs and screenshots")
    parser.add_argument("--reference-dir", type=Path, help="PNG references (any emulator) at the ROM's relative path with .png; FCEUX makes the missing ones")
    parser.add_argument("--resume", action="store_true", help="resume an interrupted capture directory")
    parser.add_argument("--skip-intro", action="store_true", help="press Start and play briefly (MSX and FCEUX alike) before the screens are taken")
    parser.add_argument("--reuse-from", type=Path, help="reuse completed cartridges from an earlier capture directory")
    args = parser.parse_args()
    if args.j < 1:
        parser.error("-j must be at least 1")
    if args.capture_dir:
        args.capture_dir = args.capture_dir.resolve()
        if not args.capture_dir.is_relative_to(ROOT):
            parser.error("--capture-dir must be under the project root")
        if args.resume:
            if not (args.capture_dir / "progress.jsonl").is_file():
                parser.error("--resume requires an existing progress.jsonl")
        else:
            args.capture_dir.mkdir(parents=True, exist_ok=False)
    elif args.resume:
        parser.error("--resume requires --capture-dir")
    if (args.skip_intro or args.reuse_from) and not args.capture_dir:
        parser.error("--skip-intro and --reuse-from require --capture-dir")
    previous = {}
    if args.reuse_from:
        args.reuse_from = args.reuse_from.resolve()
        with (args.reuse_from / "progress.jsonl").open() as progress:
            previous = {row["name"]: row for line in progress if (row := json.loads(line))}
    paths = [p for p in SOURCE.rglob("*") if p.is_file() and p.suffix.lower() == ".nes"]
    rows = []
    if args.resume:
        with (args.capture_dir / "progress.jsonl").open() as progress:
            rows = [json.loads(line) for line in progress]
        completed = {row["name"]: row for row in rows}
        if len(completed) != len(rows):
            parser.error("duplicate ROM entries in progress.jsonl")
        for path in paths:
            row = completed.get(path.relative_to(SOURCE).as_posix())
            if row and hashlib.sha1(path.read_bytes()).hexdigest() != row["sha"]:
                parser.error(f"input changed since the interrupted batch: {path}")
        for row in rows:
            if row.get("screen_path"):
                screen_quality(row)
        paths = [path for path in paths if path.relative_to(SOURCE).as_posix() not in completed]
    with ThreadPoolExecutor(args.j) as pool:
        work = partial(check, capture_dir=args.capture_dir, reference_dir=args.reference_dir, resume=args.resume,
                       skip_intro=args.skip_intro, reuse_dir=args.reuse_from, previous=previous)
        futures = [pool.submit(work, path) for path in paths]
        if args.capture_dir:
            total = len(rows) + len(paths)
            with (args.capture_dir / "progress.jsonl").open("a" if args.resume else "w") as progress:
                for future in as_completed(futures):
                    row = future.result()
                    rows.append(row)
                    progress.write(json.dumps(row) + "\n")
                    progress.flush()
                    if len(rows) % 25 == 0 or len(rows) == total:
                        print(f"{len(rows)}/{total} processed", flush=True)
        else:
            rows = [future.result() for future in as_completed(futures)]
        reports(rows)
