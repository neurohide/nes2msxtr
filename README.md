# nes2msxtr

**nes2msxtr** statically recompiles NES games into **MSX turboR** cartridges
that draw on a **V9990 (GFX9000)** and play through the PSG. The 6502 code is
traced and translated to Z80/R800 code ahead of time. A small runtime then
emulates the NES picture, sound and mapper on the MSX hardware.

> **Disclaimer**
>
> This project is a non-profit, fan-made unofficial port and is NOT
> affiliated with, authorized, maintained, sponsored, or endorsed by
> Nintendo Co., Ltd., Konami Group Corporation, Arc System Works Co., Ltd.,
> or any of their affiliates or subsidiaries.
>
> All registered trademarks, logos, game titles, characters, and related
> assets are the sole property of their respective owners (Super Mario Bros.:
> Nintendo; Contra: Konami; Double Dragon: Arc System Works). No copyright
> infringement is intended. This project is provided "as-is" for
> educational, preservation, and entertainment purposes only, and does not
> include or distribute copyrighted game ROMs or proprietary assets.
>
> Only use it on game images you own and have the right to convert.

## Quick start

Choose either route to convert and play a NES ROM on MSX turboR with a GFX9000
(V9990), using openMSX or real hardware. Both routes use the same project,
dependencies, and ROM folder.

