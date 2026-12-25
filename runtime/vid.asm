; Background tiles for boards that switch CHR ROM. This code runs in its own
; RAM segment, mapped in page 2 when needed (vid_go in ppu.asm).
;
; Each 1K CHR bank (64 tiles) is stored in the cartridge as the V9990 wants
; it (graphics.vchr). VRAM holds 27 of them at a time, in 4 palettes each; a
; bank already there costs nothing to show again. A nametable row uses the
; banks of the screen zone it is shown in, through its entry in ROWMAP, so
; the picture and the status bar can have different tiles.
;
; A zone is a run of lines drawn with one set of banks: the lines above and
; below a sprite-0 split, and those after each MMC3 scanline IRQ. ppu_apply
; and irq_one note them for the coming frame (zone_first, zone_irq); zone_finish
; loads the banks that are missing, then rewrites the rows that change.
; Until then the old picture stays, and no wrong tile is seen.

ZMAX:   equ 40                  ; zones noted per frame
VSLOTS: equ 27                  ; $00000-$1FFFF and $28000-$3F7FF, 8K each

; ---------------------------------------------------------------------------
; Vblank, no NMI handler running: note the banks the main program left, and
; when the picture goes on, have its tiles ready first.
zone_vbl:
if MMC3_CHR
else
        call zone_note
endif
        ld a, (ppu_mask)
        and $18
        ld hl, zone_disp
        ld b, (hl)
        ld (hl), a
        ret z                   ; off
        inc b
        dec b
        ret nz                  ; it was on already
        ld a, 1                 ; as long as a handler: vblanks go on
        ld (in_nmi), a
        ei
        call zone_one
        call zone_finish
        di
        xor a
        ld (in_nmi), a
        ret

if MMC3_CHR
else
; The banks the main program left, also before an NMI that runs late: with
; handlers back to back no vblank finds it at work (Four Players Tennis).
zone_note:
        call map_calc
        ld hl, pmap
        ld de, e_map
        ld bc, 8
        ldir
        ret
endif

; The coming frame's first zones, after its NMI (ppu_apply). Interrupts off.
zone_first:
        ld a, (split_on)
        or a
        jr z, zone_one
        call zone_clear
        ret z
        ld hl, top_map          ; above the split: as it was at the hit
        call zone_setmap
        ld a, (top_ctrl)
        call zone_table
        ld a, (top_sy)
        ld l, a
        ld a, (top_ctrl)
        call zone_offset
        call s0_line
        ld (zone_spl), a
        call zone_close
        ld a, (zone_spl)
        call zone_open
        ld hl, (bot_sy)
        ld a, h
        call zone_offset
        ld a, (s0_vset)         ; a $2006 address: the line right below the split
        or a
        ret z
        ld a, (zone_l0)
        ld e, a
        ld d, 0
        ld hl, (zone_off)
        or a
        sbc hl, de
        jr nc, zf_s
        ld de, 480
        add hl, de
zf_s:   ld (zone_off), hl
        ret
zone_one:  call zone_clear
        ret z
if MMC3_CHR
        xor a
        call zone_open
else
        ld a, (ppu_ctrl)        ; a program that switches after its NMI has the
        call zone_table            ; bank it left on most of the screen
        ld hl, e_map
        call zone_setmap
endif
zf_off: ld a, (scroll_y)
        ld l, a
        ld a, (ppu_ctrl)

; Y scroll L, $2000 value A -> zone_off, the map line shown at NES line 0.
zone_offset:
        ld h, a
        ld a, l
        cp 240                  ; as calc_scroll
        ld a, h
        ld h, 0
        jr c, zo_240
        res 4, l
        xor 2
zo_240:
        and 2
        jr z, zo_s
        ld de, 240
        add hl, de
zo_s:   ld (zone_off), hl
        ret

; No zones yet. Z if rendering is off: nothing to show.
zone_clear:
        xor a
        ld (zn), a
        ld (szn), a
        ld (zone_l0), a
        ld hl, al_s0            ; s0_al has set it already
        cp (hl)
        ld (hl), a
        jr nz, $+5
        ld (al_new + 2), a
        ld a, (ppu_mask)
        and $18
        ld (zone_on), a
        ret

