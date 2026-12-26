; NES PPU emulation on the V9990 (P1 mode).
;
; Background: layer A. Each NES tile exists in VRAM in 4 palette variants
; (pattern = bgtable*1024 + palette*256 + tile), so a name-table entry
; carries the attribute palette. Physical nametable k is placed in the
; 64x64 V9990 map twice so the 512x512 roll matches NES mirroring:
;   vertical mirroring:   columns k*32.., rows r and r+30
;   horizontal mirroring: rows k*30+r, columns c; and rows (1-k)*30+r,
;   columns c+32: the right half has the nametables in the other order, so
;   a view that crosses the NES wrap (line 480 -> 0) never crosses the map's
;   own wrap at 512 (calc_scroll picks the half). A game that scrolls X
;   needs both halves the same: from its first X scroll on (hm_dup), the
;   right half is a plain copy again, and rows 60-63 repeat rows 0-3.
; Sprites: NES sprite i -> V9990 sprite i, pattern slot i, uploaded on
; change (palette and flips baked in; V9990 sprites cannot flip).
; Palette: NES palette index i -> V9990 palette entry i (sprites use
; palette block 1 = entries 16-31).
;
; I/O handlers take/return the value in L and preserve AF, BC, DE.

ppu_rd_tab:
        dw io_r_open, io_r_open, io_r_2002, io_r_open
        dw io_r_2004, io_r_open, io_r_open, io_r_2007
ppu_wr_tab:
        dw io_w_2000, io_w_2001, io_nop, io_w_2003
        dw io_w_2004, io_w_2005, io_w_2006, io_w_2007

; Background table, sprite size and sprite table take effect in ppu_apply.
io_w_2000:
        push af
        ld a, (t_set)
        or a
        call nz, t_sync
        ld a, l
        ld (ppu_ctrl), a
        pop af
        ret

; Latched only: games turn rendering off at the start of their NMI and back
; on at the end, which is invisible on a NES but would blank the top of the
; V9990 picture if the NMI outlasts vblank. isr writes R#8 at vblank.
io_w_2001:
        push af
        ld a, (s0_vp)
        or a
        jr z, w2001_s
        ld a, l
        and $18
        call nz, s0_vnow        ; rendering starts from the address set meanwhile
w2001_s:
        ld a, l
        ld (ppu_mask), a
if MMC3
else
        ld a, (split_on)
        dec a                   ; $FF: not below a split
        jr nz, w2001_i
        ld a, l
        and $18
        jr nz, w2001_n
        ld a, (bot_on)
        or a
        call nz, bot_keep
        xor a
w2001_n:
        ld (bot_on), a
        ld a, l
w2001_i:
        ld (mask_irq), a
endif
        pop af
        ret

if MMC3
else
; Rendering goes off below the split: the scroll and tables until there.
bot_keep:
        push hl
        ld a, (t_set)
        or a
        call nz, t_sync
        ld a, (scroll_x)
        ld l, a
        ld a, (ppu_ctrl)
        ld h, a
        ld (bot_xc), hl
        pop hl
        ret
bot_xc: dw 0                    ; scroll_x, ppu_ctrl
bot_on: db 1                    ; 0: they count
endif

; (ppu_mask) -> V9990 R#8 (display / sprite enable). Interrupts off.
mask_apply:
        call mask_now
        and $08
        jr z, ma_bg_off
        ld a, (bg_masked)
        or a
        jr z, ma_display
        call bg_palette_restore
        xor a
        ld (bg_masked), a
        jr ma_display
if MMC3
; A = $2001 for the top of the picture. What a scanline IRQ wrote is for the
; lines after it (GI Joe blanks the bottom), unless the program wrote since.
mask_now:
        ld a, (irq_rdy)         ; the handlers are still running (longer than a
        or a                    ; frame, Jungle Book)
        jr z, mn_top
        ld a, (ppu_mask)
        ld hl, mask_irq
        cp (hl)
        ret nz
mn_top: ld a, (mask_top)
        ret
mask_top: db 0                  ; $2001 before the frame's IRQs,
mask_irq: db 0                  ; and after them
else
; A = $2001 for the top of the picture: what was written below the sprite-0
; split is for the lines after it (Back to the Future hides the sprites under
; its status bar). Rendering off counts for that frame only: more likely the
; program goes on to load something.
mask_now:
        ld a, (ppu_mask)
        ld hl, mask_irq
        cp (hl)
        ret nz
        and $18
        jr nz, mn_top
        ld a, (split_on)
        or a
        ret z
mn_top: ld a, (mask_top)
        ret
mask_top: db 0                  ; $2001 at the split,
mask_irq: db $FF                ; and written below it; $FF: nothing
endif
ma_bg_off:
        ld a, (bg_masked)
        or a
        jr nz, ma_display
        call bg_palette_blank
        ld a, 1
        ld (bg_masked), a
        jr ma_display
ma_display:
        call mask_now
        ld l, a
        ld h, $02
        and $18
        jr z, ma_off
        ld h, $82               ; display on
ma_off:
        ld a, l
        and $10
        jr nz, ma_spr
        set 6, h                ; sprites off
ma_spr:
        ld a, h
        ld c, 8
        jp vreg

; Vblank flag clears on read. Sprite-0 hit is reported from the second read
; of a frame on.
; Sprite-0 polling loops (picked by the translator): waiting for the flag
; to clear sees it clear; waiting for the hit sees it at once, and only that
; starts the split (snapshotting the above-split scroll). Plain reads, often
; just resetting the $2005/$2006 latch, never split the screen.
; The _a pair: BIT $2002 / BEQ or BNE back, the mask is in A.
io_r_2002_aclr:
        push af
        bit 6, a
        jr z, r2002_af
        pop af
io_r_2002_s0clr:
        call io_r_2002
        res 6, l
        ret
io_r_2002_ahit:
        push af
        bit 6, a
        jr z, r2002_af
        pop af
        jr io_r_2002_s0hit
r2002_af:
        pop af

io_r_2002:
        push af
        ld a, (ppu_status)
        ld l, a
        and $7F
        ld (ppu_status), a
        xor a
        ld (ppu_w), a
        ld a, (s0_state)
        or a
        jr nz, r2002_set
        inc a
        ld (s0_state), a
        res 6, l
        pop af
        ret
r2002_set:
        ld a, (in_nmi)          ; a handler can wait for the end of vblank by this
        or a                    ; flag (Zelda 2 $A737, Lifeforce $F9B3), and no isr
        jr z, r2002_s1          ; clears it meanwhile: clear on every 32nd read
        ld a, (s0_state)
        inc a
        and 31
        ld (s0_state), a
r2002_s1:
        set 6, l
        pop af
        ret

io_r_2002_s0hit:
        push af
        ld a, 1
        ld (s0_state), a
        pop af
        call io_r_2002
        push af
        ld a, (split_on)
        or a
        jr nz, r2002_done
        ld a, (OAM)
        cp $EF
        jr nc, r2002_done       ; sprite 0 hidden: no split
if MMC3
        call pal_flush
else
        ld a, (pal_spl)
        or a
        jr z, s0h_pf
        push bc
        push de
        push hl
        ld de, pal_top
        ld b, 32
        call pal_conv
        xor a
        ld (pal_dfr), a
        pop hl
        pop de
        pop bc
s0h_pf: call pal_flush
endif
        ld a, (t_set)
        or a
        call nz, t_sync
        ld a, (scroll_x)
        ld (top_sx), a
        ld a, (scroll_y)
        ld (top_sy), a
        ld a, (ppu_ctrl)
        ld (top_ctrl), a
if MMC3
else
        ld a, (ppu_mask)
        ld (mask_top), a
        ld a, 1
        ld (bot_on), a
endif
        xor a
        ld (s0_vset), a
        ld (s0_vp), a
if CHR_ROM_SWITCHED
        push bc
        push de
        push hl
        ld hl, map_calc
        call vid_go
        ld hl, pmap
        ld de, top_map
        ld bc, 8
        ldir
        pop hl
        pop de
        pop bc
endif
        ld a, 1
        ld (split_on), a
if MMC3
else
        ld a, (in_nmi)          ; by the main program: its split is for the frame
        or a                    ; after the NMI (isr, Ninja Gaiden)
        jr nz, r2002_done
        inc a
        ld (s0_main), a
endif
r2002_done:
        pop af
        ret

io_w_2003:
        push af
        ld a, l
        ld (oam_addr), a
        pop af
        ret

io_w_2004:
        push af
        push de
        ld a, (oam_addr)
        ld e, a
        ld d, OAM >> 8
        ld a, l
        ld (de), a
        inc e
        ld a, e
        ld (oam_addr), a
        ld a, 1
        ld (spr_dirty), a
        pop de
        pop af
        ret

