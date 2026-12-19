"""Reference screenshots of a NES ROM from Mesen 2 or FCEUX, for comparing with
the MSX build.

usage: nes_ref.py game.nes out_dir [seconds ...]   (default 6 12 20 30)
Writes out_dir/ref-<s>s.png, taken after that many seconds of emulated time.
Mesen 2 (~/Applications/Mesen.app, or $NES2MSX_MESEN) runs headless with
--testrunner: no window, ~5x real time. FCEUX is the fallback; it hangs or
aborts now and then.
FCEUX only advances frames when the process stays awake, hence caffeinate and
unthrottled speed. On macOS it runs inside a generated agent app (background_app)
so nothing comes to the foreground.
"""
import os
import shutil
import subprocess
import sys
import tempfile

# the input of omsx/run.tcl NES2MSX_PLAY=1, so both runs get as far: Start
# at 8 and 9.5 s, then right held, A and B pressed every 0.9 s. A and B are
# the emulator's names for those buttons.
PAD = """
local shots = {%s}
local play = %s
local frame = 0
local function pad(t)
  local p = {}
  if not play then return p end
  if (t >= 8 and t < 8.3) or (t >= 9.5 and t < 9.8) then p.start = true end
  if t >= 12 then p.right = true end
  if t >= 12.5 then
    local u = (t - 12.5) %% 0.9
    if u < 0.45 then p[A] = true end
    if u >= 0.2 and u < 0.4 then p[B] = true end
  end
  return p
end
"""

MESEN_LUA = """local A, B = "a", "b"
""" + PAD + """
local i = 1
emu.addEventCallback(function() emu.setInput(pad(frame / 60), 0) end, emu.eventType.inputPolled)
emu.addEventCallback(function()
  frame = frame + 1
  if frame >= shots[i] * 60 then
    local f = io.open("%s/ref-" .. shots[i] .. "s.png", "wb")
    f:write(emu.takeScreenshot()); f:close()
    i = i + 1
    if i > #shots then emu.stop(0) end
  end
end, emu.eventType.endFrame)
"""

LUA = """local A, B = "A", "B"
emu.speedmode("maximum")
""" + PAD + """
for _, s in ipairs(shots) do
  while frame < s * 60 do
    if play then joypad.set(1, pad(frame / 60)) end
    emu.frameadvance(); frame = frame + 1
  end
  gui.savescreenshotas("%s/ref-" .. s .. "s.png")
  emu.frameadvance(); frame = frame + 1
end
os.exit(0)
"""


def background_app():
    """A tiny agent app (no Dock icon, never activated) that runs FCEUX, so
    its window does not take focus; macOS only. -> path or None."""
    fceux = shutil.which("fceux")
    if sys.platform != "darwin" or not fceux: return None
    app = os.path.join(tempfile.gettempdir(), "nes2msxtr-fceux.app")
    exe = os.path.join(app, "Contents", "MacOS", "run")
    if not os.path.isfile(exe):
        os.makedirs(os.path.dirname(exe), exist_ok=True)
        with open(os.path.join(app, "Contents", "Info.plist"), "w") as f:
            f.write('<?xml version="1.0" encoding="UTF-8"?><plist version="1.0"><dict>'
                    '<key>CFBundleExecutable</key><string>run</string>'
                    '<key>CFBundleIdentifier</key><string>local.nes2msxtr.fceux</string>'
                    '<key>CFBundlePackageType</key><string>APPL</string>'
                    '<key>LSUIElement</key><true/><key>NSAppSleepDisabled</key><true/></dict></plist>')
        with open(exe, "w") as f:
            f.write(f'#!/bin/sh\nexec caffeinate -i "{fceux}" "$@"\n')
        os.chmod(exe, 0o755)
    return app


def mesen():
    """Path of the Mesen 2 executable, or None. Its scripts need I/O access to
    write the shots: a settings.json next to it turns that on (and makes it
    portable, so it keeps its files there)."""
    exe = os.environ.get("NES2MSX_MESEN") or os.path.expanduser("~/Applications/Mesen.app/Contents/MacOS/Mesen")
    if not os.path.isfile(exe):
        exe = shutil.which("Mesen") or "/Applications/Mesen.app/Contents/MacOS/Mesen"
    if not os.path.isfile(exe): return None
    cfg = os.path.join(os.path.dirname(exe), "settings.json")
    if not os.path.isfile(cfg):
        with open(cfg, "w") as f:
            f.write('{"Debug":{"ScriptWindow":{"AllowIoOsAccess":true}}}')
    return exe


def capture(rom, out_dir, seconds=(6, 12, 20, 30), play=False, timeout=120):
    """-> list of PNG paths taken, empty if the emulator failed or timed out."""
    os.makedirs(out_dir, exist_ok=True)
    paths = [os.path.join(out_dir, f"ref-{s}s.png") for s in seconds]
    exe = mesen()
    if exe:
        with tempfile.NamedTemporaryFile("w", suffix=".lua", delete=False) as f:
            f.write(MESEN_LUA % (",".join(map(str, sorted(seconds))), "true" if play else "false",
                                 os.path.abspath(out_dir)))
        try:
            subprocess.run([exe, "--testrunner", f"--timeout={timeout}", f.name, os.path.abspath(rom)],
                           capture_output=True, timeout=timeout + 30)
        except subprocess.TimeoutExpired:
            pass
        finally:
            os.unlink(f.name)
            # its battery save would be loaded next time, and the code/data
            # log (Debugger/*.cdl) is 256K+ per ROM
            stem = os.path.splitext(os.path.basename(rom))[0]
            for sub in ("Saves", "Debugger"):
                folder = os.path.join(os.path.dirname(exe), sub)
                for name in os.listdir(folder) if os.path.isdir(folder) else ():
                    if os.path.splitext(name)[0] == stem:
                        os.unlink(os.path.join(folder, name))
        return [p for p in paths if os.path.isfile(p)]
    # the script and ROM copy go in out_dir: FCEUX started through open(1)
    # did not see them in this process's $TMPDIR
    with tempfile.NamedTemporaryFile("w", suffix=".lua", delete=False, dir=out_dir) as f:
        f.write(LUA % (",".join(map(str, seconds)), "true" if play else "false", os.path.abspath(out_dir)))
    # FCEUX loads nothing from a path with "[" (Shadowgate (E) [!].nes) and
    # the script then waits forever: run a plainly named copy, not named like
    # the script (tmpX.nes next to tmpX.lua gives no shots either)
    nes = f.name[:-4] + "-rom.nes"
    shutil.copyfile(rom, nes)
    try:
        app = background_app()
        cmd = ["open", "-gjWn", "-a", app, "--args", "--loadlua", f.name, nes] if app else \
            ["caffeinate", "-i", "fceux", "--loadlua", f.name, nes]
        subprocess.run(cmd, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        pass        # fceux does not exit when the script fails; the shots tell
    except OSError:
        return []   # no fceux or caffeinate here
    finally:
        os.unlink(f.name)
        os.unlink(nes)
        subprocess.run(["pkill", "-9", "-f", "libexec/fceux .*" + os.path.basename(f.name)], capture_output=True)
    return [p for p in paths if os.path.isfile(p)]


if __name__ == "__main__":
    print(capture(sys.argv[1], sys.argv[2], tuple(map(int, sys.argv[3:])) or (6, 12, 20, 30)))