; An MMC3 IRQ handler ran at irq_line: a zone starts on the next line.
if MMC3
zone_irq:
        ld a, (irq_line)
        inc a
        call zone_close
        ld a, (irq_line)
        inc a
        call zone_open
        ld a, (irq_vset)        ; $2006 written: the picture goes on from
        or a                    ; that nametable row
        ret z
        ld hl, (ppu_vaddr)
        call nt_fix
        ld a, l
        rlca
        rlca
        rlca
        and 7
        ld e, a
        ld a, h
        and 3
        add a, a
        add a, a
        add a, a
        or e                    ; coarse Y
        ld e, a
        ld d, 0
        ex de, hl               ; HL = coarse Y, D = address high byte
        add hl, hl
        add hl, hl
        add hl, hl
        ld a, d
        rrca
        rrca
        rrca
        rrca
        and 7                   ; fine Y
        or l
        ld l, a
        bit 3, d
        jr z, zi_n0
        ld de, 240
        add hl, de
zi_n0:  ld a, (zone_l0)
        ld e, a
        ld d, 0
        or a
        sbc hl, de
        jr nc, zi_ok
        ld de, 480
        add hl, de
zi_ok:  ld (zone_off), hl
        ret
endif

; Open a zone at line A with the banks and the table in use now.
zone_open:
        ld (zone_l0), a
        call map_calc
        ld hl, pmap
        call zone_setmap
        ld a, (ppu_ctrl)
zone_table:
        and $10                 ; background table: 0 or 4
        rrca
        rrca
        ld (zone_bt), a
        ret

zone_setmap:
        ld de, zone_map
        ld bc, 8
        ldir
        ret

; The open zone ends above line A: note its nametable rows and banks.
zone_close:
        ld (zone_l1), a
        ld hl, zone_l0
        sub (hl)
        ret c
        ret z
        call sz_add
        ld a, (zn)
        cp ZMAX
        ret nc
        ld hl, (zone_off)          ; first row: a row cut by a zone's edge goes
        ld a, (zone_l0)            ; to the zone that shows most of it
        cp CROP + 1
        jr nc, zc_in
        ld a, CROP - 4
zc_in:  add a, 4
        call zc_div
        ld c, a                 ; C = first row
        ld hl, (zone_off)
        ld a, (zone_l1)
        cp CROP + 212
        jr c, zc_cut
        ld a, CROP + 211        ; to the bottom of the screen
        call zc_div
        inc a
        jr zc_cnt
zc_cut: add a, 4
        call zc_div
zc_cnt: sub c
        ret c
        ret z                   ; not on the screen
        ld b, a                 ; B = rows
        ld a, (mir_m)           ; row 0-59, or 0-29 in both nametables
        or a
        ld d, 60
        jr z, zc_h
        ld d, 30
zc_h:   ld a, c
zc_mod: cp d
        jr c, zc_put
        sub d
        jr zc_mod
zc_put: ld c, a
        ld a, (zn)
        ld e, a
        add a, a
        add a, e
        add a, a
        ld e, a
        ld d, 0
        ld hl, zone_tab
        add hl, de
        ld (hl), c
        inc hl
        ld (hl), b
        inc hl
        ex de, hl
        ld a, (zone_bt)
        ld c, a
        ld b, 0
        ld hl, zone_map
        add hl, bc
        ld c, 4
        ldir
        ld hl, zn
        inc (hl)
        ret
; The zone's banks for the sprites in it: a new entry when they change.
sz_add: ld a, (szn)
        or a
        jr z, sz_new
        cp SZMAX                ; shortcut: later changes keep the last entry's
        ret nc
        ld hl, (sz_p)
        ld de, zone_map
        ld b, 8
sz_c:   ld a, (de)
        cp (hl)
        jr nz, sz_new
        inc hl
        inc de
        djnz sz_c
        ret
sz_new: ld hl, szn
        ld e, (hl)
        inc (hl)
        ld d, 0
        inc hl
        add hl, de
        ld a, (zone_l0)
        ld (hl), a
        ld a, e
        add a, a
        add a, a
        add a, a
        ld e, a
        ld hl, sz_map
        add hl, de
        ld (sz_p), hl
        ex de, hl
        ld hl, zone_map
        ld bc, 8
        ldir
        ret

