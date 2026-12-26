#!/bin/sh
# usage: run.sh game.rom out_dir seconds  -- boots the cartridge on an emulated
# Panasonic FS-A1GT (MSX turboR) with a GFX9000, dumps RAM/VRAM and a screenshot.
# NES2MSX_PLAY=1 in the environment plays it (Start, run right, jump, fire;
# 2: Start every 4 s up to 40 s first, for games with an intro and menus);
# NES2MSX_POKE="32=09,30=02" keeps NES RAM bytes at those values (hex).
# NES2MSX_SCRIPT: another openMSX script to load in a hidden run (level_check.py).
# On macOS it runs hidden: no window, Dock icon, focus or sound. NES2MSX_HIDDEN=0
# shows it, 1 makes a hidden run that is not possible an error.
ROM="$1"; OUT="$2"; SECS="${3:-12}"
if [ -z "$OPENMSX" ]; then     # the macOS app, else openmsx on the PATH
    OPENMSX=/Applications/openMSX.app/Contents/MacOS/openmsx
    [ -x "$OPENMSX" ] || OPENMSX=openmsx
fi
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/ramext.sh"
mkdir -p "$OUT"
APP="${OPENMSX%/Contents/MacOS/openmsx}"
if [ "$(uname -s)" != Darwin ] || [ "$APP" = "$OPENMSX" ] || [ ! -d "$APP" ]; then
    if [ "$NES2MSX_HIDDEN" = 1 ]; then
        echo "Hidden capture requires a macOS openMSX app bundle" >&2
        exit 1
    fi
    NES2MSX_HIDDEN=0
fi
if [ "${NES2MSX_HIDDEN:-1}" = 1 ]; then
    # an agent copy of the app (LSUIElement: no Dock icon, never in front)
    AGENT="${TMPDIR:-/tmp}/nes2msxtr-openmsx-$(stat -f %m "$OPENMSX").app"
    if [ ! -d "$AGENT" ]; then
        NEW="$(mktemp -d "${TMPDIR:-/tmp}/nes2msxtr-openmsx.XXXXXX")/a.app"
        mkdir -p "$NEW/Contents/MacOS"
        cp "$APP/Contents/Info.plist" "$NEW/Contents/"
        ln -s "$APP/Contents/Resources" "$NEW/Contents/Resources"
        cp "$OPENMSX" "$NEW/Contents/MacOS/openmsx"
        plutil -replace LSUIElement -bool true "$NEW/Contents/Info.plist"
        plutil -replace CFBundleIdentifier -string local.nes2msxtr.openmsx "$NEW/Contents/Info.plist"
        codesign -f -s - "$NEW" 2>/dev/null
        [ -d "$AGENT" ] || mv "$NEW" "$AGENT"
    fi
    OUT="$(cd "$OUT" && pwd)"
    ROM="$(cd "$(dirname "$ROM")" && pwd)/$(basename "$ROM")"
    open -gjWn -a "$AGENT" --env SDL_MAC_BACKGROUND_APP=1 --env "NES2MSX_OUT=$OUT" --env "NES2MSX_SECS=$SECS" \
        --env "NES2MSX_SCREEN_TIMES=$NES2MSX_SCREEN_TIMES" --env "NES2MSX_PID_FILE=$OUT/omsx.pid" \
        --env "NES2MSX_PLAY=$NES2MSX_PLAY" \
        --stdout "$OUT/omsx.log" --stderr "$OUT/omsx.err" \
        --args -machine "$MACHINE" -ext gfx9000 -carta "$ROM" -romtype ASCII16 $RAMEXT \
        -script "$HERE/run.tcl" ${NES2MSX_SCRIPT:+-script "$NES2MSX_SCRIPT"} &
    PID=$!
    i=0
    while kill -0 "$PID" 2>/dev/null && [ "$i" -lt 120 ]; do sleep 1; i=$((i+1)); done
    if kill -0 "$PID" 2>/dev/null; then
        if [ -f "$OUT/omsx.pid" ]; then
            APP_PID="$(cat "$OUT/omsx.pid")"
            if ps -p "$APP_PID" -o command= | grep -F -- "$ROM" >/dev/null; then
                kill "$APP_PID" 2>/dev/null
            fi
        fi
        kill "$PID" 2>/dev/null
        echo "Hidden openMSX run timed out" >&2
        exit 1
    fi
    wait "$PID"
    exit $?
fi
NES2MSX_OUT="$(cd "$OUT" && pwd)" NES2MSX_SECS="$SECS" "$OPENMSX" -machine "${MACHINE:-Panasonic_FS-A1GT}" \
    -ext gfx9000 -carta "$ROM" -romtype ASCII16 $RAMEXT -script "$HERE/run.tcl" > "$OUT/omsx.log" 2>&1 &
PID=$!
i=0
while kill -0 $PID 2>/dev/null && [ $i -lt 120 ]; do sleep 1; i=$((i+1)); done
kill $PID 2>/dev/null; sleep 1; kill -9 $PID 2>/dev/null
grep -i -E "warning|error" "$OUT/omsx.log"
exit 0
