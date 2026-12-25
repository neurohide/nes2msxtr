; ---------------------------------------------------------------------------
; Mapper: PRG/CHR bank switching, PRG RAM banking, and (MMC3) the scanline
; IRQ. Split out of core.asm so mapper logic for NROM/UxROM/MMC1/MMC3 lives
; in one place.

; HL = NES address $8000-$FFFF -> L = byte. Preserves AF, BC, DE.
if MMC3
; MMC3 mode 0 maps R6 at $8000 and R7 at $A000. Mode 1 maps R6 at
; $C000, R7 at $A000, and fixes the outer 8K banks.
rom_rd:
        ex af, af'
        bit 6, h
        jr z, rr_low
        bit 5, h
        jr nz, rr_fix
        ld a, (mm_sel)
        bit 6, a
        jr nz, rr_r6          ; PRG mode 1 maps R6 at $C000
        jr rr_fix
rr_low:
        bit 5, h
        jr nz, rr_s1
        ld a, (mm_sel)
        bit 6, a
        jr nz, rr_fixlo       ; PRG mode 1 fixes $8000 to bank N-2
rr_r6:
        ld a, h
        and $1F
rr_h0:  or $80                  ; operand: window half of R6's bank
        ld h, a
rr_s0:  ld a, DSEG_PRG0         ; operand: segment of R6's bank
        jr rr_cur
rr_s1:  ld a, h
        and $1F
rr_h1:  or $A0                  ; R7
        ld h, a
rr_g1:  ld a, DSEG_PRG0
        jr rr_cur
rr_fixlo:
        ld a, h
        and $1F
        or $80
        ld h, a
        ld a, DSEG_PRG1
        jr rr_cur
rr_fix: ld a, h
        and $3F
        or $80
        ld h, a
        ld a, DSEG_PRG1
rr_cur: cp 0                    ; operand is win_seg
        jr nz, rr_map
rr_ok:  ld l, (hl)
        ex af, af'
        ret
rr_map: ld (win_seg), a
        out (MAP_P2), a
        jr rr_ok
win_seg:    equ rr_cur + 1
prg_lo:     equ rr_s0 + 1
else
rom_rd:
        ex af, af'
        bit 6, h
rr_hi:  ld a, DSEG_PRG1         ; $C000-$FFFF
        jr nz, rr_cur
rr_lo:  ld a, DSEG_PRG0         ; $8000-$BFFF: operand is prg_lo
rr_cur: cp 0                    ; operand is win_seg
        jr nz, rr_map
rr_ok:  ld a, h
        and $3F
        or $80
        ld h, a
        ld l, (hl)
        ex af, af'
        ret
rr_map: ld (win_seg), a
        out (MAP_P2), a
        jr rr_ok
; The page-2 segment is kept as the operand of the compare above, so the
; hottest path (ROM reads) checks it without a memory access.
win_seg:    equ rr_cur + 1
; The segment of the bank mapped at $8000-$BFFF (UxROM: set by mapper_w)
prg_lo:     equ rr_lo + 1
endif

; HL = page-2 window address of PRG half 0 ($8000-$BFFF, the bank mapped
; there) / 1 -> L = byte. Preserves AF, BC, DE. For tables whose half the
; translator already knows.
rom_rd0:
        ex af, af'
        ld a, (win_seg)
rr0_cp: cp DSEG_PRG0            ; operand: copy of prg_lo
        jr nz, rr0_map
rr0_ok: ld l, (hl)
        ex af, af'
        ret
rr0_map:
        ld a, (prg_lo)
        ld (win_seg), a
        out (MAP_P2), a
        jr rr0_ok
rom_rd1:
        ex af, af'
        ld a, (win_seg)
rr1_cp: cp DSEG_PRG1
        jr nz, rr1_map
rr1_ok: ld l, (hl)
        ex af, af'
        ret
rr1_map:
rr1_ld: ld a, DSEG_PRG1
        ld (win_seg), a
        out (MAP_P2), a
        jr rr1_ok

