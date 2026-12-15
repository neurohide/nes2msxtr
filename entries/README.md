# Jump targets

Each file is named `entries.<sha1>.txt`, where `<sha1>` is the SHA-1 of the
entire NES image. Builds, discovery and interactive play share this folder even when you move or rename a ROM. Each line contains a hexadecimal bank and address. A dash denotes fixed memory. The release ZIP and installers include every generated list.

## Learning results

The [95-ROM learning report](../sourcerom/entry-learning.csv) compares standard
build warnings before and after saving targets. It covers 84 ROMs with unresolved
banked calls and 11 additional profiles. Each JIT trial used attract mode and
scripted play for the duration shown per run. Miss counts combine both runs
and are shown only for accepted trials. A missing target in these short runs
can still appear later in the game.

## Entry files

| Game | ROM image in `sourcerom/` | Entry file |
|---|---|---|
| Adventures of Bayou Billy, The | `Europe/Adventures of Bayou Billy, The (E).nes` | `entries.02e465c3bfa628c6ce92cbe06199eee78d2781e3.txt` |
| Adventures of Bayou Billy, The | `USA/Adventures of Bayou Billy, The (U).nes` | `entries.7ebcfdc5cebfcd64bb371ede1af42e1b36a7e3e1.txt` |
| Banana Dash demo | `bananadashdemo.nes` | `entries.581be5540c4765a6275f44c8d791eedd26563f9e.txt` |
| Bubble Bobble | `Bubble Bobble (USA).nes` | `entries.b220cb06a7e23c55a982fd75b32554d0bf511b7b.txt` |
| Castlevania | `Castlevania (USA) (Rev 1).nes` | `entries.4e3ef47de86a941c37359bb3acfa5542a0fa7876.txt` |
| Castlevania | `Europe/Castlevania (E).nes` | `entries.5c5a8a860df86e18eb40c992042e264d39050e6c.txt` |
| Castlevania | `USA/Castlevania (U) (PRG 0).nes` | `entries.a31b8bd5b370a9103343c866f3c2b2998e889341.txt` |
| Castlevania | `USA/Castlevania (U) (PRG 1).nes` | `entries.0d6e5910d09cba12fb8b61123e6f3087a90f503c.txt` |
| Contra | `contra.nes` | `entries.c9ea66bb7cb30ad5343f1721b1d4d3219859319b.txt` |
| Donkey Kong Jr. | `Donkey Kong Jr. (World) (Rev 1).nes` | `entries.25351a86888fb964f0ba57294e6ce64fa63b227c.txt` |
| Double Dragon II | `Double Dragon II - The Revenge (USA) (Rev 1).nes` | `entries.457bf2438e11aa86947e5911c24f7075a9eceaeb.txt` |
| DuckTales | `DuckTales (USA).nes` | `entries.e2004d265e44e851f3c6053314af62a05fc4a595.txt` |
| Excitebike | `Excitebike (Japan, USA) (En).nes` | `entries.8e807f8aa465891affc51939687009b36943aade.txt` |
| Felix the Cat | `Felix the Cat (USA) (Hudson).nes` | `entries.37fa1b70e63eca4f81681ffa7538e381d41020e4.txt` |
| Fist of the North Star | `USA/Fist of the North Star (U).nes` | `entries.10d6d3500aba774a5ecb1f5b938768bb0540f8e5.txt` |
| Freedom Force | `USA/Freedom Force (U) [!].nes` | `entries.e1e78e9bb58859b9b7e2e6990c491b6473a89add.txt` |
| Guardian Legend | `Guardian Legend, The (USA).nes` | `entries.9b763c36f0fcfb983083ca7b2fad4550dacd8dcb.txt` |
| Gun.Smoke | `Gun.Smoke (USA).nes` | `entries.57daceeb93cb53c27661a02d8f8e8345b708b632.txt` |
| Jackal | `Jackal (USA).nes` | `entries.c0067eb00e9f1f82561e9a96a5c2b7e22cee806c.txt` |
| Kung Fu | `Kung Fu (Japan, USA) (En).nes` | `entries.b36ece8fc8330c36716a7eb19874c31fc5f14287.txt` |
| Lee Trevino's Fighting Golf | `USA/Lee Trevino's Fighting Golf (U).nes` | `entries.8bfb8264e8af94364e89b3b4c52f09b87d6dcbfc.txt` |
| Maniac Mansion | `Maniac Mansion (USA).nes` | `entries.a421c563742f5f33bcf922b065ad5ed3d969977a.txt` |
| Mega Man 2 | `Mega Man 2 (USA).nes` | `entries.54d53b46b961ba8b80ef57309bb0d78995d740a2.txt` |
| Motor City Patrol | `USA/Motor City Patrol (U).nes` | `entries.8f3babf76eebbd523877105fb74514c2f4169693.txt` |
| Ninja Gaiden 2 - The Dark Sword of Chaos | `USA/Ninja Gaiden 2 - The Dark Sword of Chaos (U) (Prototype).nes` | `entries.844db3125888a310c28d3dcac93e822efa2b347a.txt` |
| Ninja Gaiden 2 - The Dark Sword of Chaos | `USA/Ninja Gaiden 2 - The Dark Sword of Chaos (U).nes` | `entries.b1796660e4a4cefc72181d4bf4f97999bc048a77.txt` |
| Ninja Gaiden III | `Ninja Gaiden III - The Ancient Ship of Doom (USA).nes` | `entries.6958358c4a554bdc6d4f8571f83829989d0bb018.txt` |
| Nova | `nova.nes` | `entries.b6b07ee76492ed475f39167c89b342353f999231.txt` |
| Pro Wrestling | `Pro Wrestling (USA).nes` | `entries.ac1a0ec1ae03355aa871657f309878bdb010b097.txt` |
| Rampage | `Rampage (USA).nes` | `entries.f4bcdb31b2280469b4761067d4a30c0ddbb031f0.txt` |
| Rush'n Attack | `Europe/Rush'n Attack (E).nes` | `entries.cd86f567ac9da6c1c44d5008df2d2a0dae2b1f49.txt` |
| Rush'n Attack | `USA/Rush'n Attack (U).nes` | `entries.d3040c8f4abd0ff200b0504fed3b33a792eef162.txt` |
| Sesame Street 123 | `USA/Sesame Street 123 (U).nes` | `entries.d8154a3cd8f7216cabe8a4c2f676dc60348d9a28.txt` |
| Sesame Street ABC | `USA/Sesame Street ABC (U) [a1].nes` | `entries.8728824b1ff9207ff670214afa84cc10ff31b6d7.txt` |
| Sesame Street ABC | `USA/Sesame Street ABC (U) [a2].nes` | `entries.63561738bbb9893a96640e2da68630268512c4b5.txt` |
| Sesame Street ABC | `USA/Sesame Street ABC (U).nes` | `entries.27d87117338458218ecb8b9d003c88dfc6a01abf.txt` |
| Shadow Warriors 2 | `Europe/Shadow Warriors 2 (E) [!].nes` | `entries.5e982f48c34582d64ddbad559b8f29e66fe14528.txt` |
| Super Contra | `Super Contra (Japan).nes` | `entries.92fbbb836cc34ce16b80641b78d3a1254561cc48.txt` |
| Super Mario Bros. 2 | `Super Mario Bros. 2 (USA) (Rev 1).nes` | `entries.0dde824764daba70217e6167d01f202fb1666cb0.txt` |
| Super Mario Bros. 3 | `Super Mario Bros. 3 (USA) (Rev 1).nes` | `entries.a25d2dcbf6ec3634a84318bfe2cfe28d5331d815.txt` |
| Super Off Road | `Ivan 'Ironman' Stewart's Super Off Road (USA).nes` | `entries.fd7d5561a88f69c900c3fd71a95bcdba4296a11a.txt` |
| Toki | `Toki (USA).nes` | `entries.8b37754e3a6cb732269fc8fb7151ec9b16153f4c.txt` |
| Vindicators | `USA/Vindicators (U).nes` | `entries.adfd9a5a460ae619da2abf5af6acc75231732b36.txt` |
| Wacky Races | `Wacky Races (USA).nes` | `entries.b784f3f000574172ea78ed0ca5bcf18490cd7e3b.txt` |
| Zombie Nation | `Zombie Nation (USA).nes` | `entries.ea63840b39029b57e249be2a83624d0b9dc94ea7.txt` |
