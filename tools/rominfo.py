"""What the iNES image says about the cartridge: mapper, banks, CHR and PRG RAM."""
import sys
from dataclasses import dataclass

import nestrace


@dataclass
class Cartridge:
    mapper: int
    kind: str               # "nrom", "uxrom", "mmc1", "mmc3", ...
    full: bool              # 32K PRG window (AxROM, Color Dreams)
    ux: bool                # switchable PRG banks
    mmc3: bool
    prg_n: int              # 16K PRG banks
    chr_n: int              # 8K CHR banks
    chr_ram: bool
    mmc3_chr: bool          # CHR ROM switched in 1K / 2K pieces
    mmc1_chr: bool          # CHR ROM switched in 4K / 8K pieces
    chr8: bool              # CHR ROM switched in 8K pieces
    chr_rom_switched: bool
    prg: bytes
    chr_rom: bytes
    chr: bytes              # the 8K pattern table shown first
    mirror_v: int
    wram_banks: int         # 8K PRG RAM banks at $6000-$7FFF


def read_cartridge(rom):
    """Validate an iNES image and describe it. Exits on unsupported layouts."""
    if len(rom) < 16 or rom[:4] != b"NES\x1a": sys.exit("not an iNES file")
    mapper = nestrace.mapper_id(rom)
    kind = nestrace.MAPPERS.get(mapper)
    if kind is None: sys.exit(f"mapper {mapper} not supported")
    if mapper == 144: mapper = 11     # Color Dreams; kind keeps the bus-conflict variant
    if mapper == 71:                  # Camerica: UNROM
        mapper = 2
        # Fire Hawk's board has one-screen mirroring at $9000; the others write only $C000-$FFFF
        if b"\x8d\x00\x90" in rom: kind = "firehawk"
    full = mapper in (7, 11, 66, 79)
    ux, mmc3 = mapper in (1, 2, 4, 7, 11, 66, 79), mapper == 4
    prg_n, chr_n = rom[4], rom[5]
    if mapper in (0, 2, 7) and chr_n > 1: sys.exit(f"mapper {mapper} does not switch CHR banks")
    if mapper == 3 and chr_n > 32: sys.exit("CNROM supports up to 256K CHR")
    if mapper == 7 and prg_n > 16: sys.exit("AxROM supports up to 256K PRG")
    if mapper == 11 and (prg_n > 8 or chr_n > 16): sys.exit("Color Dreams supports up to 128K PRG and 128K CHR")
    if mapper == 66 and (prg_n not in (4, 8) or chr_n not in (2, 4)):
        sys.exit("GxROM supports 64K/128K PRG and 16K/32K CHR")
    if mapper == 79 and (prg_n not in (2, 4) or not 1 <= chr_n <= 8):
        sys.exit("NINA-03/06 supports 32K/64K PRG and up to 64K CHR ROM")
    if kind == "mmc1" and chr_n > 16: sys.exit("MMC1 with more than 128K CHR is not supported")
    if kind == "mmc1" and prg_n > 16: sys.exit("MMC1 with more than 256K PRG (SUROM) not supported")
    if ux and (prg_n < 2 or prg_n & (prg_n - 1)): sys.exit(f"{kind} with {prg_n} PRG banks not supported")
    if not ux and prg_n not in (1, 2): sys.exit(f"NROM with {prg_n} PRG banks")
    if chr_n & (chr_n - 1): sys.exit(f"{chr_n} CHR banks not supported")
    chr_ram = chr_n == 0
    mmc3_chr = mmc3 and not chr_ram         # CHR ROM switched in 1K / 2K pieces
    mmc1_chr = kind == "mmc1" and chr_n > 1  # CHR ROM switched in 4K / 8K pieces
    chr8 = mapper in (3, 11, 66, 79) and chr_n > 1
    chr_rom_switched = mmc3_chr or mmc1_chr or chr8
    trainer = 512 if rom[6] & 4 else 0
    prg_off = 16 + trainer
    prg = rom[prg_off: prg_off + prg_n * 0x4000]
    chr_off = prg_off + prg_n * 0x4000
    chr_rom = rom[chr_off: chr_off + chr_n * 0x2000]
    if mapper in (3, 7, 11, 66, 79) and (len(prg) != prg_n * 0x4000 or len(chr_rom) != chr_n * 0x2000):
        sys.exit("truncated PRG or CHR data")
    chr_ = bytes(0x2000) if chr_ram or chr_rom_switched else chr_rom[:0x2000]
    if len(chr_) < 0x2000:
        chr_ = chr_ + bytes(0x2000 - len(chr_))
        print(f"warning: CHR data is only {len(chr_)} bytes; padded with zeros", file=sys.stderr)
    mirror_v = 0 if mapper == 7 else rom[6] & 1
    # PRG RAM at $6000-$7FFF: NES 2.0 gives its size; otherwise 8K on
    # MMC1 / MMC3 boards and with a battery. MMC1 (SOROM / SXROM) selects
    # 8K banks with CHR register 0 bits 3 / 3-2.
    if rom[7] & 0x0C == 0x08:
        wram = sum(64 << n for n in (rom[10] & 15, rom[10] >> 4) if n)
    else:
        wram = 0x2000 if kind in ("mmc1", "mmc3") or rom[6] & 2 else 0
    wram_banks = min(4 if kind == "mmc1" else 1, max(1, wram // 0x2000)) if wram else 0

    return Cartridge(mapper, kind, full, ux, mmc3, prg_n, chr_n, chr_ram, mmc3_chr, mmc1_chr, chr8,
                     chr_rom_switched, prg, chr_rom, chr_, mirror_v, wram_banks)