; (HL + A) / 8 -> A
zc_div: add a, l
        ld l, a
        adc a, h
        sub l
        ld h, a
        srl h
        rr l
        srl h
        rr l
        srl h
        rr l
        ld a, l
        ret

; All the zones of the coming frame are noted: show them. Interrupts on.
zone_finish:
        ld a, (zone_on)
        or a
        ret z
        ld a, 240
        call zone_close
        call zone_apply
        call al_apply
        ld a, (szn)             ; other banks for the sprites
        or a
        ret z
        add a, a
        add a, a
        add a, a
        add a, SZMAX + 1
        ld b, a
        ld c, a
        ld hl, szn
        ld de, spr_n
zs_l:   ld a, (de)
        cp (hl)
        jr nz, zs_new
        inc hl
        inc de
        djnz zs_l
        ret
zs_new: ld b, 0
        ld hl, szn
        ld de, spr_n
        ldir
        jp spr_update

; Zones -> ROWMAP and the V9990 map.
zone_apply:
        ld hl, zn
        ld a, (hl)
        or a
        ret z
        ld b, a                 ; the zones the map shows already?
        add a, a
        add a, b
        add a, a
        inc a
        ld b, a
        ld c, a
        ld de, zo_n
za_cmp: ld a, (de)
        cp (hl)
        jr nz, za_new
        inc hl
        inc de
        djnz za_cmp
        ret
za_new: ld b, 0
        ld hl, zn
        ld de, zo_n
        ldir
        ld hl, vs_now           ; the VRAM slot of each zone's banks, loaded
        inc (hl)                ; first when it isn't there
        ld hl, zone_tab
        ld de, zone_code
        ld a, (zn)
        ld b, a
za_z:   inc hl
        inc hl
        push hl                 ; the banks of the zone above?
        push de
        push bc
        ld a, (zn)
        cp b
        jr z, za_own
        ld d, h
        ld a, l
        sub 6
        ld e, a
        jr nc, $+3
        dec d
        ld b, 4
za_eq:  ld a, (de)
        cp (hl)
        jr nz, za_own
        inc hl
        inc de
        djnz za_eq
        pop bc
        pop de
        pop af                  ; HL = the next zone
        push hl
        ld h, d
        ld a, e
        sub 4
        ld l, a
        push bc
        ld bc, 4
        ldir
        pop bc
        pop hl
        jr za_zn
za_own: pop bc
        pop de
        pop hl
        ld c, 4
za_q:   ld a, (hl)
        inc hl
        push hl
        push de
        push bc
        call vs_get
        pop bc
        pop de
        pop hl
        ld (de), a
        inc de
        dec c
        jr nz, za_q
za_zn:  djnz za_z

        ld hl, row_z            ; the zone of each nametable row
        ld b, 60
za_f:   ld (hl), $FF
        inc l
        djnz za_f
        ld a, (mir_m)
        or a
        ld a, 60
        jr z, za_lim
        ld a, 30
za_lim: ld (za_wrap + 1), a
        ld hl, zone_tab
        ld c, 0
za_r:   ld e, (hl)
        inc hl
        ld b, (hl)
        ld d, row_z >> 8
za_r1:  ld a, (de)
        inc a
        jr nz, za_r2            ; a zone further up shows it too
        ld a, c
        ld (de), a
za_r2:  inc e
        ld a, e
za_wrap:
        cp 60
        jr nz, za_r3
        ld e, 0
za_r3:  djnz za_r1
        ld de, 5
        add hl, de
        inc c
        ld a, (zn)
        cp c
        jr nz, za_r
        ld a, (mir_m)
        or a
        jr z, za_map
        ld hl, row_z
        ld de, row_z + 30
        ld bc, 30
        ldir