Install dependencies once: `make deps`, or `tools\deps.cmd` on Windows. See
[Installing dependencies](#installing-dependencies).

### Command line (power users)

1. Copy your ROM into `sourcerom/`, for example `sourcerom/mygame.nes`.
2. Build it:
   ```sh
   make ROM=mygame
   ```
   This writes `build/mygame/mygame.rom` and `build/mygame/report.txt`. The
   report lists the mapper, RAM needed, code banks and translation warnings.
3. Play it in openMSX:
   ```sh
   make run ROM=mygame
   ```

`ROM` can be a name in `sourcerom/` (with or without `.nes`) or any path.
Some jump targets are found only while the game runs. If the game stops on one
(red backdrop), `make run` adds it to
`entries/entries.<ROM-SHA1>.txt`; rebuild and play again. `make discover`
finds targets automatically by playing the game headless (see
[`entries/README.md`](entries/README.md)).

Each discovery round starts the game again and tests attract mode and scripted
play. A new target triggers another build and round. A clean round ends the
search even if later stages remain unvisited. For more coverage, try the
second play script with `DISCOVER_PLAY=2` or use `DISCOVER_POKES` to run
additional scenarios with known game-specific RAM settings. See
[`tools/discover.py`](tools/discover.py) for the format.

### Desktop app

1. Launch the app with `dotnet run --project app/Nes2MsxTr.App`, or use an
   [installer](app/README.md).
2. In **SETTINGS**, select the project folder and check that dependencies are
   installed. Put your ROM in the configured ROMs folder (default:
   `sourcerom/`).
3. Select the ROM and click **Convert**. When conversion finishes, click its
   **Play** button to run it in openMSX with the GFX9000.

To play on real MSX turboR hardware, copy the generated cartridge from
`published/` to the machine and run it with a GFX9000 attached.

A jump to an address the tracer never saw is handled by a small 6502
interpreter (`runtime/interp.asm`, one extra code bank). It runs the original
bytes until execution reaches translated code again. This is slow, so the path
still benefits from an entry target; `make discover` builds with `--no-interp`
to make unknown jumps visible as stops. `--no-interp` saves one 32K bank of
mapper RAM.

The interpreter also handles the unofficial masked stores AHX, SHX, SHY
and TAS, plus XAA and LXA using the `$EE` model. These instructions can
vary on real hardware. A fallback in the report confirms coverage of the
entry opcode only. The 12 JAM opcodes still stop execution.

### Resolve banked calls before play

When a call's PRG bank is unknown, the converter checks nearby calls
into the same slot for a bank hint. It follows branches and nested calls
for up to 256 instructions, including loops with a shared return.
It skips the candidate if another switchable bank also looks plausible.
The native lookup still uses the active bank at runtime. This analysis
can find code in scenes that scripted play never visits.

### Runtime JIT

The JIT is on by default. Clear **Runtime JIT** in the app or pass `--no-jit`
to the converter for the plain interpreter; `make jit ROM=mygame` builds a
separate copy in `build/mygame/jit/`. The cache uses 4 KiB inside the
interpreter bank. It adds no mapper segments and starts empty on boot.

On the first visit to a ROM address the interpreter records the address
and bank tags. A repeat visit to the same cache slot with matching tags
compiles a block into a 20-byte Z80 code area. Up to eight short operations
fit. Supported forms include immediate loads, zero-page loads and stores
for A, X and Y, register transfers and X/Y increments and decrements.
The first unsupported instruction resumes in the interpreter. The cache
checks the NES address and PRG bank registers, skips RAM, interrupt
handlers and slot boundaries, and holds 128 blocks. Compilation and cache
lookups cost time. Speed depends on how often a block runs.

### Learn native jump targets during play

Run `make learn ROM=mygame DISCOVER_SECS=90` with openMSX installed.
The interpreter keeps the game running while openMSX counts failed native
lookups by PRG bank and NES address. The host compiler tries up to 32 of
the most frequent eligible targets and reruns the same scenarios. This is
profile-guided recompilation. The MSX runs the new Z80 code on the next boot.

The trial must preserve existing native targets, add no build warnings,
and finish each run without a detected crash, an increase in misses, or
another miss at a promoted target. Each scenario must execute the promoted
native code in the original PRG bank wherever it previously missed.
Trial breakpoints also cover cloned routines. If a group fails validation,
the learner retries the most frequent eligible target alone with the same
checks. On success the tool appends the targets
to the ROM's SHA1 entry file and rebuilds. Compare `misses.txt` and
`trial-misses.txt` in each `.learn<N>/` build subfolder. Each data row
contains the decimal bank, address and hit count.

For indirect JMPs and dynamic banked calls and jumps, `jumps.<ROM-SHA1>.csv` in the build folder groups each
source bank and address with its observed destinations and hit counts.
Banks and addresses use hexadecimal, with `-1` for the fixed window.
Counts accumulate across completed baseline runs. These are observed
target sets, which may omit unvisited cases. The learner prioritizes
observed transfer targets over internal interpreter loops. Use
`make learn ROM=mygame JIT=1` to try the cache during learning.

To retry only calls whose PRG bank the tracer could not determine, use
`make learn ROM=mygame LEARN_UNRESOLVED=1`. This limits candidates to
destinations of those warnings, using the bank observed in openMSX.
The trial must also clear at least one warning before it can save entries.

Use `DISCOVER_PLAY` and `DISCOVER_POKES` as for discovery. A smaller miss
count does not verify game progress. Check gameplay, especially if timing
changes. Unvisited scenes, RAM code and corrupt return addresses still
need separate investigation.

### Screenshots

| Banana Dash Demo | Bubble Bobble |
|---|---|
| ![Banana Dash Demo running on MSX turboR](docs/screenshots/bananadashdemo.png) | ![Bubble Bobble running on MSX turboR](docs/screenshots/bubblebobble.png) |

| Contra | Double Dragon II |
|---|---|
| ![Contra running on MSX turboR](docs/screenshots/contra.png) | ![Double Dragon II running on MSX turboR](docs/screenshots/doubledragonii.png) |

| Super Mario Bros. |
|---|
| ![Super Mario Bros. running on MSX turboR](docs/screenshots/supermariobros.png) |

*Screenshots show tested builds running in openMSX on a Panasonic FS-A1GT
(R800) with a GFX9000.*

### Tested and supported ROMs

Hashes below are SHA-1 checksums of the complete `.nes` ROM images. Each
tested image has matching jump-target entries in [`entries/`](entries/).

**Double Dragon II – The Revenge (USA, Rev 1)** uses mapper 4 (MMC3).
With the [20 recorded jump targets](entries/entries.457bf2438e11aa86947e5911c24f7075a9eceaeb.txt),
it converts without warnings. Two 100-second discovery runs in openMSX
found no unknown jump targets. Full gameplay remains unverified.

| Game | SHA-1 (whole ROM) |
|---|---|
| Banana Dash Demo | `581be5540c4765a6275f44c8d791eedd26563f9e` |
| Bubble Bobble | `b220cb06a7e23c55a982fd75b32554d0bf511b7b` |
| Castlevania | `4e3ef47de86a941c37359bb3acfa5542a0fa7876` |
| Contra | `c9ea66bb7cb30ad5343f1721b1d4d3219859319b` |
| Donkey Kong Jr. | `25351a86888fb964f0ba57294e6ce64fa63b227c` |
| Double Dragon II – The Revenge (USA, Rev 1) | `457bf2438e11aa86947e5911c24f7075a9eceaeb` |
| DuckTales | `e2004d265e44e851f3c6053314af62a05fc4a595` |
| Excitebike | `8e807f8aa465891affc51939687009b36943aade` |
| Felix the Cat | `37fa1b70e63eca4f81681ffa7538e381d41020e4` |
| Guardian Legend | `9b763c36f0fcfb983083ca7b2fad4550dacd8dcb` |
| Gun.Smoke | `57daceeb93cb53c27661a02d8f8e8345b708b632` |
| Jackal | `c0067eb00e9f1f82561e9a96a5c2b7e22cee806c` |
| Kung Fu | `b36ece8fc8330c36716a7eb19874c31fc5f14287` |
| Maniac Mansion | `a421c563742f5f33bcf922b065ad5ed3d969977a` |
| Mega Man 2 | `54d53b46b961ba8b80ef57309bb0d78995d740a2` |
| Ninja Gaiden III | `6958358c4a554bdc6d4f8571f83829989d0bb018` |
| Pro Wrestling | `ac1a0ec1ae03355aa871657f309878bdb010b097` |
| Rampage | `f4bcdb31b2280469b4761067d4a30c0ddbb031f0` |
| Super Contra | `92fbbb836cc34ce16b80641b78d3a1254561cc48` |
| Super Mario Bros. 2 | `0dde824764daba70217e6167d01f202fb1666cb0` |
| Super Mario Bros. 3 | `a25d2dcbf6ec3634a84318bfe2cfe28d5331d815` |
| Toki | `8b37754e3a6cb732269fc8fb7151ec9b16153f4c` |
| Wacky Races | `b784f3f000574172ea78ed0ca5bcf18490cd7e3b` |
| Zombie Nation | `ea63840b39029b57e249be2a83624d0b9dc94ea7` |

### Not distributed or not yet verified

- **Not distributed:** Bubble Bobble, Contra, Double Dragon II, and Super
  Mario Bros. appear in screenshots, but their ROM images are not included.
- **Unverified:** Games and ROM revisions not listed as supported above.
- **Unsupported:** Games that require unsupported mappers or mapper modes.

## Supported NES mappers

nes2msxtr supports seven NES mapper IDs. Check the mapper and memory sizes
in `report.txt` after translation. PRG holds program code and data. CHR holds
the graphics patterns used for backgrounds and sprites.

| Mapper | Name | PRG | CHR | Notes |
|---|---|---|---|---|
| 0 | NROM | 16K / 32K | 8K ROM or RAM | Sprite-0 split screens |
| 1 | MMC1 | 16K banks at `$8000`, last one fixed (PRG mode 3), up to 256K | 8K RAM or up to 128K switched ROM | PRG RAM at `$6000` (up to 32K) |
| 2 | UxROM | 16K banks, the last one fixed | 8K RAM | |
| 3 | CNROM | 16K / 32K fixed | 8K ROM banks, up to 256K | Low bits select CHR |
| 4 | MMC3 | 8K banks at `$8000` / `$A000`, last 16K fixed (PRG mode 0) | 1K / 2K ROM banks, or 8K RAM | Scanline IRQ splits, `$A000` mirroring |
| 7 | AxROM | 32K banks, up to 256K | 8K RAM | Bit 4 selects the single-screen nametable |
| 11 | Color Dreams | 32K banks, up to 128K | 8K ROM banks, up to 128K | Low bits select PRG, high nibble selects CHR |

### Compatibility and limits

- **AxROM and Color Dreams** start in PRG bank 0. A bank switch replaces
  the entire `$8000–$FFFF` window. Leave the interpreter enabled so it can
  handle jumps the tracer could not predict.
- **CNROM, AxROM and Color Dreams** assume the game avoids bus conflicts.
- **Legacy headers** marked `DiskDude!` or `DisNi0330` overwrite the upper
  mapper bits. The translator estimates the mapper from byte 6 and adds a
  warning to `report.txt`.

Other mapper IDs, MMC1 PRG modes 0–2, SUROM, MMC3 PRG mode 1, battery saves
and DMC audio remain unsupported. See [technical details](docs/TECHNICAL.md).

### Mapper test results

<!-- batch-results:start -->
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

#### Successful conversions by folder

Run `python3 tools/batch_check.py` to refresh these tables from your own `sourcerom/` folder. The command writes detailed results to `sourcerom/batch-summary.md` and CSV files alongside it. Temporary cartridges are discarded.

<details><summary>Top level (47 built)</summary>

| ROM file | Mapper | Warnings | Fallback diagnostics |
|---|---:|---:|---:|
| `bananadashdemo.nes` | 2 | 4 | 6 |
| `BattleCity (Japan) (En).nes` | 0 | 1 | 6 |
| `Bubble Bobble (USA).nes` | 1 | 7 | 15 |
| `Castlevania (USA) (Rev 1).nes` | 2 | 0 | 9 |
| `Circus Charlie (Japan) (En).nes` | 0 | 0 | 0 |
| `contra.nes` | 2 | 0 | 0 |
| `Dig Dug (Japan) (En).nes` | 0 | 2 | 7 |
| `Donkey Kong (World) (Rev 1).nes` | 0 | 0 | 0 |
| `Donkey Kong Jr. (World) (Rev 1).nes` | 0 | 1 | 1 |
| `Double Dragon II - The Revenge (USA) (Rev 1).nes` | 4 | 0 | 6 |
| `doubledragonii.nes` | 4 | 0 | 6 |
| `DuckTales (USA).nes` | 2 | 0 | 14 |
| `Excitebike (Japan, USA) (En).nes` | 0 | 0 | 2 |
| `Felix the Cat (USA) (Hudson).nes` | 4 | 0 | 12 |
| `Guardian Legend, The (USA).nes` | 2 | 4 | 72 |
| `Gun.Smoke (USA).nes` | 2 | 1 | 2 |
| `gunsmoke.nes` | 2 | 1 | 2 |
| `Ice Climber (Japan) (En).nes` | 0 | 7 | 0 |
| `Ivan 'Ironman' Stewart's Super Off Road (USA).nes` | 7 | 0 | 0 |
| `Jackal (USA).nes` | 2 | 0 | 0 |
| `Kero Kero Keroppi no Daibouken (Japan).nes` | 3 | 0 | 100 |
| `Kung Fu (Japan, USA) (En).nes` | 0 | 0 | 0 |
| `Legend of Kage, The (USA).nes` | 3 | 3 | 2 |
| `Lemmings (USA).nes` | 1 | 1 | 83 |
| `Maniac Mansion (USA).nes` | 1 | 5 | 2 |
| `Mappy (Japan) (En).nes` | 0 | 0 | 5 |
| `Mario Bros. (Europe) (PAL-MC-0, Classic Series).nes` | 0 | 0 | 0 |
| `Mega Man 2 (USA).nes` | 1 | 1 | 311 |
| `Mickey Mouse III - Yume Fuusen (Japan).nes` | 4 | 7 | 21 |
| `Ms. Pac-Man (USA) (Tengen) (Unl).nes` | 0 | 0 | 0 |
| `Ninja Gaiden III - The Ancient Ship of Doom (USA).nes` | 4 | 1 | 29 |
| `nova.nes` | 1 | 10 | 25 |
| `Pinball (Japan, USA) (En).nes` | 0 | 1 | 3 |
| `Popeye (World) (Rev 1).nes` | 0 | 0 | 0 |
| `Pro Wrestling (USA).nes` | 2 | 0 | 2 |
| `Rampage (USA).nes` | 4 | 1 | 19 |
| `Road Fighter (Japan) (En).nes` | 0 | 0 | 0 |
| `Super Contra (Japan).nes` | 4 | 2 | 8 |
| `Super Mario Bros. (World).nes` | 0 | 0 | 0 |
| `Super Mario Bros. 2 (USA) (Rev 1).nes` | 4 | 7 | 2 |
| `Super Mario Bros. 3 (USA) (Rev 1).nes` | 4 | 10 | 66 |
| `supermariobros.nes` | 0 | 0 | 0 |
| `supermariobrosita.nes` | 0 | 0 | 0 |
| `Toki (USA).nes` | 4 | 1 | 11 |
| `Wacky Races (USA).nes` | 4 | 2 | 20 |
| `Yie Ar Kung-Fu (Japan) (En) (Rev 1.4).nes` | 0 | 2 | 0 |
| `Zombie Nation (USA).nes` | 4 | 2 | 63 |

</details>

<details><summary>Europe (183 built)</summary>

| ROM file | Mapper | Warnings | Fallback diagnostics |
|---|---:|---:|---:|
| `3-in-1 (E) [!].nes` | 4 | 13 | 70 |
| `Action in New York (E).nes` | 1 | 0 | 0 |
| `Adventure Island Classic (E) [!].nes` | 3 | 0 | 24 |
| `Adventures in the Magic Kingdom (E) [!].nes` | 1 | 0 | 6 |
| `Adventures of Bayou Billy, The (E).nes` | 1 | 10 | 2 |
| `Adventures of Rad Gravity, The (E).nes` | 1 | 0 | 2 |
| `Airwolf (E).nes` | 1 | 8 | 3 |
| `Aladdin (E) [!].nes` | 7 | 14 | 58 |
| `Asterix (E).nes` | 2 | 0 | 4 |
| `Aussie Rules Footy (E) [!].nes` | 1 | 1 | 0 |
| `BadDudes Vs DragonNinja (E) [!].nes` | 4 | 2 | 103 |
| `Balloon Fight (E).nes` | 0 | 0 | 0 |
| `Batman (E).nes` | 4 | 0 | 6 |
| `Battle of Olympus, The (E).nes` | 1 | 2 | 2 |
| `Battletoads (E).nes` | 7 | 11 | 61 |
| `Battletoads Double Dragon (E).nes` | 7 | 14 | 59 |
| `Beauty and the Beast (E) [!].nes` | 4 | 0 | 0 |
| `Bionic Commando (E).nes` | 1 | 0 | 6 |
| `Blades of Steel (E).nes` | 2 | 6 | 2 |
| `Blaster Master (E).nes` | 1 | 1 | 2 |
| `Blue Shadow (E).nes` | 4 | 4 | 16 |
| `Boulder Dash (E) [!].nes` | 1 | 0 | 24 |
| `Boy and His Blob - Trouble on Blobolonia, A (E).nes` | 1 | 2 | 14 |
| `Bram Stoker's Dracula (E).nes` | 4 | 0 | 3 |
| `Bubble Bobble (E).nes` | 1 | 8 | 21 |
| `Bucky O'Hare (E).nes` | 4 | 2 | 58 |
| `Bugs Bunny Birthday Blowout, The (E) [!].nes` | 4 | 0 | 10 |
| `California Games (E) [!].nes` | 2 | 0 | 2 |
| `Castelian (E).nes` | 2 | 2 | 4 |
| `Castlevania (E).nes` | 2 | 0 | 11 |
| `Castlevania 2 - Simon's Quest (E).nes` | 1 | 2 | 14 |
| `Caveman Ninja (E).nes` | 4 | 1 | 1 |
| `Chip 'n Dale Rescue Rangers (E).nes` | 1 | 0 | 6 |
| `Cobra Triangle (E).nes` | 7 | 3 | 4 |
| `Corvette ZR-1 Challenge (E) [!].nes` | 1 | 0 | 4 |
| `Crackout (E).nes` | 2 | 6 | 0 |
| `Darkwing Duck (E).nes` | 1 | 0 | 6 |
| `Defender of the Crown (E).nes` | 1 | 0 | 9 |
| `Devil World (E) [!].nes` | 0 | 10 | 0 |
| `Digger T. Rock - The Legend of the Lost City (E).nes` | 7 | 0 | 0 |
| `Double Dragon (E).nes` | 1 | 0 | 8 |
| `Double Dragon 3 - The Sacred Stones (E).nes` | 4 | 0 | 16 |
| `Dr Mario (E).nes` | 1 | 2 | 10 |
| `Dragon's Lair (E).nes` | 4 | 4 | 10 |
| `Drop Zone (E).nes` | 3 | 0 | 0 |
| `Duck Tales (E).nes` | 2 | 0 | 14 |
| `Dynablaster (E).nes` | 1 | 2 | 14 |
| `Elite (E).nes` | 1 | 0 | 0 |
| `Excitebike (E).nes` | 0 | 0 | 2 |
| `F-1 Sensation (E) [!].nes` | 4 | 7 | 87 |
| `Faxanadu (E).nes` | 1 | 0 | 8 |
| `Flintstones - The Rescue of Dino & Hoppy, The (E).nes` | 4 | 0 | 3 |
| `Four Players Tennis (E) [!].nes` | 1 | 10 | 15 |
| `Galaxy 5000 (E).nes` | 4 | 7 | 21 |
| `Gargoyle's Quest 2 - The Demon Darkness (E).nes` | 4 | 0 | 15 |
| `Gauntlet 2 (E).nes` | 4 | 0 | 13 |
| `Ghosts'n Goblins (E).nes` | 2 | 3 | 7 |
| `Goal! (E).nes` | 1 | 7 | 0 |
| `Goal! Two (E).nes` | 4 | 2 | 22 |
| `Godzilla - Monster of Monsters! (E).nes` | 1 | 0 | 40 |
| `Golf (E).nes` | 0 | 0 | 0 |
| `Goonies 2, The (E).nes` | 2 | 0 | 26 |
| `Gradius (E).nes` | 3 | 3 | 4 |
| `Gremlins 2 - The New Batch (E) [!].nes` | 4 | 0 | 2 |
| `Gun Smoke (E).nes` | 2 | 1 | 2 |
| `Hammerin' Harry (E) [!].nes` | 4 | 0 | 0 |
| `Hook (E).nes` | 1 | 2 | 4 |
| `Hudson's Adventure Island 2 (E).nes` | 4 | 3 | 31 |
| `Hunt for Red October, The (E) [!].nes` | 4 | 3 | 2 |
| `Ikari Warriors (E).nes` | 2 | 3 | 8 |
| `International Cricket (E) [!].nes` | 1 | 2 | 0 |
| `International Cricket (Prototype) (E).nes` | 1 | 2 | 0 |
| `Ironsword - Wizards & Warriors 2 (E) [!].nes` | 7 | 1 | 14 |
| `Isolated Warrior (E).nes` | 4 | 0 | 0 |
| `Jack Nicklaus' Greatest 18 Holes of Champ. Golf (E).nes` | 2 | 0 | 0 |
| `Jackie Chan's Action Kung Fu (E) [!].nes` | 4 | 0 | 1 |
| `James Bond Jr (E).nes` | 4 | 0 | 8 |
| `Jimmy Connor's Tennis (E).nes` | 2 | 0 | 1 |
| `Jungle Book, The (E) [!].nes` | 4 | 0 | 11 |
| `Kabuki - Quantum Fighter (E).nes` | 4 | 0 | 0 |
| `Kick Off (E).nes` | 2 | 1 | 3 |
| `Kickle Cubicle (E) [!].nes` | 4 | 4 | 33 |
| `Kirby's Adventure (E).nes` | 4 | 1 | 18 |
| `Konami Hyper Soccer (E).nes` | 2 | 0 | 6 |
| `Krusty's Fun House (E).nes` | 4 | 2 | 12 |
| `Legend of Prince Valiant, The (E).nes` | 1 | 0 | 1 |
| `Lifeforce (E) [!].nes` | 2 | 8 | 21 |
| `Lion King, The (E).nes` | 7 | 0 | 10 |
| `Little Nemo - The Dream Master (E).nes` | 4 | 1 | 21 |
| `Little Ninja Brothers (E).nes` | 4 | 8 | 45 |
| `Low G Man (E).nes` | 4 | 4 | 19 |
| `Lunar Pool (E).nes` | 0 | 4 | 17 |
| `M82 Game Selectable Working Product Display (E).nes` | 0 | 3 | 9 |
| `Mach Rider (E) [!].nes` | 0 | 2 | 3 |
| `Maniac Mansion (E).nes` | 1 | 3 | 4 |
| `Marble Madness (E).nes` | 7 | 1 | 34 |
| `Mario & Yoshi (E) [!].nes` | 1 | 0 | 0 |
| `McDonaldland (E) [!].nes` | 4 | 1 | 16 |
| `Mega Man (E) [!].nes` | 2 | 0 | 2 |
| `Mega Man 2 (E) [!].nes` | 1 | 1 | 313 |
| `Mega Man 4 (E).nes` | 4 | 0 | 13 |
| `Metal Gear (E) [!].nes` | 2 | 5 | 14 |
| `Metroid (E) [!].nes` | 1 | 3 | 16 |
| `Mission Impossible (E) [!].nes` | 4 | 1 | 1 |
| `Monster in My Pocket (E).nes` | 4 | 0 | 0 |
| `New Ghostbusters 2 (E) [!].nes` | 1 | 0 | 8 |
| `New Zealand Story (E).nes` | 4 | 6 | 23 |
| `Nintendo World Cup (E) (REV 3).nes` | 4 | 6 | 5 |
| `Nintendo World Cup (E).nes` | 4 | 5 | 6 |
| `Noah's Ark (E).nes` | 4 | 3 | 6 |
| `Over Horizon (E) [!].nes` | 4 | 0 | 6 |
| `Pac-Man (Namco) (E) [!].nes` | 0 | 0 | 0 |
| `Parasol Stars - The Story of Bubble Bobble 3 (E) [!].nes` | 1 | 0 | 0 |
| `Parodius (E).nes` | 4 | 1 | 50 |
| `Pinball (E) [!].nes` | 0 | 1 | 3 |
| `Pro Action Replay (E) [!].nes` | 0 | 7 | 0 |
| `Probotector (E).nes` | 2 | 0 | 0 |
| `Probotector 2 - Return of the Evil Forces (E).nes` | 4 | 3 | 6 |
| `Rackets & Rivals (E) [!].nes` | 4 | 8 | 38 |
| `Rad Racer (E).nes` | 1 | 1 | 2 |
| `Rainbow Islands - The Story of Bubble Bobble 2 (E) [!].nes` | 1 | 3 | 24 |
| `RC Pro-Am (E) (PRG 0).nes` | 7 | 9 | 0 |
| `RC Pro-Am (E) (PRG 1).nes` | 1 | 10 | 0 |
| `Rescue - The Embassy Mission (E) [!].nes` | 1 | 1 | 30 |
| `Road Fighter (E) [!].nes` | 0 | 0 | 0 |
| `Robocop (E) [!].nes` | 4 | 2 | 25 |
| `Rod Land (E) [!].nes` | 2 | 8 | 24 |
| `Rush'n Attack (E).nes` | 2 | 0 | 8 |
| `Rygar (E) [!].nes` | 2 | 0 | 0 |
| `Shadow Warriors (E).nes` | 1 | 0 | 0 |
| `Shadow Warriors 2 (E) [!].nes` | 4 | 0 | 2 |
| `Shadowgate (E) [!].nes` | 4 | 0 | 0 |
| `Shatterhand (E) [!].nes` | 4 | 10 | 66 |
| `Silent Service (E).nes` | 2 | 2 | 14 |
| `Simpsons - Bart Vs the Space Mutants, The (E) [!].nes` | 1 | 2 | 2 |
| `Skate or Die! (E) [!].nes` | 2 | 1 | 2 |
| `Slalom (E).nes` | 0 | 0 | 0 |
| `Smash TV (E) [!].nes` | 4 | 13 | 8 |
| `Smurfs, The (E) [!].nes` | 2 | 0 | 0 |
| `Snake Rattle'n Roll (E).nes` | 1 | 3 | 8 |
| `Snake's Revenge (E) [!].nes` | 1 | 8 | 22 |
| `Soccer (E) [!].nes` | 0 | 0 | 0 |
| `Solar Jetman - Hunt for the Golden Warpship (E).nes` | 7 | 2 | 10 |
| `Solomon's Key (E) [!].nes` | 3 | 1 | 0 |
| `Solstice (E) [!].nes` | 7 | 7 | 59 |
| `Spy Vs Spy (E) [!].nes` | 0 | 0 | 0 |
| `Star Wars (E).nes` | 4 | 1 | 0 |
| `Stealth ATF (E).nes` | 1 | 4 | 4 |
| `Street Gangs (E).nes` | 4 | 3 | 49 |
| `Super Mario Bros (E) [a1].nes` | 0 | 0 | 0 |
| `Super Mario Bros (E).nes` | 0 | 0 | 0 |
| `Super Mario Bros 2 (E) [!].nes` | 4 | 7 | 2 |
| `Super Mario Bros 3 (E).nes` | 4 | 13 | 67 |
| `Super Off-Road (E) [!].nes` | 7 | 0 | 3 |
| `Super Spike V'Ball (E) [!].nes` | 4 | 0 | 10 |
| `Super Turrican (E).nes` | 4 | 3 | 10 |
| `Sword Master (E) [!].nes` | 4 | 4 | 25 |
| `Swords and Serpents (E) [!].nes` | 2 | 0 | 9 |
| `TaleSpin (E) [!].nes` | 1 | 0 | 11 |
| `Tecmo World Wrestling (E).nes` | 1 | 6 | 20 |
| `Teenage Mutant Hero Turtles (E).nes` | 1 | 5 | 12 |
| `Teenage Mutant Hero Turtles 2 (E) [!].nes` | 4 | 3 | 50 |
| `Tennis (E) [!].nes` | 0 | 0 | 0 |
| `Terminator 2 - Judgement Day (E) [!].nes` | 4 | 0 | 13 |
| `Tetris 2 (E).nes` | 4 | 6 | 28 |
| `Tiger-Heli (E) [!].nes` | 3 | 3 | 8 |
| `Time Lord (E).nes` | 7 | 17 | 11 |
| `Top Gun (E) [!].nes` | 2 | 0 | 0 |
| `Top Gun - The Second Mission (E).nes` | 4 | 0 | 0 |
| `Totally Rad (E) [!].nes` | 4 | 0 | 0 |
| `Track & Field 2 (E).nes` | 1 | 10 | 23 |
| `Track & Field in Barcelona (E).nes` | 3 | 0 | 0 |
| `Trojan (E).nes` | 2 | 0 | 12 |
| `Trolls in Crazyland (E).nes` | 4 | 3 | 42 |
| `Turbo Racing (E).nes` | 1 | 9 | 15 |
| `Ufouria (E).nes` | 4 | 13 | 54 |
| `Wizards & Warriors (E).nes` | 7 | 3 | 6 |
| `Wrath of the Black Manta (E) [!].nes` | 1 | 3 | 10 |
| `Wrestlemania Challenge (E) [!].nes` | 2 | 0 | 5 |
| `WWF Steel Cage Challenge (E).nes` | 4 | 4 | 2 |
| `Xevious (E).nes` | 0 | 2 | 7 |
| `Zelda 2 - The Adventure of Link (E) (PRG 0).nes` | 1 | 2 | 5 |
| `Zelda 2 - The Adventure of Link (E) (PRG 2).nes` | 1 | 3 | 5 |

</details>

<details><summary>USA (779 built)</summary>

| ROM file | Mapper | Warnings | Fallback diagnostics |
|---|---:|---:|---:|
| `10-Yard Fight (U).nes` | 0 | 1 | 18 |
| `1943 (U).nes` | 2 | 1 | 69 |
| `3-D Battles of World Runner, The (U).nes` | 2 | 1 | 0 |
| `720 (U).nes` | 1 | 2 | 26 |
| `8 Eyes (U).nes` | 4 | 0 | 2 |
| `Abadox (U).nes` | 1 | 0 | 3 |
| `AD&D Dragon Strike (U) [a1].nes` | 4 | 3 | 12 |
| `AD&D Dragon Strike (U).nes` | 4 | 3 | 12 |
| `AD&D Heroes of the Lance (U).nes` | 1 | 8 | 41 |
| `AD&D Hillsfar (U) [!].nes` | 1 | 4 | 19 |
| `AD&D Pool of Radiance (U).nes` | 4 | 0 | 0 |
| `Addams Family - Pugsley's Scavenger Hunt, The (U).nes` | 1 | 1 | 6 |
| `Addams Family, The (U).nes` | 1 | 0 | 2 |
| `Adventures in the Magic Kingdom (U).nes` | 1 | 1 | 6 |
| `Adventures of Bayou Billy, The (U).nes` | 1 | 10 | 2 |
| `Adventures of Captain Comic, The (U).nes` | 11 | 0 | 26 |
| `Adventures of Dino Riki (U).nes` | 3 | 0 | 121 |
| `Adventures of Lolo (U) [!].nes` | 1 | 5 | 14 |
| `Adventures of Lolo 2 (U).nes` | 4 | 4 | 21 |
| `Adventures of Lolo 3 (U).nes` | 1 | 6 | 8 |
| `Adventures of Rad Gravity, The (U).nes` | 1 | 0 | 2 |
| `Adventures of Rocky and Bullwinkle and Friends, The (U).nes` | 4 | 0 | 7 |
| `Adventures of Tom Sawyer (U).nes` | 1 | 0 | 9 |
| `Air Fortress (U).nes` | 1 | 3 | 4 |
| `Airwolf (U).nes` | 1 | 8 | 3 |
| `Al Unser Jr Turbo Racing (U) [a1].nes` | 1 | 5 | 15 |
| `Al Unser Jr Turbo Racing (U) [a2].nes` | 1 | 5 | 15 |
| `Al Unser Jr Turbo Racing (U).nes` | 1 | 5 | 15 |
| `Alfred Chicken (U).nes` | 2 | 3 | 30 |
| `Alien 3 (U).nes` | 4 | 1 | 4 |
| `Alien Syndrome (U).nes` | 4 | 1 | 13 |
| `All-Pro Basketball (U).nes` | 1 | 0 | 1 |
| `Alpha Mission (U).nes` | 3 | 0 | 3 |
| `Amagon (U) [a1].nes` | 2 | 1 | 1 |
| `Amagon (U) [a2].nes` | 2 | 1 | 1 |
| `Amagon (U).nes` | 2 | 1 | 1 |
| `American Gladiators (U).nes` | 1 | 0 | 15 |
| `Anticipation (U).nes` | 1 | 1 | 0 |
| `Arch Rivals (U).nes` | 7 | 3 | 4 |
| `Archon (U).nes` | 2 | 0 | 10 |
| `Arkanoid (U).nes` | 3 | 1 | 0 |
| `Arkista's Ring (U) [!].nes` | 3 | 1 | 2 |
| `Astyanax (U) (Prototype).nes` | 4 | 0 | 0 |
| `Astyanax (U).nes` | 4 | 0 | 0 |
| `Athena (U) [a1].nes` | 2 | 1 | 15 |
| `Athena (U).nes` | 2 | 1 | 15 |
| `Athletic World (U).nes` | 3 | 0 | 1 |
| `Attack of the Killer Tomatoes (U).nes` | 1 | 0 | 0 |
| `Baby Boomer (U).nes` | 11 | 1 | 4 |
| `Back to the Future (U).nes` | 3 | 0 | 0 |
| `Back to the Future 2 & 3 (U).nes` | 1 | 2 | 27 |
| `Bad Dudes (U).nes` | 4 | 2 | 103 |
| `Bad News Baseball (U).nes` | 1 | 8 | 17 |
| `Bad Street Brawler (U).nes` | 1 | 1 | 10 |
| `Bandai Golf - Challenge Pebble Beach (U).nes` | 3 | 3 | 23 |
| `Barbie (U) (Rev 3).nes` | 1 | 2 | 0 |
| `Barbie (U) (Rev X).nes` | 1 | 2 | 0 |
| `Bard's Tale - Tales of the Unknown, The (U) [!].nes` | 1 | 4 | 4 |
| `Barker Bill's Trick Shooting (U).nes` | 1 | 4 | 0 |
| `Base Wars (U) [a1].nes` | 4 | 0 | 8 |
| `Base Wars (U).nes` | 4 | 0 | 8 |
| `Baseball Simulator 1.000 (U).nes` | 1 | 18 | 60 |
| `Baseball Stars (U).nes` | 1 | 14 | 35 |
| `Baseball Stars 2 (U).nes` | 4 | 0 | 32 |
| `Bases Loaded (U).nes` | 1 | 17 | 56 |
| `Bases Loaded 2 (U).nes` | 1 | 0 | 3 |
| `Bases Loaded 3 (U).nes` | 4 | 3 | 41 |
| `Bases Loaded 4 (U).nes` | 4 | 6 | 54 |
| `Batman (U) (Prototype).nes` | 4 | 0 | 4 |
| `Batman (U).nes` | 4 | 0 | 4 |
| `Batman Returns (U).nes` | 4 | 7 | 50 |
| `Battle Chess (U).nes` | 1 | 2 | 24 |
| `Battle of Olympus, The (U).nes` | 1 | 3 | 2 |
| `Battle Tank (U).nes` | 3 | 0 | 10 |
| `Battleship (U).nes` | 3 | 1 | 3 |
| `Battletoads (U).nes` | 7 | 10 | 53 |
| `Battletoads Double Dragon (U).nes` | 7 | 7 | 65 |
| `Beetlejuice (U) [!].nes` | 7 | 3 | 2 |
| `Best of the Best Championship Karate (U).nes` | 2 | 0 | 5 |
| `Bible Adventures (U) (V1.2).nes` | 11 | 2 | 6 |
| `Bible Adventures (U) (V1.3).nes` | 11 | 2 | 3 |
| `Bible Buffet (U) (Ver 6.0).nes` | 11 | 0 | 39 |
| `Big Bird's Hide and Speak (U).nes` | 1 | 2 | 30 |
| `Bigfoot (U).nes` | 1 | 0 | 0 |
| `Bill & Ted's Excellent Video Game Adventure (U).nes` | 1 | 0 | 0 |
| `Bill Elliott's NASCAR Challenge (U).nes` | 4 | 2 | 5 |
| `Bionic Commando (U).nes` | 1 | 0 | 6 |
| `Black Bass USA, The (U).nes` | 2 | 2 | 12 |
| `Blades of Steel (U).nes` | 2 | 3 | 2 |
| `Blaster Master (U) (Prototype).nes` | 1 | 0 | 1 |
| `Blaster Master (U).nes` | 1 | 1 | 1 |
| `Blue Marlin, The (U).nes` | 4 | 4 | 25 |
| `Blues Brothers, The (U).nes` | 2 | 0 | 0 |
| `Bo Jackson Baseball (U).nes` | 4 | 16 | 84 |
| `Bomberman (U).nes` | 0 | 0 | 1 |
| `Bomberman 2 (U).nes` | 1 | 5 | 14 |
| `Bonk's Adventure (U).nes` | 4 | 2 | 22 |
| `Boulder Dash (U).nes` | 1 | 0 | 13 |
| `Boy and His Blob - Trouble on Blobolonia, A (U).nes` | 1 | 2 | 14 |
| `Bram Stoker's Dracula (U).nes` | 4 | 0 | 7 |
| `Break Time (U).nes` | 1 | 1 | 6 |
| `Breakthru (U).nes` | 1 | 0 | 87 |
| `Bubble Bobble (U).nes` | 1 | 7 | 12 |
| `Bubble Bobble Part 2 (U).nes` | 4 | 0 | 6 |
| `Bucky O'Hare (U) [!].nes` | 4 | 2 | 44 |
| `Bugs Bunny Birthday Bash (Prototype) (U).nes` | 4 | 0 | 8 |
| `Bugs Bunny Birthday Blowout, The (U).nes` | 4 | 0 | 10 |
| `Bugs Bunny Crazy Castle, The (U).nes` | 1 | 0 | 24 |
| `Bugs Bunny Fun House (Prototype) (U).nes` | 1 | 0 | 30 |
| `Bump'n'Jump (U).nes` | 3 | 0 | 12 |
| `Burai Fighter (U).nes` | 4 | 7 | 4 |
| `Burger Time (U) [!].nes` | 0 | 0 | 0 |
| `Cabal (U) [a1].nes` | 7 | 18 | 0 |
| `Cabal (U).nes` | 7 | 18 | 0 |
| `Caesar's Palace (U).nes` | 7 | 14 | 11 |
| `California Games (U) [a1].nes` | 2 | 4 | 6 |
| `California Games (U).nes` | 2 | 4 | 6 |
| `Captain America and the Avengers (U).nes` | 4 | 12 | 356 |
| `Captain Planet and the Planeteers (U).nes` | 4 | 0 | 15 |
| `Captain SkyHawk (U).nes` | 7 | 5 | 62 |
| `Casino Kid (U).nes` | 2 | 33 | 50 |
| `Casino Kid 2 (U).nes` | 2 | 28 | 64 |
| `Castelian (U).nes` | 2 | 2 | 4 |
| `Castle of Dragon (U).nes` | 2 | 1 | 21 |
| `Castlequest (U).nes` | 3 | 17 | 77 |
| `Castlevania (U) (PRG 0).nes` | 2 | 0 | 11 |
| `Castlevania (U) (PRG 1).nes` | 2 | 0 | 9 |
| `Castlevania 2 - Simon's Quest (U).nes` | 1 | 2 | 14 |
| `Caveman Games (U).nes` | 1 | 3 | 13 |
| `Challenge of the Dragon (U).nes` | 11 | 0 | 4 |
| `Championship Bowling (U) [!].nes` | 3 | 1 | 15 |
| `Championship Pool (U).nes` | 2 | 7 | 11 |
| `Chessmaster, The (U).nes` | 1 | 5 | 22 |
| `Chiller (U) [!].nes` | 11 | 2 | 0 |
| `Chip 'n Dale Rescue Rangers (U) [!].nes` | 1 | 0 | 6 |
| `Chip 'n Dale Rescue Rangers 2 (U).nes` | 1 | 5 | 24 |
| `Chubby Cherub (U).nes` | 0 | 0 | 45 |
| `Circus Caper (U).nes` | 1 | 19 | 12 |
| `Circus Charlie.nes` | 0 | 0 | 0 |
| `CIRCUS.NES` | 0 | 0 | 0 |
| `City Connection (U).nes` | 3 | 1 | 0 |
| `Clash At Demonhead (U) [a1].nes` | 1 | 1 | 10 |
| `Clash At Demonhead (U).nes` | 1 | 1 | 10 |
| `Classic Concentration (U).nes` | 7 | 19 | 32 |
| `Cliffhanger (U).nes` | 4 | 1 | 6 |
| `Cobra Command (U).nes` | 1 | 1 | 28 |
| `Cobra Triangle (U).nes` | 7 | 3 | 4 |
| `Code Name Viper (U).nes` | 4 | 0 | 0 |
| `Color A Dinosaur (U).nes` | 2 | 0 | 3 |
| `Commando (U).nes` | 2 | 1 | 4 |
| `Conan (U).nes` | 2 | 1 | 13 |
| `Conflict (U) [!].nes` | 1 | 4 | 25 |
| `Conquest of the Crystal Palace (U).nes` | 4 | 7 | 37 |
| `Contra (U).nes` | 2 | 0 | 0 |
| `Contra Force (U).nes` | 4 | 6 | 39 |
| `Cool World (U).nes` | 1 | 0 | 0 |
| `Cowboy Kid (U).nes` | 4 | 4 | 55 |
| `Crash'n The Boys Street Challenge (U).nes` | 4 | 3 | 18 |
| `Crystal Mines (U).nes` | 11 | 0 | 39 |
| `Crystalis (Prototype) (U) [a1].nes` | 4 | 1 | 79 |
| `Crystalis (Prototype) (U).nes` | 4 | 1 | 79 |
| `Crystalis (U) [a1].nes` | 4 | 1 | 73 |
| `Crystalis (U) [a2].nes` | 4 | 2 | 73 |
| `Crystalis (U).nes` | 4 | 1 | 73 |
| `Cyberball (U).nes` | 4 | 2 | 43 |
| `Cybernoid - The Fighting Machine (U).nes` | 3 | 2 | 0 |
| `Dance Aerobics (U).nes` | 1 | 0 | 2 |
| `Danny Sullivan's Indy Heat (U).nes` | 7 | 0 | 4 |
| `Darkman (U).nes` | 1 | 2 | 0 |
| `Darkwing Duck (U) (Prototype).nes` | 1 | 0 | 6 |
| `Darkwing Duck (U).nes` | 1 | 0 | 6 |
| `Dash Galaxy in the Alien Asylum (U).nes` | 3 | 0 | 0 |
| `Day Dreamin' Davey (U).nes` | 1 | 1 | 2 |
| `Days of Thunder (U).nes` | 4 | 2 | 0 |
| `Deadly Towers (U).nes` | 7 | 1 | 6 |
| `Death Race (U).nes` | 11 | 0 | 12 |
| `Defender 2 (U).nes` | 0 | 3 | 0 |
| `Defender of the Crown (U).nes` | 1 | 0 | 9 |
| `Defenders of Dynatron City (U).nes` | 4 | 0 | 1 |
| `Deja Vu (U).nes` | 4 | 0 | 2 |
| `Demon Sword (U).nes` | 1 | 5 | 41 |
| `Desert Commander (U).nes` | 1 | 4 | 66 |
| `Destination Earthstar (U).nes` | 3 | 0 | 0 |
| `Destiny of an Emperor (U).nes` | 1 | 0 | 13 |
| `Dick Tracy (U).nes` | 2 | 0 | 0 |
| `Die Hard (U).nes` | 1 | 0 | 3 |
| `Dig Dug II (U) [!].nes` | 0 | 0 | 0 |
| `Digger - The Legend of the Lost City (U).nes` | 7 | 0 | 0 |
| `Dirty Harry (U).nes` | 4 | 6 | 62 |
| `Donkey Kong Jr. Math (U).nes` | 0 | 0 | 8 |
| `Double Dare (U).nes` | 7 | 1 | 2 |
| `Double Dragon (U).nes` | 1 | 0 | 7 |
| `Double Dragon 2 - The Revenge (U).nes` | 4 | 0 | 2 |
| `Double Dragon 3 - The Sacred Stones (U).nes` | 4 | 0 | 16 |
| `Double Dribble (U) (PRG 0).nes` | 2 | 2 | 13 |
| `Double Dribble (U) (PRG 1) [!].nes` | 2 | 2 | 13 |
| `Dr Chaos (U).nes` | 2 | 1 | 2 |
| `Dr Jekyll and Mr Hyde (U).nes` | 1 | 11 | 29 |
| `Drac's Night Out (Prototype) (U) [!].nes` | 1 | 3 | 11 |
| `Dragon Fighter (U).nes` | 1 | 1 | 4 |
| `Dragon Spirit - The New Legend (U).nes` | 4 | 0 | 2 |
| `Dragon Warrior (U) (PRG 0).nes` | 1 | 1 | 2 |
| `Dragon Warrior (U) (PRG 1).nes` | 1 | 1 | 2 |
| `Dragon Warrior 2 (U).nes` | 1 | 5 | 26 |
| `Dragon's Lair (U).nes` | 2 | 5 | 21 |
| `Duck Tales (U) (Prototype).nes` | 2 | 0 | 14 |
| `Duck Tales (U).nes` | 2 | 0 | 14 |
| `Duck Tales 2 (U).nes` | 2 | 1 | 12 |
| `Dungeon Magic - Sword of the Elements (U).nes` | 1 | 1 | 2 |
| `Dusty Diamond's All-Star Softball (U).nes` | 1 | 1 | 14 |
| `Dynowarz - Destruction of Spondylus (U).nes` | 1 | 2 | 5 |
| `Earth Bound (Prototype) (U).nes` | 4 | 7 | 32 |
| `Earth Bound Zero (Neo Demiforce v1.01 Hack-1) (U).nes` | 4 | 7 | 32 |
| `Earth Bound Zero (Neo Demiforce v1.01 Hack-2) (U).nes` | 4 | 7 | 32 |
| `Elevator Action (U).nes` | 0 | 2 | 1 |
| `Eliminator Boat Duel (U).nes` | 1 | 1 | 0 |
| `Evert & Lendl Top Player's Tennis (U).nes` | 1 | 10 | 15 |
| `Exodus (U) (V4.0) [!].nes` | 11 | 8 | 45 |
| `F-117a Stealth Fighter (U) [!].nes` | 4 | 5 | 257 |
| `F-15 Strike Eagle (U).nes` | 4 | 5 | 31 |
| `Family Feud (U).nes` | 1 | 7 | 0 |
| `Fantastic Adventures of Dizzy, The (1993 Version) (U).nes` | 2 | 2 | 43 |
| `Fantasy Zone (U).nes` | 4 | 2 | 2 |
| `Faria (U).nes` | 1 | 2 | 29 |
| `Faxanadu (U).nes` | 1 | 0 | 8 |
| `Felix the Cat (U).nes` | 4 | 0 | 17 |
| `Ferrari - Grand Prix Challenge (U) [!].nes` | 1 | 0 | 6 |
| `Fester's Quest (U) (Prototype).nes` | 1 | 0 | 6 |
| `Fester's Quest (U).nes` | 1 | 0 | 6 |
| `Final Fantasy (U) [a1].nes` | 1 | 2 | 15 |
| `Final Fantasy (U).nes` | 1 | 2 | 15 |
| `Fire 'n Ice (U).nes` | 4 | 4 | 69 |
| `Firehouse Rescue (U).nes` | 3 | 0 | 2 |
| `Fist of the North Star (U).nes` | 2 | 0 | 3 |
| `Flight of the Intruder (U).nes` | 2 | 0 | 1 |
| `Flintstones - The Rescue of Dino & Hoppy, The (U).nes` | 4 | 2 | 5 |
| `Flintstones 2 - The Surprise at Dinosaur Peak!, The (U).nes` | 4 | 0 | 1 |
| `Flying Dragon - The Secret Scroll (U).nes` | 2 | 5 | 8 |
| `Flying Warriors (U).nes` | 1 | 8 | 26 |
| `Formula One Built To Win (U) [!].nes` | 1 | 6 | 30 |
| `Frankenstein - The Monster Returns (U).nes` | 1 | 6 | 60 |
| `Free Fall (U) (Prototype) [!].nes` | 11 | 1 | 0 |
| `Freedom Force (U) [!].nes` | 1 | 0 | 3 |
| `Friday the 13th (U).nes` | 3 | 1 | 46 |
| `Fun House (U).nes` | 2 | 0 | 0 |
| `Galactic Crusader (Sachen) (U).nes` | 11 | 3 | 13 |
| `Galaga (U).nes` | 0 | 0 | 0 |
| `Galaxy 5000 (U).nes` | 4 | 4 | 19 |
| `Gargoyle's Quest 2 - The Demon Darkness (U).nes` | 4 | 0 | 15 |
| `Gauntlet (U).nes` | 4 | 1 | 5 |
| `Gauntlet 2 (U).nes` | 4 | 1 | 11 |
| `Genghis Khan (U).nes` | 1 | 0 | 6 |
| `George Foreman's KO Boxing (U).nes` | 4 | 19 | 25 |
| `Ghostbusters (U).nes` | 3 | 1 | 9 |
| `Ghostbusters 2 (U).nes` | 1 | 3 | 2 |
| `Ghosts'n Goblins (U).nes` | 2 | 3 | 7 |
| `Ghoul School (U).nes` | 1 | 0 | 0 |
| `GI Joe (U).nes` | 4 | 1 | 17 |
| `GI Joe - The Atlantis Factor (U).nes` | 4 | 0 | 2 |
| `Gilligan's Island (U).nes` | 2 | 1 | 9 |
| `Goal! (U).nes` | 1 | 7 | 0 |
| `Godzilla - Monster of Monsters! (U).nes` | 1 | 0 | 39 |
| `Godzilla 2 - War of the Monsters (U).nes` | 1 | 1 | 0 |
| `Gold Medal Challenge '92 (U).nes` | 4 | 11 | 60 |
| `Golf Grand Slam (U).nes` | 1 | 1 | 0 |
| `Golgo 13 - Top Secret Episode (U).nes` | 1 | 0 | 7 |
| `Goonies 2, The (U) [a1].nes` | 2 | 0 | 26 |
| `Goonies 2, The (U).nes` | 2 | 0 | 26 |
| `Gotcha! (U).nes` | 3 | 6 | 0 |
| `Gradius (U).nes` | 3 | 3 | 4 |
| `Great Waldo Search, The (U).nes` | 1 | 1 | 5 |
| `Greg Norman's Golf Power (U).nes` | 1 | 17 | 49 |
| `Gremlins 2 - The New Batch (U).nes` | 4 | 0 | 2 |
| `Guardian Legend, The (U).nes` | 2 | 4 | 72 |
| `Guerrilla War (U).nes` | 1 | 1 | 0 |
| `Gun Nac (U).nes` | 4 | 0 | 9 |
| `Gun Smoke (U).nes` | 2 | 1 | 2 |
| `Harlem Globetrotters (U).nes` | 1 | 3 | 46 |
| `Hatris (U).nes` | 1 | 2 | 7 |
| `Heavy Barrel (U).nes` | 4 | 0 | 15 |
| `Heavy Shreddin' (U).nes` | 1 | 0 | 0 |
| `Hero Quest (U) (Prototype) [!].nes` | 2 | 2 | 6 |
| `Hollywood Squares (U).nes` | 7 | 0 | 14 |
| `Home Alone (U) [!].nes` | 4 | 10 | 8 |
| `Home Alone 2 - Lost in New York (U).nes` | 4 | 1 | 5 |
| `Hook (U).nes` | 1 | 2 | 2 |
| `Hoops (U).nes` | 1 | 1 | 1 |
| `Hudson Hawk (U).nes` | 1 | 0 | 1 |
| `Hudson's Adventure Island (U).nes` | 3 | 0 | 24 |
| `Hudson's Adventure Island 2 (U).nes` | 4 | 11 | 29 |
| `Hudson's Adventure Island 3 (U).nes` | 4 | 4 | 84 |
| `Hunt for Red October, The (U).nes` | 4 | 3 | 2 |
| `Hydlide (U).nes` | 0 | 0 | 0 |
| `I Can Remember (U).nes` | 3 | 0 | 3 |
| `Ice Climber (U).nes` | 0 | 7 | 0 |
| `Ice Hockey (U).nes` | 0 | 0 | 0 |
| `Ikari 3 - The Rescue (U).nes` | 1 | 8 | 12 |
| `Ikari Warriors (U) (PRG 0).nes` | 2 | 3 | 8 |
| `Ikari Warriors (U) (PRG 1) [!].nes` | 2 | 3 | 8 |
| `Ikari Warriors 2 - Victory Road (U).nes` | 1 | 3 | 6 |
| `Image Fight (U).nes` | 4 | 2 | 16 |
| `Immortal, The (U).nes` | 4 | 13 | 16 |
| `Incredible Crash Dummies, The (U).nes` | 4 | 2 | 2 |
| `Indiana Jones and the Last Crusade (Taito) (U).nes` | 1 | 0 | 0 |
| `Indiana Jones and the Last Crusade (UBI Soft) (U).nes` | 2 | 4 | 12 |
| `Indiana Jones and the Temple of Doom (Tengen) (U).nes` | 4 | 2 | 8 |
| `Indiana Jones and the Temple of Doom (U).nes` | 4 | 2 | 8 |
| `Infiltrator (U).nes` | 4 | 0 | 9 |
| `Iron Tank (U).nes` | 1 | 2 | 0 |
| `Ironsword - Wizards & Warriors 2 (U).nes` | 7 | 1 | 14 |
| `Isolated Warrior (U).nes` | 4 | 0 | 10 |
| `Ivan Ironman Stewart's Super Offroad (U).nes` | 7 | 0 | 0 |
| `Jack Nicklaus' Greatest 18 Holes of Champ. Golf (U).nes` | 2 | 0 | 0 |
| `Jackal (U) [a1].nes` | 2 | 0 | 0 |
| `Jackal (U).nes` | 2 | 1 | 0 |
| `Jackie Chan's Action Kung Fu (U).nes` | 4 | 0 | 1 |
| `James Bond Jr (U).nes` | 4 | 0 | 15 |
| `Jaws (U) [!].nes` | 3 | 2 | 14 |
| `Jaws (U) [a1].nes` | 3 | 3 | 14 |
| `Jaws (U) [a2].nes` | 3 | 2 | 14 |
| `Jeopardy! (U).nes` | 7 | 0 | 0 |
| `Jeopardy! 25th Anniversary Edition (U).nes` | 7 | 0 | 0 |
| `Jeopardy! Junior Edition (U).nes` | 7 | 0 | 0 |
| `Jetsons - Cogswell's Caper!, The (U).nes` | 4 | 9 | 77 |
| `Jimmy Connor's Tennis (U).nes` | 2 | 0 | 1 |
| `Joe & Mac (U).nes` | 4 | 1 | 1 |
| `John Elway's Quarterback (U).nes` | 3 | 0 | 0 |
| `Jordan Vs Bird - One On One (U).nes` | 2 | 0 | 0 |
| `Joshua (U) (Ver 5.0 CHR 6.0).nes` | 11 | 5 | 64 |
| `Joshua (U) (Ver 6.0) [!].nes` | 11 | 4 | 71 |
| `Journey to Silius (U).nes` | 1 | 2 | 9 |
| `Joust (U).nes` | 3 | 1 | 0 |
| `Joypad Test Cartridge (U).nes` | 0 | 2 | 7 |
| `Jungle Book, The (U).nes` | 4 | 0 | 8 |
| `Jurassic Park (U).nes` | 4 | 5 | 18 |
| `Kabuki - Quantum Fighter (U).nes` | 4 | 0 | 0 |
| `Karate Champ (U).nes` | 3 | 2 | 17 |
| `Karate Kid, The (U).nes` | 3 | 2 | 5 |
| `Karnov (U).nes` | 4 | 0 | 69 |
| `Kick Master (U).nes` | 4 | 12 | 83 |
| `Kickle Cubicle (U).nes` | 4 | 4 | 35 |
| `Kid Klown (U).nes` | 4 | 9 | 21 |
| `Kid Kool (U).nes` | 2 | 2 | 0 |
| `Kid Niki - Radical Ninja (U) (PRG 0).nes` | 1 | 9 | 57 |
| `Kid Niki - Radical Ninja (U) (PRG 1) [!].nes` | 1 | 10 | 52 |
| `King Neptune's Adventure (U).nes` | 11 | 1 | 63 |
| `King of Kings, The (U) (V1.1).nes` | 11 | 0 | 13 |
| `King of Kings, The (U) (V1.2) [!].nes` | 11 | 2 | 11 |
| `King of Kings, The (U) (V1.3).nes` | 11 | 0 | 15 |
| `King of Kings, The (U) (V5.0 CHR 1.3).nes` | 11 | 0 | 13 |
| `King's Knight (U).nes` | 3 | 0 | 0 |
| `King's Quest V (U).nes` | 4 | 1 | 17 |
| `Kings of the Beach (U).nes` | 3 | 5 | 0 |
| `Kirby's Adventure (U) (PRG 0).nes` | 4 | 1 | 33 |
| `Kirby's Adventure (U) (PRG 1) [!].nes` | 4 | 1 | 29 |
| `Kiwi Kraze (U).nes` | 4 | 8 | 34 |
| `Klash Ball (U).nes` | 2 | 62 | 210 |
| `Knight Rider (U).nes` | 1 | 12 | 0 |
| `Krazy Kreatures (U) [a1].nes` | 3 | 4 | 0 |
| `Krion Conquest, The (U) [a1].nes` | 4 | 1 | 13 |
| `Krion Conquest, The (U).nes` | 4 | 1 | 13 |
| `Krusty's Fun House (U).nes` | 4 | 2 | 12 |
| `Kung Fu (U) [a1].nes` | 0 | 0 | 0 |
| `Kung Fu (U).nes` | 0 | 0 | 0 |
| `Kung-Fu Heroes (U).nes` | 3 | 0 | 2 |
| `Last Action Hero (U) [!].nes` | 4 | 17 | 26 |
| `Last Ninja, The (U).nes` | 4 | 24 | 32 |
| `Last Starfighter, The (U).nes` | 3 | 0 | 11 |
| `Lee Trevino's Fighting Golf (U).nes` | 1 | 5 | 21 |
| `Legacy of the Wizard (U).nes` | 4 | 1 | 35 |
| `Legend of Kage, The (U).nes` | 3 | 3 | 2 |
| `Legend of the Ghost Lion (U).nes` | 1 | 0 | 24 |
| `Legend of Zelda, The (U) (PRG 0).nes` | 1 | 12 | 25 |
| `Legend of Zelda, The (U) (PRG 1).nes` | 1 | 4 | 16 |
| `Legendary Wings (U).nes` | 2 | 3 | 7 |
| `Legends of the Diamond (U).nes` | 4 | 7 | 91 |
| `Lemmings (U).nes` | 1 | 0 | 78 |
| `Lethal Weapon (U).nes` | 1 | 0 | 0 |
| `Lifeforce (U).nes` | 2 | 8 | 20 |
| `Little League Baseball - Championship Series (U).nes` | 1 | 4 | 14 |
| `Little Mermaid, The (U).nes` | 2 | 1 | 6 |
| `Little Nemo - The Dream Master (U).nes` | 4 | 2 | 25 |
| `Little Ninja Brothers (U).nes` | 4 | 15 | 60 |
| `Little Samson (U).nes` | 4 | 4 | 31 |
| `Lode Runner (U).nes` | 0 | 0 | 0 |
| `Lone Ranger, The (U).nes` | 4 | 27 | 146 |
| `Loopz (U).nes` | 2 | 2 | 9 |
| `Low G Man (U).nes` | 4 | 4 | 22 |
| `Lunar Pool (U).nes` | 0 | 0 | 4 |
| `M.U.L.E. (U).nes` | 1 | 2 | 11 |
| `M.U.S.C.L.E. (U).nes` | 0 | 2 | 0 |
| `Mad Max (U) [!].nes` | 4 | 0 | 13 |
| `Mafat Conspiracy - Golgo 13 (U).nes` | 4 | 0 | 1 |
| `Magic Darts (U).nes` | 1 | 1 | 0 |
| `Magic Johnson's Fast Break (U).nes` | 1 | 8 | 33 |
| `Magic of Scheherazade, The (U).nes` | 1 | 5 | 21 |
| `Magician (U) (Prototype).nes` | 4 | 5 | 6 |
| `Magician (U).nes` | 4 | 5 | 6 |
| `Magmax (U) (Prototype).nes` | 0 | 0 | 0 |
| `Magmax (U).nes` | 0 | 0 | 0 |
| `Major League Baseball (U) [a1].nes` | 3 | 2 | 0 |
| `Major League Baseball (U).nes` | 3 | 2 | 0 |
| `Maniac Mansion (U).nes` | 1 | 7 | 0 |
| `Mappy-Land (U).nes` | 4 | 3 | 5 |
| `Marble Madness (U).nes` | 7 | 3 | 34 |
| `Mario is Missing! (U).nes` | 4 | 0 | 0 |
| `Mario's Time Machine! (U) [a1].nes` | 4 | 0 | 3 |
| `Mario's Time Machine! (U).nes` | 4 | 0 | 3 |
| `Marvel's X-Men (U) [a1].nes` | 2 | 1 | 2 |
| `Marvel's X-Men (U).nes` | 2 | 1 | 2 |
| `Master Chu & The Drunkard Hu (U).nes` | 11 | 0 | 1 |
| `MC Kids (U).nes` | 4 | 1 | 16 |
| `Mechanized Attack (U).nes` | 1 | 0 | 2 |
| `Mega Man (U).nes` | 2 | 1 | 2 |
| `Mega Man 2 (U).nes` | 1 | 1 | 311 |
| `Mega Man 3 (Prototype) (U) [!].nes` | 4 | 1 | 59 |
| `Mega Man 3 (U) [!].nes` | 4 | 0 | 57 |
| `Mega Man 4 (U).nes` | 4 | 2 | 18 |
| `Mega Man 5 (U).nes` | 4 | 2 | 25 |
| `Mega Man 6 (U).nes` | 4 | 0 | 10 |
| `Menace Beach (U).nes` | 11 | 0 | 5 |
| `Mendel Palace (U).nes` | 4 | 4 | 11 |
| `Metal Fighter (U) [a1].nes` | 11 | 1 | 4 |
| `Metal Fighter (U).nes` | 11 | 1 | 4 |
| `Metal Gear (U).nes` | 2 | 8 | 14 |
| `Metal Mech (U).nes` | 1 | 5 | 9 |
| `Metal Storm (U).nes` | 4 | 0 | 6 |
| `Metroid (U).nes` | 1 | 3 | 16 |
| `Michael Andretti's World Grand Prix (U).nes` | 4 | 0 | 0 |
| `Mickey Mousecapade (U).nes` | 3 | 1 | 0 |
| `Mickey's Adventures in Numberland (U).nes` | 4 | 3 | 25 |
| `Mickey's Safari in Letterland (U).nes` | 4 | 3 | 17 |
| `Micro Machines (U).nes` | 2 | 4 | 1 |
| `Might and Magic (U).nes` | 4 | 2 | 10 |
| `Mighty Bomb Jack (U).nes` | 3 | 0 | 6 |
| `Mighty Final Fight (U).nes` | 4 | 1 | 11 |
| `Millipede (U).nes` | 0 | 2 | 0 |
| `Milon's Secret Castle (U).nes` | 3 | 0 | 11 |
| `Miracle Piano Teaching System, The (U).nes` | 1 | 0 | 1 |
| `Mission Cobra (U).nes` | 11 | 0 | 0 |
| `Mission Impossible (U).nes` | 4 | 1 | 5 |
| `Monopoly (U).nes` | 1 | 0 | 0 |
| `Monster in My Pocket (U).nes` | 4 | 0 | 0 |
| `Monster Party (U).nes` | 1 | 1 | 13 |
| `Monster Truck Rally (U).nes` | 3 | 0 | 0 |
| `Moon Ranger (U).nes` | 11 | 0 | 2 |
| `Motor City Patrol (U).nes` | 1 | 4 | 6 |
| `Ms Pac-Man (Namco) (U).nes` | 0 | 0 | 6 |
| `Ms Pac-Man (U).nes` | 0 | 0 | 0 |
| `Muppet Adventure - Chaos at the Carnival (U).nes` | 1 | 2 | 0 |
| `Mutant Virus, The (U).nes` | 1 | 0 | 0 |
| `NARC (U).nes` | 7 | 0 | 8 |
| `NES Open Tournament Golf (U) [a1].nes` | 1 | 2 | 2 |
| `NES Open Tournament Golf (U).nes` | 1 | 2 | 2 |
| `NES Play Action Football (U).nes` | 4 | 13 | 36 |
| `NES PowerPad Test Cart (U) [!].nes` | 0 | 0 | 0 |
| `NES Test Cart (Official Nintendo) (U) [!].nes` | 0 | 2 | 7 |
| `NFL Football (U).nes` | 2 | 2 | 5 |
| `Nigel Mansell's World Championship Challenge (U).nes` | 1 | 0 | 0 |
| `Nightmare On Elm Street, A (U).nes` | 7 | 2 | 33 |
| `Nightshade (U) [a1].nes` | 4 | 23 | 52 |
| `Nightshade (U).nes` | 4 | 23 | 52 |
| `Ninja Crusaders (U).nes` | 4 | 13 | 6 |
| `Ninja Gaiden (U) [a1].nes` | 1 | 3 | 10 |
| `Ninja Gaiden (U) [a2].nes` | 1 | 3 | 10 |
| `Ninja Gaiden (U).nes` | 1 | 3 | 10 |
| `Ninja Gaiden 2 - The Dark Sword of Chaos (U) (Prototype).nes` | 4 | 0 | 2 |
| `Ninja Gaiden 2 - The Dark Sword of Chaos (U).nes` | 4 | 0 | 2 |
| `Ninja Gaiden 3 - The Ancient Ship of Doom (U).nes` | 4 | 1 | 29 |
| `Ninja Kid (U).nes` | 3 | 0 | 5 |
| `Nintendo World Cup (U).nes` | 4 | 6 | 7 |
| `Nobunaga's Ambition (U).nes` | 1 | 1 | 0 |
| `North & South (U).nes` | 4 | 0 | 11 |
| `Operation Secret Storm (U).nes` | 11 | 0 | 2 |
| `Operation Wolf (U).nes` | 1 | 2 | 24 |
| `Orb 3D (U).nes` | 1 | 0 | 0 |
| `Othello (U).nes` | 0 | 0 | 4 |
| `Overlord (U).nes` | 1 | 11 | 0 |
| `P'radikus Conflict (U).nes` | 11 | 0 | 0 |
| `Pac-Man (Tengen) (U) [!].nes` | 0 | 0 | 2 |
| `Pac-Man (U) (Namco).nes` | 0 | 0 | 0 |
| `Pac-Man (U) [!].nes` | 0 | 0 | 2 |
| `Pacmania (U).nes` | 4 | 2 | 2 |
| `Palamedes (U).nes` | 1 | 0 | 0 |
| `Panic Restaurant (U).nes` | 4 | 2 | 24 |
| `Paperboy (U).nes` | 3 | 0 | 9 |
| `Paperboy 2 (U).nes` | 2 | 1 | 2 |
| `Perfect Fit (U).nes` | 3 | 0 | 0 |
| `Pesterminator (U).nes` | 11 | 0 | 0 |
| `Peter Pan & The Pirates (U).nes` | 1 | 5 | 0 |
| `Phantom Fighter (U).nes` | 1 | 6 | 21 |
| `Pictionary (U).nes` | 1 | 8 | 31 |
| `Pinball Quest (U) [a1].nes` | 1 | 0 | 0 |
| `Pinball Quest (U).nes` | 1 | 0 | 0 |
| `Pirates! (U).nes` | 1 | 1 | 2 |
| `Platoon (U) (PRG 0).nes` | 1 | 0 | 0 |
| `Platoon (U) (PRG 1) [!].nes` | 1 | 2 | 7 |
| `Port Test Cartridge (U).nes` | 0 | 1 | 0 |
| `POW - Prisoners of War (U).nes` | 1 | 0 | 1 |
| `Power Blade (U) [!].nes` | 4 | 2 | 12 |
| `Power Blade 2 (U).nes` | 4 | 8 | 32 |
| `Power Punch 2 (U).nes` | 4 | 11 | 10 |
| `Predator (U).nes` | 1 | 1 | 0 |
| `Prince of Persia (U) [a1].nes` | 2 | 3 | 2 |
| `Prince of Persia (U) [a2].nes` | 2 | 3 | 2 |
| `Prince of Persia (U).nes` | 2 | 3 | 2 |
| `Princess Tomato in Salad Kingdom (U).nes` | 1 | 0 | 0 |
| `Pro Action Replay (No Cart Present) (U) [!].nes` | 0 | 11 | 0 |
| `Pro Action Replay (Rev B) (U) [!].nes` | 0 | 11 | 0 |
| `Pro Wrestling (U).nes` | 2 | 0 | 2 |
| `Punisher, The (U).nes` | 4 | 3 | 14 |
| `Puss 'n Boots - Pero's Great Adventure (U).nes` | 2 | 0 | 0 |
| `Puzzle (U) [a1].nes` | 3 | 2 | 0 |
| `Puzzle (U) [a2].nes` | 3 | 2 | 0 |
| `Puzzle (U) [a3].nes` | 3 | 2 | 0 |
| `Puzznic (U).nes` | 3 | 0 | 3 |
| `Pyramid (U) (Sachen).nes` | 0 | 1 | 0 |
| `Pyramid (U) (Sachen-Hacker).nes` | 3 | 0 | 5 |
| `Q-bert (U).nes` | 3 | 4 | 10 |
| `Qix (U).nes` | 1 | 2 | 66 |
| `Quattro Adventure (Aladdin) (U).nes` | 2 | 5 | 12 |
| `Race America (U).nes` | 1 | 0 | 2 |
| `Racket Attack (U).nes` | 1 | 0 | 2 |
| `Rad Racer (U).nes` | 1 | 1 | 2 |
| `Rad Racer 2 (U) [!].nes` | 4 | 0 | 0 |
| `Raid 2020 (U) [!].nes` | 11 | 3 | 6 |
| `Raid on Bungeling Bay (U) [a2].nes` | 0 | 0 | 0 |
| `Raid on Bungeling Bay (U).nes` | 0 | 0 | 0 |
| `Rainbow Islands - The Story of Bubble Bobble 2 (U).nes` | 2 | 1 | 7 |
| `Rally Bike (U).nes` | 2 | 0 | 2 |
| `Rambo (U).nes` | 2 | 1 | 0 |
| `Rampage (U).nes` | 4 | 1 | 19 |
| `Rampart (U).nes` | 4 | 17 | 16 |
| `RBI Baseball (U).nes` | 4 | 1 | 17 |
| `RBI Baseball 2 (U).nes` | 4 | 0 | 23 |
| `RBI Baseball 3 (U).nes` | 4 | 12 | 23 |
| `RC Pro-Am (U) (PRG 1).nes` | 1 | 10 | 0 |
| `RC Pro-Am 2 (U).nes` | 7 | 0 | 11 |
| `Remote Control (U).nes` | 1 | 3 | 31 |
| `Ren & Stimpy Show, The (U).nes` | 4 | 2 | 11 |
| `Renegade (U).nes` | 2 | 2 | 4 |
| `Rescue - The Embassy Mission (U).nes` | 1 | 1 | 30 |
| `Ring King (U).nes` | 4 | 0 | 2 |
| `River City Ransom (U).nes` | 4 | 3 | 49 |
| `Road Runner (U).nes` | 4 | 1 | 3 |
| `RoadBlasters (U).nes` | 1 | 1 | 17 |
| `Robin Hood - Prince of Thieves (U).nes` | 1 | 13 | 36 |
| `Robo Warrior (U).nes` | 2 | 10 | 31 |
| `Robocop (U).nes` | 4 | 2 | 25 |
| `Robocop 2 (U).nes` | 1 | 0 | 0 |
| `Robocop 3 (U).nes` | 1 | 1 | 0 |
| `Robocop Vs The Terminator (Prototype) (U) [a1].nes` | 4 | 1 | 1 |
| `Robocop Vs The Terminator (Prototype) (U).nes` | 4 | 1 | 1 |
| `Robodemons (U).nes` | 11 | 0 | 8 |
| `Rock 'n' Ball (U).nes` | 4 | 0 | 8 |
| `Rocket Ranger (U) [!].nes` | 1 | 2 | 14 |
| `Rocketeer, The (U).nes` | 1 | 0 | 0 |
| `Rockin' Kats (U) [!].nes` | 4 | 2 | 8 |
| `Roger Clemens MVP Baseball (U).nes` | 4 | 9 | 39 |
| `Rollerball (U).nes` | 1 | 2 | 6 |
| `Rollerblade Racer (U).nes` | 4 | 0 | 8 |
| `Rollergames (U) [!].nes` | 4 | 5 | 15 |
| `Rolling Thunder (U).nes` | 4 | 0 | 0 |
| `Romance of the Three Kingdoms (U).nes` | 1 | 2 | 40 |
| `Roundball - 2-on-2 Challenge (U).nes` | 4 | 5 | 24 |
| `Rush'n Attack (U).nes` | 2 | 1 | 8 |
| `Rygar (U).nes` | 2 | 0 | 0 |
| `SCAT - Special Cybernetic Attack Team (U).nes` | 1 | 2 | 2 |
| `Secret Scout (U).nes` | 11 | 0 | 2 |
| `Section Z (U).nes` | 2 | 2 | 2 |
| `Seicross (U).nes` | 0 | 0 | 0 |
| `Sesame Street 123 (U).nes` | 1 | 1 | 2 |
| `Sesame Street ABC (U) [a1].nes` | 1 | 1 | 0 |
| `Sesame Street ABC (U) [a2].nes` | 1 | 1 | 0 |
| `Sesame Street ABC (U).nes` | 1 | 0 | 0 |
| `Sesame Street ABC - 123 (U).nes` | 1 | 0 | 2 |
| `Sesame Street Countdown (U).nes` | 1 | 1 | 5 |
| `Shadow of the Ninja (U).nes` | 4 | 7 | 22 |
| `Shadowgate (U).nes` | 4 | 1 | 0 |
| `Shatterhand (U).nes` | 4 | 19 | 87 |
| `Shingen The Ruler (U) [a1].nes` | 1 | 1 | 14 |
| `Shingen The Ruler (U).nes` | 1 | 1 | 14 |
| `Shockwave (U).nes` | 11 | 0 | 0 |
| `Shooting Range (U).nes` | 3 | 1 | 10 |
| `Short Order - Eggsplode (U).nes` | 1 | 12 | 10 |
| `Side Pocket (U).nes` | 2 | 2 | 8 |
| `Silent Assault (U).nes` | 11 | 0 | 0 |
| `Silent Service (U) [a1].nes` | 2 | 2 | 14 |
| `Silent Service (U).nes` | 2 | 2 | 14 |
| `Silk Worm (U).nes` | 1 | 3 | 99 |
| `Silver Surfer (U).nes` | 4 | 2 | 29 |
| `Simpsons - Bart Vs the Space Mutants, The (U).nes` | 1 | 2 | 0 |
| `Simpsons - Bart Vs the World, The (U).nes` | 4 | 1 | 2 |
| `Simpsons - Bartman Meets Radioactive Man, The (U).nes` | 4 | 4 | 42 |
| `Skate or Die 2 - The Search for Double Trouble (U).nes` | 1 | 0 | 24 |
| `Skate or Die! (U) [a1].nes` | 2 | 0 | 0 |
| `Skate or Die! (U).nes` | 2 | 1 | 0 |
| `Ski or Die (U).nes` | 1 | 4 | 5 |
| `Sky Kid (U).nes` | 1 | 0 | 0 |
| `Sky Shark (U).nes` | 1 | 3 | 15 |
| `Slalom (U).nes` | 0 | 0 | 0 |
| `Smash TV (U) [!].nes` | 4 | 16 | 8 |
| `Snake Rattle'n Roll (U).nes` | 1 | 3 | 8 |
| `Snake's Revenge (U).nes` | 1 | 10 | 24 |
| `Snoopy's Silly Sports Spectacular (U).nes` | 1 | 0 | 190 |
| `Snow Bros (U).nes` | 1 | 0 | 13 |
| `Solar Jetman - Hunt for the Golden Warpship (U).nes` | 7 | 2 | 10 |
| `Solomon's Key (U) [!].nes` | 3 | 0 | 2 |
| `Solstice (U) [a1].nes` | 7 | 10 | 50 |
| `Solstice (U).nes` | 7 | 9 | 50 |
| `Space Shuttle Project (U).nes` | 1 | 0 | 0 |
| `Spelunker (U) [!].nes` | 0 | 0 | 0 |
| `Spider-Man - Return of the Sinister Six (U) [!].nes` | 4 | 1 | 0 |
| `Spiritual Warfare (U) (Ver 6.0).nes` | 11 | 7 | 41 |
| `Spiritual Warfare (U) (Ver 6.1).nes` | 11 | 4 | 59 |
| `Spot (U).nes` | 1 | 1 | 7 |
| `Spy Hunter (U).nes` | 3 | 2 | 0 |
| `Spy Vs Spy (U).nes` | 0 | 0 | 0 |
| `Sqoon (U).nes` | 0 | 0 | 0 |
| `Stadium Events (U).nes` | 3 | 3 | 26 |
| `Stanley - The Search for Dr Livingston (U).nes` | 4 | 0 | 0 |
| `Star Force (U).nes` | 3 | 0 | 1 |
| `Star Soldier (U).nes` | 3 | 2 | 0 |
| `Star Trek - 25th Anniversary (U).nes` | 4 | 39 | 189 |
| `Star Trek - The Next Generation (U).nes` | 2 | 7 | 5 |
| `Star Voyager (U).nes` | 3 | 0 | 2 |
| `Star Wars (U).nes` | 4 | 1 | 0 |
| `Star Wars - The Empire Strikes Back (U).nes` | 4 | 0 | 5 |
| `Starship Hector (U).nes` | 2 | 1 | 38 |
| `Startropics (U).nes` | 4 | 5 | 14 |
| `Startropics 2 - Zoda's Revenge (U) [a1].nes` | 4 | 2 | 4 |
| `Startropics 2 - Zoda's Revenge (U).nes` | 4 | 2 | 4 |
| `Stealth ATF (U).nes` | 1 | 4 | 4 |
| `Stinger (U).nes` | 2 | 0 | 0 |
| `Street Cop (U).nes` | 1 | 0 | 3 |
| `Street Fighter 2010 (U).nes` | 4 | 5 | 14 |
| `Strider (U).nes` | 1 | 4 | 50 |
| `Sunday Funday (U).nes` | 11 | 4 | 8 |
| `Super C (U).nes` | 4 | 3 | 6 |
| `Super Cars (U).nes` | 2 | 7 | 12 |
| `Super Dodge Ball (U).nes` | 1 | 3 | 24 |
| `Super Glove Ball (U).nes` | 2 | 0 | 0 |
| `Super Jeopardy! (U).nes` | 1 | 0 | 0 |
| `Super Mario Bros - Duck Hunt - Track Meet (U).nes` | 1 | 11 | 22 |
| `Super Mario Bros 2 (U) (PRG 0).nes` | 4 | 7 | 4 |
| `Super Mario Bros 2 (U) (PRG 1).nes` | 4 | 7 | 2 |
| `Super Mario Bros 3 (U) (PRG 0).nes` | 4 | 10 | 55 |
| `Super Mario Bros 3 (U) (PRG 1) [a1].nes` | 4 | 10 | 55 |
| `Super Mario Bros 3 (U) (PRG 1) [a2].nes` | 4 | 10 | 66 |
| `Super Mario Bros 3 (U) (PRG 1) [a3].nes` | 4 | 10 | 55 |
| `Super Mario Bros 3 (U) (PRG 1).nes` | 4 | 10 | 66 |
| `Super Pitfall (U).nes` | 2 | 4 | 4 |
| `Super Spike V'Ball (U).nes` | 4 | 0 | 10 |
| `Super Sprint (U).nes` | 4 | 0 | 0 |
| `Super Spy Hunter (U).nes` | 4 | 6 | 23 |
| `Super Team Games (U).nes` | 3 | 0 | 10 |
| `Superman (U).nes` | 1 | 7 | 73 |
| `Swamp Thing (U) [!].nes` | 1 | 1 | 1 |
| `Sword Master (U).nes` | 4 | 4 | 25 |
| `Swords and Serpents (U) [a1].nes` | 2 | 1 | 9 |
| `Swords and Serpents (U).nes` | 2 | 1 | 9 |
| `T&C 2 - Thrilla's Surfari (U).nes` | 4 | 3 | 9 |
| `T&C Surf Design (U).nes` | 3 | 3 | 5 |
| `Taboo - The Sixth Sense (U).nes` | 1 | 1 | 0 |
| `Tag Team Wrestling (U).nes` | 0 | 0 | 0 |
| `Tagin' Dragon (U).nes` | 11 | 0 | 0 |
| `TaleSpin (U).nes` | 1 | 0 | 11 |
| `Target Renegade (U).nes` | 1 | 1 | 5 |
| `Tecmo Baseball (U).nes` | 1 | 0 | 0 |
| `Tecmo Bowl (U) (PRG 0).nes` | 1 | 3 | 2 |
| `Tecmo Bowl (U) (PRG 1).nes` | 1 | 5 | 2 |
| `Tecmo Bowl (U) (Prototype).nes` | 1 | 3 | 2 |
| `Tecmo Cup - Soccer Game (U) [a1].nes` | 1 | 4 | 10 |
| `Tecmo Cup - Soccer Game (U).nes` | 1 | 4 | 10 |
| `Tecmo NBA Basketball (U).nes` | 4 | 0 | 17 |
| `Tecmo Super Bowl (U).nes` | 4 | 14 | 75 |
| `Tecmo World Wrestling (U).nes` | 1 | 6 | 16 |
| `Teenage Mutant Ninja Turtles (U).nes` | 1 | 5 | 10 |
| `Teenage Mutant Ninja Turtles 2 (U).nes` | 4 | 12 | 56 |
| `Teenage Mutant Ninja Turtles 3 (U).nes` | 4 | 35 | 125 |
| `Teenage Mutant Ninja Turtles Tournament Fighters (U).nes` | 4 | 3 | 14 |
| `Terminator 2 - Judgement Day (U) (Prototype).nes` | 4 | 0 | 9 |
| `Terminator 2 - Judgement Day (U).nes` | 4 | 0 | 13 |
| `Terminator, The (U).nes` | 4 | 5 | 20 |
| `Terra Cresta (U).nes` | 2 | 3 | 7 |
| `Tetris (U) [!].nes` | 1 | 2 | 7 |
| `Tetris 2 (U) [!].nes` | 4 | 6 | 28 |
| `Three Stooges (U) (Prototype).nes` | 1 | 2 | 12 |
| `Three Stooges (U).nes` | 1 | 4 | 24 |
| `Thunderbirds (U).nes` | 1 | 3 | 282 |
| `Thundercade (U).nes` | 2 | 1 | 11 |
| `Tiger-Heli (U).nes` | 3 | 3 | 8 |
| `Time Lord (U).nes` | 7 | 17 | 9 |
| `Times of Lore (U).nes` | 2 | 0 | 49 |
| `Tiny Toon Adventures (U).nes` | 4 | 7 | 41 |
| `Tiny Toon Adventures 2 - Trouble in Wackyland (U).nes` | 4 | 19 | 67 |
| `Tiny Toon Adventures Cartoon Workshop (U).nes` | 4 | 2 | 36 |
| `To The Earth (U).nes` | 4 | 0 | 1 |
| `Toki (U).nes` | 4 | 1 | 11 |
| `Tom & Jerry (and Tuffy) (U).nes` | 4 | 1 | 4 |
| `Tombs and Treasure (U).nes` | 1 | 0 | 47 |
| `Toobin (U) [a1].nes` | 4 | 6 | 21 |
| `Toobin (U).nes` | 4 | 6 | 21 |
| `Top Gun (U).nes` | 2 | 0 | 0 |
| `Top Gun - The Second Mission (U).nes` | 4 | 0 | 0 |
| `Total Recall (U).nes` | 2 | 0 | 0 |
| `Totally Rad (U).nes` | 4 | 0 | 0 |
| `Touch Down Fever (U).nes` | 1 | 6 | 4 |
| `Toxic Crusaders (U).nes` | 4 | 0 | 12 |
| `Track & Field (U).nes` | 3 | 0 | 0 |
| `Track & Field 2 (U).nes` | 1 | 10 | 25 |
| `Treasure Master (U).nes` | 1 | 2 | 5 |
| `Trog (U).nes` | 2 | 1 | 38 |
| `Trojan (U).nes` | 2 | 1 | 14 |
| `Twin Cobra (U).nes` | 4 | 2 | 12 |
| `Twin Eagle (U).nes` | 2 | 2 | 9 |
| `U-Force Test Cartridge (U).nes` | 0 | 1 | 6 |
| `Ultima - Exodus (U).nes` | 1 | 0 | 46 |
| `Ultima - Quest of the Avatar (U).nes` | 1 | 3 | 22 |
| `Ultima - Warriors of Destiny (U).nes` | 1 | 5 | 19 |
| `Ultimate Air Combat (U).nes` | 4 | 3 | 22 |
| `Ultimate Basketball (U).nes` | 4 | 0 | 1 |
| `Ultimate Stuntman (U).nes` | 2 | 2 | 35 |
| `Uninvited (U).nes` | 4 | 0 | 0 |
| `Untouchables, The (U).nes` | 1 | 0 | 0 |
| `Vegas Dream (U).nes` | 1 | 5 | 10 |
| `Vice - Project Doom (U).nes` | 4 | 3 | 3 |
| `Vindicators (U).nes` | 4 | 4 | 6 |
| `Volleyball (U).nes` | 0 | 0 | 0 |
| `Wacky Races (U).nes` | 4 | 2 | 19 |
| `Wall Street Kid (U) [a1].nes` | 2 | 2 | 28 |
| `Wall Street Kid (U) [a2].nes` | 2 | 2 | 28 |
| `Wall Street Kid (U).nes` | 2 | 2 | 28 |
| `Wally Bear and the No Gang (U).nes` | 11 | 1 | 6 |
| `Wario's Woods (U).nes` | 4 | 48 | 287 |
| `Wayne Gretzky Hockey (U).nes` | 2 | 0 | 2 |
| `Wayne's World (U).nes` | 4 | 0 | 4 |
| `WCW World Championship Wrestling (U).nes` | 4 | 14 | 73 |
| `Werewolf - The Last Warrior (U).nes` | 4 | 1 | 28 |
| `Wheel of Fortune (U).nes` | 7 | 0 | 0 |
| `Wheel of Fortune - Starring Vanna White (U).nes` | 7 | 0 | 1 |
| `Wheel of Fortune Family Edition (U).nes` | 7 | 0 | 0 |
| `Wheel of Fortune Junior Edition (U).nes` | 7 | 0 | 0 |
| `Where in Time is Carmen Sandiego (U).nes` | 4 | 4 | 14 |
| `Where's Waldo (U).nes` | 4 | 3 | 5 |
| `Who Framed Roger Rabbit (U) [a1].nes` | 7 | 1 | 2 |
| `Who Framed Roger Rabbit (U).nes` | 7 | 1 | 2 |
| `Whomp'Em (U).nes` | 4 | 2 | 10 |
| `Widget (U).nes` | 4 | 0 | 0 |
| `Wild Gunman (U) [!].nes` | 0 | 0 | 2 |
| `Wild Gunman (U).nes` | 0 | 0 | 2 |
| `Willow (U).nes` | 1 | 3 | 2 |
| `Win, Lose or Draw (U).nes` | 1 | 1 | 5 |
| `Winter Games (U).nes` | 2 | 0 | 0 |
| `Wizardry - Proving Grounds of the Mad Overlord (U).nes` | 1 | 0 | 4 |
| `Wizardry - The Knight of Diamonds (U).nes` | 4 | 1 | 145 |
| `Wizards & Warriors (U).nes` | 7 | 3 | 6 |
| `Wizards & Warriors 3 (U).nes` | 7 | 8 | 20 |
| `Wolverine (U).nes` | 4 | 0 | 6 |
| `World Champ (U) [!].nes` | 4 | 1 | 6 |
| `World Class Track Meet (U).nes` | 3 | 0 | 24 |
| `World Games (U).nes` | 7 | 6 | 24 |
| `Wrath of the Black Manta (U).nes` | 1 | 3 | 10 |
| `Wurm (U).nes` | 4 | 0 | 7 |
| `WWF King of the Ring (U).nes` | 4 | 1 | 2 |
| `WWF Steel Cage Challenge (U).nes` | 4 | 3 | 0 |
| `WWF Wrestlemania (U).nes` | 7 | 0 | 0 |
| `WWF Wrestlemania Challenge (U).nes` | 2 | 0 | 9 |
| `Xenophobe (U).nes` | 1 | 1 | 6 |
| `Xevious (U).nes` | 0 | 2 | 7 |
| `Xexyz (U).nes` | 1 | 11 | 52 |
| `Yo! Noid (U).nes` | 1 | 0 | 12 |
| `Yoshi (U).nes` | 1 | 0 | 0 |
| `Yoshi's Cookie (U).nes` | 4 | 1 | 27 |
| `Young Indiana Jones Chronicles, The (U).nes` | 4 | 1 | 6 |
| `Zanac (U).nes` | 2 | 4 | 43 |
| `Zelda 2 - The Adventure of Link (U).nes` | 1 | 4 | 7 |
| `Zen Intergalactic Ninja (U).nes` | 4 | 8 | 86 |
| `Zombie Nation (U).nes` | 4 | 2 | 62 |

</details>

<details><summary>World (33 built)</summary>

| ROM file | Mapper | Warnings | Fallback diagnostics |
|---|---:|---:|---:|
| `1942 (JU).nes` | 0 | 2 | 3 |
| `Balloon Fight (JU).nes` | 0 | 0 | 0 |
| `Baseball (UE) [!].nes` | 0 | 11 | 22 |
| `Bubble Bath Babes (UE) [!].nes` | 3 | 0 | 0 |
| `Clu Clu Land (JU).nes` | 0 | 2 | 5 |
| `Donkey Kong (JU).nes` | 0 | 0 | 0 |
| `Donkey Kong 3 (JUE).nes` | 0 | 0 | 8 |
| `Donkey Kong Jr. (JU).nes` | 0 | 1 | 1 |
| `Dr Mario (JU) [a1].nes` | 1 | 2 | 10 |
| `Dr Mario (JU).nes` | 1 | 2 | 10 |
| `Duck Hunt (JUE).nes` | 0 | 0 | 0 |
| `Excitebike (JU).nes` | 0 | 0 | 2 |
| `Fantastic Adventures of Dizzy, The (Aladdin) (UE).nes` | 2 | 3 | 6 |
| `Golf (JU).nes` | 0 | 0 | 0 |
| `Gyromite (JUE).nes` | 0 | 0 | 0 |
| `Hogan's Alley (JU).nes` | 0 | 2 | 7 |
| `Ice Climber (JE).nes` | 0 | 7 | 0 |
| `Kid Icarus (UE).nes` | 1 | 1 | 5 |
| `Mach Rider (JU) [a1].nes` | 0 | 2 | 3 |
| `Mach Rider (JU).nes` | 0 | 2 | 3 |
| `Mario Bros (JU).nes` | 0 | 0 | 2 |
| `Peek-A-Boo Poker (UE) [!].nes` | 3 | 1 | 0 |
| `Pinball (JU).nes` | 0 | 1 | 3 |
| `Popeye (JU) (PRG 0) [a1].nes` | 0 | 0 | 0 |
| `Popeye (JU) (PRG 0).nes` | 0 | 0 | 0 |
| `Popeye (JU) (PRG 1) [!].nes` | 0 | 0 | 0 |
| `Soccer (JU).nes` | 0 | 0 | 0 |
| `Stack-Up (JU).nes` | 0 | 0 | 0 |
| `Super Mario Bros (JU) (PRG 0).nes` | 0 | 0 | 0 |
| `Super Mario Bros (JU) (PRG 1).nes` | 0 | 0 | 0 |
| `Tennis (JU).nes` | 0 | 0 | 0 |
| `Urban Champion (JU).nes` | 0 | 0 | 0 |
| `Wrecking Crew (JUE).nes` | 1 | 0 | 14 |

</details>
<!-- batch-results:end -->

In openMSX, all three [mapper tests](tools/test_mappers.py) matched the
reference CPU's RAM results with the interpreter disabled. The tests cover
CHR switching, PRG bank changes, interrupt vectors and AxROM nametable selection.

## What you need

To build:
- Python 3 and `make`
- [`z80asm`](https://www.nongnu.org/z80asm/)
- [cc65](https://cc65.github.io/), only to assemble the bundled test ROMs

To play:
- An MSX turboR (FS-A1ST or FS-A1GT) with a **GFX9000** (V9990 at I/O port
  `$60`).
- Enough RAM in one memory mapper for the game. `report.txt` gives the amount.
  The A1GT's internal 512K is enough for all three samples. Bigger games run
  from a RAM expansion cartridge, which the runtime finds at boot.
- Or [openMSX](https://openmsx.org/) with the FS-A1GT system ROMs. `make run`
  starts it with a GFX9000, and with a RAM expansion when the game needs one.

See [Installing dependencies](#installing-dependencies) for a script that
installs all of this.

## Installing dependencies

The scripts in `tools/` install the build tools and openMSX, then check that
openMSX can start an FS-A1GT with a GFX9000.

**macOS** (needs [Homebrew](https://brew.sh/)) **and Debian / Ubuntu** (apt,
asks for `sudo`):

```
make deps                  # or: tools/deps.sh
tools/deps.sh --check      # only report what is missing
```

On another Linux, `--check` lists what is missing; install it with your
package manager.

**Windows:** nes2msxtr runs in WSL (Windows Subsystem for Linux), since the
build uses `make` and shell scripts. WSL needs Windows 10 version 2004 or
later, or Windows 11. From a Command Prompt or PowerShell in the project
folder:

```
tools\deps.cmd                    # or: powershell -File tools\deps.ps1
tools\deps.cmd -Check             # only report what is missing
tools\deps.cmd -Distro Debian     # use another WSL distribution
```

1. The first run installs WSL with Ubuntu (it asks for administrator rights).
   Restart Windows if asked, finish the Ubuntu setup (user name and
   password), then run `tools\deps.cmd` again.
2. The second run installs the tools inside WSL with apt.
3. Build and play from WSL, for example `wsl make ROM=mygame` in the project
   folder. openMSX opens its window through WSLg.

**System ROMs (all platforms):** the FS-A1GT system ROMs are copyrighted, so
the scripts don't install them. Copy your own dumps into
`~/.openMSX/share/systemroms/` (inside WSL on Windows). The script reports
them missing until openMSX finds them.

**Choosing openMSX:** `make run` and the test scripts use the openMSX app in
`/Applications` if it is there, otherwise `openmsx` on the `PATH`. Set
`OPENMSX=/path/to/openmsx` to use another.

## Desktop app

`app/` has a small cross-platform front end (.NET 8, Avalonia) that makes the
conversion easier to manage. Instead of typing `make discover` and `make` for
each game, you tick the ROMs and press **Convert**.

![nes2msxtr app: settings, ROM list and conversion log](docs/screenshots/app.png)

*The app (Windows, Linux and macOS use the same window). This is a reference
screenshot; the paths and ROMs shown are only an example.*

- **SETTINGS** (top panel, click its tab to fold it): the project folder, the
  ROMs folder (`sourcerom/`), the output folder (`published/` by default) and a
  checklist of the dependencies: Python 3, z80asm, `make` for Play/replay,
  openMSX and the FS-A1GT system ROMs. **Install missing** installs what a
  package manager can (Homebrew, apt, winget); **Recheck** tests again. Direct
  conversion with discovery off does not need openMSX or system ROMs.
- **ROMs**: every `*.nes` in the ROMs folder with its SHA-1 and mapper. Tick one
  or several. "published" marks a ROM already in the output folder, and a red
  "ready to fix (N)" marks one with crash traces saved in `build/<game>/`.
- **Discover** offers **Stop on miss** (default: 90 seconds and 60 rounds),
  **Learn jumps** (profile and check one trial build) and **Off**. Seconds and
  play mode apply to both discovery scripts; rounds apply to **Stop on miss**.
  Optional RAM pokes use `DISCOVER_POKES` syntax. **Runtime JIT** applies to
  the final cartridge and defaults to on.
- **Convert**: for each ticked ROM it runs the selected discovery mode (seconds
  and play mode are set below the list), then `tools/nes2msxtr.py`, copies the
  cartridge to the output folder, and, if "clean traces after build" is ticked,
  deletes the crash traces and openMSX dumps from `build/<game>/`.
- **Play** and **Record** use `make run`; **Replay** on a ROM row starts the
  latest saved crash recording. These require `make`, openMSX and system ROMs.
- **LOG** (right, closed until something is logged): the output of every step,
  scrolling. Open or close it with the `«` / `»` button on the right edge.

Start it with `dotnet run --project app/Nes2MsxTr.App`. Steps for macOS, Linux
and Windows (WSL or native) and the single-file builds are in
[app/README.md](app/README.md).

### Installers and portable builds

Run `make portable` with the .NET 8 SDK and Python 3 to create
`dist/nes2msxtr-1.7-win-x64-portable.zip`. Extract the entire folder to a
writable location and launch `nes2msxtr-app.exe`. The macOS installer build
also creates a ZIP of the signed app alongside the disk image.

The installers carry the app and the project files (no ROMs). The app icon
is made from `assets/0-nes-to-msx-turbor.png` by `make icon`.

- **macOS**: build the disk image with
  ```
  make installer VERSION=1.7             # Apple silicon
  make installer VERSION=1.7 RID=osx-x64 # Intel
  ```
  It writes `dist/nes2msxtr-1.7-osx-arm64.dmg`. Open it and drag
  `nes2msxtr.app` to Applications. The first start copies the project to
  `~/nes2msxtr`, where your ROMs (`sourcerom/`) and the builds go. The app is
  not notarized: the first time, open it with right-click, **Open**.
- **Windows**: on Windows, with the .NET 8 SDK, Python 3 and Inno Setup 6
  (`winget install JRSoftware.InnoSetup`), run
  ```
  powershell -ExecutionPolicy Bypass -File installer\windows.ps1 1.7
  ```
  It writes `dist\nes2msxtr-1.7-win-x64-setup.exe`. The setup installs for
  the current user, without admin rights, into
  `%LOCALAPPDATA%\Programs\nes2msxtr`, adds a Start menu entry (a desktop
  shortcut is optional) and an uninstaller. Put your ROMs in its `sourcerom\`
  folder. SmartScreen may warn about the unsigned setup: **More info**, then
  **Run anyway**.

The dependencies (Python 3, z80asm, openMSX, the FS-A1GT system ROMs) are not
in the installers: use **Install missing** in the app, or see
[Installing dependencies](#installing-dependencies).

## Layout

```
nes2msxtr/
  sourcerom/      your NES ROM images (ignored by git, never distributed)
  entries/        shared jump targets, included in every distribution
  build/<game>/   output: <game>.rom (ASCII16 megaROM), report.txt, ...
  tools/          translator (nes2msxtr.py, nestrace.py) and test tools
  app/            desktop front end (.NET 8): dependencies, ROM list, convert, log
  runtime/        Z80 runtime: PPU on the V9990, APU on the PSG, mappers
  testrom/        original test ROMs (NROM, UxROM, MMC3)
  docs/           technical notes and screenshots
```

## Controls

| NES | MSX keyboard | Joystick 1 |
|---|---|---|
| D-pad | cursor keys | stick |
| A | Z or SPACE | trigger A |
| B | X | trigger B |
| Start | RETURN | |
| Select | SELECT (F7 in openMSX) or TAB | |

## Other commands

```
make profile ROM=game     # play headless, rebuild with hot routines copied into
                          # the code banks that call them (repeat 2-3 times)
make replay ROM=game REPLAY=build/game/crash-1.omr
                          # replay a session saved on a crash (or F11)
make test                 # translate the test ROMs and compare their RAM with
                          # a reference 6502 run, in openMSX
make clean                # remove build/ and keep entries/
make deps                 # install the build tools and openMSX (tools/deps.sh)
make itch VERSION=1.7     # zip the tool (no ROMs) into dist/ for itch.io
```

Windows install, generating a ROM, the NROM happy path, and the
discover/crash/replay workflow for other mappers:
[docs/HOWTO_WINDOWS.md](docs/HOWTO_WINDOWS.md).

## How it works

In short: a recursive-descent tracer follows the code from the reset, NMI and
IRQ vectors. It finds jump tables, computed jumps and the bank mapped at each
call. Each instruction then becomes a few Z80 instructions, packed into 32K
code banks. NES background tiles become V9990 patterns, sprites a cached
V9990 sprite pattern table, the APU the PSG. Mapper writes go to a runtime
that keeps the PRG, CHR and mirroring state.

Details, design decisions and limits: [docs/TECHNICAL.md](docs/TECHNICAL.md).

## License

nes2msxtr is released under the [MIT License](LICENSE). The license covers the
tools, runtime, test ROMs, documentation and boot picture in this repository.
It does not cover NES game images or the cartridges built from them: those
hold code and graphics translated from the original game and belong to its
copyright holders. Don't distribute converted cartridges.

See the disclaimer at the top of this file. NES is a trademark of Nintendo;
MSX is a trademark of MSX Licensing Corporation.

---

## Contributing

Contributions are welcome!

- ⭐ **Star** this repo to help others discover it
- 🐛 **Report bugs** via [Issues](https://github.com/neurohide/nes2msxtr/issues)
- 💡 **Suggest features** via [Issues](https://github.com/neurohide/nes2msxtr/issues)

---

## Support

If the project is useful to you, consider supporting development:

[![Buy Me a Coffee](assets/buymeacoffee.svg)](https://buymeacoffee.com/neurohide)
