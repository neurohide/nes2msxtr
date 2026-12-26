# NES batch results

**1,028 of 1,089 files built** across 1,089 distinct input hashes. 889 built without warnings, 139 built with warnings and 61 failed. Warnings are about I/O only; 628 builds also have no recorded limitation.

Of the warning-free builds, 806 use runtime fallbacks. Counts include each diagnostic separately, so a jump and the opcode at its destination can appear together. Interpreter coverage of an entry instruction does not guarantee that the entire path will run.

Each successful conversion produced a nonempty ASCII16 cartridge and a complete report using the default translator settings and saved jump targets. Screenshots are snapshots, not proof of correct gameplay or of reaching every screen.

| Mapper | Tested | Built | Warning-free | No limitations | Failed |
|---|---:|---:|---:|---:|---:|
| 0 · NROM | 97 | 93 | 85 | 81 | 4 |
| 1 · MMC1 | 300 | 297 | 265 | 194 | 3 |
| 2 · UxROM | 142 | 141 | 113 | 85 | 1 |
| 3 · CNROM | 71 | 71 | 61 | 53 | 0 |
| 4 · MMC3 | 306 | 306 | 258 | 132 | 0 |
| 7 · AxROM | 54 | 52 | 47 | 28 | 2 |
| 11 · Color Dreams | 39 | 37 | 35 | 34 | 2 |
| 66 · GXROM | 5 | 5 | 4 | 3 | 0 |
| 71 · UXROM | 11 | 11 | 7 | 6 | 0 |
| 79 · NINA | 14 | 14 | 13 | 11 | 0 |
| 144 · COLORDREAMS144 | 1 | 1 | 1 | 1 | 0 |
| Other | 49 | 0 | 0 | 0 | 49 |

[All builds](mapper-builds.csv) · [Errors](batch-errors.csv) · [Warnings](batch-warnings.csv) · [Runtime fallbacks](batch-fallbacks.csv) · [Unsupported mappers](unsupported-mappers.csv) · [Marked headers](marked-headers.csv)

## Failed conversions

| Reason | Files |
|---|---:|
| Unsupported mapper | 49 |
| Unsupported PRG or CHR layout | 11 |
| Untraced vector | 1 |

## Warnings

242 diagnostics. Each file can appear in multiple categories.

[Counts by type](warnings-by-type.csv) · [Details grouped by type](batch-warnings.csv)

| Category | Warnings | Files |
|---|---:|---:|
| Indirect jump through I/O | 121 | 75 |
| Unmapped I/O | 121 | 73 |

## Runtime fallbacks

62,578 diagnostics across 936 builds. The translator records the original addresses in `fallbacks.txt` alongside each build report. Page-1 returns use the emulated stack to resolve the destination. An interpreter entry only confirms that the first opcode has a handler.

## How to interpret the warnings

- Check invalid opcodes and overlapping instructions against the active PRG bank. A speculative target can lead into data and produce several follow-on warnings.
- Untraced jumps can use the interpreter. RTS dispatches may resolve at runtime. Exercise the affected scene in openMSX before relying on either path.
- Stack conflicts, BRK instructions and unsupported mapper modes can interrupt gameplay. Prioritize those addresses when reproducing a crash.
- Verify the mapper against a clean dump when the header contains a legacy signature.
