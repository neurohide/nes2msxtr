"""NES palette, tile and splash picture conversion to V9990 data."""
import math
import sys
# -- graphics / tables -----------------------------------------------------------
# NES composite -> RGB: the standard NTSC YIQ decode formula from the
# NESdev wiki (https://www.nesdev.org/wiki/PPU_palettes), not any one
# emulator's code.
def nes_palette():
    lo = [-0.12, 0.00, 0.31, 0.72]
    hi = [0.40, 0.68, 1.00, 1.00]
    out = []
    for n in range(64):
        hue, lvl = n & 15, n >> 4
        if hue >= 14: out.append((0, 0, 0)); continue
        l, h = lo[lvl], hi[lvl]
        if hue == 0: l = h
        if hue == 13: h = l
        y, sat = (l + h) / 2, (h - l) / 2 if hue not in (0, 13) else 0
        ang = math.radians(193 - hue * 30)
        i, q = sat * math.cos(ang), sat * math.sin(ang)
        rgb = (y + 0.956 * i + 0.621 * q, y - 0.272 * i - 0.647 * q, y - 1.106 * i + 1.703 * q)
        out.append(tuple(max(0, min(31, round(c * 31))) for c in rgb))
    return out

def tile_rows(chr_, t):
    off = t * 16
    if off + 16 > len(chr_):
        return [[0] * 8 for _ in range(8)]
    b = chr_[off: off + 16]
    return [[((b[y] >> (7 - x)) & 1) | (((b[y + 8] >> (7 - x)) & 1) << 1) for x in range(8)]
            for y in range(8)]

