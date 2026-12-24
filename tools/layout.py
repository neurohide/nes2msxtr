"""Packing translated routines into code banks and emitting the bank assembly."""
from translator import lbl
from z80size import zsize

# -- sizes / packing -----------------------------------------------------------
FAR_JP = 9          # ex af,af' / ld a,n / ld hl,nn / jp far_jump
FAR_CALL = 3 + 9    # call stub / stub: ex af,af' / ld a,n / ld hl,nn / jp far_call

def item_size(it, multi):
    s = sum(zsize(x) for x in it[1])
    if multi:
        s += sum(FAR_CALL if isinstance(x, tuple) and x[0] == "CALL" else
                 FAR_JP + 3 if isinstance(x, tuple) and x[0] in ("JP", "JPCC") else 0 for x in it[1])
    return s

def pack(items, cap, multi):
    """items: (addr, lines, ft) -> list of banks, each a list of items"""
    banks, cur, size = [], [], 0
    for it in items:
        s = item_size(it, multi)
        if cur and size + s + FAR_JP > cap:
            banks.append(cur); cur, size = [], 0
        cur.append(it); size += s
    if cur: banks.append(cur)
    return banks

CLONE_MAX = 600     # bytes: largest routine copied into a calling bank
CLONE_MAX_HOT = 3000    # ... when the profile measured its calls

def plan_clones(banks, cap, profile=None):
    """bank -> set of addresses of other banks' code to copy into it.

    Each bank gets its own copy of small routines it calls or jumps to in
    another bank (the code a target reaches without following calls), so
    those transfers and their returns don't switch banks. Routines that the
    profile ({(bank, NES target): count}, from `make profile`) measured as
    hot come first, then the smallest with the most call sites, while the
    bank has room.
    """
    profile = profile or {}
    bank_of = {a: i for i, b in enumerate(banks) for a, _, _ in b}
    order = [it for b in banks for it in b]
    idx = {it[0]: i for i, it in enumerate(order)}

    def body(t, limit=CLONE_MAX):
        seen, work, size = set(), [t], 0
        while work:
            a = work.pop()
            if a in seen or a not in idx: continue
            seen.add(a); it = order[idx[a]]
            size += item_size(it, True) + 3
            if size > limit: return None, 0
            work += [x[-1] for x in it[1] if isinstance(x, tuple) and x[0] in ("JP", "JPCC")]
            if it[2] and idx[a] + 1 < len(order): work.append(order[idx[a] + 1][0])
        return seen, size

    used = [sum(item_size(it, True) for it in b) + FAR_JP for b in banks]
    clones = {bi: set() for bi in range(len(banks))}
    # rounds: calls made from copies added in one round are candidates in
    # the next (a copied routine that calls another bank). Measured routines
    # get all their rounds before any unmeasured one is considered.
    for only_hot in ([True] * 6 if profile else []) + [False] * 4:
        calls = {}
        for bi, b in enumerate(banks):
            here = [it[1] for it in b] + [order[idx[a]][1] for a in clones[bi]]
            for lines in here:
                for x in lines:
                    if isinstance(x, tuple) and x[0] in ("CALL", "JP"):
                        t = x[-1]
                        if bank_of.get(t, bi) != bi and t not in clones[bi]:
                            calls[(bi, t)] = calls.get((bi, t), 0) + 1
        cands = []
        for (bi, t), n in calls.items():
            seen, size = body(t, CLONE_MAX_HOT if (bi, t) in profile else CLONE_MAX)
            if not seen: continue
            # measured weight: the edge itself, or a measured edge that only
            # exists from a copy of this routine (its own cross-bank calls)
            inner = [x[-1] for a in seen for x in order[idx[a]][1]
                     if isinstance(x, tuple) and x[0] in ("CALL", "JP")]
            hot = max([profile.get((bi, t), 0)] + [profile.get((bi, u), 0) for u in inner])
            if only_hot and not hot: continue
            cands.append(((-hot / size, size / n), bi, seen))   # calls saved per byte
        added = False
        for _, bi, seen in sorted(cands, key=lambda c: c[0]):
            new = {a for a in seen if bank_of[a] != bi} - clones[bi]
            size = sum(item_size(order[idx[a]], True) + 3 for a in new)
            if new and used[bi] + size <= cap:
                clones[bi] |= new; used[bi] += size; added = True
        if not added and not only_hot: break
    return clones

