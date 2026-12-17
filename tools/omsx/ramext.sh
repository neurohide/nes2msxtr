# Sourced by run.sh / view.sh with ROM set. A build that needs more mapper RAM
# than the FS-A1GT's 512K runs on a 1 MB variant of the same machine (a RAM
# cartridge would need a third slot: the game and the GFX9000 take both).
# The variant is derived from the installed machine file on first use; the
# 5-bit mapper read-back becomes 6 bits so that 64 segments are visible.
RAMEXT=""
MACHINE=Panasonic_FS-A1GT
REPORT="$(dirname "$ROM")/report.txt"
if [ -f "$REPORT" ]; then
    NEED=$(sed -n 's/.*(\([0-9]*\)K RAM needed.*/\1/p' "$REPORT" | head -1)
    if [ -n "$NEED" ] && [ "$NEED" -gt 512 ]; then
        MACHINE=Panasonic_FS-A1GT_1MB
        DEST="$HOME/.openMSX/share/machines/$MACHINE.xml"
        if [ ! -f "$DEST" ]; then
            for dir in /Applications/openMSX.app/Contents/Resources/share/machines \
                       /opt/homebrew/share/openmsx/machines /usr/share/openmsx/machines \
                       /usr/local/share/openmsx/machines; do
                if [ -f "$dir/Panasonic_FS-A1GT.xml" ]; then
                    mkdir -p "$(dirname "$DEST")"
                    sed 's|<size>512</size>|<size>1024</size>|;s|<MapperReadBackBits>5<|<MapperReadBackBits>6<|' \
                        "$dir/Panasonic_FS-A1GT.xml" > "$DEST"
                    break
                fi
            done
        fi
    fi
fi