io_r_2004:
        push af
        push de
        ld a, (oam_addr)
        ld e, a
        ld d, OAM >> 8
        ld a, (de)
        ld l, a
        pop de
        pop af
        ret

io_w_2005:
        push af
        ld a, (ppu_w)
        xor 1
        ld (ppu_w), a
        ld a, (t_set)
        jr z, w2005_y
        or a
        call nz, t_sync
        ld a, l
        ld (scroll_x), a
        pop af
        ret
w2005_y:
        or a
        call nz, t_sync
        ld a, l
        ld (scroll_y), a
        push bc                 ; also between the two $2006 writes: its bits 8-9
        rlca                    ; and 12-14 (the usual full scroll change)
        rlca
        ld b, a
        and 3
        ld c, a
        ld a, b
        rlca
        rlca
        and $70
        or c
        ld c, a
        ld a, (t_hi)
        and $0C
        or c
        ld (t_hi), a
        pop bc
        pop af
        ret

; The PPU has one register (t) behind $2005, $2006 and the nametable bits of
; $2000. A $2006 pair is noted here, and sets the scroll when somebody asks.
; Preserves all but AF.
t_sync:
        push bc
        ld a, (t_lo)
        ld b, a
        and 31
        add a, a
        add a, a
        add a, a
        ld c, a
        ld a, (scroll_x)        ; fine X stays
        and 7
        or c
        ld (scroll_x), a
        ld a, (t_hi)
        ld c, a
        srl a                   ; coarse Y: C bits 1-0, B bits 7-5
        rr b
        srl a
        rr b
        ld a, b
        and $F8
        ld b, a
        ld a, c                 ; fine Y: bits 6-4
        rrca
        rrca
        rrca
        rrca
        and 7
        or b
        ld (scroll_y), a
        ld a, c
        rrca
        rrca
        and 3
        ld c, a
        ld a, (ppu_ctrl)
        and $FC
        or c
        ld (ppu_ctrl), a
        xor a
        ld (t_set), a
        pop bc
        ret
t_set:  db 0                    ; a $2006 pair not in scroll_x/y yet:
t_hi:   db 0
t_lo:   db 0

; The picture goes on from the $2006 address now, below a sprite-0 split.
s0_vnow:
        push hl
        ld hl, (ppu_vaddr)
        ld (s0_v), hl
        pop hl
        xor a
        ld (s0_vp), a
        inc a
        ld (s0_vset), a
        ret
s0_v:   dw 0
s0_vp:  db 0                    ; such an address waits for rendering to go on

io_w_2006:
        push af
        ld a, (ppu_w)
        xor 1
        ld (ppu_w), a
        ld a, l
        jr z, w2006_lo
        and $3F
        ld (t_hi), a
        pop af
        ret
w2006_lo:
        ld (ppu_vaddr), a
        ld (t_lo), a
        ld a, (t_hi)
        ld (ppu_vaddr + 1), a
        ld a, 1
        ld (t_set), a
        ld a, (split_on)
        or a
        jr z, w2006_s
        ld (s0_vp), a
        ld a, (ppu_mask)
        and $18
        call nz, s0_vnow
w2006_s:
if MMC3
        ld a, 1                 ; mid-frame: moves the picture (irq_one)
        ld (irq_vset), a
endif
        pop af
        ret

io_w_2007:
        push af
        push bc
        push de
        ld a, l
        ld (wr_val), a
        ld hl, (ppu_vaddr)
        call ppu_write
        call vaddr_inc
        pop de
        pop bc
        pop af
        ret

io_r_2007:
        push af
        push bc
        push de
        ld hl, (ppu_vaddr)
        ld a, h
        and $3F
        ld h, a
        cp $3F
        jr nc, r2007_pal
        call ppu_peek
        ld a, (ppu_buf)
        ld h, a
        ld a, l
        ld (ppu_buf), a
        ld l, h
        jr r2007_done
r2007_pal:
        call pal_index
        ld h, PAL_SHADOW >> 8
        ld l, (hl)
r2007_done:
        push hl
        call vaddr_inc
        pop hl
        pop de
        pop bc
        pop af
        ret

vaddr_inc:
        ld hl, (ppu_vaddr)
        ld de, 1
        ld a, (ppu_ctrl)
        and 4
        jr z, vinc_1
        ld e, 32
vinc_1: add hl, de
        ld a, h
        and $3F
        ld h, a
        ld (ppu_vaddr), hl
        ret

; L = palette address low byte -> L = palette index with mirrors folded
pal_index:
        ld a, l
        and $1F
        ld l, a
        and $13
        cp $10
        ret nz
        ld a, l
        and $0F
        ld l, a
        ret

; A = nametable number (0-3) -> A = physical nametable (0-1)
nt_mirror:
if AXROM
        ld a, (ax_page)
        ret
else
        push hl
        ld hl, mir_v
        bit 0, (hl)
        pop hl
        jr nz, ntm_v
        rrca
ntm_v:  and 1
        ret
endif

; HL = PPU address $0000-$3EFF -> L = byte
ppu_peek:
        ld a, h
        cp $20
        jr c, pk_chr
        rrca
        rrca
        and 3
        call nt_mirror
        add a, a
        add a, a
        ld b, a
        ld a, h
        and 3
        add a, b
        add a, NT_SHADOW >> 8
        ld h, a
        ld l, (hl)
        ret
pk_chr:
if CHR_ROM_SWITCHED
        push hl                 ; the copy must show the banks mapped now (games
        ld a, (chr_remap)       ; read CHR ROM data through $2007)
        or a
        jr nz, pk_new
        call pk_slot
        jr z, pk_now
        pop hl                  ; (pk_slot changed it)
        push hl
pk_new: ld a, i
        jp pe, $+5              ; NMOS bug: an interrupt at LD A,I reads as DI
        ld a, i
        push af
        di
        ld a, (chr_remap)
        or a
        jr z, pk_cp
        push hl
        ld hl, map_calc
        call vid_go
        pop hl
pk_cp:  call pk_slot
        call nz, cr_copy
        pop af
        jp po, pk_now
        ei
pk_now: pop hl
endif
        ld a, DSEG_MISC
        call win_map
        ld a, h
        or $80
        ld h, a
        ld l, (hl)
        ret

if CHR_ROM_SWITCHED
; H = PPU address high byte -> C = its 1K slot, A = the bank mapped there, HL =
; the bank the copy has there; Z if it is the same.
pk_slot:
        ld a, h
        rrca
        rrca
        and 7
        ld c, a
        ld b, 0
        ld hl, pmap
        add hl, bc
        ld a, (hl)
        ld hl, mc_map
        add hl, bc
        cp (hl)
        ret

; Run the routine at HL in the video segment (vid.asm).
vid_go: ld a, DSEG_VID
        call win_map
        jp (hl)
endif

; A = segment -> page 2 (cached). Preserves HL.
win_map:
        push hl
        ld hl, win_seg
        cp (hl)
        jr z, wm_ok
        ld (hl), a
        out (MAP_P2), a
wm_ok:  pop hl
        ret

; HL = PPU address, (wr_val) = value. Clobbers everything but IX/IY.
ppu_write:
        ld a, h
        and $3F
        ld h, a
        cp $20
if CHR_RAM
        jp c, chr_write
else
        ret c                   ; pattern tables are CHR ROM
endif
        cp $3F
        jr nc, pw_pal
        rrca
        rrca
        and 3
        call nt_mirror
        ld (nt_k), a
        ld a, h
        and 3
        ld h, a
        ld (nt_off), hl
        ld a, (nt_k)
        add a, a
        add a, a
        add a, h
        add a, NT_SHADOW >> 8
        ld d, a
        ld e, l
        ld a, (de)
        ld c, a                 ; old byte
        ld a, (wr_val)
        ld (de), a
        ld a, h
        cp 3
        jp nz, nt_cell
        ld a, l
        cp $C0
        jp c, nt_cell
        ld a, (wr_val)
        xor c
        ret z                   ; attribute byte unchanged
        ld (nt_x), a
        jp nt_attr
pw_pal: call pal_index
        ld h, PAL_SHADOW >> 8
        ld a, (wr_val)
        and $3F
        ld (hl), a
        ld e, l
        ld a, (split_on)        ; written below a split: those colours are for the
if MMC3                         ; bottom, the picture keeps the top's (Dash Galaxy)
        ld hl, irq_rdy
        xor 1
        and (hl)
        xor 1                   ; 0 if neither a split nor a line IRQ's handler
endif
        or a
        jr nz, pw_pal_dfr
        ld a, (bg_masked)
        or a
        jr z, pw_pal_apply
        ld a, e
        cp 16
        jr nc, pw_pal_apply
        or a
        jr nz, pw_pal_skip
        call bg_palette_blank
        ret
pw_pal_apply:
        ld a, (wr_val)
        and $3F
        jp pal_set
