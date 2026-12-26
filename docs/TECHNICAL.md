# nes2msxtr: technical notes

Statically recompiles supported NROM, MMC1, UxROM, MMC3, AxROM, Color Dreams,
GxROM and NINA-03/06 games into an **MSX turboR cartridge**
(ASCII16 megaROM) that draws on a **V9990 / GFX9000** and plays through the PSG.
Use it only on games you have the rights to port.

> **Disclaimer:** a non-profit, fan-made, unofficial project, NOT affiliated
> with, authorized or endorsed by Nintendo Co., Ltd., Konami Group Corporation,
> Arc System Works Co., Ltd. or their affiliates. All trademarks, game titles
> and related assets belong to their owners. nes2msxtr is MIT-licensed (see
> [LICENSE](../LICENSE)); the license does not cover game images or the
> cartridges built from them.

```
make ROM=game               # -> build/game/game.rom + build/game/report.txt
make run ROM=path/to/game.nes  # boot it in openMSX (FS-A1GT + GFX9000); a crash
                               # (or F11) saves build/<game>/crash-<n>.omr + .rom/.lbl/.txt
make replay ROM=path/to/game.nes REPLAY=build/game/crash-1.omr
                               # play that session back headless, report the stop
make profile ROM=path/to/game.nes  # play it headless, rebuild with hot routines
                               # copied into the banks that call them (2-3 runs)
make discover ROM=path/to/game.nes # run it headless (attract mode, then scripted
                               # play) and add computed-jump targets the tracer
                               # missed to entries/entries.<sha1>.txt
make discover ROM=contra DISCOVER_POKES="32=09,30=00;32=09,30=01;..."
                               # ... plus one play run per set of NES RAM bytes
                               # held fixed (here Contra: $32 lives, $30 level),
                               # so scripted play reaches every level
make discover ROM=doubledragonii DISCOVER_PLAY=2 DISCOVER_POKES="432=09;432=09,422=01;432=09,422=02"
                               # scripted play that presses Start every 4 s
                               # up to 40 s first (intro and menus), unpauses
                               # when the sprites stand still, and walks up and
                               # down too; here Double Dragon II with infinite
                               # lives ($0432) on each difficulty ($0422)
make test                      # end-to-end check with the bundled test ROMs (openMSX runs hidden)
python3 tools/level_check.py path/to/game.nes build/game out_dir
                               # play points deep in the game (see Level test)
```

Needs Python 3, `z80asm`, and cc65 plus openMSX for the tests. `make run` and the
tests expect the FS-A1GT system ROM in openMSX.

## How it works

| Stage | File |
|---|---|
| Trace code vs. data from the vectors; find jump-table dispatchers, computed-jump tables, stack depth and (UxROM, MMC3) the bank mapped at each call into a switchable slot | `tools/nestrace.py` |
| Translate every 6502 instruction to Z80/R800, pack into 32K code banks | `tools/nes2msxtr.py` |
| Runtime: boot, interrupts, banking, PPU/APU/pad emulation (page-3 RAM) | `runtime/*.asm` |
| Reference 6502 + RAM comparison for testing | `tools/ref6502.py`, `tools/compare.py` |
| openMSX driver (dumps RAM, V9990 state, PSG, screenshot) | `tools/omsx/` |

**Register mapping:** A→A, X→C (B is always 0), Y→E. D holds the last N/Z result,
the Z80 carry is the 6502 carry, and V is a memory flag that is only computed when
the game ever branches on it. NES RAM sits at `$C000`. ROM data is read through a
16K window in page 2, and I/O goes to runtime handlers.

**Stack:**
- `PHA`/`PLA`/`PHP`/`PLP` use a real 6502 stack in NES page 1, with S kept by
  the runtime. `PHP` pushes a real status byte (N V 1 B D I Z C).
- `JSR` writes its return address into page 1 and `RTS` reads it back from
  there, so the 6502 stack alone decides where a return goes, as on a NES. A
  game may read or move the stack pointer, drop return addresses or switch
  tasks. A cache page (`RC` in `runtime/defs.asm`) holds the Z80 address that
  belongs to each stack slot. An address that isn't in it goes through the
  jump lookup.
