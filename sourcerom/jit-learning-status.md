# JIT learning status and plan

Status snapshot: 2026-12-16

## Current status

The learner log, `entry-learning.csv`, contains 95 distinct ROM hashes. Its recorded run lengths range from 15 to 25 seconds per scenario, so it does not establish completion of the requested 16-second idle and 16-second scripted runs.

| Result | ROMs |
|---|---:|
| Targets saved after replay checks | 10 |
| No eligible targets | 58 |
| CPU hang | 19 |
| Trial warnings or missing native targets | 7 |
| Miss-count check failed | 1 |
| **Total logged** | **95** |

The 10 successful learner runs added 106 targets. Failed trials did not add targets according to the log. The current Makefile defaults `DISCOVER_SECS` to 90; set it to 16 for this sweep. The learner runs idle mode (`0`) and scripted mode (`DISCOVER_PLAY`, default `1`). Identical ROM hashes should share one profile.

The existing `jit-verification.md` reports a JIT rebuild of 1,137 library files: 1,042 successful builds and 95 failures. Its build diagnostics matched the previous batch, including warnings. That report checks build outputs and diagnostics, not gameplay or runtime misses.

The library batch records 1,133 distinct input hashes. The learner log currently covers 95 distinct hashes; it is not yet a full-library learning sweep.

## Plan

1. Sweep each distinct buildable ROM with 16 seconds of idle play and 16 seconds of scripted input. Reuse one profile for identical hashes.
2. Keep replay verification as the gate for saved targets. Exclude unsupported PRG bank modes and report them. Keep failed trial outputs outside the repository.
3. Retry or investigate CPU hangs, warning changes, missing native targets, and miss-count failures individually. Save no targets from failed checks.
4. Rebuild all previously successful library ROMs with JIT and the verified saved entries.
5. Compare rebuilt ROMs with the verified baseline by input hash, build success, warnings, nonempty output, and JIT activation.
6. Summarize coverage, saved targets, skipped ROMs, failed checks, and any runtime miss changes. The existing baseline contains no gameplay comparison, so treat runtime results as new measurements.

## Run settings

Use `DISCOVER_SECS=16 DISCOVER_PLAY=1` for the learner. The learner's scenario list is an idle run followed by the configured scripted run. Keep additional input scenarios fixed across baseline and trial replays if `DISCOVER_POKES` is used.