pw_pal_skip:
        ret
pw_pal_dfr:
        ld a, 1
        ld (pal_dfr), a
        ret

; The colours put off that the top's handler has not written again: they are for
; the whole picture. At the next split, or after an NMI without one.
pal_flush:
        ld a, (pal_dfr)
        or a
        ret z
        push bc
        push de
        push hl
        xor a
        ld (pal_dfr), a
        ld a, (bg_masked)
        or a
        call nz, bg_palette_blank
        ld hl, PAL_SHADOW + 16
        ld de, 16 * 256 + 16
        call bp_restore
        ld a, (bg_masked)
        or a
        call z, bg_palette_restore
        pop hl
        pop de
        pop bc
        ret
pal_dfr: db 0
if MMC3
else
; PAL_SHADOW's first B colours -> their V9990 bytes at DE.
pal_conv:
        ld hl, PAL_SHADOW
pc_l:   ld a, (hl)
        inc hl
        push hl
        push bc
        ld l, a
        ld h, 0
        ld b, h
        ld c, a
        add hl, hl
        add hl, bc
        ld bc, nes_rgb
        add hl, bc
        ldi
        ldi
        ldi
        pop bc
        pop hl
        djnz pc_l
        ret
; B bytes at HL -> the V9990 palette from entry 0 on. Interrupts off.
pal_load:
        ld a, 14
        out (V_REGS), a
        xor a
        out (V_REGD), a
        ld c, V_PAL
        otir
        ret
pal_spl: db 0                   ; the split on screen has its own colours
pal_bot: defs 48, 0
pal_top: defs 96, 0
endif

; P1 cannot disable layer A separately from sprites. When the NES hides BG,
; match its palette to the universal backdrop; keep PAL_SHADOW intact.
bg_palette_blank:
        ld a, (PAL_SHADOW)
        ld d, 16
        ld e, 0
bp_blank:
        push af
        call pal_set
        pop af
        inc e
        dec d
        jr nz, bp_blank
        ret

bg_palette_restore:
        ld hl, PAL_SHADOW
        ld d, 16
        ld e, 0
bp_restore:
        ld a, (hl)
        push hl
        call pal_set
        pop hl
        inc hl
        inc e
        dec d
        jr nz, bp_restore
        ret

; A = NES colour, E = palette index: load V9990 palette entry E.
pal_set:
        ld l, a
        ld h, 0
        ld c, l
        ld b, 0
        add hl, hl
        add hl, bc
        ld bc, nes_rgb
        add hl, bc
        ld a, i
        jp pe, $+5              ; NMOS bug: an interrupt at LD A,I reads as DI
        ld a, i
        push af
        di
        ld a, 14
        out (V_REGS), a
        ld a, e
        add a, a
        add a, a
        out (V_REGD), a
        ld a, (hl)
        out (V_PAL), a
        inc hl
        ld a, (hl)
        out (V_PAL), a
        inc hl
        ld a, (hl)
        out (V_PAL), a
        pop af
        jp po, $+4
        ei
        ret

if CHR_ROM_SWITCHED
; $2007 reads: A = 1K bank for slot C, HL = its mc_map entry. Copies it from
; the cartridge (page 1) straight into the CHR copy (page 2). Interrupts off.
cr_copy:
        ld (hl), a
        ld e, a
        rrca
        rrca
        rrca
        rrca
        and $0F
        add a, CHR_BANK0
        ld (cr_sseg), a
        ld a, e
        and 15
        add a, a
        add a, a
        or $40
        ld (cr_shi), a
        ld a, c
        add a, a
        add a, a
        or $80
        ld (cr_dhi), a
        ld a, DSEG_MISC
        call win_map
        call cart_in
        ld a, (cr_sseg)
        ld (ASCII16_P1), a
        ld a, (cr_shi)
        ld h, a
        ld l, 0
        ld a, (cr_dhi)
        ld d, a
        ld e, 0
        ld bc, $400
        ldir
        ld b, 1                 ; page 1 back to RAM (the code bank)
        jp set_page_ram

; Tile E (0-63) of 1K bank D: its 8 rows of 4 bytes from the cartridge to
; ct_raw, two pixels a byte. Clobbers all but IX, IY.
ct_load:
        ld a, d
        rrca
        rrca
        rrca
        and $1F
        add a, VCHR_BANK0
        ld (ctl_s + 1), a
        ld a, d
        and 7
        add a, a
        add a, a
        add a, a
        or $40
        ld h, a
        ld a, e
        and $20
        rrca
        rrca
        rrca
        or h
        ld h, a
        ld a, e
        and $1F
        add a, a
        add a, a
        ld l, a
        ld a, i
        jp pe, $+5              ; NMOS bug: an interrupt at LD A,I reads as DI
        ld a, i
        push af
        di
        push hl
        call cart_in
        pop hl
ctl_s:  ld a, 0
        ld (ASCII16_P1), a
        ld de, ct_raw
        ld bc, $08FF
ctl_l:  ldi
        ldi
        ldi
        ldi
        ld a, l                 ; rows are 128 bytes apart
        add a, 124
        ld l, a
        jr nc, $+3
        inc h
        djnz ctl_l
        ld b, 1
        call set_page_ram
        pop af
        ret po
        ei
        ret

; Page 1 -> the cartridge slot.
cart_in:
        ld a, (cart_s)
        cp $FF
        jr z, ci_p
        add a, a                ; it shares the RAM's expanded slot
        add a, a
        ld e, a
        ld a, ($FFFF)
        cpl
        and $F3
        or e
        ld ($FFFF), a
ci_p:   ld a, (cart_p)
        add a, a
        add a, a
        ld e, a
        in a, (PPI_SLOT)
        and $F3
        or e
        out (PPI_SLOT), a
        ret

        defs (32 - ($ & 31)) & 31, 0
ct_raw:     defs 32             ; a sprite tile (ct_load)
pmap:       defs 8              ; 1K bank per slot of the pattern tables (map_calc),
top_map:    defs 8              ; the one at the sprite-0 hit,
mc_map:     db 0, 1, 2, 3, 4, 5, 6, 7   ; the one in the CHR copy
spr_n:      db 1                ; the ones the sprites are drawn with: entries
spr_ln:     defs SZMAX          ; from the top, first line of each, banks
spr_map:    defs SZMAX * 8
su_zo:      dw spr_map          ; the entry of the current sprite
s0_key:     dw $FFFF            ; bank and tile s0_row is for
s0_row:     db 0
cr_sseg:    db 0
cr_shi:     db 0
cr_dhi:     db 0
cart_p:     db 0                ; cartridge slot
cart_s:     db $FF              ; ... its sub-slot, if it shares RAM's slot
endif

if CHR_SHADOW
if CHR_RAM
; CHR RAM write: HL = PPU address < $2000, (wr_val) = value. The byte goes
; to the CHR copy in DSEG_MISC (which $2007 reads use too) and its tile is
; marked for chr_flush.
chr_write:
        ld a, DSEG_MISC
        call win_map
        ld a, h
        or $80
        ld d, a
        ld e, l
        ld a, (wr_val)
        ex de, hl
        cp (hl)
        ret z                   ; unchanged
        ld (hl), a
        ex de, hl
        ld a, l
        rrca
        rrca
        rrca
        rrca
        and 7
        ld b, a                 ; tile & 7
        add hl, hl
        ld e, h                 ; tile >> 3
        ld d, 0
        ld hl, chr_dirty
        add hl, de
        ld a, 1
        inc b
cw_sh:  dec b
        jr z, cw_set
        add a, a
        jr cw_sh
cw_set: or (hl)
        ld (hl), a
        ld a, 1
        ld (chr_any), a
        ret
endif

; Rebuild the tiles written since the last flush (one bit per tile in
; chr_dirty): the 4 palette copies of the background pattern in VRAM, the
; sprite source rows (spr0/spr1) and s0row. Then the sprite pattern cache
; is emptied, so every sprite is uploaded again from the new tiles. Limit
; each vblank to 4 tiles; leave remaining dirty bits queued for the next.
; Interrupts off; clobbers everything but IX/IY.
chr_flush:
        xor a
        ld (chr_any), a
        ld (cf_count), a
        ld hl, chr_dirty
        ld a, 64
cf_byte:
        ld (cf_left), a
        ld a, (hl)
        or a
        jr z, cf_next
        push hl
        ld c, a                 ; tiles left in this byte
        ld a, (cf_left)
        neg
        add a, 64
        ld l, a
        ld h, 0
        add hl, hl
        add hl, hl
        add hl, hl              ; first tile of the byte
        ld b, 8
cf_bit: srl c
        jr nc, cf_skip
        push bc
        push hl
        call chr_tile
        pop hl
        pop bc
        ld a, (cf_count)
        inc a
        ld (cf_count), a
        cp 4
        jr z, cf_partial
