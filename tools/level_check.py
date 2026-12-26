#!/usr/bin/env python3
"""Test a converted game inside its levels, not only its first minute.

usage: level_check.py game.nes build_dir out_dir [--frames N] [--points N] [--reuse]

1. Mesen 2 explores the game: from saved states it tries random input for some
   seconds at a time and keeps the states that show new pieces of map. Deaths
   and menus lead nowhere new, so the search moves on through the levels.
2. For a few points along the longest path it writes out the whole state of the
   NES, the input that follows and its pictures (level-<n>.txt, nes-<n>-<s>.png).
3. openMSX boots the cartridge of build_dir (its .rom and game.lbl), puts that
   state in the runtime (omsx/level.tcl) and plays the same input for 10 s of
   NES time. The input goes by joypad reads: the n-th read sees the same
   buttons on both, however long the MSX takes.
Prints one line per point: ok and how much slower than the NES it ran, or where
the runtime stopped. msx-<n>-<s>.png are the pictures at the same joypad reads
as the NES's (misses-<n>.txt: the jumps to code the tracer did not find, bank,
address and how often; that code is interpreted, slowly). They should show the same scene, but for games that draw random
numbers from the time they wait. A fault that needs what happened before the
point is not found.
"""
import argparse
import glob
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import nes_ref
import nestrace

SHOTS = (1, 3, 5, 7, 10)        # seconds after the point
SEG = 600                       # frames played there