za_map: ld e, 0                 ; rows whose banks changed
za_m:   ld d, row_z >> 8
        ld a, (de)
        cp $FF
        jr z, za_mn
        add a, a
        add a, a
        add a, zone_code & $FF
        ld l, a
        ld h, zone_code >> 8
        push de
        ld a, e
        add a, a
        add a, a
        ld e, a
        ld d, ROWMAP >> 8
        ld b, 4
        ld c, 0                 ; C = bit per quarter, the first in bit 3
za_c:   sla c
        ld a, (de)
        cp (hl)
        jr z, za_cs
        ld a, (hl)
        ld (de), a
        inc c
za_cs:  inc hl
        inc e
        djnz za_c
        pop de
        ld a, c
        or a
        jr z, za_mn
        call row_uses
        jr z, za_mn
        push de
        call row_emit
        pop de
za_mn:  inc e
        ld a, e
        cp 60
        jr nz, za_m
        ret

; NZ if row E shows a tile of the quarters in C (bit 3: tiles $00-$3F).
; Preserves E.
row_uses:
        ld hl, q_lo + 3         ; a flag per quarter
        ld b, 4
ru_f:   xor a
        rr c
        rla
        ld (hl), a
        dec l
        djnz ru_f
        push de
        call row_nt
        ld h, q_lo >> 8
        ld b, 32
ru_l:   ld a, (de)
        inc e
        rlca
        rlca
        and 3
        ld l, a
        ld a, (hl)
        or a
        jr nz, ru_y
        djnz ru_l
ru_y:   pop de
        ret

; E = row 0-59 -> DE = its tiles in NT_SHADOW, (re_r) = row in its
; nametable, (re_k) = nametable
row_nt: ld a, e
        ld d, NT_SHADOW >> 8
        ld bc, 0
        cp 30
        jr c, rn_k0
        sub 30
        ld d, (NT_SHADOW >> 8) + 4
        inc c
rn_k0:  ld (re_r), a
        ld b, a
        ld a, c
        ld (re_k), a
        ld a, b
        rrca
        rrca
        rrca
        ld b, a
        and $E0
        ld e, a
        ld a, b
        and 3
        or d
        ld d, a
        ret

; Every row again: the mirroring or the map's layout changed.
row_all:
        ld a, $FF               ; the rows of each zone too
        ld (zo_n), a
        ld e, 0
ra_l:   push de
        call row_emit
        pop de
        inc e
        ld a, e
        cp 60
        jr nz, ra_l
        ret

; Draw nametable row E (0-59) with its banks, in every place the V9990 map
; has it (see the top of ppu.asm).
row_emit:
        ld a, e
        add a, a
        add a, a
        ld l, a
        ld h, ROWMAP >> 8
        push de
        ld de, q_lo
        ld bc, $0400            ; C = quarter << 6
re_q:   ld a, (hl)
        and $C0
        xor c
        ld (de), a
        set 2, e
        ld a, (hl)
        and $1C
        ld (de), a
        res 2, e
        inc e
        inc l
        ld a, c
        add a, $40
        ld c, a
        djnz re_q
        pop de
        call row_nt
        ld (re_nt), de
        ld a, d                 ; attributes: $3C0 + row / 4 * 8
        or 3
        ld h, a
        ld a, (re_r)
        ld c, a
        add a, a
        and $38
        or $C0
        ld l, a
        ld (re_at), hl
        ld a, c                 ; the lower half of the attribute byte?
        and 2
        ld (re_low), a
        ld a, (re_k)
        ld b, a
        ld a, (mir_m)
        or a
        jr z, re_hor
        ld a, b                 ; vertical: side by side
        rrca
        rrca
        ld b, c
        ld c, a                 ; B = map row, C = $40 for the right half
        push bc
        call row_out
        pop bc
        ld a, (vm_dup)
        or a
        ret z
        ld a, b
        add a, 30
        ld b, a
        jr row_out
re_hor: ld a, b                 ; horizontal: one above the other
        or a
        ld a, c
        jr z, re_h0
        add a, 30
re_h0:  ld b, a
        ld c, 0
        ld a, (hm_dup)
        or a
        jr nz, re_dup
        push bc
        call row_out
        pop bc
        ld c, $40
re_ho:  ld a, b                 ; right half: the other nametable first
        sub 30
        jr nc, re_ho1
        add a, 60
re_ho1: ld b, a