cf_skip:
        inc hl
        djnz cf_bit
        pop hl
        xor a
        ld (hl), a
cf_next:
        inc hl
        ld a, (cf_left)
        dec a
        jr nz, cf_byte
        jr cf_done
cf_partial:
        ld a, 9                 ; restore the remaining bits to their slots
        sub b                   ; B still counts the current and later bits
        ld d, a
cf_restore:
        sla c
        dec d
        jr nz, cf_restore
        pop hl
        ld (hl), c
        ld a, 1                  ; resume remaining CHR work next vblank
        ld (chr_any), a
        ret
cf_done:
        ld hl, SC_THI           ; empty the sprite pattern cache
        ld de, SC_THI + 1
        ld bc, $FF
        ld (hl), $FF
        ldir
        ld a, 1
        ld (spr_dirty), a
        ret

; HL = tile 0-511: rebuild it from the CHR copy.
chr_tile:
        ld (ct_t), hl
        ld a, DSEG_MISC
        call win_map
        add hl, hl
        add hl, hl
        add hl, hl
        add hl, hl
        set 7, h
        ld de, ct_raw           ; 8 rows x 4 bytes of 2-bit pixels
        ld b, 8
ct_row: push bc
        ld c, (hl)              ; plane 0
        ld a, l
        add a, 8
        ld l, a
        ld b, (hl)              ; plane 1
        sub 7
        ld l, a
        push hl
        ld h, 4
ct_px:  xor a                   ; two pixels: 00 b c 00 b c
        sla b
        rla
        sla c
        rla
        add a, a
        add a, a
        sla b
        rla
        sla c
        rla
        ld (de), a
        inc de
        dec h
        jr nz, ct_px
        pop hl
        pop bc
        djnz ct_row

        ld hl, ct_raw           ; s0row: first row with a pixel set
        ld bc, $0800
ct_s0l: ld a, (hl)
        inc hl
        or (hl)
        inc hl
        or (hl)
        inc hl
        or (hl)
        inc hl
        jr nz, ct_s0f
        inc c                   ; 8: blank
        djnz ct_s0l
ct_s0f: ld hl, (ct_t)
        ld de, s0row
        add hl, de
        ld (hl), c

        ld hl, ct_raw           ; mirrored rows for h-flipped sprites
        ld de, ct_raw + 32
        ld b, 8
ct_fl:  push bc
        inc hl
        inc hl
        inc hl
        ld b, 4
ct_fb:  ld a, (hl)
        rrca
        rrca
        rrca
        rrca
        ld (de), a
        inc de
        dec hl
        djnz ct_fb
        ld bc, 5
        add hl, bc
        pop bc
        djnz ct_fl

        ld hl, (ct_t)           ; sprite source: (tile * 2 + hflip) * 32
        ld a, h
        add a, DSEG_SPR0
        call win_map
        ld h, 0
        add hl, hl
        add hl, hl
        add hl, hl
        add hl, hl
        add hl, hl
        add hl, hl
        set 7, h
        ex de, hl
        ld hl, ct_raw
        ld bc, 64
        ldir

        ; background: pattern P = table*1024 + palette*256 + tile at
        ; (P / 32) * 1024 + (P % 32) * 4, rows 128 bytes apart
        ld hl, (ct_t)
        ld a, l
        and 31
        add a, a
        add a, a
        ld (ct_lo), a
        ld a, l
        rlca
        rlca
        rlca
        and 7
        add a, a
        add a, a
        bit 0, h
        jr z, ct_t0
        add a, 128
ct_t0:  ld (ct_hi), a
        ld de, ct_raw
        ld c, SPR_LUT >> 8      ; same expansion: pixel v -> palette*4 + v
ct_pal: ld b, 0
ct_bgr: ld a, b
        rrca
        and $80
        ld l, a
        ld a, (ct_lo)
        or l
        ld l, a
        ld a, b
        srl a
        ld h, a
        ld a, (ct_hi)
        add a, h
        ld h, a
        xor a
        call vwaddr
        ld h, c
        ld a, (de)
        inc de
        ld l, a
        ld a, (hl)
        out (V_VRAM), a
        ld a, (de)
        inc de
        ld l, a
        ld a, (hl)
        out (V_VRAM), a
        ld a, (de)
        inc de
        ld l, a
        ld a, (hl)
        out (V_VRAM), a
        ld a, (de)
        inc de
        ld l, a
        ld a, (hl)
        out (V_VRAM), a
        inc b
        ld a, b
        cp 8
        jr nz, ct_bgr
        ex de, hl
        ld de, -32
        add hl, de
        ex de, hl
        ld a, (ct_hi)
        add a, 32
        ld (ct_hi), a
        inc c
        ld a, c
        cp (SPR_LUT >> 8) + 4
        jr nz, ct_pal
        ret

chr_dirty:
        defs 64, 0
ct_raw:
        defs 64, 0
endif

; Rewrite the V9990 entries for cell (nt_k, nt_off), nt_off < $3C0.
nt_cell:
if AXROM
        ld a, (ax_shown)        ; a write to the page that is not on screen
        ld hl, nt_k
        cp (hl)
        ret nz
endif
        ld hl, (nt_off)
        ld a, l
        and 31
        ld (nt_c), a
        add hl, hl
        add hl, hl
        add hl, hl
        ld a, h
        ld (nt_r), a
        ld hl, (nt_off)
        ld a, (nt_k)
        add a, a
        add a, a
        add a, h
        add a, NT_SHADOW >> 8
        ld h, a
        ld a, (hl)
        ld (nt_tile), a
        ld a, (nt_r)            ; attribute byte for this cell
        and $1C
        add a, a
        ld l, a
        ld a, (nt_c)
        rrca
        rrca
        and 7
        add a, l
        add a, $C0
        ld l, a
        ld a, (nt_k)
        add a, a
        add a, a
        add a, (NT_SHADOW >> 8) + 3
        ld h, a
        ld c, (hl)
        ld a, (nt_r)            ; quadrant shift 0/2/4/6
        and 2
        add a, a
        ld b, a
        ld a, (nt_c)
        and 2
        or b
        jr z, nc_ns
        ld b, a
nc_sh:  srl c
        djnz nc_sh
nc_ns:  ld a, c
        and 3
        ld b, a
if CHR_ROM_SWITCHED
        ld a, (nt_k)            ; the VRAM slot its row uses for this quarter of
        or a                    ; the tiles
        ld a, (nt_r)
        jr z, nc_k0
        add a, 30
nc_k0:  add a, a
        add a, a
        ld l, a
        ld a, (nt_tile)
        ld c, a
        rlca
        rlca
        and 3
        or l
        ld l, a
        ld h, ROWMAP >> 8
        ld a, c
        and $3F
        ld c, a
        ld a, (hl)
        and $C0
        or c
        ld (nt_tile), a
        ld a, (hl)
        and $1C
else
        ld a, (nt_r)            ; above a sprite-0 table split: the other table
        ld hl, bg_row
        cp (hl)
        ld a, (bg_shown)
        jr nc, nc_bt
        xor 4
nc_bt:
endif
        or b
        ld (nt_ehi), a          ; pattern bits 12-8: table*4 + palette
if AXROM
        ; Repeat the selected physical page in all four nametables.
        ld a, (nt_c)
        ld c, a
        ld a, (nt_r)
        ld b, a
        call nt_emit
        set 5, c
        call nt_emit
        ld a, b
        add a, 30
        ld b, a
        call nt_emit
        res 5, c
        jp nt_emit
endif
        ld a, (mir_m)
        or a
        jr z, nc_hor
        ld a, (nt_k)
        rrca
        rrca
        rrca
        ld b, a
        ld a, (nt_c)
        or b
        ld c, a
        ld a, (nt_r)
        ld b, a
        call nt_emit
        ld a, (vm_dup)          ; rows 30-59: only once the view can reach them
        or a
        ret z
        ld a, b
        add a, 30
        ld b, a
        jp nt_emit
nc_hor: ld a, (nt_k)
        or a
        jr z, nc_h0
        ld a, 30
nc_h0:  ld b, a
        ld a, (nt_r)
        add a, b
        ld b, a
        ld a, (nt_c)
        ld c, a
if CHR_ROM_SWITCHED
        ld a, (hm_dup)
        or a
        jr z, nt_hd1
        call nt_both
        ld a, b
        cp 4
        jr nc, nt_al
        push bc
        add a, 60
        ld b, a
        call nt_both
        pop bc
nt_al:  call al_of
        ret nc
        jr nt_raw
nt_both:
        call al_in
        ret c
nt_raw: call nt_emit            ; both halves
        set 5, c
        call nt_emit
        res 5, c
        ret
nt_hd1: call nt_emit
        set 5, c
        jr nt_hd
