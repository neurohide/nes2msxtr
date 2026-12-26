; Record the split of the IRQ at irq_line, for irq_one. Included in the main
; part, or beside vid.asm where that is there.
if CHR_ROM_SWITCHED
irq_note:
else
irq_rec:
endif
        ld a, (irq_line)        ; what an IRQ near the top turns on is for most of
        cp 64                   ; the picture (Jungle Book: sprites from line 14 on)
        jr nc, ir_mid
        ld a, (ppu_mask)
        ld l, a
        and $18
        jr z, ir_mid
        ld a, l
        ld (mask_top), a
ir_mid:
if MMC3_CHR
        call zone_irq
endif
        ld a, (irq_n)
        cp 4
        ret nc
        ld a, (irq_line)        ; the line interrupt one line early, as
        sub CROP + 1            ; the scroll write lands a line late
        ret c
        ret z
        cp 211
        ret nc
        ld b, a                 ; V9990 line
        ld a, (irq_n)
        ld c, a
        add a, a
        add a, c
        add a, a
        ld hl, irq_nxt
        add a, l
        ld l, a
        adc a, h
        sub l
        ld h, a
        ld (hl), b
        inc hl
        push hl
        ld hl, vregs            ; calc_scroll's output is ppu_apply's
        ld de, irq_sv
        ld bc, 4
        ldir
        call irq_pos
        ld a, (irq_vset)
        ld c, a
        pop hl
        ld (hl), c
        inc hl
        ex de, hl
        ld hl, vregs
        ld bc, 4
        ldir
        ld hl, irq_sv
        ld de, vregs
        ld bc, 4
        ldir
        ld hl, irq_n
        inc (hl)
        ret

; A split whose handler wrote $2006: the address -> V9990 scroll (vregs), for
; irq_rec.
irq_pos:
        ld a, (irq_vset)
        or a
        jr nz, ip_v
        call cur_to_reg         ; only X: $2005 / $2000 from this handler
        call calc_scroll
if MMC3_CHR
        ld a, (mir_m)           ; and Y stays: in the same half of the map as
        ld hl, hm_dup           ; above the split (The Hunt for Red October)
        or (hl)
        ret nz
        ld a, (irq_n)
        ld hl, irq_sv + 3
        or a
        jr z, ip_x
        ld c, a
        add a, a
        add a, c
        add a, a
        ld c, a
        ld b, 0
        ld hl, irq_nxt - 1
        add hl, bc
ip_x:   ld a, (hl)
        and $20
        ld c, a
        ld hl, vregs + 3
        ld a, (hl)
        and $1F
        or c
        ld (hl), a
endif
        ret
ip_v:
        ld hl, (ppu_vaddr)      ; $2006 set coarse X/Y, fine Y, nametable
        call nt_fix
        ld a, l
        and 31
        add a, a
        add a, a
        add a, a
        ld b, a
        ld a, (scroll_x)        ; fine X from $2005
        and 7
        or b
        ld (reg_sx), a
        ld a, l
        rlca
        rlca
        rlca
        and 7
        ld b, a
        ld a, h
        and 3
        rlca
        rlca
        rlca
        or b                    ; coarse Y
        add a, a
        add a, a
        add a, a
        ld b, a
        ld a, h
        rrca
        rrca
        rrca
        rrca
        and 7                   ; fine Y
        or b
        ld (reg_sy), a
        ld a, h
        rrca
        rrca
        and 3
        ld (reg_ctrl), a
        call calc_scroll
if MMC3_CHR
        ld a, (mir_m)
        or a
        jr nz, io_mv
        ld a, (reg_sy)          ; horizontal mirroring: the map line, 2 less as
        ld l, a                 ; the V9990 shows it that much further on
        ld h, 0
        ld a, (reg_ctrl)
        and 2
        ld de, 240 - 2
        jr nz, io_k1
        ld de, 480 - 2
io_k1:  add hl, de
        ld de, 480
        or a
        sbc hl, de
        jr nc, io_k0
        add hl, de
io_k0:  ld a, (hm_dup)
        or a
        jr z, io_half
        ex de, hl
        ld hl, al_fix
        call vid_go
        jr io_pos
io_half:
        ld a, (vregs + 3)       ; the right half has the nametables in the
        and $1F                 ; other order
        ld de, 240
        or a
        sbc hl, de
        jr c, io_left
        or $20
        jr io_hx
io_left:
        add hl, de
io_hx:  ld (vregs + 3), a
        jr io_pos
io_mv:
endif
        ld hl, (vregs)          ; mid-frame SCAY: no crop, and the V9990 shows
        ld de, -CROP - 2        ; it 2 lines further on
        add hl, de
        bit 7, h
        jr z, io_pos
        ld de, 480
        ld a, (mir_m)
        or a
        jr z, io_h
        ld de, 240
io_h:   add hl, de
io_pos: ld a, h
        and $1F
        ld h, a
        ld (vregs), hl
        ret

; HL = scroll address -> H: its nametable bits as the map needs them,
; if the handler changed the mirroring (James Bond Jr's status bar).
nt_fix: ld a, (mir_m)
        ld e, a
        ld a, (mir_v)
        cp e
        ret z
        ld a, h
        res 2, h
        res 3, h
        dec e                   ; the board's is the other one: A bits 3 / 2
        jr z, nf_v
        and 4
        ret z
        set 3, h
        ret
nf_v:   and 8                   ; one nametable beside itself: from its right half
        add a, a                ; on, most of the line is past the wrap
        xor l
        and 16
        ret z
        set 2, h
        ret