- Up to version 1.7, a game that seemed to use the stack only for calls and
  saved registers kept its return addresses on the Z80 stack alone. That was a
  few percent faster, but a wrong guess crashed the game. The translator still
  has this mode for its unit tests. Builds no longer use it.
- The NMI pushes a 3-byte frame. When it interrupts a known wait loop, the
  frame holds the loop's real 6502 PC (Dragon Warrior looks at it). Anywhere
  else the interrupt can stop the translated code in the middle of an
  instruction, so the PC is a handle: one of 8 addresses where the game has no
  code, chosen for each game (`handle_window` in `tools/artifacts.py`). When a
  handler leaves for another task, the runtime keeps the stopped program in one
  of 8 slots, and a jump to the handle resumes it.
- Some handlers put another PC in that frame to run more code after the `RTI`,
  and that code then jumps back to the interrupted PC (the sound driver of
  Mega Man 3). Once the runtime has seen such a jump, it treats that code as
  part of the interrupt and holds the next NMI until it is done.

**Overlapping instructions**

Some games branch into an operand to select a different instruction.
For example, the bytes `CD A9 01` execute `CMP $01A9` from the first byte
or `LDA #1` from the second. The translator emits both instructions and
jumps over the alternate entry after the compare. It checks that both
paths rejoin at the same traced address and rechecks any branch that
looked unconditional when only one path was known. An overlap warning
still calls for checking the entry point, active bank and source table.

Some routines pop the caller's return address and read a literal word
after the JSR. The tracer checks that the routine copies both bytes to a
separate zero-page pair, adds three to the stacked PC with carry, and
jumps through that adjusted PC. Execution resumes after the word. A jump
through the copied value still qualifies for dispatcher analysis.

An inferred entry inside a JSR operand can coexist with the call when
both paths rejoin after the instruction. The tracer checks a fixed-ROM
callee for ordinary returns on every path, allowing up to 32 instructions
and forward branches. Nested calls and stack manipulation fail this check.

Packed data can look like a long series of 6502 branches. When testing
direct and RTS-style word tables, the tracer normally follows up to 64
instructions. For fixed ROM targets, if all 64 are contiguous two-byte
instructions and at least 16 branches are pending, the walk must finish
within 256 instructions. This checks the branches without changing the
table length or shifting neighboring targets by one byte. Switchable
banks, explicit entries and direct control flow bypass this extra check.
For packed data in either type of bank, a separate check examines a
pending backward branch at the start of the guess or just after a JSR.
If the next 64 bytes use at most three distinct values and the branch
lands on a JAM or a transfer into PPU registers in the same mapping,
the tracer rejects that speculative target. The remaining table entries
keep their original addresses.

MMC1 PRG modes 0–3 and MMC3 PRG modes 0–1 update the runtime PRG read windows.
After a control write that changes the active mapping, execution resumes via
the mapper-aware jump lookup. Untranslated code then runs in the interpreter,
which reads from the active PRG banks. These modes need the interpreter enabled.
In games that can change the mode, translated reads and jumps into a window
another mode remaps also use the active mapping instead of a fixed address.

The MMC3 tracer also recognizes a helper that saves the previous PRG pair,
converts Y to an even bank number, and writes consecutive banks to R6
and R7. It checks the selector writes, mode updates and bank identifier
before using an immediate selector for the next call. A related routine
reads a pair number and destination word after JSR, calls through the
word and advances the saved return PC by four. The tracer records that
destination in the selected slot and resumes after the three data bytes.

When two guessed pointers compete for the same bytes, the tracer checks
the guesses again after tracing the table. It retries without entries that
could not be compiled because they overlapped another instruction. The
retry must preserve the decoded instructions, control flow and bank
selection and introduce no new warnings. The final code map must also
rule out the discarded guesses. `report.txt` lists each rejected pointer
and the instruction that blocked it. Entries from files or runtime
discovery and targets reached by other code keep their diagnostics.
If the retry rediscovers a pointer, the tracer keeps it and tests the
remaining guesses again.