endif
        call nt_emit
        ld a, c
        add a, 32
        ld c, a
        ld a, (hm_dup)
        or a
        jr z, nt_hd
        call nt_emit
        ld a, b
        cp 4
        ret nc
        ld a, c
        sub 32
        ld c, a
        ld a, b
        add a, 60
        ld b, a
        call nt_emit
        ld a, c
        add a, 32
        ld c, a
        jp nt_emit
nt_hd:
        ld a, b                 ; right half: the other nametable order
        sub 30
        jr nc, nc_h1
        add a, 60
nc_h1:  ld b, a
        jp nt_emit

if CHR_ROM_SWITCHED
; Map rows al_d on (al_n of them) show a copy of nametable rows al_s on
; (al_fix in vid.asm). C if map row B is one of them. Preserves BC, DE.
al_in:  ld a, b
        ld hl, al_d
        sub (hl)
        and 63
        ld hl, al_n
        cp (hl)
        ret
; B = nametable row (0-59) -> C and B = its map row in the copy, if it has one.
al_of:  ld a, b
        ld hl, al_s
        sub (hl)
        jr nc, $+4
        add a, 60
        ld hl, al_n
        cp (hl)
        ret nc
        ld hl, al_d
        add a, (hl)
        and 63
        ld b, a
        scf
        ret
al_d:   db 0
al_s:   db 0
al_n:   db 0
endif

; -> A = NES line of the sprite-0 split: sprite 0 Y + 2 + first opaque row.
s0_line:
if CHR_ROM_SWITCHED
        ld a, (OAM + 1)
        ld e, a
        ld a, (ppu_ctrl)
        ld d, a
        and 8                   ; pattern table; 8x16: from the tile number
        bit 5, d
        jr z, sl_8
        ld a, e
        res 0, e
        and 1
sl_8:   jr z, sl_tab
        ld a, 4
sl_tab: ld l, a
        ld a, e
        rlca
        rlca
        and 3
        or l
        ld hl, spr_map
        add a, l
        ld l, a
        jr nc, $+3
        inc h
        ld d, (hl)              ; bank
        ld a, e
        and $3F
        ld e, a
        ld hl, (s0_key)
        or a
        sbc hl, de
        jr z, sl_same
        ld (s0_key), de
        call sl_scan
        jr nc, sl_rowf
        ld a, (ppu_ctrl)        ; 8x16: the lower tile (Ninja Gaiden)
        and $20
        jr z, sl_none
        ld de, (s0_key)
        inc e
        call sl_scan
        ld a, c
        set 3, a
        ld c, a
        jr nc, sl_rowf
sl_none:
        ld c, 0
sl_rowf:
        ld a, c
        ld (s0_row), a
sl_same:
        ld a, (OAM)
        ld hl, s0_row
        add a, (hl)
        add a, 2
        ret
; Tile E of bank D -> C = its first row with a pixel set; carry: blank.
sl_scan:
        call ct_load
        ld hl, ct_raw
        ld bc, $0800
sl_row: ld a, (hl)
        inc hl
        or (hl)
        inc hl
        or (hl)
        inc hl
        or (hl)
        inc hl
        ret nz
        inc c
        djnz sl_row
        scf
        ret
else
        ld a, (OAM + 1)
        ld l, a
        ld h, 0
        ld a, (ppu_ctrl)
        bit 5, a
        jr z, sl_8
        srl l                   ; 8x16: tile bit 0 picks the table
        jr nc, sl_e
        inc h
sl_e:   sla l
        jr sl_t0
sl_8:   and 8
        jr z, sl_t0
        inc h
sl_t0:  ld de, s0row
        add hl, de
        ld a, (hl)
        cp 8
        jr c, sl_r
        ld a, (ppu_ctrl)        ; blank: the lower tile, or none
        and $20
        jr z, sl_r
        inc hl
        ld a, (hl)
        add a, 8
        cp 16
        jr c, sl_r
        xor a
sl_r:   ld hl, OAM
        add a, (hl)
        add a, 2
        ret
endif

s0_vset: db 0                   ; $2006 written since the sprite-0 hit
bot_sy:  dw 0                   ; reg_sy and reg_ctrl below the split
s0_main: db 0                   ; the main program split the frame that ends now
s0_hold: db 0                   ; NMIs that leave its split as it is
mir_m:  db 0                    ; the mirroring the map is drawn with
hm_dup: db 0                    ; horizontal mirroring: right half = left
bg_shown: db 0                  ; BG pattern table in the V9990 map (0 / 4)
bg_row: db 0                    ; NT rows above it use the other BG table
vm_dup: db CROP > 28            ; vertical mirroring: rows 30-59 = rows 0-29
bg_masked: db 0                 ; BG palette hidden while NES $2001 bit 3 is clear

; B = map row, C = map column: write (nt_tile, nt_ehi). Preserves BC, DE.
nt_emit:
        ld a, b
        srl a
        or $C0
        ld h, a
        ld a, b
        rrca
        and $80
        ld l, a
        ld a, c
        add a, a
        add a, l
        ld l, a
        ld a, i
        jp pe, $+5              ; NMOS bug: an interrupt at LD A,I reads as DI
        ld a, i
        push af
        di
        xor a                   ; vwaddr inlined: VRAM address $7xxxx
        out (V_REGS), a
        ld a, l
        out (V_REGD), a
        ld a, h
        out (V_REGD), a
        ld a, $07
        out (V_REGD), a
        ld a, (nt_tile)
        out (V_VRAM), a
        ld a, (nt_ehi)
        out (V_VRAM), a
        pop af
        jp po, $+4
        ei
        ret

; Attribute byte written: refresh those of the 4x4 cells it covers whose
; 2-bit palette changed (nt_x = old XOR new).
nt_attr:
        ld a, (nt_off)
        sub $C0
        ld b, a
        and 7
        add a, a
        add a, a
        ld c, a                 ; first column
        ld a, b
        and $38
        rrca
        ld b, a                 ; first row
        ld d, 4
na_r:   ld a, b
        cp 30
        ret nc
        ld e, 4
        push bc
na_c:   ld a, b                 ; quadrant shift 0/2/4/6 of this cell
        and 2
        add a, a
        ld h, a
        ld a, c
        and 2
        or h
        inc a
        ld h, a
        ld a, (nt_x)
na_sh:  dec h
        jr z, na_tst
        rrca
        jr na_sh
na_tst: and 3
        jr z, na_skip
        ld l, b
        ld h, 0
        add hl, hl
        add hl, hl
        add hl, hl
        add hl, hl
        add hl, hl
        ld a, l
        or c
        ld l, a
        ld (nt_off), hl
        push bc
        push de
        call nt_cell
        pop de
        pop bc
na_skip:
        inc c
        dec e
        jr nz, na_c
        pop bc
        inc b
        dec d
        jr nz, na_r
        ret

; Rebuild every cell (background pattern table switched).
nt_refresh_all:
        push bc
        push de
        push hl
if CHR_ROM_SWITCHED
        ld a, (in_nmi)          ; it lets interrupts in, for frames: no NMI,
        push af                 ; no second redraw meanwhile
        ld a, 1
        ld (in_nmi), a
        ld hl, row_all
        call vid_go
        di
        pop af
        ld (in_nmi), a
else
if AXROM
        ld a, (ax_page)
        ld (ax_shown), a
else
        xor a
endif
nra_k:  ld (nt_k), a
        ld hl, 0
nra_l:  ld (nt_off), hl
        call nt_cell
        ld hl, (nt_off)
        inc hl
        ld a, h
        cp 3
        jr nz, nra_l
        ld a, l
        cp $C0
        jr nz, nra_l
if 1 - AXROM
        ld a, (nt_k)
        inc a
        cp 2
        jr nz, nra_k
endif
endif
        pop hl
        pop de
        pop bc
        ret

; OAM DMA from NES page L.
io_w_4014:
        push af
        push bc
        push de
        ld a, l
        cp $08
        jr nc, dma_slow
        and 7
        add a, NES_RAM >> 8
        ld h, a
        ld l, 0
        ld de, OAM
        ld bc, 256
        ldir
        jr dma_done
dma_slow:
        ld h, a
        ld l, 0
        ld de, OAM
dma_l:  push hl
        call mem_rd
        ld a, l
        ld (de), a
        pop hl
        inc l
        inc e
        jr nz, dma_l
dma_done:
        call spr_update
        pop de
        pop bc
        pop af
        ret

; Convert OAM to V9990 sprites. Clobbers HL; preserves BC, DE, IX, IY.
spr_update:
        ld a, (su_iff)          ; the vblank isr can interrupt a spr_update of
        push af                 ; the main code: keep its su_iff
if CHR_ROM_SWITCHED
        ld hl, (su_zo)
        push hl
        ld hl, spr_map
        ld (su_zo), hl