LUA = r"""
local OUT, FRAMES, POINTS, SEG = "%s", %d, %d, %d
local SHOTS = {%s}
math.randomseed(%d)
local M, E = emu.memType, emu.eventType
local char, byte, rnd = string.char, string.byte, math.random
local A, B, SEL, START, UP, DOWN, LEFT, RIGHT = 1, 2, 4, 8, 16, 32, 64, 128
local names = {[A]="a", [B]="b", [SEL]="select", [START]="start", [UP]="up", [DOWN]="down", [LEFT]="left", [RIGHT]="right"}
local pads = {}
for m = 0, 255 do
  local p = {}
  for bit, name in pairs(names) do p[name] = m & bit ~= 0 end
  pads[m] = p
end
local mask, frame = 0, 0
emu.addEventCallback(function() emu.setInput(pads[mask], 0) end, E.inputPolled)

-- the buttons of every joypad read (a strobe, $4016 back to 0)
local reads, strobe = {}, false
emu.addMemoryCallback(function(_, v)
  if v & 1 == 0 and strobe then reads[#reads + 1] = string.format("%%02x", mask) end
  strobe = v & 1 == 1
end, emu.callbackType.write, 0x4016)

-- run fn where Mesen allows saving and loading: inside an instruction
local function exec(fn)
  local r, done
  local id = emu.addMemoryCallback(function()
    if not done then done = true; r = fn() end
  end, emu.callbackType.exec, 0, 0xFFFF)
  while not done do coroutine.yield() end
  emu.removeMemoryCallback(id, emu.callbackType.exec, 0, 0xFFFF)
  return r
end
local function step(m) mask = m; frame = frame + 1; coroutine.yield() end

-- pieces of map (4x4 tiles) never seen before
local seen = {}
local function news()
  local n, get, mem = 0, emu.read, M.nesNametableRam
  for page = 0, 1024, 1024 do
    for y = 0, 6 do for x = 0, 7 do
      local at, k = page + y * 128 + x * 4, {}
      for r = 0, 96, 32 do for c = 0, 3 do k[#k + 1] = get(at + r + c, mem) end end
      k = char(table.unpack(k))
      if not seen[k] then seen[k] = true; n = n + 1 end
    end end
  end
  return n
end

-- one to a few seconds of input, as a list of masks per frame
local function macro(early, out)
  local r, n = rnd(), rnd(20, 70)
  local hold, tap = 0, 0
  if early and r < .35 then hold, tap, n = 0, START, 24
  elseif early and r < .5 then hold, tap, n = 0, A, 24
  elseif r < .55 then hold, tap = RIGHT, ({A, A, B, A + B, 0})[rnd(5)]
  elseif r < .62 then hold, tap = RIGHT + B, A
  elseif r < .70 then hold, tap = LEFT, ({A, B, 0})[rnd(3)]
  elseif r < .78 then hold, tap = UP, ({A, B, 0})[rnd(3)]
  elseif r < .86 then hold, tap = DOWN, ({A, B, 0})[rnd(3)]
  elseif r < .95 then hold, tap = 0, ({A, B})[rnd(2)]
  elseif r < .98 then tap, n = START, 24
  else tap, n = SEL, 12 end
  local period = rnd(12, 40)
  for i = 0, n - 1 do
    out[#out + 1] = hold | (i %% period < period // 2 and tap or 0)
  end
end

local function hex(from, n, mem)
  local t = {}
  for i = 0, n - 1 do t[#t + 1] = string.format("%%02x", emu.read(from + i, mem)) end
  return table.concat(t)
end
local function dump(name, pc, s, p)
  local st, t = emu.getState(), {}
  for k, v in pairs(st) do
    if k:find("^cpu") or k:find("^ppu") or k:find("^mapper") then t[#t + 1] = k .. "=" .. tostring(v) end
  end
  t[#t + 1], t[#t + 2], t[#t + 3] = "pc=" .. pc, "s=" .. s, "p=" .. p
  for i = 0, 3 do
    local a = emu.convertAddress(0x2000 + i * 0x400, M.nesPpuMemory)
    t[#t + 1] = "nt" .. i .. "=" .. (a and a.address or 0) // 0x400
  end
  t[#t + 1] = "prgaddr=" .. (emu.convertAddress(0x8000, M.nesMemory) or {address = 0}).address
  t[#t + 1] = "ram=" .. hex(0, 0x800, M.nesInternalRam)
  t[#t + 1] = "nt=" .. hex(0, 0x800, M.nesNametableRam)
  t[#t + 1] = "oam=" .. hex(0, 0x100, M.nesSpriteRam)
  if emu.getMemorySize(M.nesChrRam) > 0 then t[#t + 1] = "chr=" .. hex(0, 0x2000, M.nesPpuDebug) end
  local work, save = emu.getMemorySize(M.nesWorkRam), emu.getMemorySize(M.nesSaveRam)
  if work + save == 0x2000 then     -- the game may have it off (Wizardry - The Knight of Diamonds)
    t[#t + 1] = "wram=" .. hex(0, 0x2000, work > 0 and M.nesWorkRam or M.nesSaveRam)
  elseif work + save > 0 then
    t[#t + 1] = "wram=" .. hex(0x6000, 0x2000, M.nesDebug)
  end
  local f = io.open(OUT .. "/" .. name, "w")
  f:write(table.concat(t, "\n"), "\n"); f:close()
end

-- the PC the NMI interrupted, S before it, P
local on_nmi
emu.addEventCallback(function()
  if not on_nmi then return end
  local s = emu.getState()["cpu.sp"]
  local at = function(i) return emu.read(0x100 + ((s + i) & 255), M.nesInternalRam) end
  on_nmi(at(2) | at(3) << 8, (s + 3) & 255, at(1))
end, E.nmi)

local function main()
  for i = 1, 90 do step(0) end
  local cells = {{state = exec(emu.createSavestate), depth = 0, input = {}, visits = 0, kids = {}}}
  news()
  while frame < FRAMES do
    local best
    local first = rnd() < .65 and math.max(1, #cells - 5) or 1
    for i = first, #cells do
      local c = cells[i]
      if not best or c.visits + rnd() * .9 < best.visits + rnd() * .9 then best = c end
    end
    best.visits = best.visits + 1
    exec(function() emu.loadSavestate(best.state) end)
    local at, input, plan, got = best, {}, {}, 0
    -- go on while there is news; longer from a state that gave none: intros
    -- take their time
    local i, stop = 0, math.min(1200, 180 + 120 * best.visits)
    while i < stop do
      i = i + 1
      if #plan == 0 then macro(at.depth < 6, plan) end
      local m = table.remove(plan, 1)
      input[#input + 1] = m
      step(m)
      if i %% 15 == 0 then
        got = got + news()
        if got >= 6 and #input >= 45 then
          local c = {state = exec(emu.createSavestate), depth = at.depth + 1, input = input, visits = 0,
                     kids = {}, parent = at, frame = frame}
          at.kids[#at.kids + 1] = c
          cells[#cells + 1] = c
          at, input, got = c, {}, 0
          stop = math.max(stop, i + 240)
        end
      end
    end
  end

  -- points along the longest path, the last one near its end
  local last = cells[1]
  for _, c in ipairs(cells) do if c.depth > last.depth then last = c end end
  local path = {}
  local c = last
  while c do table.insert(path, 1, c); c = c.parent end
  print("explored cells=" .. #cells .. " depth=" .. last.depth)
  local used, n = {}, 0
  for i = 1, POINTS do
    local k = math.max(1, math.floor(#path * (.2 + .78 * i / POINTS) + .5))
    if not used[k] then
      used[k] = true; n = n + 1
      local future = {}
      for j = k + 1, #path do for _, m in ipairs(path[j].input) do future[#future + 1] = m end end
      while #future < SEG + 200 do macro(false, future) end
      local cell = path[k]
      -- where the main program usually waits for the NMI
      local count, mode = {}, nil
      exec(function() emu.loadSavestate(cell.state) end)
      on_nmi = function(pc) count[pc] = (count[pc] or 0) + 1 end
      for f = 1, 60 do step(future[f]) end
      on_nmi = nil
      for pc, v in pairs(count) do if not mode or v > count[mode] then mode = pc end end
      local start, now
      exec(function() emu.loadSavestate(cell.state) end)
      for f = 1, 60 do
        now = f
        if mode then
          on_nmi = function(pc, s, p)
            if not start and (math.abs(pc - mode) <= 8 or f > 50) then start = f; reads = {}; dump("level-" .. n .. ".txt", pc, s, p) end
          end
        elseif f == 20 then
          exec(function()
            local st = emu.getState()
            start = f; reads = {}; dump("level-" .. n .. ".txt", st["cpu.pc"], st["cpu.sp"], st["cpu.ps"])
          end)
        end
        step(future[f])
        if start then break end
      end
      on_nmi = nil
      if start then
        local shot, at = 1, {}
        for j = 1, SEG do
          step(future[now + j] or 0)
          if SHOTS[shot] and j == SHOTS[shot] * 60 then
            local f = io.open(OUT .. "/nes-" .. n .. "-" .. SHOTS[shot] .. ".png", "wb")
            f:write(emu.takeScreenshot()); f:close()
            at[shot] = #reads
            shot = shot + 1
          end
        end
        local f = io.open(OUT .. "/level-" .. n .. ".txt", "a")
        f:write("pads=" .. table.concat(reads) .. "\nshots=" .. table.concat(at, " ") .. "\n"); f:close()
        print("point " .. n .. " depth=" .. cell.depth .. " pc=" .. string.format("%%04x", mode or 0))
      end
    end
  end
end

local co = coroutine.create(main)
emu.addEventCallback(function()
  if coroutine.status(co) == "dead" then emu.stop(0) return end
  local ok, err = coroutine.resume(co)
  if not ok then print("script error: " .. tostring(err)); emu.stop(1) end
end, E.startFrame)
"""


