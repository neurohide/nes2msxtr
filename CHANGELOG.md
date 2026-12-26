# Changelog

## Unreleased

Convert your games again to get these changes: the runtime is part of every
cartridge.

### New

- **RAM size of the MSX.** Every game that can now fits in the 512K of a plain
  FS-A1GT. When the translated code of a game does not fit, the code the
  converter is least sure about is left to the interpreter: the game plays the
  same, but slower. If your turboR has 1 MB, tick **1 MB RAM** in the app, or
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

### Games recommended with 1 MB

Until now the converter used as much RAM as a game asked for, and 81 games of
the test library asked for more than 512K. 74 of them now fit, but most of those
run slower at 512K than they did with a RAM expansion, so choose 1 MB for the
games listed here if you have it.

The numbers say how long the game takes compared with a NES: 1.0 is full speed,
2.0 is twice as long. They come from up to three places in each game, played in
openMSX for 45 seconds. "Over" means that the game was even slower than that
when the time ran out. A star means that at least one of the places gave no
number, because the game stopped or did not read the joypad for 20 seconds.

With 1 MB these run at up to twice the time of a NES on average:

| Game | 512K | 1 MB |
|---|---|---|
| AD&D Dragon Strike (U) | 1.4 to 2.4 | 1.2 to 2.0 |
| Best of the Best Championship Karate (U) | 1.9 to 2.4 | 1.4 to 2.2 |
| Big Nose Freaks Out (U) | 3.7 to over 9.0 | 1.2 to 1.6 |
| Big Nose Freaks Out (U, Aladdin) | over 9.0 | 1.5 to 1.7 |
| Big Nose the Caveman (U) | 3.8 to over 6.4 | 1.2 to 1.4 |
| Bionic Commando (E) | over 4.5 | 1.5 to 1.9 |
| Bionic Commando (U) | over 4.5 | 1.5 to 1.7 |
| Captain America and the Avengers (U) | 1.7 to 2.0 | 1.1 to 1.2 |
| Crystalis (U, Prototype) | 1.0 to 1.5 | 1.0 to 1.1 |
| Destiny of an Emperor (U) | 3.7 to 4.4 | 1.1 to 1.5 |
| Double Dare (U) | over 6.4 | 1.2 to 2.2 |
| Earth Bound (U, Prototype) | 2.5 to 2.6 | 1.3 |
| Earth Bound Zero (Neo Demiforce v1.01 Hack-1) (U) | 2.0 to 2.8 | 1.2 to 1.5 |
| Earth Bound Zero (Neo Demiforce v1.01 Hack-2) (U) | 2.0 to 2.8 | 1.2 to 1.5 |
| Elite (E) | 2.2 to 3.9 | 1.6 to 1.8 |
| F-117a Stealth Fighter (U) | 1.7 to over 15.0 | 1.1 to 2.4 |
| Ikari Warriors 2 - Victory Road (U) | over 6.4 | 1.5 to 1.9 |
| Linus Spacehead's Cosmic Crusade (U, Aladdin) \* | 2.9 to 3.2 | 1.0 to 1.1 |
| Little Samson (U) | 2.6 to 3.9 | 1.1 to 1.5 |
| Mega Man 2 (E) | over 4.5 | 1.1 to 1.4 |
| Mega Man 2 (U) | over 4.5 | 1.1 to 1.4 |
| NES Open Tournament Golf (U) | 1.5 to 3.8 | 1.2 to 2.2 |
| Phantom Fighter (U) | 2.4 to 3.8 | 1.6 to 2.3 |
| Princess Tomato in Salad Kingdom (U) | 1.8 to 2.9 | 1.0 to 1.1 |
| Robin Hood - Prince of Thieves (U) \* | over 4.5 | 1.5 |
| Space Shuttle Project (U) | 1.3 to 1.7 | 1.0 to 1.1 |
| Startropics (U) | 3.4 | 1.0 |
| Startropics 2 - Zoda's Revenge (U) | 3.6 to 3.7 | 1.0 |
| Strider (U) | 2.5 to 3.9 | 1.0 to 1.1 |
| Tecmo Super Bowl (U) | 2.3 to 2.4 | 1.6 |
| The Miracle Piano Teaching System (U) | over 4.5 | 1.2 to 1.4 |
| The Rocketeer (U) | 1.4 to 2.8 | 1.0 |
| Ultima - Quest of the Avatar (U) | 1.2 to 1.3 | 1.0 to 1.1 |