endif
        push bc
        push de
        push ix
        push iy
        xor a
        ld (spr_dirty), a
        ld a, (spr_ctrl)
        ld (sp_mode), a
        ld c, 4                 ; cache key bits shared by every sprite:
        bit 5, a                ; 8x16 -> bit 2, 8x8 from $1000 -> bit 3
        jr nz, su_kb
        ld c, 0
        bit 3, a
        jr z, su_kb
        ld c, 8
su_kb:  ld a, c
        ld (su_kbase), a
        ld a, i                 ; interrupts stay as they were, except around
        jp pe, $+5              ; NMOS bug: an interrupt at LD A,I reads as DI
        ld a, i
        ld a, 0                 ; VRAM address writes: a long upload must not
        jp po, $+4              ; hold off the split line interrupt
        inc a
        ld (su_iff), a
        ld hl, su_stamp
        inc (hl)
        jr nz, su_st
        inc (hl)                ; not 0, the stamp of a slot no sprite has used: all
su_st:                          ; 256 looked taken by this pass, and su_find went
                                ; round for ever (AD&D Dragon Strike)
        ld c, 1                 ; attribute table at $3FE00, written entry by
                                ; entry; C != 0: VRAM address must be set
        ld hl, OAM
        ld de, SPR_HID          ; DE = hidden flag of the current sprite
        ld b, 64                ; B = sprites left (sprite number = 64 - B)
su_lp:  ld a, (hl)              ; Y
        cp $EF
        jr c, su_show
        ld a, (de)
        or a
        jr z, su_hide
        ld c, 1                 ; already disabled in VRAM: skip it
su_nx:  inc e
        ld a, l
        add a, 4
        ld l, a
        djnz su_lp
        pop iy
        pop ix
        pop de
        pop bc
if CHR_ROM_SWITCHED
        pop hl
        ld (su_zo), hl
endif
        pop af
        ld (su_iff), a
        ret

su_hide:
        ld a, 1
        ld (de), a
        call su_aw
        ld a, $E0               ; below the picture: a disabled sprite still
        out (V_VRAM), a         ; counts in the 16 per line (Y 0 would take
        xor a                   ; lines 1-16 from the real ones)
        out (V_VRAM), a
        out (V_VRAM), a
        ld a, $10               ; disabled
        out (V_VRAM), a
        jr su_nx

su_show:
        xor a
        ld (de), a
        push de
        push bc
if CHR_ROM_SWITCHED
        ld a, (spr_n)
        dec a
        call nz, su_zone
endif
        inc l
        ld e, (hl)              ; E = tile
        inc l
        ld a, (hl)
        and $C3                 ; flips and palette
        ld c, a
        ld a, (su_kbase)
        or c
        ld c, a                 ; C = key high byte
        bit 2, a
        jr z, su_k8
        bit 0, e                ; 8x16: tile bit 0 picks the table
        jr z, su_k16
        set 3, c
su_k16: res 0, e
su_k8:  push hl
        call su_find            ; -> A = pattern
        pop hl
        pop bc
        pop de
        jr nc, su_nup
        ld c, 1                 ; an upload moved the VRAM address
su_nup: push de
        ld d, a                 ; D = pattern
        push hl
        ld a, e
        sub SPR_HID & $FF
        ld l, a                 ; sprite number
        ld h, SPR_PAT >> 8
        ld (hl), d
        pop hl
        dec l
        dec l
        call su_aw
        ld a, (hl)              ; Y
        sub CROP
        out (V_VRAM), a
        ld a, d
        out (V_VRAM), a
        inc l
        inc l
        ld a, (hl)              ; attributes
        inc l
        and $20                 ; behind background
        or $40                  ; palette block 1
        ld d, a
        ld a, (hl)              ; X
        out (V_VRAM), a
        ld a, d
        out (V_VRAM), a
        dec l
        dec l
        dec l
        pop de
        jp su_nx

if CHR_ROM_SWITCHED
; A = entries - 1, HL -> the sprite's Y: the banks of the zone its middle is in.
su_zone:
        push hl
        ld b, a
        ld a, (hl)
        add a, 8
        ld c, a
        ld de, spr_map
        ld hl, spr_ln + 1
su_z:   ld a, c
        cp (hl)
        jr c, su_zd
        inc hl
        ld a, e
        add a, 8
        ld e, a
        jr nc, $+3
        inc d
        djnz su_z
su_zd:  ld (su_zo), de
        pop hl
        ret
endif

; Set the VRAM address to the attribute entry of this sprite (E = its
; hidden-flag address) if a skip or an upload moved it. Clears C.
su_aw:  ld a, c
        or a
        ret z
        ld c, 0
        push hl
        ld a, e
        sub SPR_HID & $FF
        add a, a
        add a, a
        ld l, a
        ld h, $FE
        ld a, $03
        call su_vwaddr
        pop hl
        ret

; vwaddr with interrupts off, then back to spr_update's entry state.
su_vwaddr:
        di
        call vwaddr
        push af
        ld a, (su_iff)
        or a
        jr z, $+3
        ei
        pop af
        ret

; E = tile low byte, C = key high byte (flips and palette in $C3, tile bit 8
; in bit 3, 8x16 in bit 2) -> A = V9990 pattern, uploaded on a miss. Probes
; 4 slots from a hash of the key; a miss takes the first slot not used yet
; in this pass. Carry set if it uploaded. Clobbers BC, DE, HL.
su_find:
if CHR_ROM_SWITCHED
; Here the key names the 1K bank instead of the table, so the patterns of a
; bank switched back and forth stay: D = bank, E = tile in it and flips, C =
; palette and size.
        ld a, e
        rlca
        rlca
        and 3
        bit 3, c
        jr z, sf_t0
        or 4
sf_t0:  ld hl, (su_zo)
        add a, l
        ld l, a
        jr nc, $+3
        inc h
        ld d, (hl)
        ld a, c
        and $C0
        ld l, a
        ld a, e
        and $3F
        or l
        ld e, a
        ld a, c
        and 7
        ld c, a
        rrca                    ; hash: tile x5 (runs of tiles don't pile into
        rrca                    ; one set) ^ bank ^ palette
        rrca
        ld l, a
        ld a, d
        rrca
        rrca
        rrca
        rrca
        xor l
        ld l, a
        ld a, e
        add a, a
        add a, a
        add a, e
        xor l
        and $FC
        ld l, a
        ld b, 0                 ; B = age of the victim slot (in sp_free)
sf_l:   ld h, SC_TLO >> 8
        ld a, (hl)
        cp d
        jr nz, sf_no
        inc h
        ld a, (hl)
        cp e
        jr nz, sf_no
        ld h, SC_KEY >> 8
        ld a, (hl)
        cp c
        jr z, sf_hit
else
        ld a, e                 ; hash: tile x5 (runs of tiles don't pile into
        add a, a                ; one window; a slot outside the 4 probed is
        add a, a                ; never found again) ^ key bits x32
        add a, e
        ld l, a
        ld a, c
        rrca
        rrca
        rrca
        xor l
        ld l, a
        ld d, 4
        ld b, 0                 ; B = age of the victim slot (in sp_free)
sf_l:   ld h, SC_TLO >> 8
        ld a, (hl)
        cp e
        jr nz, sf_no
        inc h
        ld a, (hl)
        cp c
        jr z, sf_hit
endif
sf_no:  ld h, SC_STAMP >> 8     ; B = age of the oldest slot so far (0: none).
        ld a, (su_stamp)        ; Oldest, not first stale: a slot used last
        sub (hl)                ; pass may belong to a sprite later in this
        cp b                    ; one, and evicting it cascades into a miss
        jr c, sf_nx             ; for every sprite, every frame. Age 0 =
        jr z, sf_nx             ; used by this pass: never taken.
        ld b, a
        ld a, l
        ld (sp_free), a
sf_nx:  inc l
if CHR_ROM_SWITCHED
        ld a, l
        and 3
else
        dec d
endif
        jr nz, sf_l
        ld a, b
        or a
        jr nz, sf_take
        ld h, SC_STAMP >> 8     ; whole window in use: take the next free slot
        ld a, (su_stamp)
sf_far: cp (hl)
        jr nz, sf_farok
        inc l
        jr sf_far
sf_farok:
        ld a, l
        ld (sp_free), a
sf_take:
        ld a, (sp_free)
        ld l, a
        ld (sp_pat), a
if CHR_ROM_SWITCHED
        ld h, SC_KEY >> 8
        ld (hl), c
        inc h                   ; SC_TLO, SC_THI, SC_STAMP
        ld (hl), d
        inc h
        ld (hl), e
        inc h
        ld a, (su_stamp)
        ld (hl), a
        ld a, d
        ld (sp_bank), a
        ld a, e
        and $3F
        ld (sp_t0), a
        ld a, e
        and $C0
        or c
        and $C3
        ld (sp_attr), a