Sometimes both entry points already have native code. When one came
from an inferred table, the tracer checks each successor and the stack
depth at both entries. A conditional branch needs a traced destination
and fallthrough. An embedded `RTS` must be a plain return. The build
report lists verified pairs under `native alternate entries`. The two
addresses remain independently reachable.

If both addresses came from tables, the outer instruction also needs a
straight-line path from a separate instruction outside the guessed entries.
The tracer accepts direct stores to mapped PRG RAM and supported MMC3
registers when the next instruction stays mapped. A PRG-mode control write
resumes through the runtime lookup so the next instruction uses the new mapping.
The shared continuation reads flags from whichever path ran. For example,
`8D C9 FD` executes `STA $FDC9` from the first byte or `CMP #$FD` from
the second. A following `BNE` uses the incoming zero flag after the store
and the comparison result after the compare.

**Interpreter coverage for untraced jumps**

The interpreter handles the seven additional opcode forms without
expanding speculative tracing. For AHX, TAS, SHX and SHY it masks the
source with the unindexed address high byte plus one. On page crossing,
the masked value also replaces the write address high byte. TAS sets
the 6502 stack pointer to `A & X` before applying the mask.

XAA computes `(A | $EE) & X & immediate`. LXA loads both A and X with
`(A | $EE) & immediate`. This model matches the
[NES 6502 single-step tests](https://github.com/SingleStepTests/ProcessorTests/tree/main/nes6502).
The result can vary on hardware. The runtime keeps JAM opcodes as stops.
Builds with `--no-interp` keep the original diagnostics for missing targets,
except when MMC1 PRG modes 0–2 or MMC3 PRG mode 1 are detected; those builds
stop because mapper-aware execution requires the interpreter.

**Computed jumps:**
- The tracer finds jump-table dispatchers that pop their return address
  (`JSR` + inline `.word` list).
- It also scans the code before every `RTS` and `JMP (ptr)` for where the
  pushed or stored bytes came from: `LDA table,X/Y` or `LDA #imm`. Split lo/hi
  tables and word tables are both recognised.
- Each table is walked entry by entry while the target still looks like code.
  The walk stops at an invalid opcode, `BRK`, an address outside ROM, or bytes
  already traced as code.
- The pointer of a `JMP (ptr)` is also followed back from every store into it
  (`_pointer_values`): registers loaded by the callers, a copy from another
  pointer, tables indexed from `$80`, and tables with a column for the target's
  bank (Hunt for Red October `$E06D`).
- Where a table's bank is unknown, a run of ascending addresses is taken as one
  bank's list, if only one bank has code at all of them (Hammerin' Harry
  `$C030`). A table may also start at the value its index is compared with.
- A row of eight or more `JMP`s counts as reached when traced code enters one of
  them. Other banks usually enter the rest.
- Some routines keep the word after their `JSR` as the address of a task or
  handler to run later (Gauntlet 2 and ten more games share that library). The
  tracer follows those words too. Three bytes after a `JSR` may be a bank and an
  address, in either order, and a dispatcher may have the length of its table
  before it (Wizardry - The Knight of Diamonds `$F8DF`, `$EC15`).
- At run time `PHA`/`PHA`/`RTS` and `JMP (ptr)` look the address up in that
  list. An address that was never found stops the machine with a red backdrop,
  and the NES address is left in `bad_addr`.

**UxROM:**
- Code in the switchable half (`$8000-$BFFF`) is traced once per bank it can
  run in, under the address `(bank + 1) << 16 | addr`, so the same NES address
  in two banks becomes two separate routines (labels `n_1xxxx`, `n_2xxxx`, ...).
  The fixed bank keeps plain addresses.
- To find which bank a fixed-bank `JSR`/`JMP $8xxx` reaches, the tracer
  follows constants through the code from the vectors: registers, the set of
  banks that may be mapped, and the few RAM bytes that bank-switching code
  loads. A store to ROM selects a bank. A switch routine like
  `LDA tbl,Y / STA tbl,Y` is analysed once for each caller's `LDY #n`.