def emit_banks(banks, multi, cap=None, profile=None, indirect=(), probes=()):
    bank_of = {a: i for i, b in enumerate(banks) for a, _, _ in b}
    order = [it for b in banks for it in b]
    idx = {it[0]: i for i, it in enumerate(order)}
    clones = plan_clones(banks, cap, profile) if multi and cap else {}
    files, nstub, missing = [], 0, set()
    for bi, items in enumerate(banks):
        out = ["        org $0000", "        call crash", "        defs $0038 - $, 0",
               "        jp isr", "        defs $0100 - $, 0"]
        stubs = []
        edge_counts = {}
        mine = clones.get(bi, set())
        def local(t):
            """label of t in this bank, or None if it lives in another bank"""
            if bank_of.get(t) == bi: return lbl(t)
            if t in mine: return f"c{bi}_{t:04x}"
            return None
        def far(t):
            if t not in bank_of:        # dyn_jump can enter the interpreter
                missing.add(t)
                return [f"ld hl,{t & 0xFFFF}", "jp dyn_jump"]
            return ["ex af,af'", f"ld a,{bank_of[t]}", f"ld hl,{lbl(t)}", "jp far_jump"]
        def emit(label, lines, site):
            nonlocal nstub, stubs, out
            out.append(f"{label}:")
            if site in probes:
                out.append(f"probe_{bi}_{site:x}:")
            for x in lines:
                if isinstance(x, str):
                    if site in indirect and x in ("jp dyn_jump", "call dyn_call"):
                        occurrence = edge_counts.get(site, 0)
                        suffix = f"_{occurrence}" if occurrence else ""
                        out.append(f"edge_{bi}_{site:x}{suffix}:")
                        edge_counts[site] = occurrence + 1
                    out.append("        " + x)
                    continue
                kind, *rest = x
                if kind == "LABEL": out.append(f"{label}_d:")    # lookup entry (translator ret_lines)
                elif kind == "RC":      # note where this JSR returns to, for rts_sw
                    out += ["        ld h,RC >> 8", f"        ld (hl),{label}_r >> 8", "        dec l", f"        ld (hl),{label}_r & $FF"]
                elif kind == "RCD":     # what rts_sw compares, just before that place
                    c = rest[0] - 1 & 0xFFFF
                    out += [f"        db {c & 255},{c >> 8},{rest[1]}", f"{label}_r:"]
                elif kind == "JP":
                    t = rest[0]
                    if local(t): out.append(f"        jp {local(t)}")
                    else: out += ["        " + y for y in far(t)]
                elif kind == "JPCC":
                    cc, t = rest
                    if local(t): out.append(f"        jp {cc},{local(t)}")
                    else:
                        nstub += 1
                        out.append(f"        jp {cc},stub_{nstub}")
                        stubs += [f"stub_{nstub}:"] + ["        " + y for y in far(t)]
                elif kind == "CALL":
                    t = rest[0]
                    if t not in bank_of:
                        missing.add(t)
                        out += [f"        ld hl,{t & 0xFFFF}", "        call dyn_call"]
                    elif not multi:
                        out.append(f"        call {lbl(t)}")
                    elif local(t):
                        out.append(f"        call {local(t)}")
                    else:
                        nstub += 1
                        out.append(f"        call stub_{nstub}")
                        stubs += [f"stub_{nstub}:"] + ["        " + y for y in far(t)[:-1]] + ["        jp far_call"]
        for k, (a, lines, ft) in enumerate(items):
            emit(lbl(a), lines, a)
            # fall-through into the next bank
            if k == len(items) - 1 and ft and bi + 1 < len(banks):
                nxt = banks[bi + 1][0][0]
                out += ["        " + y for y in (["jp " + local(nxt)] if local(nxt) else far(nxt))]
        # copies of other banks' routines; fall-through becomes a jump
        for a in sorted(mine):
            _, lines, ft = order[idx[a]]
            emit(f"c{bi}_{a:04x}", lines, a)
            if ft:
                nxt = order[idx[a] + 1][0]
                out += ["        " + y for y in (["jp " + local(nxt)] if local(nxt) else far(nxt))]
        out += stubs
        out.append("        defs $8000 - $, $ff")
        files.append("\n".join(out) + "\n")
    return files, bank_of, sorted(missing)