else
        ld h, SC_TLO >> 8
        ld (hl), e
        inc h
        ld (hl), c
        inc h
        ld a, (su_stamp)
        ld (hl), a
        ld a, e                 ; tile 0-511 and attributes for the upload
        ld (sp_t0), a
        ld a, c
        rrca
        rrca
        rrca
        and 1
        ld (sp_t0 + 1), a
        ld a, c
        and $C3
        ld (sp_attr), a
endif
        call spr_upload
        ld a, (sp_pat)
        scf                     ; carry: uploaded, the VRAM address moved
        ret
sf_hit: ld h, SC_STAMP >> 8
        ld a, (su_stamp)
        ld (hl), a
        ld a, l
        or a
        ret

; Upload 16 lines of pattern (sp_pat) for tile (sp_t0) with (sp_attr).
; The source tile is mapped once per 8 lines. 8x8 sprites leave lines 8-15
; as they are while no 8x16 pattern has been uploaded (sp_tall): the boot
; cleared them.
spr_upload:
        ld a, (sp_pat)          ; DE = pattern offset within $20000
        and $F0
        rrca
        ld d, a
        ld a, (sp_pat)
        and $0F
        add a, a
        add a, a
        add a, a
        ld e, a
        xor a
        ld (sp_line), a
        ld a, (sp_mode)
        and $20
        jr z, spu_half
        ld (sp_tall), a
spu_half:
        ld a, (sp_mode)
        and $20
        jr nz, spu_tall
        ld a, (sp_line)
        or a
        jp nz, spu_low8
        jr spu_src              ; A = 0: the tile itself
spu_tall:
        ld a, (sp_line)
        rrca
        rrca
        rrca
        and 1
        ld c, a
        ld a, (sp_attr)
        rlca
        and 1
        xor c                   ; vertical flip swaps the two tiles
spu_src:
if CHR_ROM_SWITCHED
        push de
        ld hl, sp_t0
        add a, (hl)
        ld e, a
        ld a, (sp_bank)
        ld d, a
        call ct_load
        pop de
        ld hl, ct_raw
else
        ld hl, (sp_t0)
        add a, l
        ld l, a
        adc a, h
        sub l
        ld h, a                 ; tile index 0-511
        add hl, hl
        add hl, hl
        add hl, hl
        add hl, hl
        add hl, hl
        add hl, hl              ; tile * 64
        ld a, (sp_attr)
        and $40
        rrca
        or l
        ld l, a                 ; + hflip * 32
        ld a, h
        rlca
        rlca
        and 3
        add a, DSEG_SPR0
        call win_map
        ld a, h
        and $3F
        or $80
        ld h, a
endif
        push hl                 ; row 0 of the tile in the window
        ld a, (sp_attr)
        and 3
        add a, SPR_LUT >> 8
        ld b, a                 ; B = palette expansion page
        ld c, 0                 ; C = row xor: 7 when flipped vertically
        ld a, (sp_attr)
        rlca
        jr nc, spu_row
        ld c, 7
spu_row:
        call spu_addr
        pop hl
        push hl
        ld a, (sp_line)
        and 7
        xor c
        add a, a
        add a, a
        or l
        ld l, a                 ; + row * 4
        push de
        ld d, b
if CHR_ROM_SWITCHED
        ld a, (sp_attr)
        and $40
        jr nz, spu_fl
endif
        ld a, (hl)
        inc l
        ld e, a
        ld a, (de)
        out (V_VRAM), a
        ld a, (hl)
        inc l
        ld e, a
        ld a, (de)
        out (V_VRAM), a
        ld a, (hl)
        inc l
        ld e, a
        ld a, (de)
        out (V_VRAM), a
        ld a, (hl)
        ld e, a
        ld a, (de)
        out (V_VRAM), a
spu_rd: pop de
        ld hl, sp_line
        inc (hl)
        ld a, (hl)
        and 7
        jr nz, spu_row
        pop hl
        ld a, (sp_line)         ; 8 or 16
        cp 16
        jp nz, spu_half
        ret
if CHR_ROM_SWITCHED
spu_fl: inc l                   ; flipped: the row backwards
        inc l
        inc l
        ld h, 4
spu_f1: push hl
        ld h, ct_raw >> 8
        ld a, (hl)
        rrca
        rrca
        rrca
        rrca
        ld e, a
        ld a, (de)
        out (V_VRAM), a
        pop hl
        dec l
        dec h
        jr nz, spu_f1
        jr spu_rd
endif
spu_low8:
        ld a, (sp_tall)         ; an 8x16 pattern may have used the slot
        or a
        ret z
spu_zero:
        call spu_addr
        xor a
        out (V_VRAM), a
        out (V_VRAM), a
        out (V_VRAM), a
        out (V_VRAM), a
        ld hl, sp_line
        inc (hl)
        ld a, (hl)
        cp 16
        jr nz, spu_zero
        ret

; VRAM address of line (sp_line) of the pattern at DE. Clobbers A, HL.
spu_addr:
        ld a, (sp_line)
        ld h, a
        rrca
        and $80
        or e
        ld l, a
        ld a, h
        srl a
        add a, d
        ld h, a
        ld a, VR_SPRPAT_HI
        jp su_vwaddr

; ---------------------------------------------------------------------------
; Scroll. Called with interrupts off at the end of each frame's NMI.
; Computes the scroll registers for the next frame. The game's NMI usually
; ends well after vblank, and a mid-frame Y-scroll write would restart the
; picture, so isr writes R#8 and R#17-R#20 at the start of the next frame.
; The pattern tables and sprite size in $2000 are latched too: games often
; write $2000 = 0 at the start of their NMI and restore it at the end, and
; a background table switch rebuilds the whole map, while a sprite update
; in between (OAM DMA) would use the wrong size. They take effect when a
; frame ends with them changed.
ppu_apply:
        ld a, (t_set)
        or a
        call nz, t_sync
if MMC3
else
        ld a, (split_on)
        dec a
        jr nz, pa_now
        ld a, (bot_on)
        or a
        jr nz, pa_now
        ld a, (scroll_x)
        ld l, a
        ld a, (ppu_ctrl)
        ld h, a
        push hl
        ld hl, (bot_xc)
        call pa_set
        call pa_now
        pop hl
pa_set: ld a, l
        ld (scroll_x), a
        ld a, h
        ld (ppu_ctrl), a
        ret
pa_now:
endif
        ld a, (ppu_ctrl)
        and $28
        ld hl, spr_ctrl
        cp (hl)
        jr z, pa_spr
        ld (hl), a
        ld a, 1
        ld (spr_dirty), a
pa_spr:
if CHR_ROM_SWITCHED             ; vid.asm has the background tables
else
        ld a, (ppu_ctrl)
        and $10
        rrca
        rrca
        ld c, a                 ; C = table below the split (or everywhere)
        ld b, 0                 ; B = first NT row below it, 0 = no table split
        ld a, (split_on)        ; sprite-0 split to the other table (Shadowgate:
        or a                    ; picture from $0000, menu from $1000)
        jr z, pa_bgs
        ld a, (top_ctrl)
        and $10
        rrca
        rrca
        cp c
        jr z, pa_bgs
        call s0_line
        ld e, a
        ld hl, top_sy           ; the split's line in the map
        add a, (hl)
        jr c, pa_bgw
        cp 240
        jr c, pa_bgo
pa_bgw: add a, 16               ; past the map's end; the rows before it are
        ld d, a                 ; cropped (Super Glove Ball, Y = $E8)?
        ld a, (hl)
        cp 240 - CROP
        jr c, pa_bg1
        ld a, d
pa_bgo: ld d, a
        ld a, (s0_vset)
        or a
        ld a, d
        jr nz, pa_bgv
        add a, 4                ; rows mostly above the line keep the top table
        rrca
        rrca
        rrca
        and $1F
        ld b, a
        jr pa_bgs
pa_bgv: add a, 7                ; a $2006 address below the split, in map rows
        rrca                    ; that the picture above does not reach: from
        rrca                    ; that row (Castelian, two nametables in turn)
        rrca
        and $1F
        ld e, a
        ld hl, (s0_v)
        add hl, hl
        add hl, hl
        add hl, hl
        ld a, h
        and $1F
        ld b, a
        cp e
        jr nc, pa_bgs
        ld b, 0
        call s0_line
        ld e, a
pa_bg1: ld a, e                 ; shortcut: the same rows on both sides of the
        cp 120                  ; split have one table, the larger part's
        jr c, pa_bgs
        ld a, c
        xor 4
        ld c, a
pa_bgs: ld hl, (bg_shown)       ; and bg_row
        or a
        sbc hl, bc
        jr z, pa_bg
        ld (bg_shown), bc
        call nt_refresh_all