- Code that only a pointer table reaches is analysed after that, from an unknown
  state, and so is what follows a call that never returns by itself: some wait
  routines loop until the NMI handler restores the stack and returns for them.
  This adds banks and never takes back what the vectors showed.
- A bank known on one path to a call and unknown on another still gives a
  target. A target in one of several banks is dropped if other code runs into it.
- Some games keep the number of the mapped bank in RAM and restore it from there
  (`_bank_mirrors`: Rollerball `$037B`). A read of such an address gives the bank
  the tracer knows is mapped. A value unknown to the tracer still counts as a bit
  of the MMC1's serial port, so the later bits stay in line.
- An inline table after a `JSR` may have a column with the bank of each case (Ski
  or Die `$E582`), and so may the rows of a pointer table (Knight Rider).
- MMC3 code that runs or branches from the `$8000` slot into the `$A000` one goes
  through the lookup of the bank mapped there. An instruction with its operand
  across that border is left to the interpreter (Rampart `$9FFF`: bank 14 goes on
  in bank 13).
- At run time, a store to ROM goes to `mapper_w`, which maps the PRG
  segment. A fixed-bank call into the switchable half looks up the address
  and the bank mapped now (`dyn_call`). Banked code reads its own bank's
  constants directly.
- Computed-jump tables are recognised two levels deep: a pointer from a
  table, then `LDA (ptr),Y / INY / LDA (ptr),Y` into the jump pointer. Seen
  from the fixed bank, such tables are walked in the bank the analysis
  found. When that isn't known, they are walked in each bank and the banks
  where they hold code are kept.
- Some routines take arguments immediately after `JSR`. The tracer recognises
  routines that pull the return address, add a fixed length with carry and
  push both bytes back. It resumes after the arguments and keeps the original
  return address on the emulated stack for the routine to read. A separate
  entry point can still reach code inside the argument bytes.
- For recognised PPU update routines, the tracer distinguishes a two-byte
  pointer from a list of updates following the call. Each update starts
  with two address bytes. In its payload, `$FE` starts the next update
  and `$FF` ends the list. The scan stops at an unknown bank boundary
  or an index wrap. When a flag selects buffered or direct writes, both
  routines must agree on the argument format.
- What the tracer still misses (say, a table pointer kept in RAM per level)
  stops the game with the address and bank. `make run` (on a stop) and
  `make discover` add it to `entries/entries.<sha1>.txt`, which the next build
  reads as extra entry points.

**MMC3:**
- PRG mode 0 maps R6 at `$8000` and R7 at `$A000`; mode 1 maps R6
  at `$C000`, R7 at `$A000`, and fixes the outer 8K banks. In mode 1 the code
  at `$8000` is traced and looked up in the last bank but one. The MMC1's mode 2
  works the same way, with bank 0 at `$8000`.
  Banked code is traced per 8K bank, and the bank analysis keeps a tuple of
  the banks in both slots, so code at `$8000` calling into `$A000` (and
  fixed code calling either) gets the right bank. Where the other slot isn't
  known, it is assumed to hold the other half of a 16K pair, as games that
  switch 16K at a time map them.
- For games that cache the selected bank in zero page, the tracer
  recognises a fixed-bank helper that loads A with a bank and X with
  R6 or R7. It checks the mode initialisation, cache reload and mapper
  writes before using the result for an immediately following call or
  jump. A second entry into that instruction prevents this inference.
- Some fixed-bank helpers read a bank number and a little-endian address
  after `JSR`. When the helper selects a 16K pair through R6 and R7 and
  jumps through that address, the tracer adds the destination in the
  matching 8K bank. It also recognises a direct `JMP` to an indexed
  inline word-table dispatcher.
- The analysis also tracks the last `$8000` write and the bytes a routine
  pushed, so a switch routine that reads its caller's `PHA` back with
  `TSX / LDA $0102,X` still resolves.
- CHR ROM is switched in 1K / 2K pieces (R0-R5, `$8000` bit 7 swaps the
  halves). See **Switched CHR ROM** below.
- `$A000` mirroring applies at once; the V9990 map is rebuilt at the next
  frame.