re_dup: push bc                 ; both halves the same, rows 60-63 = 0-3
        call re_both
        pop bc
        ld a, b
        cp 4
        jr nc, re_al
        push bc
        add a, 60
        ld b, a
        call re_both
        pop bc
re_al:  call al_of              ; and its copy for a split
        ret nc
        jr re_raw
re_both:
        call al_in
        ret c
re_raw: ld c, 0
        push bc
        call row_out
        pop bc
        ld c, $40

; The row at map row B, C = 0 left / $40 right half of the map.
row_out:
        ld a, b
        srl a
        ld h, a
        ld a, 0
        rra
        or c
        ld l, a
        ld a, h
        or $C0
        ld h, a
        ld a, $07
        call vid_addr
        ld de, (re_nt)
        ld h, q_lo >> 8
        exx
        ld hl, (re_at)
        ld b, 8
ro_l:   ld a, (re_low)
        or a
        ld a, (hl)
        jr z, ro_up
        rrca
        rrca
        rrca
        rrca
ro_up:  inc l
        ld c, a
        exx
        and 3
        ld b, a
        call ro_2
        exx
        ld a, c
        rrca
        rrca
        exx
        and 3
        ld b, a
        call ro_2
        exx
        djnz ro_l
        exx
        ret
ro_2:   call ro_1               ; two cells of palette B
ro_1:   ld a, (de)
        inc e
        ld c, a
        rlca
        rlca
        and 3
        ld l, a
        ld a, c
        xor (hl)
        out (V_VRAM), a
        set 2, l
        ld a, (hl)
        or b
        out (V_VRAM), a
        ret

; VRAM write address A:HL, then interrupts back on if they may be.
vid_addr:
        di
        call vwaddr
vid_ei: ld a, (vid_iff)
        or a
        ret z
        ei
        ret

; For a sprite-0 split (ppu_apply): its first V9990 line is A + 1, vregs the top's Y.
s0_al:  ld a, (hm_dup)
        or a
        jr nz, sa_dup
        ld a, (vregs + 1)
        cp d
        ex de, hl
        ret z
        ld a, 1                 ; the copy needs the map's halves alike: from
        ld (hm_dup), a          ; the next frame on
        jp nt_refresh_all
sa_dup: ld a, 1
        ld (al_s0), a
        ld a, c                 ; the split's screen line
        add a, CROP + 1
        ld (irq_line), a
        ld hl, (vregs)
        ld (irq_sv), hl
        xor a
        ld (al_new + 2), a
        jr al_fix
al_s0:  db 0
if MMC3
else
irq_line: db 0
irq_sv: dw 0
endif

; ---------------------------------------------------------------------------
; A split's first map line DE -> HL = the line to scroll to. The V9990 takes
; bit 8 of the Y scroll only at the frame start, so a split into the other
; half of the map (a status bar under a picture that scrolls) can't be shown
; from there: its rows are copied to map rows the picture doesn't show.
; shortcut: one such split per frame, and the picture has one Y scroll above it.
al_fix: ld (al_ml), de
        ld a, (irq_line)
        sub CROP + 1
        ld (al_l), a
        ld a, (irq_sv + 1)      ; the picture's half (0 / 1)
        and 1
        ld c, a
        cp d
        jr nz, af_al
        ld a, (al_l)            ; and not past the map's last line
        ld l, a
        ld a, 212
        sub l
        ld l, a
        ld h, 0
        add hl, de
        ld a, h
        cp 2
        ex de, hl
        ld hl, (al_ml)
        ret c
af_al:  ld a, c
        rrca
        rrca
        rrca
        ld (al_h), a            ; 0 / $20
        ld de, (al_ml)          ; the row it starts with
        ld a, e
        srl d
        rra
        rrca
        rrca
        and $3F
        ld e, a
        ld a, (al_new + 2)      ; the frame has a copy already: only its rows
        or a
        jr z, af_new
        ld b, a
        ld a, (al_new + 1)
        ld c, a
        ld a, e
        sub c
        jr c, af_no
        cp b
        jr nc, af_no
        ld c, a
        ld a, (al_new)
        add a, c
        and 63
        jr af_line