These are clearly faster with 1 MB, but still slow:

| Game | 512K | 1 MB |
|---|---|---|
| Aladdin (E) | over 15.0 | over 9.0 |
| Bases Loaded 3 (U) | 3.8 to over 6.4 | 3.6 to over 4.5 |
| Bases Loaded 4 (U) | over 9.0 | over 4.5 |
| Battletoads (E) | over 15.0 | over 6.4 |
| Battletoads (U) | over 15.0 | over 4.5 |
| Battletoads Double Dragon (E) | over 15.0 | over 9.0 |
| Battletoads Double Dragon (U) | over 15.0 | 4.2 to over 15.0 |
| Bonk's Adventure (U) | over 4.5 | 2.3 to over 4.5 |
| Cowboy Kid (U) | 4.0 to over 6.4 | 2.3 to 3.8 |
| Crash'n The Boys Street Challenge (U) | 2.1 to 3.5 | 1.7 to 3.1 |
| Day Dreamin' Davey (U) | 2.5 to 3.5 | 2.0 to 2.6 |
| Dirty Harry (U) | 3.6 to 4.4 | 2.1 to 2.5 |
| Greg Norman's Golf Power (U) \* | 2.4 | 1.9 to 2.3 |
| Ironsword - Wizards & Warriors 2 (E) | over 6.4 | over 4.5 |
| Krusty's Fun House (E) | over 4.5 | over 4.5 |
| Krusty's Fun House (U) | over 4.5 | 2.6 to over 6.4 |
| Mega Man 3 (U) | over 4.5 | 2.4 to 2.6 |
| Mega Man 3 (U, Prototype) | over 4.5 | 2.6 to 3.4 |
| Mega Man 5 (U) | over 9.0 | 2.6 to 3.2 |
| Micro Machines (UE, Aladdin) | over 4.5 | 1.5 to 4.1 |
| Might and Magic (U) | over 6.4 | 1.0 to over 6.4 |
| Overlord (U) | over 4.5 | 2.2 to 3.1 |
| RC Pro-Am 2 (U) | over 6.4 | 3.7 to over 4.5 |
| Solar Jetman - Hunt for the Golden Warpship (E) | over 4.5 | 1.6 to 2.4 |
| Solar Jetman - Hunt for the Golden Warpship (U) | over 9.0 | 1.7 to 2.4 |
| Star Trek - 25th Anniversary (U) \* | over 15.0 | 1.2 to over 9.0 |
| Super Mario Bros 3 (E) | over 4.5 | 3.2 to 3.3 |
| Super Mario Bros 3 (U) (PRG 0) | over 4.5 | 3.3 to 3.7 |
| Super Mario Bros 3 (U) (PRG 1) | over 4.5 | 2.8 to 3.5 |
| Teenage Mutant Hero Turtles 2 (E) | over 4.5 | 4.2 to over 4.5 |
| Teenage Mutant Ninja Turtles 2 (U) | over 4.5 | 4.0 to over 4.5 |
| The Fantastic Adventures of Dizzy (UE, Aladdin) | 2.7 to 3.5 | 1.9 to 2.4 |
| The Simpsons - Bartman Meets Radioactive Man (U) | 4.4 to over 4.5 | 3.2 to over 4.5 |
| Ultima - Warriors of Destiny (U) \* | over 15.0 | 2.1 to 3.1 |
| Ultimate Stuntman (U) | over 6.4 | 2.8 to 3.9 |
| Wizards & Warriors 3 (U) | over 9.0 | 3.5 to 4.0 |

Other large games were measured too and gain little or nothing from 1 MB, for
example The Legend of Zelda, Faxanadu, Dragon Warrior 2, Crystalis, Shatterhand
and Wario's Woods. Ultimate Air Combat and Micro Machines (U) were even
slower with it. Leave those at 512K.

### Games that need more than 512K

These do not fit in 512K whatever you choose, and need the 1 MB machine:
Kirby's Adventure (all three versions), Mega Man 4 (U and E), Mega Man 6 and
AD&D Pool of Radiance.

### Known problems

- Destiny of an Emperor, Phantom Fighter and Greg Norman's Golf Power fitted in
  512K before too, but are slower there than they were: about three times for
  the first, 1.4 and 1.8 times for the others. With 1 MB the first two run
  about as before.
- Robin Hood - Prince of Thieves stops with an error in two of the three places
  tested, and 3-in-1 (E) in all three. Both did so before these changes.