; Write to ROM, L = value. UxROM: select the bank at $8000-$BFFF (the
; game avoids bus conflicts by writing the value the ROM holds there).
; Preserves AF, BC, DE.
mapper_w:
if UXROM + MMC1 + PRG32 + CHR8
        push af
        ld a, i                 ; atomic, as mm_8001
        jp pe, $+5              ; NMOS bug: an interrupt at LD A,I reads as DI
        ld a, i
        push af
        di
if CHR8
        ld a, l
if COLOR_DREAMS
        rrca
        rrca
        rrca
        rrca
endif
        and (CHR_MASK + 1) / 8 - 1
        ld (chr8_bank), a
        ld a, 1
        ld (chr_remap), a
endif
if AXROM * PRG32
        ld a, l
        and $10
        rrca
        rrca
        rrca
        rrca
        push hl
        ld hl, ax_page
        cp (hl)
        jr z, ax_same
        ld (hl), a
        ld a, 1
        ld (mir_dirty), a
ax_same: pop hl
endif
if UXROM + MMC1 + PRG32
        ld a, l
if GXROM
        rrca
        rrca
        rrca
        rrca
endif
if NINA
        rrca
        rrca
        rrca
endif
        and PRG_MASK
        ld (nes_bank), a
if MMC1
        call m1_map
else
if PRG32
        add a, a
endif
        add a, DSEG_PRG0
        ld (prg_lo), a
        ld (rr0_cp + 1), a
if PRG32
        inc a
        ld (rr_hi + 1), a
        ld (rr1_cp + 1), a
        ld (rr1_ld + 1), a
endif
endif
endif
        pop af
        jp po, mw_di
        ei
mw_di:  pop af
endif
        ret

if CHR8
chr8_bank: db 0
endif
if AXROM
ax_page: db 0
endif
if PRG32
; B = translated window, HL = NES continuation.
window_resume:
        ex af, af'
        ld a, (nes_bank)
        cp b
        ld b, 0
        jr z, window_same
        ex af, af'
        inc sp
        inc sp
        jp dyn_jump
window_same:
        ex af, af'
        ret
endif

if MMC1
; MMC1 serial port: H = NES address high byte, L = value. Bit 7 resets
; the shift register; the 5th write loads the register H selects. Only
; PRG mode 3 (16K at $8000, the last bank fixed). Preserves AF, BC, DE.
m1_wr:
        push af
        ld a, i                 ; atomic, as mapper_w
        jp pe, $+5              ; NMOS bug: an interrupt at LD A,I reads as DI
        ld a, i
        push af
        di
        bit 7, l
        jr nz, m1_reset
        rr l                    ; bit 0 in at the top, 5 writes: bits 7-3
        ld a, (m1_sr)
        rra
        ld (m1_sr), a
        ld a, (m1_cnt)
        inc a
        ld (m1_cnt), a
        cp 5
        jr nz, m1_done
        ld a, (m1_sr)
        rrca
        rrca
        rrca
        and $1F
        ld l, a                 ; L = register value
        ld a, h                 ; address bits 15-13: the register
        rlca
        rlca
        rlca
        and 3
        jr z, m1_ctrl
        dec a
        jp z, m1_chr0
        dec a
        jp z, m1_chr1
if PRG_MASK - 1
else
        ld a, (m1_pm)
        or a
        jr nz, m1_prg
        ld l, a
m1_prg:
endif
        call mapper_w           ; $E000: PRG bank
m1_rst: xor a
        ld (m1_cnt), a
        ld (m1_sr), a
m1_done:
        pop af
        jp po, m1_di
        ei
m1_di:  pop af
        ret
; The reset write also sets PRG mode 3 (Robocop 3 sets mode 2, then
; resets the shift register and runs JMP $C000 in the last bank)
m1_reset:
if PRG_MASK - 1
else
        ld a, 8
        ld (m1_pm), a
endif
        ld a, (m1_control)
        ld l, a
        or $0C
        cp l
        jr z, m1_rst
        ld (m1_control), a
        call m1_map
        jr m1_rst