- Scanline IRQ: there is no raster timing to count lines with, so after each
  NMI the runtime runs the counter over lines 0-239 and calls the game's IRQ
  handler at each line where it reaches 0 (while rendering is on and I is
  clear). The scroll each handler leaves (`$2005` / `$2000`, or a `$2006`
  write that moves the picture) is recorded and shown in the next frame with
  V9990 line interrupts, like the top-of-frame scroll.
- Interrupt handlers run with the `$8000` select value saved and restored
  around them: handlers that switch banks without restoring it rely on the
  NES main loop being idle when they run, which a slower one isn't.
- Other idioms seen in MMC3 games: a 2-byte `NOP` (`$80`) used to skip a
  byte like the `BIT` trick, a return address pushed by hand before
  `JMP (ptr)` (the pushed address + 1 is traced), `STA abs / RTS` code built
  in RAM (`ram_jump` runs it), and an NMI handler that pulls its own frame
  and returns from the wait loop it interrupted (`nmi_rts` / `spin_wait`).

**Switched CHR ROM** (MMC1, MMC3 and the boards that switch 8K;
`runtime/vid.asm`): the cartridge holds each 1K CHR bank twice, as the NES has
it (sprites and `$2007` reads use that one) and as V9990 patterns.
- VRAM holds 27 background banks at a time, in 4 palettes each. A bank that is
  already there costs nothing to show again.
- A zone is a run of lines drawn with one set of banks: above and below a
  sprite-0 split, and after each MMC3 scanline IRQ. Each nametable row uses the
  banks of the zone it is shown in, so the picture and the status bar can have
  different tiles.
- At the end of the NMI the runtime loads the banks that are missing, then
  rewrites the map rows whose banks changed. Until then the old picture stays.
- This code runs in its own RAM segment, mapped at `$8000` when needed. The
  runtime must end below `$F900` on these boards (`$FB00` on the others).

**CHR RAM:** a `$2007` write to `$0000-$1FFF` goes to a CHR copy (in the misc
segment, which `$2007` reads use too) and marks the tile dirty. At the start
of each frame the dirty tiles are rebuilt: the 4 palette copies of the
background pattern in VRAM, the sprite source rows and `s0row`. The sprite
pattern cache is then emptied.

