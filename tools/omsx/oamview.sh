#!/bin/sh
# usage: oamview.sh game.rom out_dir  -- like view.sh, plus F10 = OAM/RAM dump
ROM="$1"; OUT="$2"
OPENMSX=${OPENMSX:-/Applications/openMSX.app/Contents/MacOS/openmsx}
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/ramext.sh"
lbl() { grep "^$1:" "$OUT/game.lbl" | sed 's/.*\$/0x/'; }
export NES2MSX_OUT="$(cd "$OUT" && pwd)" NES2MSX_ROM="$(cd "$(dirname "$ROM")" && pwd)/$(basename "$ROM")"
export NES2MSX_CRASH="$(lbl crash)" NES2MSX_BADADDR="$(lbl bad_addr)" NES2MSX_CURBANK="$(lbl cur_bank)" NES2MSX_BADBANK="$(lbl bad_bank)"
exec "$OPENMSX" -machine "${MACHINE:-Panasonic_FS-A1GT}" -ext gfx9000 -carta "$ROM" -romtype ASCII16 $RAMEXT \
    -script "$HERE/view.tcl" -script "$HERE/oamdump.tcl"
