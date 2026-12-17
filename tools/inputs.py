"""Per-ROM inputs saved next to the entries: profile.txt and entries.txt."""
import os

def read_profile(path):
    """profile.txt from tools/profile.py: 'count bank target' per line."""
    prof = {}
    if path and os.path.exists(path):
        for line in open(path):
            f = line.split()
            if len(f) == 3 and not line.startswith("#"):
                prof[(int(f[1]), int(f[2], 16))] = int(f[0])
    return prof

def read_entries(path, mem):
    """entries.txt: 'bank address' per line (hex; bank '-' outside the
    switchable half, MMC3: the 8K bank), computed-jump targets seen only at
    run time. Written
    by make run / make discover when a lookup misses."""
    out = []
    if path and os.path.exists(path):
        with open(path) as source:
            lines = source.readlines()
        for line in lines:
            f = line.split()
            if len(f) != 2 or line.startswith("#"): continue
            a = int(f[1], 16)
            if mem.slot(a) is not None:
                if f[0] == "-": continue
                a = mem.banked(a, int(f[0], 16))
            out.append(a)
    return out