**Memory at run time** (everything but switched CHR ROM is copied into mapper
RAM at boot). At boot the runtime looks for memory mappers in the slots it
can switch to (any primary slot, or a sub-slot of page 3's own slot) and
counts their segments. It runs from the machine's own RAM when the game fits
there (the report says how much it needs), else from the largest RAM
expansion that holds it; with none, it says how much RAM is needed. `make
run` and the tests add an openMSX `ram1mb` / `ram2mb` / `ram4mb` cartridge
to slot B when the report asks for more than 512K. A RAM expansion behind a
slot expander in another slot isn't used.
- `$0000-$7FFF`: a code bank
- `$8000-$BFFF`: a data window (PRG banks, sprite tiles, CHR, the
  computed-jump lookup table)
- `$C000-$FFFF`: NES RAM, PPU/APU state, the runtime and the stack

**Graphics (V9990 P1 mode):**
- Each NES background tile is stored 4 times, once per palette. A name-table entry
  therefore picks tile and attribute palette together.
- NES sprite *i* becomes V9990 sprite *i*. V9990 sprites can't flip, so each
  (tile, flip, palette, size) combination gets its own pattern from a 256-entry
  cache. A sprite only uploads a pattern on a cache miss, so games that shuffle
  sprite slots every frame don't re-upload anything.
- Sprite-0 splits use the V9990 line interrupt. `$2002` polling loops that wait
  for the sprite-0 flag to clear or to be set are recognised by the translator
  and end at once, since there is no raster timing. Only such a loop starts a
  split: other `$2002` reads (latch resets, vblank waits) leave the screen
  whole. The part below can have its own scroll, background table, tile banks
  and colours. What the game writes after turning rendering off below the split
  belongs to the next frame (Castelian).
  With a third part below, set after a delay routine of its own, that routine is
  left to the interpreter: the NMI then usually comes before the third part, which
  would otherwise take the place of the second (Knight Rider's title).
- The V9990 takes bit 8 of the vertical scroll only at the start of a frame. When
  a split needs the other half of the map, the rows it shows are copied to the
  half in use.
- A vertical scroll of 240-255 shows attribute bytes as tiles on a NES. Only its
  low bits are used: the same nametable from line 0 (Joust).
- `$2001` and the scroll are latched and written to the V9990 at the start of
  the next frame, so an NMI that runs past vblank doesn't blank or tear the top
  of the picture. The pattern-table and sprite-size bits of `$2000` are
  latched too, and take effect when a frame ends with them changed. Games
  often write `$2000 = 0` at the start of their NMI, and a background-table
  switch rebuilds the whole map.
- 212 of the 240 NES lines are shown. `--crop` sets how many lines are hidden at
  the top (default 16).

**Lag frames:** a game whose main loop waits for the NMI in a small loop
polling RAM (`LDA frame / CMP #2 / BCC back`, as the translator marks them)
builds its sprite buffer, CHR bank shadows and scroll during the frame and
expects the NMI to find them finished. When the translated main loop is
still busy at vblank, the NMI is held back (up to 8 frames) and run when the
main loop reaches its wait, once per vblank missed, like a NES lag frame:
the game slows down instead of showing half-built sprites. This only applies
while the game is actually using such a wait (one seen in the last 8
frames). After the game turns the NMI on, it gets up to 3 frames to reach its
first wait. When no wait comes for 8 frames, one NMI runs in the middle of the
main loop's work, as on a NES, and the ones held back are dropped. If the
handler then takes longer than a frame, the main loop gets the next frame for
itself.

A vblank that comes while a handler is still running queues one more NMI, never
two. A game that counts frames in its handler and waits for a multiple of 8
would otherwise see every second value only, and could wait for ever.

The same happens when the main program runs in the interpreter. There the
wait is found at run time: a loop that comes round for the third time with
the same registers. Without one, the NMI runs after 2,048 interpreted jumps,
about one NES frame of work. After 255 vblanks without a wait it is no longer
held.

Two more places take a held NMI: a `LDA $2002 / BPL` loop, which on a NES sees
the flag only after the NMI, and a wait inside a handler that comes round with
an NMI held (Fantasy Zone). A wait that is passed at once, with nothing held,
is no sign of a main loop: after four times 8 frames without a real wait, NMIs
come at once again (T&C Surf Designs 2).

Not every wait is the main loop's: some games also wait for an NMI in the
middle of a load. The held NMIs therefore all run only if the 6502 stack
pointer is where it was at the previous wait. Otherwise one runs and the
others are dropped.

An NMI handler can wait too, for another NMI or for a flag that an MMC3
scanline IRQ sets (Bucky O'Hare). Both run only after the handler, so a
handler that waits becomes the main program. Its `RTI` resumes the program it
interrupted. A loop that counts its reads and leaves at a change is such a wait
as well (Gauntlet 2 `$FFEF`).

A main program may wait for a value that holds only from the NMI to the frame's
last scanline IRQ (Hunt for Red October `$B385`). Where both handlers write the
polled byte (`IRQ_WAIT`), the IRQs run after the program has looked at it twice
or has left the loop, or at the next NMI at the latest.

**Sound:**
- Pulse 1 → PSG A, pulse 2 → PSG B, triangle → PSG C. Noise is mixed into C.
- Envelopes, length counters, sweep and the linear counter are emulated at 60 Hz.
  The PSG runs at the NES CPU clock, so periods map exactly.

**Controller:**
- D-pad: cursor keys or joystick 1.
- A: Z, SPACE or trigger A. B: X or trigger B.
- Start: RETURN. Select: SELECT (F7 in openMSX) or TAB.

## Level test

`tools/level_check.py` tests a converted game past its first screens, without a
hand-made save or input recording:

1. Mesen 2 explores the game. From saved states it tries random input for a few
   seconds at a time and keeps the states that show new pieces of map, so
   deaths and menus lead nowhere and the search moves on through the levels.
2. At a few points of the longest path it writes the state of the NES (RAM,
   registers, mapper, video memory), the input that follows and its pictures.
3. openMSX boots the cartridge and stops at the game's first instruction.
   `tools/omsx/level.tcl` puts the state in through the runtime's own write
   handler, one call per 6502 write, sets the RAM and the registers and jumps to
   the interrupted address. The same input then plays for 10 s of NES time.

The input is tied to joypad reads, not to time: the n-th read sees the same
buttons on both machines, so a slower cartridge still shows the same scene.
Each point gives one line: `ok` with the time taken against the NES, or `STOP`
with the place where the runtime stopped. `msx-<n>-<s>.png` and `nes-<n>-<s>.png`
are the pictures to compare. `misses-<n>.txt` lists jumps to code the tracer did
not find, which runs interpreted and slowly. Games that take random numbers from
the time they wait can show other scenes. A game that reads no joypad for 20 s
where the NES still does counts as frozen.

A fault that needs what happened before the point is not found. A few stops come
from the transplant itself (Mega Man 3 prototype: the runtime had not yet seen
the game return to its main loop), so confirm a stop in normal play. Files whose
header names a board other than Mesen's (Alien Syndrome) are not tested, and
points of a game that Mesen itself cannot run (Fire Hawk) mean nothing. A
freeze reported after 20 s can also be a long computation: Greg Norman's Golf
Power reads no joypad while it creates a course, which takes 3 to 5 times as long
as on the NES.

## Status

Verified on an emulated Panasonic FS-A1GT (R800 mode) with a GFX9000, using three
original test ROMs:
- `testrom`: ALU flags, `BIT`, zero-page wrap, `(zp),Y`/`(zp,X)`, return-address
  drops, jump-table dispatch, the sprite-0 split, scrolling, sprites and the APU.
- `stacktest`: `PHA`/`PHA`/`RTS` through split and word tables (also inside the
  NMI), `JMP (ptr)` tables, `TSX` reads of pushed bytes and of `JSR` return
  addresses, `TSX`/`TXS` save and restore, `PHP`/`PLP` status bytes, return-frame
  drops, an inline jump-table engine, a comparison
  operand that doubles as a load, and a table that selects between a load
  and a return in its operand, plus a subroutine that reads three inline
  bytes and returns past them. It shows a green
  backdrop when every check passes and red otherwise.
- `uxtest` (UxROM, CHR RAM): calls from the fixed bank into the same address
  in each bank, reads of the switchable half from fixed and banked code, a
  banked routine calling back into its own bank through a fixed helper, a
  `JMP (ptr)` table inside a bank, a bank switch through `STA (ptr),Y`, CHR
  RAM written and read back through `$2007`, and an NMI that saves, switches
  and restores the bank. Its background patterns, as rebuilt from CHR RAM,
  are compared with the reference CHR too.
- `mmc3test` (MMC3, 32K CHR ROM): the same addresses in different banks of
  each slot, paired and not, a call from `$8000` code into whatever `$A000`
  holds, fixed code reading both slots, a `JMP (ptr)` table in a bank, the
  2-byte `NOP` skip, a return address pushed by hand, code built in RAM, CHR
  banks read through `$2007` with and without inversion, `$A000` mirroring,
  and two scanline IRQs per frame. The reference 6502 runs the IRQ counter
  the same way.
- `uxtest` again, padded with `--pad-kb 600` to need 816K: it runs from a
  1MB RAM expansion.

After 200 frames the NES RAM of each ROM matches the reference 6502 byte for
byte. Page 1 is excluded, because NMI frames hold the PC. Each ROM passes as one
code bank and when forced into 2K banks (`--bank-kb 2`).

## Limits

These are reported in `report.txt` where detectable:

- NROM, MMC1, UxROM, MMC3, AxROM, Color Dreams, GxROM and NINA-03/06 only.
  No other mappers, battery saves, or DMC.
  GxROM maps 32 KiB PRG and 8 KiB CHR banks (PRG bits 4–5, CHR bits 0–1).
  NINA-03/06 maps 32 KiB PRG and 8 KiB CHR banks; writes to odd pages from
  `$41xx` through `$5Fxx` select PRG with bit 3 and CHR with bits 0–2.
  Mapper 66 and 79 implementations have not yet been validated with ROM
  gameplay. Bus conflicts are not emulated for GxROM.
  Mapper 71 is handled as UxROM. Fire Hawk's board, recognised by its writes to
  `$9000`, has one-screen mirroring there and switches banks at `$C000-$FFFF`.
  MMC1 supports PRG modes 0–3 up to 256K; MMC3 supports PRG modes 0–1.
  After a control write, code without a matching native entry needs the
  interpreter. CHR ROM supports 4K / 8K switching up to 128K; CHR RAM is one
  8K bank. The tracer follows the MMC1 five-write serial port.
  A 32K MMC1 game in 32K mode has all its PRG mapped at once and runs as in mode 3
  with bank 0 (Snake Rattle'n Roll, Adventures of Lolo).
  MMC1 one-screen mirroring is not emulated: the last two-screen mode stays,
  which looks the same while the game uses one page (Circus Caper).
- MMC3: the IRQ handler runs right after the NMI rather than at its line,
  and a split shows from the next frame on. IRQs masked by I are dropped for
  that frame. Colours changed by the handler apply to the whole frame.
- Up to 27 background CHR banks of 1K are in VRAM at a time. A frame that needs
  more shows some wrong tiles. A sprite uses the banks of the zone its first
  line is in, with at most 8 sets of banks per frame.
- UxROM: banked code is assumed to run with its own bank mapped (code that
  switches the bank under itself isn't followed). Bus conflicts are not
  emulated; games write the value the ROM holds anyway.
- CHR RAM tiles written during a frame show from the next frame on.
- No DMC channel. Its IRQ, which some games use as a timer for splits, comes only
  in games whose IRQ handler programs the DMC (Mig-29, Silent Service, Bee 52),
  and not on the MMC1 or MMC3. Others go without: Fire Hawk's cockpit, drawn below
  such a split, is missing. Noise and triangle share PSG channel C.
- Raster effects other than one sprite-0 split or MMC3 IRQ splits aren't
  emulated. Splits that the game times with a delay loop are not either (Stealth
  ATF's cockpit).
- `BIT` results used for both N and Z keep only Z. So does `PLP` of a status
  byte with both N and Z set.
- Computed jumps are found by pattern. Targets built some other way (arithmetic
  on the address, a pointer copied from RAM, a table index computed elsewhere)
  are missing from the lookup list and stop the game at run time. The report
  says `RTS dispatch with unknown targets` for the `RTS` case.
- Not supported:
  - Unrecognised routines that compute variable lengths for inline arguments.
- Multi-bank code: a call within a bank is a plain `CALL`/`RET`; a call into
  another bank keeps the caller's bank on a small bank stack. Each bank also
  gets copies of routines it calls in other banks, so those calls don't
  switch banks. Without a profile the copies are picked statically; `make
  profile` plays the game in openMSX (Start, then run right and jump),
  records which cross-bank calls are hot in `build/<game>/profile.txt`, and
  rebuilds with those routines copied first. Profiles of successive runs are
  merged.
- RAM: about 160K for a small game. Each extra 32K code bank needs 32K more. A1ST
  (256K) fits about 4 code banks, A1GT (512K) about 12. More runs from a RAM
  expansion (up to 4080K, in one memory mapper). The converter aims at 512K, or
  at `--ram-kb`. When the code doesn't fit, `by_use` puts it in order by an
  estimate of how often each instruction runs: from the vectors down (an NMI
  handler counts 10 times the reset), 0.8 for a backward branch, one half for
  another, shared out over a jump table or unknown banks. Short loops that only
  wait come first. `by_worth` keeps 7 parts of that order and 3 of `by_certainty`,
  what the vectors reach through known banks, routine by routine. The end of that list is left to the interpreter, and
  `fallbacks.txt` says how many instructions that is. `back_in` adds the places
  where the interpreter can go back to translated code to the lookup table. A
  game with room for fewer than two code banks gets the next larger size.
- R800 speed hasn't been profiled on real hardware yet. If a game's NMI runs past a
  frame, that frame is skipped.
