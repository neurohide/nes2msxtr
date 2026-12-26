# Changelog

## 1.10 (2026-12-26)

Convert your games again to get these changes: the runtime is part of every
cartridge.

### New

- **RAM size of the MSX.** Every game that can now fits in the 512K of a plain
  FS-A1GT. When the translated code of a game does not fit, the code
  that probably runs least is left to the interpreter: the game plays the same,
  but may be slower. If your turboR has 1 MB, tick **1 MB RAM** in the app, or
  use `RAM_KB=1024` with `make` and `--ram-kb 1024` with `tools/nes2msxtr.py`.
  The games that gain from it are listed below.
- `tools/level_check.py` tests a converted game inside its levels, not only in
  its first minute.

### Fixed

- Hammerin' Harry (E), Mig-29, Silent Service, Bee 52, Snake Rattle'n Roll,
  Wheel of Fortune, Gauntlet 2 and Red October no longer freeze. Bee 52 and Red
  October are still slow.
- Mega Man 5, the Mega Man 3 prototype and Battletoads Double Dragon no longer
  crash in the places where they did.
- More game code is found and translated, so many games run faster, among them
  Wizardry - The Knight of Diamonds, Rampart, Terminator, McDonaldland, Baseball
  Stars 2 and Elite (E).
- The **seconds** and **rounds** boxes of the app show the whole number.
- The app finds the converted games of ROMs in folders, and puts them in the same
  folder of the output folder with their whole name. Before, the versions of a
  game from different folders replaced each other.

### Games recommended with 1 MB

Until now the converter used as much RAM as a game asked for, and 81 games of
the test library asked for more than 512K. 74 of them now fit. Many run as well
as with 1 MB, or nearly so. The games in these two tables are clearly slower at
512K, so choose 1 MB for them if you have it.

The numbers say how long the game takes compared with a NES: 1.0 is full speed,
2.0 is twice as long. They come from up to three places in each game, played in
openMSX for 45 seconds. "Over" means that the game was even slower than that
when the time ran out. A star means that at least one of the places gave no
number, because the game stopped or did not read the joypad for 20 seconds.

With 1 MB these run at up to twice the time of a NES on average:

| Game | 512K | 1 MB |
|---|---|---|
| AD&D Dragon Strike (U) | 1.7 to 4.1 | 1.2 to 2.0 |
| Baseball Stars 2 (U) | 1.1 to 2.2 | 1.1 to 1.2 |
| Big Nose Freaks Out (U) | 1.4 to 3.4 | 1.2 to 1.6 |
| Big Nose Freaks Out (U, Aladdin) | 2.8 to 3.5 | 1.5 to 1.7 |
| Bionic Commando (E) | 3.9 to 4.3 | 1.5 to 1.9 |
| Bionic Commando (U) | 3.9 to 4.4 | 1.5 to 1.7 |
| Captain America and the Avengers (U) | 1.6 to 2.0 | 1.1 to 1.2 |
| Double Dare (U) | over 4.5 | 1.2 to 2.2 |
| Earth Bound (U, Prototype) | 1.7 to 1.8 | 1.3 |
| Earth Bound Zero (Neo Demiforce v1.01 Hack-1) (U) | 1.4 to 2.7 | 1.2 to 1.5 |
| Earth Bound Zero (Neo Demiforce v1.01 Hack-2) (U) | 1.4 to 2.7 | 1.2 to 1.5 |
| Elite (E) | 3.4 to over 4.5 | 1.6 to 1.8 |
| F-117a Stealth Fighter (U) | 1.3 to 4.3 | 1.1 to 2.4 |
| F-15 Strike Eagle (U) | 1.2 to over 4.5 | 1.1 to 1.9 |
| Final Fantasy (U) | 1.3 to 1.7 | 1.1 to 1.5 |
| Linus Spacehead's Cosmic Crusade (U, Aladdin) | 1.2 to 1.4 | 1.0 to 1.1 |
| Little Samson (U) | 1.5 to 1.9 | 1.1 to 1.5 |
| Mega Man 2 (E) | 1.6 to 1.8 | 1.1 to 1.4 |
| Mega Man 2 (U) | 1.6 to 1.8 | 1.1 to 1.4 |
| Phantom Fighter (U) | 1.9 to 3.1 | 1.6 to 2.3 |
| Strider (U) | 1.6 to 2.2 | 1.0 to 1.1 |
| Tecmo Super Bowl (U) | 1.9 to 2.1 | 1.6 |
| The Rocketeer (U) | 1.1 to 1.4 | 1.0 |
| Yoshi's Cookie (U) | 1.1 to 3.4 | 1.0 to 1.1 |