af_no:  ld hl, (al_ml)
        ret
af_new: ld a, e
        ld (al_new + 1), a
        ld a, (al_ml)
        and 7
        ld b, a                 ; rows down to the bottom of the screen
        ld a, (al_l)
        ld c, a
        ld a, 212 + 9
        sub c
        add a, b
        rrca
        rrca
        rrca
        and $1F
        ld (al_rows), a
        ld hl, (irq_sv)         ; the picture: first map row, rows
        ld a, l
        and 7
        add a, c
        add a, 15
        rra
        rrca
        rrca
        and $3F
        ld d, a
        ld a, h
        rra
        ld a, l
        rra
        rrca
        rrca
        and $3F
        ld e, a
        ld a, (al_n)            ; where the copy is now, if it can stay
        or a
        jr z, af_scan
        ld a, (al_h)
        ld c, a
        ld a, (al_d)
        ld l, a
        and $20
        cp c
        jr nz, af_scan
        call af_free
        jr nc, af_got
af_scan:
        ld a, e
        add a, d
        add a, 2                ; leave some room to scroll
        ld b, 32
af_s:   and $1F
        ld c, a
        ld a, (al_h)
        or c
        ld l, a
        call af_free
        jr nc, af_got
        ld a, c
        inc a
        djnz af_s
        jr af_no
af_got: ld a, (al_rows)
        ld (al_new + 2), a
        ld a, l
        ld (al_new), a
af_line:
        ld l, a                 ; row A -> line
        ld h, 0
        add hl, hl
        add hl, hl
        add hl, hl
        ld a, (al_ml)
        and 7
        or l
        ld l, a
        ret

; C if al_rows map rows from L on touch the picture's D rows from E on.
; Preserves BC, DE, L.
af_free:
        ld a, l
        sub e
        and 63
        cp d
        ret c
        ld a, (al_rows)
        ld h, a
        ld a, e
        sub l
        and 63
        cp h
        ret

; The rows of the copy changed: put back those it hid, draw the new ones.
al_apply:
        ld a, (al_new + 2)
        ld hl, al_n
        or (hl)
        ret z
        ld hl, al_new
        ld de, al_d
        ld b, 3
aa_c:   ld a, (de)
        cp (hl)
        jr nz, aa_new
        inc hl
        inc de
        djnz aa_c
        ret
aa_new: ld a, (al_d)
        ld c, a
        ld a, (al_n)
        ld b, a
        ld hl, (al_new)
        ld a, (al_new + 2)
        di
        ld (al_d), hl
        ld (al_n), a
        ei
        ld a, b
        or a
        jr z, aa_draw
aa_old: push bc
        ld a, c
        and 63
        ld b, a
        call al_in              ; still a copy
        jr c, aa_on
        ld a, b
        cp 60
        jr c, $+4
        sub 60
        ld e, a
        call row_emit
aa_on:  pop bc
        inc c
        djnz aa_old
aa_draw:
        ld a, (al_n)
        or a
        ret z
        ld b, a
        ld a, (al_s)
aa_d:   cp 60
        jr c, $+4
        sub 60
        ld e, a
        push bc
        push de
        call row_emit
        pop de
        pop bc
        ld a, e
        inc a
        djnz aa_d
        ret


; ---------------------------------------------------------------------------
; A = 1K CHR bank -> A = ROWMAP code of its VRAM slot; loads it if missing,
; over the slot unused for longest.
vs_get: ld hl, vs_bank
        ld bc, VSLOTS
        cpir
        dec hl
        jr z, vg_hit
        push af
        ld hl, vs_age
        ld b, VSLOTS
        ld d, 0
        ld a, (vs_now)
        ld c, a
vg_l:   ld a, c
        sub (hl)
        cp d
        jr c, vg_n
        jr z, vg_n
        ld d, a
        ld e, l
vg_n:   inc l
        djnz vg_l
        ld l, e
        res 5, l
        pop af
        ld (hl), a
        push hl
        call vs_draw
        pop hl
vg_hit: set 5, l                ; vs_age
        ld a, (vs_now)
        ld (hl), a
        res 5, l
        set 6, l                ; vs_code
        ld a, (hl)
        ret