; Control: mirroring (one-screen modes are not supported). It applies
; to $2007 at once; the V9990 map is rebuilt at vblank.
; With 32K of PRG, modes 0 and 1 (32K at $8000) are mode 3 with bank 0, which
; the translated code expects (Snake Rattle'n Roll, RC Pro-Am).
m1_ctrl:
if PRG_MASK - 1
else
        ld a, l
        and 8
        ld (m1_pm), a
        jr nz, m1_ctrl_pm
        ld (nes_bank), a
        ld a, l
        or $0C
        ld l, a
m1_ctrl_pm:
endif
if MMC1_CHR
        ld a, (m1_control)
        xor l
        and $10
        jr z, m1_ctrl_mode
        ld a, 1
        ld (chr_remap), a
m1_ctrl_mode:
endif
        ld a, l
        ld (m1_control), a
        call m1_map
        ld a, l
        and 3
        cp 2
        jr c, m1_rst
        xor 3                   ; 2 vertical -> 1, 3 horizontal -> 0
        ld (mir_v), a
        jp m1_rst

; Update the two 16K read windows for the MMC1 PRG mode and bank register.
m1_map:
        ld a, (m1_control)
        and $0C
        cp $08
        jr z, m1_map_2
        cp $0C
        jr z, m1_map_3
        ld a, (nes_bank)
        and $FE
        add a, DSEG_PRG0
        ld (rr_lo + 1), a
        ld (rr0_cp + 1), a
        ld (prg_lo), a
        inc a
        jr m1_map_hi
m1_map_2:
        ld a, DSEG_PRG0
        ld (rr_lo + 1), a
        ld (rr0_cp + 1), a
        ld (prg_lo), a
        ld a, (nes_bank)
        add a, DSEG_PRG0
        jr m1_map_hi
m1_map_3:
        ld a, (nes_bank)
        add a, DSEG_PRG0
        ld (rr_lo + 1), a
        ld (rr0_cp + 1), a
        ld (prg_lo), a
        ld a, DSEG_PRG1
m1_map_hi:
        ld (rr_hi + 1), a
        ld (rr1_cp + 1), a
        ld (rr1_ld + 1), a
        ret

; CHR bank 0: on SOROM / SXROM also the PRG RAM bank
m1_chr0:
if MMC1_CHR
        ld a, l
        ld (m1_chr_r0), a
        ld a, 1
        ld (chr_remap), a
endif
if WRAM_MASK
        ld a, l
        rrca
        rrca
if WRAM_SHIFT - 2
        rrca
endif
        and WRAM_MASK
        call wram_bank
endif
        jp m1_rst

m1_chr1:
if MMC1_CHR
        ld a, l
        ld (m1_chr_r1), a
        ld a, 1
        ld (chr_remap), a
endif
        jp m1_rst

m1_control: db $0C              ; MMC1 power-on default: mode 3, 8K CHR
if PRG_MASK - 1
else
m1_pm:      db 8                ; 0: the game set mode 0 or 1
endif
m1_chr_r0:  db 0
m1_chr_r1:  db 0
m1_sr:      db 0                ; shift register (bits 7-3 after 5 writes)
m1_cnt:     db 0                ; writes so far
endif

if WRAM
; HL = NES address $6000-$7FFF -> L = byte of the PRG RAM bank mapped
; there. Preserves AF, BC, DE.
wram_rd:
        ex af, af'
        ld a, h
wr_hi:  xor $E0                 ; operand: $E0 / $C0, the bank's window half
        ld h, a
        ld a, (win_seg)
wr_sg:  cp DSEG_WRAM            ; operand: the bank's segment
        jr nz, wr_map
wr_ok:  ld l, (hl)
        ex af, af'
        ret
wr_map: ld a, (wr_sg + 1)
        ld (win_seg), a
        out (MAP_P2), a
        jr wr_ok

; HL = NES address $6000-$7FFF, value in A / C (X) / E (Y). Preserves
; AF, BC, DE.
wram_wa:
        push af
        jr ww_go
wram_wc:
        push af
        ld a, c
        jr ww_go
wram_we:
        push af
        ld a, e
ww_go:  push de
        ld e, a
        ld a, h
ww_hi:  xor $E0                 ; operand: as wr_hi
        ld h, a
        ld a, (win_seg)
ww_sg:  cp DSEG_WRAM            ; operand: as wr_sg
        jr nz, ww_map
ww_ok:  ld (hl), e
        pop de
        pop af
        ret
ww_map: ld a, (ww_sg + 1)
        ld (win_seg), a
        out (MAP_P2), a
        jr ww_ok

; A = 8K PRG RAM bank -> mapped at $6000-$7FFF. Clobbers AF, HL.
wram_bank:
        ld h, $E0
        srl a
        jr nc, wb_even
        ld h, $C0
wb_even:
        add a, DSEG_WRAM
        ld (wr_sg + 1), a
        ld (ww_sg + 1), a
        ld a, h
        ld (wr_hi + 1), a
        ld (ww_hi + 1), a
        ret
endif

if MMC3
; MMC3 register writes, L = value. Preserves AF, BC, DE.
mm_8000:
        push af
        ld a, (mm_sel)
        xor l
        ld a, l
        ld (mm_sel), a
        jp p, mm_pop            ; CHR inversion unchanged
        ld a, 1
        ld (chr_remap), a
mm_pop: pop af
mm_ret: ret

mm_8001:
        push af
        push de
        push hl
        ld a, i                 ; atomic: an interrupt must not see the bank
        jp pe, $+5              ; NMOS bug: an interrupt at LD A,I reads as DI
        ld a, i
        push af                 ; half switched (nes_bank1 vs rom_rd)
        di
        ld e, l                 ; E = value
        ld a, (mm_sel)
        and 7
        ld d, a                 ; D = register
        ld hl, mm_regs
        add a, l
        ld l, a
        adc a, h
        sub l
        ld h, a
        ld a, d
        cp 6
        jr c, m1_chr
        ld (hl), e
        ld a, e
        and PRG_MASK
        bit 0, d
        jr nz, m1_r7
        ld (nes_bank), a
        call m1_seg
        ld (rr_s0 + 1), a
        ld a, e
        ld (rr_h0 + 1), a
        jr m1_done
m1_r7:  ld (nes_bank1), a
        call m1_seg
        ld (rr_g1 + 1), a
        ld a, e
        ld (rr_h1 + 1), a
        jr m1_done
m1_chr:
        ld (hl), e
if MMC3_CHR
        ld a, 1
        ld (chr_remap), a
endif
m1_done:                        ; EI last: a handler can send the program back
        pop af                  ; with the Y it saved here (Bases Loaded 4 $C1E1)
        pop hl
        pop de
        jp po, m1_di
        pop af
        ei
        ret
m1_di:  pop af
        ret
; A = 8K bank -> A = segment, E = window half ($80 / $A0)
m1_seg: ld e, $80
        srl a
        jr nc, m1_even
        ld e, $A0
m1_even:
        add a, DSEG_PRG0
        ret

; Mirroring applies to $2007 at once; the V9990 map is rebuilt at vblank.
mm_a000:
        push af
        ld a, l
        and 1
        xor 1                   ; 1: vertical
        ld (mir_v), a
        pop af
        ret
mm_c000:
        push af
        ld a, l
        ld (irq_latch), a
        pop af
        ret
mm_c001:
        push af
        ld a, 1
        ld (irq_reload), a
        pop af
        ret
mm_e000:
        push af
        xor a
        ld (irq_en), a
        pop af
        ret
mm_e001:
        push af
        ld a, 1
        ld (irq_en), a
        pop af
        ret

; HL = NES address $8000-$FFFF, (wr_val) = value: the register it selects.
mapper_wa:
        push af
        push de
        ld a, h                 ; (address bits 14-13) * 2 + bit 0
        rlca
        rlca
        rlca
        and 3
        add a, a
        bit 0, l
        jr z, mwa_e
        inc a
mwa_e:  add a, a
        ld e, a
        ld d, 0
        ld hl, mm_tab
        add hl, de
        ld e, (hl)
        inc hl
        ld d, (hl)
        ex de, hl
        pop de
        pop af
        push hl                 ; -> handler with L = value
        ld hl, (wr_val)
        ret
mm_tab: dw mm_8000, mm_8001, mm_a000, mm_ret, mm_c000, mm_c001, mm_e000, mm_e001

mm_sel:     db 0                ; last $8000 write
mm_regs:    db 0, 2, 4, 5, 6, 7, 0, 1   ; R0-R7
irq_latch:  db 0
irq_reload: db 0
irq_en:     db 0
endif

if MMC3
mw_rom: jp mapper_wa
endif
if MMC1
mw_rom: push af
        ld a, (wr_val)
        ld l, a
        pop af
        jp m1_wr
endif
if 1 - MMC3 - MMC1
mw_rom:
if AXROM * UXROM
        push af                 ; H = NES address
        ld a, h
        and $F0
        cp $90
        ld hl, (wr_val)
        jr z, fh_go
        cp $C0
        jr c, fh_ret
        pop af
else
        ld hl, (wr_val)
endif
        jp mapper_w
endif
if AXROM * UXROM
; Fire Hawk's $9000, L = value: bit 4 selects the nametable.
fh_mir: push af
fh_go:  ld a, l
        rrca
        rrca
        rrca
        rrca
        and 1
        ld hl, ax_page
        cp (hl)
        jr z, fh_ret
        ld (hl), a
        ld a, 1
        ld (mir_dirty), a
fh_ret: pop af
        ret
endif

if MMC3
; MMC3 scanline IRQ. There is no raster timing to count lines with, so the
; vblank isr runs the counter over the coming frame's lines 0-239 right
; after the NMI (irq_frame), calling the game's IRQ handler at each line
; where it reaches 0. What the handler did to the scroll is recorded as a
; split (line, R#17-R#20) for that frame, which irq_start and isr_line
; then show with V9990 line interrupts, like ppu_apply's top-of-frame
; scroll. Entry: V9990 line, 1 if Y changed (a $2006 write) else 0, R#17-20.
irq_start:
        xor a
        ld (irq_k), a
        ld a, (irq_rdy)         ; the list is being rebuilt (handlers longer than
        or a                    ; a frame): show the last one again
        jr z, is_old
        ld a, (irq_n)
        ld (irq_nact), a
        or a
        jr nz, is_on
        ld a, (r9_val)          ; none: ppu_apply's choice
        ld c, 9
        jp vreg
is_on:  ld hl, irq_nxt
        ld de, irq_act
        ld bc, 4 * 6
        ldir
is_old: ld a, (irq_nact)
        or a
        ret z
        ld a, (irq_act)
        ld c, 10
        call vreg
        xor a
        ld c, 11
        call vreg
        ld a, $03
        ld c, 9
        jp vreg

; Line interrupt with IRQ splits: the next one's scroll.
il_irq: ld a, (irq_k)
        ld b, a
        add a, a
        add a, b
        add a, a
        ld hl, irq_act + 1
        add a, l
        ld l, a
        adc a, h
        sub l
        ld h, a
        ld a, (hl)              ; mode
        inc hl
        or a
        jr z, il_x
        ld a, 17
        out (V_REGS), a
        ld a, (hl)
        out (V_REGD), a
        inc hl
        ld a, (hl)
        out (V_REGD), a
        inc hl
        jr il_x2
il_x:   inc hl
        inc hl
        ld a, 19
        out (V_REGS), a
il_x2:  ld a, (hl)
        out (V_REGD), a
        inc hl
        ld a, (hl)
        out (V_REGD), a
        inc hl
        ld a, (irq_k)
        inc a
        ld (irq_k), a
        ld b, a
        ld a, (irq_nact)
        cp b
        jr z, il_last
        ld a, (hl)              ; next entry's line
        ld c, 10
        jp vreg
il_last:
        ld a, $01
        ld c, 9
        jp vreg

; Run the counter over lines 0-239 (clocked while rendering is on: the
; pre-render line, then each line), calling the IRQ handler where it hits
; 0 with IRQs enabled.
irq_frame:
        xor a
        ld (irq_over), a
        ld (irq_n), a
        ld a, (ppu_mask)
        and $18
        ret z
        ld a, (p_id)            ; the interrupted code masks IRQs
        and 4
        ret nz
        ld hl, irq_reload       ; pre-render line
        ld a, (irq_cnt)
        or a
        jr z, if_rl
        ld a, (hl)
        or a
        jr nz, if_rl
        ld a, (irq_cnt)
        dec a
        ld (irq_cnt), a
        jr if_go
if_rl:  ld (hl), 0
        ld a, (irq_latch)
        ld (irq_cnt), a
if_go:  ld hl, -1               ; HL = line of the last clock
if_l:   ld a, (irq_cnt)
        or a
        ret z                   ; latch 0: not emulated
        ld e, a
        ld d, 0
        add hl, de              ; the line where it reaches 0
        ld a, h
        or a
        jr nz, if_over
        ld a, l
        cp 240
        jr nc, if_over
        xor a
        ld (irq_cnt), a
        ld a, (irq_en)
        or a
        jr z, if_noirq
        ld a, l
        ld (irq_line), a
        push hl
        call irq_one
        pop hl
        ld a, (irq_over)
        or a
        ret nz
if_noirq:
        inc hl                  ; next line's clock reloads it
        ld a, l
        cp 240
        ret nc
        xor a
        ld (irq_reload), a
        ld a, (irq_latch)
        ld (irq_cnt), a
        jr if_l
if_over:
        ld de, -239             ; still counting at the end of the frame
        add hl, de
        ld a, l
        ld (irq_cnt), a
        ret

; The IRQ at NES line irq_line: run the handler, record its split for the
; line after.
irq_one:
        xor a
        ld (irq_vset), a
        ld hl, call_irq
        call int_run
        ld a, (irq_over)        ; cli_irq has recorded it
        or a
        ret nz
irq_rec:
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
        ld hl, zone_irq
        call vid_go
endif
        ld a, (irq_n)
        cp 4
        ret nc
        ld a, (irq_line)        ; the line interrupt one line early, as
        dec a                   ; the scroll write lands a line late
        sub CROP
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
if MMC3_CHR
        ld hl, irq_pos
        call vid_go
else
        call irq_pos
endif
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

if FAITHFUL
; A handler waits after a CLI: the frame's next IRQ comes in there and may
; drop the frame of this one (Jungle Book $E0EF, $E210: TSX / ADC #6 / TXS).
cli_irq:
        push af
        ld a, (irq_rdy)
        or a
        jr nz, ci_out           ; not in irq_frame
        push bc
        push de
        di
        ld a, (s6_ptr)
        push af
        call irq_rec            ; its split, as set up to here
        ld a, (irq_line)
        ld l, a
        ld h, 0
        call if_noirq           ; the other IRQs of the frame
        ld a, 1
        ld (irq_over), a
        pop bc
        ld a, (s6_ptr)
        cp b
        ei
        pop de
        pop bc
        jr z, ci_out
        di                      ; this handler is over too
        ld sp, (ir_sp)
        jp ir_ret
ci_out: pop af
        ret
endif
irq_over:   db 0                ; cli_irq ran the rest of the frame's IRQs
irq_cnt:    db 0                ; the MMC3 counter
irq_n:      db 0                ; splits recorded for the coming frame
irq_rdy:    db 1                ; that list is complete
irq_nact:   db 0                ; splits of this frame
irq_k:      db 0                ; next one to show
irq_line:   db 0
irq_vset:   db 0                ; $2006 written by this IRQ handler
irq_act:    defs 4 * 6
irq_nxt:    defs 4 * 6
irq_sv:     defs 4
endif