def bg_vram(chr_):
    """64K: pattern P = table*1024 + pal*256 + tile, V9990 P1 layout."""
    v = bytearray(0x10000)
    for t in range(2):
        for tile in range(256):
            rows = tile_rows(chr_, t * 256 + tile)
            for p in range(4):
                P = t * 1024 + p * 256 + tile
                base = (P // 32) * 1024 + (P % 32) * 4
                for y, r in enumerate(rows):
                    px = [(p * 4 + c) if c else 0 for c in r]
                    for k in range(4):
                        v[base + y * 128 + k] = px[2 * k] << 4 | px[2 * k + 1]
    return bytes(v)

def spr_src(chr_):
    """32K: tile T (0-511), hflip h -> 8 rows x 4 bytes of raw 2-bit pixels."""
    v = bytearray(0x8000)
    for T in range(512):
        rows = tile_rows(chr_, T)
        for h in range(2):
            for y, r in enumerate(rows):
                px = r[::-1] if h else r
                for k in range(4):
                    v[(T * 2 + h) * 32 + y * 4 + k] = px[2 * k] << 4 | px[2 * k + 1]
    return bytes(v)

def vchr(chr_):
    """Per 1K CHR bank 2K: its 64 tiles as in V9990 P1 patterns, two rows of 32
    (128 bytes a line), two raw 2-bit pixels a byte."""
    v = bytearray(len(chr_) * 2)
    for t in range(len(chr_) // 16):
        base = t // 32 * 1024 + t % 32 * 4
        for y, r in enumerate(tile_rows(chr_, t)):
            for k in range(4):
                v[base + y * 128 + k] = r[2 * k] << 4 | r[2 * k + 1]
    return bytes(v)

def read_png(path):
    """Indexed or 8-bit RGB PNG -> dimensions, pixel rows, and RGB palette."""
    d = open(path, "rb").read()
    if d[:8] != b"\x89PNG\r\n\x1a\n": sys.exit(f"{path}: not a PNG file")
    p, idat, pal = 8, b"", []
    while p < len(d):
        n, t = int.from_bytes(d[p:p + 4], "big"), d[p + 4:p + 8]
        c = d[p + 8:p + 8 + n]
        if t == b"IHDR": w, h, depth, ctype, _, _, lace = c[:4], c[4:8], c[8], c[9], c[10], c[11], c[12]
        elif t == b"PLTE": pal = [tuple(c[i:i + 3]) for i in range(0, n, 3)]
        elif t == b"IDAT": idat += c
        p += 12 + n
    w, h = int.from_bytes(w, "big"), int.from_bytes(h, "big")
    if lace or ctype not in (2, 3) or (ctype == 2 and depth != 8):
        sys.exit(f"{path}: must be indexed or 8-bit RGB, non-interlaced PNG")
    import zlib
    raw = zlib.decompress(idat)
    stride = w * 3 if ctype == 2 else (w * depth + 7) // 8
    bpp = 3 if ctype == 2 else 1
    rows, prev, k = [], bytearray(stride), 0
    for _ in range(h):
        f, line = raw[k], bytearray(raw[k + 1:k + 1 + stride]); k += 1 + stride
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b, cc = prev[i], prev[i - bpp] if i >= bpp else 0
            if f == 1: line[i] = (line[i] + a) & 255
            elif f == 2: line[i] = (line[i] + b) & 255
            elif f == 3: line[i] = (line[i] + (a + b) // 2) & 255
            elif f == 4:
                pa, pb, pc = abs(b - cc), abs(a - cc), abs(a + b - 2 * cc)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else cc)) & 255
        prev = line
        if ctype == 2:
            rows.append([tuple(line[x * 3:x * 3 + 3]) for x in range(w)])
        else:
            rows.append([(line[x * depth // 8] >> (8 - depth - x * depth % 8)) & ((1 << depth) - 1) for x in range(w)])
    return w, h, rows, pal

def splash_bin(path):
    """32K, two ROM banks: the boot picture for V9990 B1 mode (256 wide, 4 bpp).
    $0000: 212 lines x 128 bytes, the picture centred on colour 0;
    $6A00: 16 palette entries, 5-bit R, G, B."""
    w, h, rows, pal = read_png(path)
    if not pal:
        from collections import Counter
        colors = Counter(c for row in rows for c in row)
        boxes = [list(colors.items())]
        while len(boxes) < 16:
            split = max((i for i, box in enumerate(boxes) if len(box) > 1),
                        key=lambda i: max(max(c[ch] for c, _ in boxes[i]) - min(c[ch] for c, _ in boxes[i])
                                          for ch in range(3)) * sum(n for _, n in boxes[i]), default=-1)
            if split < 0:
                break
            box = boxes.pop(split)
            channel = max(range(3), key=lambda ch: max(c[ch] for c, _ in box) - min(c[ch] for c, _ in box))
            box.sort(key=lambda item: item[0][channel])
            halfway, total = sum(n for _, n in box) / 2, 0
            cut = 1
            for cut, (_, n) in enumerate(box, 1):
                total += n
                if total >= halfway:
                    break
            cut = min(max(cut, 1), len(box) - 1)
            boxes.extend((box[:cut], box[cut:]))
        pal = [tuple((sum(c[ch] * n for c, n in box) + sum(n for _, n in box) // 2) //
                     sum(n for _, n in box) for ch in range(3)) for box in boxes]
        indices = {c: min(range(len(pal)), key=lambda i: sum((c[ch] - pal[i][ch]) ** 2 for ch in range(3)))
                   for c in colors}
        rows = [[indices[c] for c in row] for row in rows]
    if w != 256 or h > 212 or len(pal) > 16 or max(map(max, rows)) > 15:
        sys.exit(f"{path}: the boot picture must be 256 pixels wide, at most 212 high, 16 colours")
    top, bg = (212 - h) // 2, 0
    rows = [[bg] * 256] * top + rows + [[bg] * 256] * (212 - h - top)
    v = bytearray(r[x] << 4 | r[x + 1] for r in rows for x in range(0, 256, 2))
    pal = (pal + [(0, 0, 0)] * 16)[:16]
    v += bytes(c >> 3 for rgb in pal for c in rgb)
    return bytes(v) + b"\xff" * (0x8000 - len(v))

def db_lines(data, per=16):
    return ["        db " + ",".join(str(x) for x in data[i:i + per]) for i in range(0, len(data), per)]
