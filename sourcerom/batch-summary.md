# NES batch results

**1,042 of 1,137 files built** across 1,133 distinct input hashes. 391 built without warnings, 651 built with warnings and 95 failed.

Of the warning-free builds, 228 use runtime fallbacks. Counts include each diagnostic separately, so a jump and the opcode at its destination can appear together. Interpreter coverage of an entry instruction does not guarantee that the entire path will run.

Each successful conversion produced a nonempty ASCII16 cartridge and a complete report using the default translator settings and saved jump targets. Gameplay was not tested in this batch.

| Mapper | Tested | Built | Warning-free | Failed |
|---|---:|---:|---:|---:|
| 0 · NROM | 114 | 110 | 74 | 4 |
| 1 · MMC1 | 304 | 301 | 93 | 3 |
| 2 · UxROM | 150 | 149 | 54 | 1 |
| 3 · CNROM | 73 | 73 | 34 | 0 |
| 4 · MMC3 | 318 | 318 | 98 | 0 |
| 7 · AxROM | 55 | 53 | 18 | 2 |
| 11 · Color Dreams | 40 | 38 | 20 | 2 |
| Other | 83 | 0 | 0 | 83 |

[All builds](mapper-builds.csv) · [Errors](batch-errors.csv) · [Warnings](batch-warnings.csv) · [Runtime fallbacks](batch-fallbacks.csv) · [Unsupported mappers](unsupported-mappers.csv) · [Marked headers](marked-headers.csv)

## Failed conversions

| Reason | Files |
|---|---:|
| Unsupported mapper | 83 |
| Unsupported PRG or CHR layout | 11 |
| Untraced vector | 1 |

## Warnings

2,973 diagnostics. Each file can appear in multiple categories.

[Counts by type](warnings-by-type.csv) · [Details grouped by type](batch-warnings.csv)

| Category | Warnings | Files |
|---|---:|---:|
| Untraced jump target | 608 | 259 |
| Invalid opcode | 535 | 248 |
| Inconsistent stack depth | 473 | 219 |
| Unknown call bank | 296 | 100 |
| Unmapped I/O | 295 | 154 |
| Overlapping instructions | 213 | 116 |
| BRK | 201 | 55 |
| Stack change inside routine | 175 | 93 |
| Indirect jump through I/O | 64 | 32 |
| Legacy header | 52 | 52 |
| Unsupported MMC3 mode | 41 | 41 |
| Unsupported MMC1 mode | 19 | 19 |
| Unstable trace | 1 | 1 |

## Invalid opcodes

[Trace paths](opcode-diagnostics.csv) share 323 distinct ROM and address pairs with untraced jumps. Check the source of each jump and the active bank first. A byte may be data even when it has an instruction mnemonic. Interpreter support alone does not confirm execution.

| Reason | Warnings |
|---|---:|
| CPU halt | 359 |
| Interpreter-only opcode | 168 |
| Instruction crosses $FFFF | 5 |
| Guarded unofficial opcode | 3 |

## Runtime fallbacks

17,319 diagnostics across 801 builds. The translator records the original addresses in `fallbacks.txt` alongside each build report. Page-1 returns use the emulated stack to resolve the destination. An interpreter entry only confirms that the first opcode has a handler.

## How to interpret the warnings

- Check invalid opcodes and overlapping instructions against the active PRG bank. A speculative target can lead into data and produce several follow-on warnings.
- Untraced jumps can use the interpreter. RTS dispatches may resolve at runtime. Exercise the affected scene in openMSX before relying on either path.
- Stack conflicts, BRK instructions and unsupported mapper modes can interrupt gameplay. Prioritize those addresses when reproducing a crash.
- Verify the mapper against a clean dump when the header contains a legacy signature.