; Load bank A into VRAM slot L (HL = its vs_bank entry), in the 4 palettes.
vs_draw:
        set 6, l
        ld c, (hl)              ; code
        push bc
        ld b, a
        rrca
        rrca
        rrca
        and $1F
        add a, VCHR_BANK0
        ld (vd_seg + 1), a
        ld a, b
        and 7
        add a, a
        add a, a
        add a, a
        or $40
        ld h, a
        ld l, 0
        ld de, vd_buf
        ld b, 8                 ; 256 bytes at a time: the interrupts are off
vd_cp:  push bc                 ; while page 1 is the cartridge
        push hl
        push de
        di
        call cart_in
        pop de
        pop hl
vd_seg: ld a, 0
        ld (ASCII16_P1), a
        ld bc, $100
        ldir
        push hl
        push de
        ld b, 1
        call set_page_ram
        call vid_ei
        pop de
        pop hl
        pop bc
        djnz vd_cp
        pop bc                  ; code: slot in the table << 6 | table << 2
        ld a, c
        rrca
        rrca
        and 7
        srl a
        ld (vd_hi + 1), a       ; VRAM address bits 18-16
        ld a, 0
        rra
        ld b, a
        ld a, c
        rlca
        rlca
        and 3
        add a, a
        add a, a
        add a, a
        or b
        ld h, a                 ; palettes are $2000 apart
        ld l, 0
        ld d, SPR_LUT >> 8
vd_pal: push hl
vd_hi:  ld a, 0
        call vid_addr
        ld hl, vd_buf
        ld c, 8
vd_pg:  ld b, 32
vd_l:   ld e, (hl)
        inc l
        ld a, (de)
        out (V_VRAM), a
        ld e, (hl)
        inc l
        ld a, (de)
        out (V_VRAM), a
        ld e, (hl)
        inc l
        ld a, (de)
        out (V_VRAM), a
        ld e, (hl)
        inc l
        ld a, (de)
        out (V_VRAM), a
        ld e, (hl)
        inc l
        ld a, (de)
        out (V_VRAM), a
        ld e, (hl)
        inc l
        ld a, (de)
        out (V_VRAM), a
        ld e, (hl)
        inc l
        ld a, (de)
        out (V_VRAM), a
        ld e, (hl)
        inc l
        ld a, (de)
        out (V_VRAM), a
        djnz vd_l
        inc h
        dec c
        jr nz, vd_pg
        pop hl
        ld a, h
        add a, $20
        ld h, a
        inc d
        ld a, d
        cp (SPR_LUT >> 8) + 4
        jr nz, vd_pal
        ret

; Boot: fill every slot with the bank the tables name. Interrupts off.
vs_boot:
        ld hl, vs_bank
vb_l:   push hl
        ld a, (hl)
        call vs_draw
        pop hl
        inc l
        ld a, l
        cp VSLOTS
        jr nz, vb_l
        ld a, 1
        ld (vid_iff), a
        ret

; ---------------------------------------------------------------------------
; pmap = the 1K CHR ROM bank behind each 1K of the pattern tables now.
map_calc:
        xor a
        ld (chr_remap), a
if MMC3_CHR
        ld hl, mm_regs
        ld a, (mm_sel)
        rla
        ld de, pmap
        jr nc, mc_n
        ld de, pmap + 4
mc_n:   ld b, 2
mc_2k:  ld a, (hl)
        inc hl
        and CHR_MASK & $FE
        ld (de), a
        inc de
        inc a
        ld (de), a
        inc de
        djnz mc_2k
        ld a, (mm_sel)
        rla
        ld de, pmap + 4
        jr nc, mc_n2
        ld de, pmap
mc_n2:  ld b, 4
mc_1k:  ld a, (hl)
        inc hl
        and CHR_MASK
        ld (de), a
        inc de
        djnz mc_1k
        ret
endif
if MMC1_CHR
        ld hl, pmap
        ld a, (m1_control)
        bit 4, a
        jr nz, mc_4k
        ld a, (m1_chr_r0)       ; one 8K bank
        srl a
        add a, a
        add a, a
        add a, a
        ld b, 8
        jr mc_seq
