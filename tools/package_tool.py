#!/usr/bin/env python3
"""Zip nes2msxtr itself (tools, runtime, testrom, docs, app, Makefile, deps
scripts) for itch.io. Carries no NES ROMs: sourcerom/, build/ and dist/
are left out; sourcerom/ and published/ go in empty.

usage: package_tool.py [version]
       package_tool.py --dir DEST     copy the same files into DEST (installers)
       package_tool.py --win-portable VERSION PUBLISH_DIR
"""
import os, shutil, sys, zipfile
from entry_store import migrate_all

PATHS = ["tools", "runtime", "testrom", "docs", "entries", "assets", "app", "installer",
         "Makefile", "README.md", "CHANGELOG.md", "LICENSE"]
SKIP_EXT = (".pyc", ".nes", ".rom", ".o", ".lbl")
SKIP_DIR = {"__pycache__", "bin", "obj"}
EMPTY_DIRS = ["sourcerom", "published"]     # for the user's ROMs and the converted cartridges

def files():
    migrate_all()
    for base in PATHS:
        if os.path.isfile(base):
            yield base
            continue
        for root, dirs, fs in os.walk(base):
            dirs[:] = [d for d in dirs if d not in SKIP_DIR]
            for f in fs:
                if f != ".DS_Store" and not f.startswith("._") and not f.lower().endswith(SKIP_EXT):
                    yield os.path.join(root, f)

def to_dir(dest):
    for d in EMPTY_DIRS:
        os.makedirs(os.path.join(dest, d), exist_ok=True)
    for p in files():
        os.makedirs(os.path.join(dest, os.path.dirname(p)), exist_ok=True)
        shutil.copy2(p, os.path.join(dest, p))
    print(f"copied the project into {dest}")

def main(version="1.10", win_publish=None):
    os.makedirs("dist", exist_ok=True)
    name = f"nes2msxtr-{version}"
    prefix = ""
    if win_publish:
        exe = os.path.join(win_publish, "nes2msxtr-app.exe")
        if not os.path.isfile(exe):
            sys.exit(f"Missing self-contained Windows executable: {exe}")
        prefix = name + "-win-x64/"
        name += "-win-x64-portable"
    zpath = os.path.join("dist", name + ".zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        if win_publish:
            z.write(exe, prefix + "nes2msxtr-app.exe")
        for d in EMPTY_DIRS:
            zi = zipfile.ZipInfo(prefix + d + "/")
            zi.external_attr = (0o40755 << 16) | 0x10      # a directory, rwxr-xr-x
            z.writestr(zi, "")
        for p in files():
            z.write(p, prefix + p)
    print(f"wrote {zpath}")

if __name__ == "__main__":
    if sys.argv[1:2] == ["--dir"]:
        to_dir(sys.argv[2])
    elif sys.argv[1:2] == ["--win-portable"]:
        main(sys.argv[2], sys.argv[3])
    else:
        main(*sys.argv[1:])
