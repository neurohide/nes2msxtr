# sourcerom

Put the NES ROM images you own here (iNES `.nes` files). They are ignored by
git and never distributed with this project.

`make ROM=romname` then builds `build/romname/romname.rom`. The README lists the
SHA-1 of each image the samples were tested with.

To rebuild every input, retain the resulting cartridges and capture snapshots,
run `python3 tools/batch_check.py -j 4 --capture-dir build/batch-run`. The
capture directory must not already exist. Each ROM gets a separate directory
containing its cartridge, report and screenshots at 6, 12, 20 and 30 emulated
seconds. The CSV and README list record capture errors separately from build
errors. These snapshots do not establish that every game screen was reached.
Snapshots with four or fewer RGB colors are flagged for review; a blank
transition can be normal and other rendering problems may not be detected.
On macOS openMSX runs hidden without taking foreground focus. To continue an
interrupted capture, repeat the command with `--resume` and the same directory.
Use `--skip-intro` to press Start and play briefly, capture at 12, 20, 30 and
45 seconds, and skip intro comparison. `--reuse-from build/previous-batch`
reuses unchanged cartridges from a previous capture while taking new images.

Optionally add `--reference-dir PATH` to compare each snapshot with a PNG at
the corresponding ROM-relative path, replacing `.nes` with `.png`. An exact
RGB pixel match is reported as `Exact match`; a different image needs manual
review and is not proof of a faulty intro. Missing references are reported
explicitly. Store reference images and generated screenshots locally only.