mc_4k:  ld a, (m1_chr_r0)       ; two 4K banks
        add a, a
        add a, a
        ld b, 4
        call mc_seq
        ld a, (m1_chr_r1)
        add a, a
        add a, a
        ld b, 4
endif
if CHR8
        ld hl, pmap
        ld a, (chr8_bank)
        add a, a
        add a, a
        add a, a
        ld b, 8
endif
mc_seq: ld c, a                 ; B banks from A on
mc_s:   ld a, c
        and CHR_MASK
        ld (hl), a
        inc hl
        inc c
        djnz mc_s
        ret

; ---------------------------------------------------------------------------
zone_disp: db 0                    ; rendering was on at the last vblank
zone_on:   db 0                    ; ... is on in the coming frame
zone_spl:  db 0
zone_l0:   db 0                    ; the open zone: first line,
zone_l1:   db 0
zone_off:  dw 0                    ; map line at NES line 0,
zone_bt:   db 0                    ; background table (0 / 4)
zone_map:  defs 8                  ; and banks
e_map:  defs 8                  ; the banks at the last vblank
sz_p:   dw 0                    ; the last entry's banks
szn:    db 0                    ; banks for the sprites: entries, first line of
sz_ln:  defs SZMAX              ; each, the 8 banks of each (spr_n, spr_ln,
sz_map: defs SZMAX * 8          ; spr_map)
al_new: defs 3                  ; the coming frame's al_d, al_s, al_n
al_ml:  dw 0
al_l:   db 0
al_h:   db 0
al_rows: db 0
zn:     db 0                    ; zones of the coming frame: first row, rows,
zone_tab:  defs ZMAX * 6           ; the 4 background banks
zo_n:   db 0                    ; those the map shows
zo_tab: defs ZMAX * 6
re_nt:  dw 0
re_at:  dw 0
re_r:   db 0
re_k:   db 0
re_low: db 0
vs_now: db 0                    ; zone_apply passes, for vs_age
vid_iff:
        db 0                    ; interrupts may be on (not while booting)

        defs ($100 - ($ & $FF)) & $FF, 0
vs_bank:                        ; bank in each VRAM slot
        db 0 & CHR_MASK, 1 & CHR_MASK, 2 & CHR_MASK, 3 & CHR_MASK, 4 & CHR_MASK, 5 & CHR_MASK
        db 6 & CHR_MASK, 7 & CHR_MASK, 8 & CHR_MASK, 9 & CHR_MASK, 10 & CHR_MASK, 11 & CHR_MASK
        db 12 & CHR_MASK, 13 & CHR_MASK, 14 & CHR_MASK, 15 & CHR_MASK, 16 & CHR_MASK, 17 & CHR_MASK
        db 18 & CHR_MASK, 19 & CHR_MASK, 20 & CHR_MASK, 21 & CHR_MASK, 22 & CHR_MASK, 23 & CHR_MASK
        db 24 & CHR_MASK, 25 & CHR_MASK, 26 & CHR_MASK
        defs 32 - VSLOTS, 0
vs_age: defs 32, 0              ; vs_now when it was last used
vs_code:                        ; pattern bits 7-6, and 12-10 in bits 4-2;
        db $00, $40, $80, $C0, $04, $44, $84, $C4   ; $20000 has the sprites
        db $08, $48, $88, $C8, $0C, $4C, $8C, $CC
        db $14, $54, $94, $D4, $18, $58, $98, $D8
        db $1C, $5C, $9C
        defs 32 - VSLOTS, 0
        defs ($100 - ($ & $FF)) & $FF, 0
zone_code:                      ; ROWMAP codes of each zone (in one page)
        defs ZMAX * 4, 0
        defs ($100 - ($ & $FF)) & $FF, 0
q_lo:   defs 4, 0               ; row_emit: XOR for a tile of each quarter,
q_hi:   defs 4, 0               ; then the entry's high byte without palette
        defs ($100 - ($ & $FF)) & $FF, 0
row_z:  defs 60, 0              ; zone of each nametable row
        defs ($100 - ($ & $FF)) & $FF, 0
vd_buf: defs $800, 0
