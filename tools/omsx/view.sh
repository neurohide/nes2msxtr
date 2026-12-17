#!/bin/sh
# usage: view.sh game.rom out_dir [replay.omr]  -- runs the cartridge in openMSX
# (FS-A1GT + GFX9000) with crash recording; with a replay, plays it back
# headless and reports where it stopped.
ROM="$1"; OUT="$2"; REPLAY="$3"
if [ -z "$OPENMSX" ]; then     # the macOS app, else openmsx on the PATH
    OPENMSX=/Applications/openMSX.app/Contents/MacOS/openmsx
    [ -x "$OPENMSX" ] || OPENMSX=openmsx
fi
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/ramext.sh"
# labels of the cartridge being run: the copy saved with a replay, if any
LBL="$OUT/game.lbl"
[ -n "$REPLAY" ] && [ -f "${REPLAY%.omr}.lbl" ] && LBL="${REPLAY%.omr}.lbl"
lbl() { grep "^$1:" "$LBL" | sed 's/.*\$/0x/'; }
export NES2MSX_OUT="$(cd "$OUT" && pwd)" NES2MSX_ROM="$(cd "$(dirname "$ROM")" && pwd)/$(basename "$ROM")"
if [ -f "$OUT/rom.sha1" ]; then
    ENTRIES="$(cd "$HERE/../.." && pwd)/entries"
    mkdir -p "$ENTRIES" || exit 1
    export NES2MSX_ENTRIES="$ENTRIES/entries.$(cat "$OUT/rom.sha1").txt"
fi
export NES2MSX_CRASH="$(lbl crash)" NES2MSX_BADADDR="$(lbl bad_addr)" NES2MSX_CURBANK="$(lbl cur_bank)"
export NES2MSX_BADBANK="$(lbl bad_bank)"
if [ -z "$REPLAY" ]; then
    exec "$OPENMSX" -machine "${MACHINE:-Panasonic_FS-A1GT}" -ext gfx9000 -carta "$ROM" -romtype ASCII16 $RAMEXT \
        -script "$HERE/view.tcl"
fi
export NES2MSX_REPLAY="$(cd "$(dirname "$REPLAY")" && pwd)/$(basename "$REPLAY")"
"$OPENMSX" -machine "${MACHINE:-Panasonic_FS-A1GT}" -ext gfx9000 -carta "$ROM" -romtype ASCII16 $RAMEXT \
    -script "$HERE/replay.tcl" 2>&1 | grep -E '^replay|^  |rror'

openmsx -machine "${MACHINE:-Panasonic_FS-A1GT}" -ext gfx9000 -carta supermariones.rom -romtype ASCII16 -ext ram 1024mb
