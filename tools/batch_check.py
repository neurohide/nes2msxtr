"""Check every .nes under sourcerom without touching build/ or published/."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import csv
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import nestrace
from interp_bank import INTERP_OPS

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "sourcerom"
START = "<!-- batch-results:start -->"
END = "<!-- batch-results:end -->"


def check(path):
    data = path.read_bytes()
    valid = len(data) >= 16 and data.startswith(b"NES\x1a")
    row = dict(name=path.relative_to(SOURCE).as_posix(), sha=hashlib.sha1(data).hexdigest(),
               mapper=nestrace.mapper_id(data) if valid else None, err="", warnings=[], fallbacks=[])
    if not valid:
        row["err"] = "not an iNES file"
        return row
    with tempfile.TemporaryDirectory() as tmp:
        try:
            result = subprocess.run([sys.executable, str(ROOT / "tools/nes2msxtr.py"), str(path), tmp],
                                    capture_output=True, text=True, timeout=180)
        except subprocess.TimeoutExpired:
            row["err"] = "timeout"
            return row
        if result.returncode:
            row["err"] = (result.stderr or result.stdout).strip()[-1000:] or f"exit {result.returncode}"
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
                    return row
        row["err"] = "incomplete warning report"
        return row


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
             "using the default translator settings and saved jump targets. Gameplay was not tested in this batch.",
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
             "Temporary cartridges are discarded."]
    for name in sorted(set(map(folder, rows)), key=lambda s: (s != "Top level", s)):
        group = [r for r in rows if not r["err"] and folder(r) == name]
        if not group: continue
        lines += ["", f"<details><summary>{name} ({len(group)} built)</summary>", "",
                  "| ROM file | Mapper | Warnings | Limitations | Fallback diagnostics |", "|---|---:|---:|---:|---:|"]
        for r in group:
            title = r["name"].split("/")[-1].replace("|", r"\|")
            lines.append(f"| `{title}` | {r['mapper']} | {len(r['warnings'])} | {limits(r)} | "
                         f"{len(r.get('fallbacks', [])) - limits(r)} |")
        lines += ["", "</details>"]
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
        results.append((path, mapper, status, "" if r["err"] else len(r["warnings"]), r["sha"],
                        "" if r["err"] else len(r.get("fallbacks", []))))
        if h[7:16] in (b"DiskDude!", b"DisNi0330"):
            marked.append((path, h[7:16].decode(), raw, mapper, status))
        if r["err"]:
            failures.append((path, raw, mapper, category(r), r["err"], r["sha"]))
            if category(r) == "Unsupported mapper": missing[mapper] += 1
        warnings.extend((path, mapper, family(w), w) for w in r["warnings"])
        fallbacks.extend((path, mapper, w) for w in r.get("fallbacks", []))
    table("mapper-builds", "ROM,Mapper ID,Build result,Warnings,SHA1,Fallback diagnostics", results)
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
    args = parser.parse_args()
    paths = [p for p in SOURCE.rglob("*") if p.is_file() and p.suffix.lower() == ".nes"]
    with ThreadPoolExecutor(args.j) as pool:
        reports(pool.map(check, paths))
