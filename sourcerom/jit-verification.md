# JIT build verification

Rebuilt every input from [the previous batch](batch-summary.md) with `--jit` and the current saved entries. All file paths and SHA-1 hashes matched. Each successful conversion produced a nonempty cartridge and a report confirming JIT activation.

| Metric | Previous | JIT enabled | Change |
|---|---:|---:|---:|
| ROM files | 1,137 | 1,137 | 0 |
| Successful builds | 1,042 | 1,042 | 0 |
| Failed builds | 95 | 95 | 0 |
| Builds without warnings | 391 | 391 | 0 |
| Builds with warnings | 651 | 651 | 0 |
| Total warnings | 2,973 | 2,973 | 0 |
| Fallback diagnostics (separate) | 17,319 | 17,319 | 0 |

## Warnings by type

| Metric | Previous | JIT enabled | Change |
|---|---:|---:|---:|
| Untraced jump target | 608 | 608 | 0 |
| Invalid opcode | 535 | 535 | 0 |
| Inconsistent stack depth | 473 | 473 | 0 |
| Unknown call bank | 296 | 296 | 0 |
| Unmapped I/O | 295 | 295 | 0 |
| Overlapping instructions | 213 | 213 | 0 |
| BRK | 201 | 201 | 0 |
| Stack change inside routine | 175 | 175 | 0 |
| Indirect jump through I/O | 64 | 64 | 0 |
| Legacy header | 52 | 52 | 0 |
| Unsupported MMC3 mode | 41 | 41 | 0 |
| Unsupported MMC1 mode | 19 | 19 | 0 |
| Unstable trace | 1 | 1 | 0 |

Each ROM retained the same build status and warning messages, including repeated messages. See [warnings by ROM](batch-warnings.csv) and [failed builds](batch-errors.csv).

This comparison measures build diagnostics. It does not measure runtime misses, gameplay coverage or speed. No new gameplay profiles were collected.
