"""Size in bytes of the Z80 instructions the translator emits."""

REG8 = {"a", "b", "c", "d", "e", "h", "l", "(hl)"}

def zsize(ins):
    if isinstance(ins, tuple):
        return {"LABEL": 0, "RC": 7}.get(ins[0], 3)
    if ins.startswith(";") or ins.endswith(":"): return 0
    m, _, ops = ins.partition(" ")
    ops = ops.replace(" ", "")
    if m in ("call", "jp"): return 1 if ops == "(hl)" else 3
    if m in ("ret", "ccf", "scf", "ex", "push", "pop", "inc", "dec", "di", "ei", "halt", "nop"): return 1
    if m in ("sla", "srl", "rl", "rr", "bit", "set", "res", "jr"): return 2
    if m in ("add", "adc", "sub", "sbc", "and", "or", "xor", "cp"):
        if ops in ("hl,bc", "hl,de", "hl,hl"): return 1
        last = ops.split(",")[-1]
        return 1 if last in REG8 else 2
    if m == "ld":
        dst, src = ops.split(",", 1)
        if dst in ("hl", "bc", "de", "sp"): return 3
        if dst.startswith("(") and dst != "(hl)": return 3
        if src.startswith("(") and src != "(hl)": return 3
        if src in REG8: return 1
        return 2
    raise ValueError(ins)