These are clearly faster with 1 MB, but still slow:

| Game | 512K | 1 MB |
|---|---|---|
| Bases Loaded 4 (U) | over 9.0 | over 4.5 |
| Battletoads (E) | over 15.0 | over 6.4 |
| Battletoads Double Dragon (E) | over 9.0 | over 9.0 |
| Battletoads Double Dragon (U) | over 6.4 | 4.2 to over 15.0 |
| Cowboy Kid (U) | 2.6 to over 4.5 | 2.3 to 3.8 |
| Dirty Harry (U) | 3.3 to 4.3 | 2.1 to 2.5 |
| Krusty's Fun House (E) | over 4.5 | over 4.5 |
| Krusty's Fun House (U) | 4.1 to over 9.0 | 2.6 to over 6.4 |
| Mega Man 3 (U) | over 4.5 | 2.4 to 2.6 |
| Mega Man 3 (U, Prototype) | over 4.5 | 2.6 to 3.4 |
| Mega Man 5 (U) | over 6.4 | 2.6 to 3.2 |
| Micro Machines (UE, Aladdin) | 1.9 to 3.4 | 1.5 to 4.1 |
| Might and Magic (U) | 1.4 to over 6.4 | 1.0 to over 6.4 |
| Overlord (U) | 4.1 to over 4.5 | 2.2 to 3.1 |
| RC Pro-Am 2 (U) | over 6.4 | 3.7 to over 4.5 |
| Solar Jetman - Hunt for the Golden Warpship (E) | 3.2 to over 6.4 | 1.6 to 2.4 |
| Solar Jetman - Hunt for the Golden Warpship (U) | over 9.0 | 1.7 to 2.4 |
| Star Trek - 25th Anniversary (U) \* | over 15.0 | 1.2 to over 9.0 |
| Super Mario Bros 3 (E) | 4.1 to 4.3 | 3.2 to 3.3 |
| The Simpsons - Bartman Meets Radioactive Man (U) | over 4.5 | 3.2 to over 4.5 |
| Ultima - Warriors of Destiny (U) | 2.1 to over 4.5 | 2.1 to 3.1 |
| Ultimate Air Combat (U) | over 4.5 | 2.0 to 2.8 |
| Ultimate Stuntman (U) | 3.1 to over 6.4 | 2.8 to 3.9 |
| Wizards & Warriors 3 (U) | over 9.0 | 3.5 to 4.0 |

Other large games were measured too and gain little from 1 MB, for example
Destiny of an Emperor, The Legend of Zelda, Faxanadu, Dragon Warrior 2,
Crystalis, Battle Chess and Shatterhand. Leave those at 512K.

### Games that need more than 512K

These do not fit in 512K whatever you choose, and need the 1 MB machine:
Kirby's Adventure (all three versions), Mega Man 4 (U and E), Mega Man 6 and
AD&D Pool of Radiance.

### Known problems

- Attack of the Killer Tomatoes (U) can stop with an error between the
  introduction and the first level. The game gives itself six frames to load the
  level, and the MSX takes longer. Its levels have no background, as in 1.9.
- The title picture of Knight Rider (U) flickers, as in 1.9.
- Phantom Fighter and The Simpsons - Bartman Meets Radioactive Man fitted in 512K
  before too, but are 10 to 20% slower there than they were.
- Robin Hood - Prince of Thieves stops with an error in two of the three places
  tested, and 3-in-1 (E) in all three. Both did so before these changes.