def explore(rom, out, frames, points, seed=1, timeout=400):
    """Run the search; -> its messages."""
    exe = nes_ref.mesen()
    if not exe: sys.exit("Mesen 2 is needed (see tools/nes_ref.py)")
    for old in glob.glob(os.path.join(glob.escape(out), "level-*.txt")) + glob.glob(os.path.join(glob.escape(out), "nes-*.png")):
        os.unlink(old)
    with tempfile.NamedTemporaryFile("w", suffix=".lua", delete=False) as f:
        f.write(LUA % (out, frames, points, SEG, ",".join(map(str, SHOTS)), seed))
    try:
        r = subprocess.run([exe, "--testrunner", f"--timeout={timeout}", f.name, os.path.abspath(rom)],
                           capture_output=True, text=True, errors="replace", timeout=timeout + 30)
        return [s for s in r.stdout.splitlines() if "Uninitialized" not in s and s.strip()]
    except subprocess.TimeoutExpired:
        return ["explore timeout"]
    finally:
        os.unlink(f.name)


def mapper_writes(st, mapper):
    """6502 writes that bring the board's registers to the saved state."""
    prg, chr8 = int(st["prgaddr"]) // 0x4000, int(st.get("mapper.chrMemoryOffset0", 0)) // 0x2000
    one = st["nt0"] == st["nt3"]            # one-screen
    if mapper == 1:
        flag = lambda k: st["mapper." + k] == "true"
        mirror = (int(st["nt0"]) if one else 2 if st["nt0"] == st["nt2"] else 3)
        ctrl = flag("chrMode") << 4 | flag("prgMode") << 3 | flag("slotSelect") << 2 | mirror
        out = [(0x8000, 0x80)]
        for reg, v in ((0x8000, ctrl), (0xA000, int(st["mapper.chrReg0"])), (0xC000, int(st["mapper.chrReg1"])),
                       (0xE000, int(st["mapper.prgReg"]) | flag("wramDisable") << 4)):
            out += [(reg, v >> i & 1) for i in range(5)]
        return out
    if mapper == 4:
        sel = int(st["mapper.reg8000"])
        out = []
        for r in range(8): out += [(0x8000, sel & 0xC0 | r), (0x8001, int(st[f"mapper.registers{r}"]))]
        out += [(0x8000, sel), (0xA000, int(st["mapper.regA000"])), (0xA001, int(st["mapper.regA001"])),
                (0xC000, int(st["mapper.irqReloadValue"])), (0xC001, 0),
                (0xE001 if st["mapper.irqEnabled"] == "true" else 0xE000, 0)]
        return out
    if mapper == 71: return [(0xC000, prg)] + ([(0x9000, int(st["nt0"]) << 4)] if one else [])
    return {2: [(0xC000, prg)], 3: [(0x8000, chr8)], 7: [(0x8000, prg // 2 | int(st["nt0"]) << 4)],
            11: [(0x8000, prg // 2 | chr8 << 4)], 144: [(0x8001, prg // 2 | chr8 << 4)],
            66: [(0x8000, prg // 2 << 4 | chr8)], 79: [(0x4100, (prg // 2) << 3 | chr8)]}.get(mapper, [])


def one_screen(st, mapper, page):
    """Writes that show nametable page alone (boards that can do that)."""
    if mapper == 7: return [(0x8000, page << 4)]
    if mapper == 71: return [(0x9000, page << 4)]
    return []


def level_tcl(path, rom, build, out, n):
    """The state in path as a script for openMSX (sourced by omsx/level.tcl)."""
    st = dict(l.split("=", 1) for l in open(path).read().splitlines() if "=" in l)
    on = lambda k: st["ppu." + k] == "true"
    header = open(rom, "rb").read(16)
    mapper = nestrace.mapper_id(header)
    writes = [(0x2000, 0), (0x2001, 0)]
    def upload(addr, data):
        writes.extend([(0x2006, addr >> 8), (0x2006, addr & 255)] + [(0x2007, b) for b in data])
    nt, board = bytes.fromhex(st["nt"]), mapper_writes(st, mapper)
    if st["nt0"] == st["nt3"] and mapper == 1:
        # the runtime has no one-screen mode for the MMC1 and keeps its last
        # two-screen one: vertical, with the page shown in both
        writes += [(0x8000, 0x80)] + [(0x8000, 0x0E >> i & 1) for i in range(5)]
        for addr in 0x2000, 0x2400: upload(addr, nt[int(st["nt0"]) * 0x400:][:0x400])
        writes += board
    elif st["nt0"] == st["nt3"]:
        if mapper not in (7, 71): raise KeyError("one-screen mode")     # wrong mapper in the header
        for page in 0, 1:
            writes += one_screen(st, mapper, page)
            upload(0x2000, nt[page * 0x400:][:0x400])
        writes += board
    else:
        writes += board
        # page 1's address: the board's choice, else the file header's as in the
        # cartridge (Mesen corrects wrong headers, Chiller)
        second = [st[f"nt{i}"] for i in range(4)].index("1") if mapper in (1, 4) else 2 - (header[6] & 1)
        for page in 0, 1: upload(0x2000 + 0x400 * second * page, nt[page * 0x400:][:0x400])
    if "chr" in st: upload(0, bytes.fromhex(st["chr"]))
    upload(0x3F00, [int(st.get(f"ppu.paletteRam{i & 15 if i % 4 == 0 else i}", 15)) for i in range(32)])
    if "wram" in st: writes += [(0x6000 + i, b) for i, b in enumerate(bytes.fromhex(st["wram"]))]
    writes += [(0x0200 + i, b) for i, b in enumerate(bytes.fromhex(st["oam"]))] + [(0x2003, 0), (0x4014, 2)]
    t = int(st["ppu.tmpVideoRamAddr"])
    ctrl = (on("control.verticalWrite") << 2 | on("control.largeSprites") << 5 | t >> 10 & 3 |
            (st["ppu.control.spritePatternAddr"] != "0") << 3 | (st["ppu.control.backgroundPatternAddr"] != "0") << 4)
    mask = sum(on("mask." + k) << b for b, k in enumerate(
        ("grayscale", "backgroundMask", "spriteMask", "backgroundEnabled", "spritesEnabled",
         "intensifyRed", "intensifyGreen", "intensifyBlue")))
    writes += [(0x4015, 15), (0x4017, 0xC0), (0x2006, 0), (0x2006, 0), (0x2000, ctrl),
               (0x2005, (t & 31) << 3 | int(st["ppu.xScroll"])), (0x2005, (t >> 5 & 31) << 3 | t >> 12 & 7),
               (0x2001, mask)]
    lbl = dict(re.findall(r"^(\w+):\s*equ \$([0-9a-fA-F]+)", open(os.path.join(build, "game.lbl")).read(), re.M))
    lbl.setdefault("interp_entry", "0")     # --no-interp
    p, r = int(st["p"]), {k: int(st["cpu." + k]) for k in "axy"}
    shots = [x for pair in zip(SHOTS, st["shots"].split()) for x in pair]
    lines = [f"set lv_{k} 0x{lbl[k]}" for k in ("go_reset", "nv_halt", "mem_wr_v", "wr_val", "dyn_jump", "s6_ptr", "p_id",
                                                "vflag", "ppu_ctrl", "read_pad", "pad_strobe", "interp_entry", "crash", "bad_addr", "bad_bank", "cur_bank")]
    lines += [f"set lv_writes {{{' '.join(f'{a} {v}' for a, v in writes)}}}",
              f"set lv_ram {st['ram']}",
              f"set lv_regs {{pc {st['pc']} s {st['s']} p {p} a {r['a']} x {r['x']} y {r['y']} nmi {int(on('control.nmiOnVerticalBlank'))}}}",
              f"set lv_pads {{{' '.join(map(str, bytes.fromhex(st['pads'])))}}}",
              f"set lv_shots {{{' '.join(map(str, shots))}}}", f"set lv_out {{{out}}}", f"set lv_n {n}",
              f"source {{{os.path.join(HERE, 'omsx', 'level.tcl')}}}"]
    script = os.path.join(out, f"run-{n}", "level.tcl")
    os.makedirs(os.path.dirname(script), exist_ok=True)
    with open(script, "w") as f: f.write("\n".join(lines) + "\n")
    return script


def play(rom, build, out, n):
    """Run point n on the cartridge -> its result line."""
    try:
        script = level_tcl(os.path.join(out, f"level-{n}.txt"), rom, build, out, n)
    except KeyError as e:           # mapper 4 in the header, another board in Mesen's database (Alien Syndrome,
        return f"not tested: Mesen and the ROM's header disagree on the board ({e})"      # NES Play Action Football)
    run, res = os.path.dirname(script), os.path.join(out, f"result-{n}.txt")
    for old in [res] + glob.glob(os.path.join(glob.escape(out), f"msx-{n}-*.png")):
        if os.path.exists(old): os.unlink(old)
    cart = glob.glob(os.path.join(glob.escape(build), "*.rom"))[0]
    subprocess.run(["sh", os.path.join(HERE, "omsx", "run.sh"), cart, run, "110"], capture_output=True,
                   env=dict(os.environ, NES2MSX_HIDDEN="1", NES2MSX_SCRIPT=script, NES2MSX_PLAY="", NES2MSX_SCREEN_TIMES=""))
    return open(res).read().strip() if os.path.exists(res) else "no result (openMSX stopped or timed out)"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("rom")
    ap.add_argument("build")
    ap.add_argument("out")
    ap.add_argument("--frames", type=int, default=10800, help="NES frames to explore (default 10800, about a minute)")
    ap.add_argument("--points", type=int, default=4, help="points of the path to test (default 4)")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=2, help="openMSX runs at the same time")
    ap.add_argument("--reuse", action="store_true", help="keep the points already in out_dir, only play them again")
    a = ap.parse_args()
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    if not a.reuse: print("\n".join(explore(a.rom, out, a.frames, a.points, a.seed)), flush=True)
    points = sorted(int(re.search(r"level-(\d+)", p)[1]) for p in glob.glob(os.path.join(glob.escape(out), "level-*.txt")))
    if not points: sys.exit("no point to test")
    with ThreadPoolExecutor(a.jobs) as pool:
        results = list(pool.map(lambda n: play(a.rom, a.build, out, n), points))
    for n, r in zip(points, results): print(f"level {n}: {r}")
    sys.exit(any(not r.startswith("ok") for r in results))


if __name__ == "__main__":
    main()