pa_bg:
endif
        ld a, (mir_m)            ; first X scroll with horizontal mirroring:
        ld hl, hm_dup           ; the map's right half becomes a copy
        or (hl)
        jr nz, pa_hm
        ld a, (scroll_x)
        or a
        jr z, pa_hm
        ld (hl), 1
        call nt_refresh_all
pa_hm:
if CROP < 29
        ld a, (mir_m)           ; vertical mirroring: the first Y scroll that
        or a                    ; shows NES rows 30+ (Y + CROP + 212 > 240)
        jr z, pa_vm             ; turns on the copy at rows 30-59
        ld hl, vm_dup
        ld a, (hl)
        or a
        jr nz, pa_vm
        ld a, (scroll_y)
        cp 29 - CROP
        jr nc, pa_vdup
        ld a, (top_sy)
        cp 29 - CROP
        jr c, pa_vm
pa_vdup:
        ld (hl), 1
        call nt_refresh_all
pa_vm:
endif
        ld a, (split_on)
        or a
if MMC3
        jp z, pa_nosplit
else
        jr nz, pa_spl
        ld (pal_spl), a
        jp pa_nosplit
pa_spl: ld a, (pal_dfr)         ; colours written below the split: loaded there by
        ld (pal_spl), a         ; the line interrupt, the top's at vblank
        or a
        ld de, pal_bot
        ld b, 16
        call nz, pal_conv
endif
        call cur_to_reg         ; below the split: current scroll after the hit
        ld a, (s0_vset)         ; $2005 and $2000 move only X there, Y waits
        or a                    ; for the next frame. $2006 moves both
        jr nz, pa_botr
        ld a, (top_sy)
        ld (reg_sy), a
        ld a, (top_ctrl)
        and 2
        ld h, a
        ld a, (ppu_ctrl)
        and $FD
        or h
        ld (reg_ctrl), a
        jr pa_boty
pa_botr:
        call s0_vy
pa_boty:
        ld hl, (reg_sy)         ; for zone_first (reg_sy, reg_ctrl)
        ld (bot_sy), hl
        call calc_scroll
        ld hl, vregs
        ld de, bot_regs
        ld bc, 4
        ldir
        ld a, (top_sx)
        ld (reg_sx), a
        ld a, (top_sy)
        ld (reg_sy), a
        ld a, (top_ctrl)
        ld (reg_ctrl), a
        call calc_scroll
        ld a, (mir_m)           ; horizontal mirroring: and the top's map half
        or a
        jr nz, pa_half
        ld a, (bot_regs + 3)
        and $1F
        ld b, a
        ld a, (vregs + 3)
        and $20
        or b
        ld (bot_regs + 3), a
pa_half:
        call s0_line            ; the game's new scroll shows from the line
        sub CROP                ; after the hit
        jr c, pa_allbot
        jr z, pa_allbot
        ; The NES scroll written after sprite 0 controls the lower section;
        ; account for the split line because V9990 scroll is top-of-frame.
        push af
        ld hl, (bot_regs)
        ld e, a
        ld d, 0
        ld a, (s0_vset)
        or a
        ld a, e
        jr z, pa_rel
        ld e, CROP + 1          ; a $2006 address: the map line right below the
        or a                    ; split, not the one at the top of the screen
        sbc hl, de
        jr nc, pa_abs
        ld de, 480
        add hl, de
        jr pa_abs
pa_rel: add hl, de
pa_abs:
        ld a, h
        and $1F
        ld h, a
        ; The V9990 takes SCAY bits 8+ only at the frame start: a mid-frame
        ; write changes the low byte alone. With the vertical-mirroring copy
        ; (rows 30-59 = rows 0-29), the same image is 240 lines up.
if CHR_ROM_SWITCHED
if MMC3
        ld a, (irq_nact)        ; IRQ splits have theirs (irq_one)
        or a
        jr nz, pa_nal
endif
        ld a, (mir_m)           ; horizontal mirroring: copied rows (al_fix)
        or a
        jr nz, pa_nal
        ex de, hl
        pop af
        push af
        ld c, a
        ld hl, s0_al
        call vid_go
        jr pa_hiok
pa_nal:
endif
        ld a, (vregs + 1)       ; the top's Y (calc_scroll above)
        cp h
        jr z, pa_hiok
        ld a, (mir_m)
        or a
        jr z, pa_hiok
        ld a, (vm_dup)
        or a
        jr z, pa_hiok
        ld de, -240
        add hl, de
pa_hiok:
        ld (bot_regs), hl
        pop af
if MMC3
        ld c, a                 ; IRQ splits on screen: leave the line
        ld a, (irq_nact)        ; interrupt to them
        or a
        ld a, c
        ret nz
endif
        ld c, 10
        call vreg
        xor a
        ld c, 11
        call vreg
        ld a, $03
        jr pa_w9
pa_allbot:
        ld hl, bot_regs
        ld de, vregs
        ld bc, 4
        ldir
        jr pa_write
pa_nosplit:
        call cur_to_reg
        call calc_scroll
pa_write:
        ld a, $01
pa_w9:  ld (r9_val), a
if MMC3
        ld b, a
        ld a, (irq_nact)
        or a
        ret nz
        ld a, b
endif
        ld c, 9
        jp vreg

; (s0_v) -> reg_sy and bit 1 of reg_ctrl.
s0_vy:  ld hl, (s0_v)
        ld a, h
        and 3
        ld b, a
        ld a, l
        srl b
        rra
        srl b
        rra
        and $F8
        ld b, a
        ld a, h
        rrca
        rrca
        rrca
        rrca
        and 7
        or b
        ld (reg_sy), a
        ld a, h
        rrca
        rrca
        and 2
        ld b, a
        ld a, (reg_ctrl)
        and $FD
        or b
        ld (reg_ctrl), a
        ret

cur_to_reg:
        ld a, (t_set)
        or a
        call nz, t_sync
        ld a, (scroll_x)
        ld (reg_sx), a
        ld a, (scroll_y)
        ld (reg_sy), a
        ld a, (ppu_ctrl)
        ld (reg_ctrl), a
        ret

; (reg_sx, reg_sy, reg_ctrl) -> vregs = R#17-R#20
calc_scroll:
        ld hl, reg_sy           ; Y 240-255: up to 16 lines of attributes, then
        ld a, (hl)              ; line 0 of the same nametable (Joust: 255)
        cp 240
        jr c, cs_240
        and $EF
        ld (hl), a
        inc hl
        ld a, (hl)
        xor 2
        ld (hl), a
cs_240:
        ld a, (reg_ctrl)
        and 1
        ld h, a
        ld a, (reg_sx)
        ld l, a
        and 7
        ld (vregs + 2), a
        srl h
        rr l
        srl h
        rr l
        srl h
        rr l
        ld a, l
        ld (vregs + 3), a
        ld a, (reg_sy)
        ld l, a
        ld h, 0
        ld de, CROP
        add hl, de
        ld a, (mir_m)
        or a
if MMC3
if CROP < 29
        jr z, cs_h
        ld a, (vm_dup)          ; a Y set by a scanline IRQ (ppu_apply sees
        or a                    ; only the NMI's): rows 30-59 from the next
        jr nz, cs_wrapped       ; frame on (isr rebuilds the map)
        ld a, (reg_sy)
        cp 29 - CROP
        jr c, cs_wrapped
        ld a, 1
        ld (vm_dup), a
        ld (mir_dirty), a
        jr cs_wrapped
cs_h:
endif
endif
        jr nz, cs_wrapped       ; vertical: nametables 0 and 2 are the same
        ld a, (reg_ctrl)
        and 2
        jr z, cs_y
        ld de, 240
        add hl, de
cs_y:   ld de, 480
        or a
        sbc hl, de
        jr nc, cs_hor
        add hl, de
cs_hor: ld a, (hm_dup)
        or a
        jr nz, cs_wrapped
        ld a, (vregs + 3)       ; X is 0 here: nametables 0 and 1 are the same
        and $1F
        ld (vregs + 3), a
        ld de, 240              ; lines 240-479: the right half, where they
        or a                    ; are lines 0-239, so the view (at most 240
        sbc hl, de              ; lines) never reaches the 512-line wrap
        jr c, cs_left
        ld a, (vregs + 3)
        add a, 32
        and $3F
        ld (vregs + 3), a
        jr cs_wrapped
cs_left:
        add hl, de
cs_wrapped:
        ld a, l
        ld (vregs), a
        ld a, h
        and $1F
        ld (vregs + 1), a
        ret

write_scroll:
        ld a, 17
        out (V_REGS), a
        ld a, (vregs)
        out (V_REGD), a
        ld a, (vregs + 1)
        out (V_REGD), a
        ld a, (vregs + 2)
        out (V_REGD), a
        ld a, (vregs + 3)
        out (V_REGD), a
        ret
