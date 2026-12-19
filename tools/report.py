"""Collect the final warnings and write report.txt and fallbacks.txt; prints the report."""
from translator import SEG_BASE


def write_report(P, T, banks, blob_end, jit, multi, name, plan, profile, rom_path, size, w, c):
    """Collect the final warnings and write report.txt and fallbacks.txt; prints the report."""
    T.warn = sorted(set(T.warn))
    if getattr(P, "mode1", None) or getattr(P, "mode1_unknown", None):
        if T.interp:
            T.recovered.add("MMC3 PRG mode 1: mapper-aware runtime dispatch after control writes")
        else:
            T.warn.append("MMC3 PRG mode 1 requires the runtime interpreter")
    if getattr(P, "m1mode", None):
        if T.interp:
            T.recovered.add("MMC1 PRG mode 0-2: mapper-aware runtime dispatch after control writes")
        else:
            T.warn.append("MMC1 PRG modes 0-2 require the runtime interpreter")
    # The learner compares this raw set across trial builds, so keep it whole.
    # Only I/O warnings stay visible: everything else is a known limitation,
    # kept in fallbacks.txt where the tracer or translator could not settle it.
    T.raw_warn = set(T.warn)
    for warning in list(T.warn):
        if not (warning.startswith("access to") or "unmapped I/O" in warning):
            T.warn.remove(warning)
            T.recovered.add("limitation: " + warning)
    title = {"uxrom": "UxROM", "axrom": "AxROM", "colordreams": "Color Dreams", "colordreams144": "Color Dreams (144)"}.get(c.kind, c.kind.upper())
    mirroring = "single-screen" if c.mapper == 7 else "vertical" if c.mirror_v else "horizontal"
    report = [f"input: {rom_path}", f"{title}, PRG {len(c.prg) // 1024}K, "
              f"{'CHR RAM' if c.chr_ram else f'CHR ROM {len(c.chr_rom) // 1024}K'}, mirroring {mirroring}"
              + (f", PRG RAM {c.wram_banks * 8}K" if c.wram_banks else ""),
              f"6502 instructions: {len(P.code)}, jump tables: {len(P.tables)}, dispatchers: {len(P.engines)}, "
              f"computed-jump sites: {len(P.dispatch)}, lookup entries: {len(plan.dyn)}",
              f"stack: {'faithful (JSR return addresses kept in page 1)' if T.faithful else 'data only in page 1'}",
              f"code banks: {len(banks)} ({'multi-bank' if multi else 'single bank'})"
              + (f", hot copies from profile.txt ({len(profile)} edges)" if multi and profile else ""),
              f"entry points from entries.txt: {len(P.extra) - len(P.static)}, found by static analysis: {len(P.static)}",
              f"mapper segments used: {SEG_BASE}..{SEG_BASE + plan.nsegs - 1} ({plan.ram_k}K RAM needed"
              + (", more than the turboR's 512K: runs from a RAM expansion (memory mapper)" if plan.ram_k > 512 else "") + ")",
              f"runtime blob: ${0xD700:04X}-${blob_end:04X}", f"cartridge: {name}, {size // 1024}K ASCII16",
              f"warnings ({len(T.warn)}):"] + ["  " + x for x in T.warn]
    if P.alternates:
        pairs = ", ".join(f"${a:04X}/${t:04X}" for a, t in sorted(P.alternates.items()))
        report.insert(-len(T.warn) - 1, f"native alternate entries: {pairs}")
    if P.rejected_pointers:
        rejected = ", ".join(f"${a:04X} overlaps ${t:04X}" for a, t in sorted(P.rejected_pointers.items()))
        report.insert(-len(T.warn) - 1, f"rejected static pointer guesses: {rejected}")
    if jit: report.insert(-len(T.warn) - 1, "runtime JIT: 128 slots in interpreter RAM")
    w("fallbacks.txt", "".join(line + "\n" for line in sorted(T.recovered)))
    if T.recovered:
        report.insert(-len(T.warn) - 1, f"runtime fallbacks: {len(T.recovered)} diagnostics (see fallbacks.txt)")
    w("report.txt", "\n".join(report) + "\n")
    print("\n".join(report))
