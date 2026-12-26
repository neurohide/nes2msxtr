#!/bin/sh
# macOS installer: nes2msxtr.app (the app, with the project in
# Contents/Resources/project) in a drag-to-Applications disk image.
# usage: installer/macos.sh [version] [rid]     rid: osx-arm64 (default) or osx-x64
# writes dist/nes2msxtr-<version>-<rid>.dmg
set -e
cd "$(dirname "$0")/.."
VERSION=${1:-1.10}
RID=${2:-osx-arm64}
# not in the project: an editor open on it restores any new csproj it finds, and
# files that turn up after the signing make the signature invalid
STAGE=$(mktemp -d)
APP=$STAGE/nes2msxtr.app
mkdir -p dist "$APP/Contents/MacOS" "$APP/Contents/Resources"

dotnet publish app/Nes2MsxTr.App -c Release -r "$RID" -p:Version="$VERSION" -o "$APP/Contents/MacOS"
python3 tools/package_tool.py --dir "$APP/Contents/Resources/project"
cp installer/icon.icns "$APP/Contents/Resources/"

cat > "$APP/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>nes2msxtr</string>
  <key>CFBundleDisplayName</key><string>nes2msxtr</string>
  <key>CFBundleIdentifier</key><string>net.nes2msxtr.app</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleExecutable</key><string>nes2msxtr-app</string>
  <key>CFBundleIconFile</key><string>icon</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
EOF

# ad-hoc signature: Apple silicon refuses to run unsigned code
xattr -cr "$APP"
codesign --force --deep -s - "$APP"
codesign --verify --deep --strict "$APP"
ditto -c -k --keepParent --norsrc "$APP" "dist/nes2msxtr-$VERSION-$RID.zip"

ln -s /Applications "$STAGE/Applications"
DMG=dist/nes2msxtr-$VERSION-$RID.dmg
LOCAL_DMG="${TMPDIR:-/tmp}/nes2msxtr-$VERSION-$RID-$$.dmg"
rm -f "$DMG" "$LOCAL_DMG"
hdiutil create -volname "nes2msxtr $VERSION" -srcfolder "$STAGE" -format UDZO -ov "$LOCAL_DMG"
cp "$LOCAL_DMG" "$DMG"
rm -f "$LOCAL_DMG"
rm -rf "$STAGE"
echo "wrote $DMG"
