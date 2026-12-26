; nes2msxtr runtime core (runs from page-3 RAM).

; ---------------------------------------------------------------------------
; Second-stage boot. BIOS is still in page 0 and the cartridge in page 1;
; boot_init has switched to the R800 already.
boot2:
        di
        call v9990_detect
        jp nz, no_v9990
if SPLASH
        call splash_show
endif

        call ram_find           ; the memory mapper to run from
        jp c, no_ram
if CHR_ROM_SWITCHED
        in a, (PPI_SLOT)        ; the cartridge (page 1 now): CHR ROM is read
        rrca                    ; from it when banks switch
        rrca
        and 3
        ld (cart_p), a
        ld hl, p3_slot
        cp (hl)
        jr nz, boot_cart        ; another primary slot: its expander stays put
        ld a, (p3_slot + 1)
        cp $FF
        jr z, boot_cart
        ld a, ($FFFF)
        cpl
        rrca
        rrca
        and 3
        ld (cart_s), a
boot_cart:
endif

        ld b, 2                 ; page 2 -> RAM, copy ROM banks into segments
        call set_page_ram
        ld b, 0
boot_copy:
        ld a, b
        inc a
        ld (ASCII16_P1), a
        ld a, b
        add a, SEG_BASE
        out (MAP_P2), a
        push bc
        ld hl, $4000
        ld de, $8000
        ld bc, $4000
        ldir
        pop bc
        inc b
        ld a, b
        cp NSEGS
        jr nz, boot_copy

        call v9990_init         ; also uploads the BG patterns from ROM
        call psg_init
        xor a                   ; MSX VDP: display and interrupts off
        out ($99), a
        ld a, $81
        out ($99), a
        xor a
        out ($99), a
        ld a, $80
        out ($99), a
        in a, ($99)

        ld hl, NES_RAM          ; clear NES RAM, PPU and APU state
        ld de, NES_RAM + 1
        ld bc, RUNTIME - NES_RAM - 1
        ld (hl), 0
        ldir
        call boot_init_state

        ; pages 0 and 1 -> RAM (code bank 0), page 2 -> PRG data
        ld a, SEG_BASE
        out (MAP_P0), a
        inc a
        out (MAP_P1), a
        ld b, 0
        call set_page_ram
        ld b, 1
        call set_page_ram
        ld a, DSEG_PRG0
        ld (win_seg), a
        out (MAP_P2), a

        ld sp, STACK_TOP
if FAITHFUL
else
        ld hl, rts_empty        ; what a RET on the empty stack pops
        ld (STACK_TOP), hl
endif
        im 1
if CHR_ROM_SWITCHED
        ld hl, vs_boot
        call vid_go
endif
        ld bc, 0                ; X = 0, B = 0 invariant
        ld de, 0
        xor a
        ld (cur_bank), a
        ld a, RESET_BANK
        call set_bank
        ei
        jp go_reset

; Initial state after the RAM clear.
boot_init_state:
if CHR_ROM_SWITCHED
        ld hl, ROWMAP
        ld de, ROWMAP + 1
        ld bc, $FF
        ld (hl), 0
        ldir
        ld hl, SC_KEY           ; empty sprite pattern cache ($FF is no key)
        ld de, SC_KEY + 1
else
        ld hl, SC_THI           ; empty sprite pattern cache ($FF is no key)
        ld de, SC_THI + 1
endif
        ld bc, $FF
        ld (hl), $FF
        ldir
        ld hl, SC_STAMP
        ld de, SC_STAMP + 1
        ld bc, $FF
        ld (hl), 0
        ldir
        xor a                   ; page 1 still holds the cartridge
        ld (ASCII16_P1), a      ; restore bank 0 after the BG upload
        ld hl, spr_lut_src      ; sprite palette expansion tables
        ld de, SPR_LUT
        ld bc, $400
        ldir
        ld hl, NES_RAM + $1FD   ; 6502 S = $FD, I set, as after a NES reset
        ld (s6_ptr), hl
        ld hl, BSTK_TOP
        ld (bstk), hl
        ld a, 4
        ld (p_id), a
        ld a, $01
        ld (r9_val), a
        ld a, MIRROR_V
        ld (mir_v), a
        ld (mir_m), a
        ld a, 8                 ; no idle point seen yet
        ld (idle_age), a
        ld a, $B8
        ld (psg_mix), a
        ld a, $80
        ld (pad_shift), a
if CHR_ROM_SWITCHED
        ld a, 1                  ; load the mapper's initial CHR ROM banks
        ld (chr_remap), a
endif
        ld a, 1                 ; pulse 1 negates in ones' complement
        ld (APU + $20 + 6), a
        ret

; B = page (0-2): select the memory mapper ram_find chose there.
set_page_ram:
        ld hl, (map_slot)

; B = page (0-2), L = primary slot, H = sub-slot ($FF: not expanded). The
; sub-slot register at $FFFF is only reachable for page 3's own primary
; slot; ram_find only picks such slots. Preserves HL, B.
set_page_slot:
        ld a, b
        add a, a
        ld c, a                 ; shift = 2 * page
        ld a, 3
        call shl_c
        cpl
        ld e, a                 ; keep mask
        ld a, h
        cp $FF
        jr z, sps_p
        call shl_c
        ld d, a
        ld a, ($FFFF)
        cpl
        and e
        or d
        ld ($FFFF), a
sps_p:  ld a, l
        call shl_c
        ld d, a
        in a, (PPI_SLOT)
        and e
        or d
        out (PPI_SLOT), a
        ret

; Find the memory mapper to run from: page 3's own when it has the
; RAM_SEGS segments the game needs (segments 0..SEG_BASE-1 stay the
; system's), else the largest other one that has them, a RAM expansion.
; Slots behind another primary slot's expander can't be switched from page
; 3 and aren't looked at. Carry: none is big enough.
ram_find:
        in a, (PPI_SLOT)
        rlca
        rlca
        and 3
        ld l, a
        ld h, $FF
        call exp_of
        jr z, rf_p3
        ld a, ($FFFF)
        cpl
        rlca
        rlca
        and 3
        ld h, a
rf_p3:  ld (p3_slot), hl
        ld (map_slot), hl
        call rf_size
        cp RAM_SEGS
        ret nc                  ; enough in the machine's own RAM
        xor a
        ld (rf_best), a
        ld l, 0
rf_pl:  ld a, l
        call exp_of
        jr nz, rf_ex
        ld a, (p3_slot)
        cp l
        jr z, rf_np             ; page 3's, done
        ld h, $FF
        call rf_try
        jr rf_np
rf_ex:  ld a, (p3_slot)
        cp l
        jr nz, rf_np
        ld h, 0
rf_sl:  ld a, (p3_slot + 1)
        cp h
        call nz, rf_try
        inc h
        ld a, h
        cp 4
        jr nz, rf_sl
rf_np:  inc l
        ld a, l
        cp 4
        jr nz, rf_pl
        ld a, (rf_best)
        cp RAM_SEGS
        ret
; HL = slot: keep it if its mapper is the largest so far
rf_try: call rf_size
        ld e, a
        ld a, (rf_best)
        cp e
        ret nc
        ld a, e
        ld (rf_best), a
        ld (map_slot), hl
        ret

; A = primary slot -> NZ if expanded. Preserves HL.
exp_of: push hl
        ld e, a
        ld d, 0
        ld hl, EXPTBL
        add hl, de
        ld a, (hl)
        pop hl
        and $80
        ret

; HL = slot -> A = memory mapper segments seen at page 2 there (0: no RAM),
; at most 255: a marker in byte 0 of each segment, written from the top so
; mirrored segments keep the lowest number. Only byte 0 of a segment is
; touched ($C000 in page 3: NES RAM, cleared later). Preserves HL.
rf_size:
        ld b, 2
        call set_page_slot
        ld b, 0
rfs_w:  dec b
        ld a, b
        out (MAP_P2), a
        ld ($8000), a
        or a
        jr nz, rfs_w
rfs_r:  ld a, b
        out (MAP_P2), a
        ld a, ($8000)
        cp b
        jr nz, rfs_end
        inc b
        jr nz, rfs_r
        dec b
rfs_end:
        ld a, b
        ret

map_slot:   dw 0                ; memory mapper slot: primary, sub ($FF: none)
p3_slot:    dw 0                ; page 3's slot
rf_best:    db 0

; A <<= C (C may be 0)
shl_c:
        inc c
        dec c
        ret z
        push bc
        ld b, c
shl_c_l:
        add a, a
        djnz shl_c_l
        pop bc
        ret

no_v9990:
        ld hl, msg_no_v9990
nv_l:   ld a, (hl)
        or a
        jr z, nv_halt
        call CHPUT
        inc hl
        jr nv_l
nv_halt:
        ei
        jr nv_halt
msg_no_v9990:
        db "This cartridge needs a V9990", 13, 10
        db "(GFX9000) at I/O port $60.", 13, 10, 0
no_ram:
        ld hl, msg_no_ram       ; in tables.asm: the size needed
        jr nv_l

; ---------------------------------------------------------------------------
; V9990

; Z set when a V9990 answers at port $60.
v9990_detect:
        ld a, $07
        ld hl, $FFF0
        call vwaddr
        ld a, $A5
        out (V_VRAM), a
        ld a, 3
        out (V_REGS), a
        ld a, $F0
        out (V_REGD), a
        ld a, $FF
        out (V_REGD), a
        ld a, $07
        out (V_REGD), a
        in a, (V_VRAM)
        cp $A5
        ret

; Set VRAM write address: A = bits 18-16, HL = bits 15-0. Interrupts off.
vwaddr:
        push af
        xor a
        out (V_REGS), a
        ld a, l
        out (V_REGD), a
        ld a, h
        out (V_REGD), a
        pop af
        out (V_REGD), a
        ret

; Write V9990 register: A = value, register number in C. Interrupts off.
vreg:
        push af
        ld a, c
        out (V_REGS), a
        pop af
        out (V_REGD), a
        ret

; Fill VRAM: A = bits 18-16, HL = addr, DE = count, value in (vfill_val)
vfill:
        call vwaddr
vfill_l:
        ld a, (vfill_val)
        out (V_VRAM), a
        dec de
        ld a, d
        or e
        jr nz, vfill_l
        ret
vfill_val:
        db 0

v9990_init:
        xor a
        out (V_SYS), a          ; XTAL clock, no reset
        ld hl, v9990_regs
        call vreg_list
        xor a
        ld (vfill_val), a
        ld a, VR_SPRPAT_HI      ; sprite patterns $20000-$27FFF (all 256: the
        ld hl, $0000            ; right half of each stays transparent)
        ld de, $8000
        call vfill
        ld a, $07               ; name tables A and B
        ld hl, $C000
        ld de, $4000
        call vfill
        ld a, $04               ; layer B pattern 0
        ld hl, $0000
        ld de, $0400
        call vfill
        ld a, $03               ; sprite attribute table: all disabled
        ld hl, $FE00
        call vwaddr
        ld b, 128
vi_sat: ld a, $E0               ; Y below the picture (see su_hide)
        out (V_VRAM), a
        xor a
        out (V_VRAM), a
        out (V_VRAM), a
        ld a, $10
        out (V_VRAM), a
        djnz vi_sat
        ld a, 14                ; palette: all black
        out (V_REGS), a
        xor a
        out (V_REGD), a
        ld b, 192
vi_pal: out (V_PAL), a
        djnz vi_pal

if CHR_ROM_SWITCHED             ; background patterns: vs_boot
else
        xor a                   ; background patterns from ROM -> $00000
        ld hl, 0
        call vwaddr
        ld a, BG_BANK
vi_bg:  ld (ASCII16_P1), a
        push af
        ld hl, $4000
        ld c, V_VRAM
        ld d, 64
vi_bgl: ld b, 0
        otir
        dec d
        jr nz, vi_bgl
        pop af
        inc a
        cp BG_BANK + 4
        jr nz, vi_bg
endif
        ld a, $07               ; clear any pending interrupt flags
        out (V_INT), a
        ret

; Write the register, value pairs at HL ($FF ends).
vreg_list:
        ld a, (hl)
        cp $FF
        ret z
        inc hl
        ld c, a
        ld a, (hl)
        inc hl
        call vreg
        jr vreg_list

if SPLASH
; Boot picture from ROM (SPLASH_BANK, 2 banks: B1 bitmap, then palette at
; $6A00 of the second) shown for 3 seconds. v9990_init sets P1 mode again.
splash_show:
        xor a
        out (V_SYS), a
        ld hl, splash_regs
        call vreg_list
        xor a                   ; 212 lines x 128 bytes -> $00000
        ld hl, 0
        call vwaddr
        ld a, SPLASH_BANK
        ld (ASCII16_P1), a
        ld hl, $4000
        ld c, V_VRAM
        ld d, 64
ss_a:   ld b, 0
        otir
        dec d
        jr nz, ss_a
        ld a, SPLASH_BANK + 1
        ld (ASCII16_P1), a
        ld hl, $4000
        ld d, $2A
ss_b:   ld b, 0
        otir
        dec d
        jr nz, ss_b
        ld a, 14                ; palette 0-15
        out (V_REGS), a
        xor a
        out (V_REGD), a
        ld b, 48
        ld c, V_PAL
        otir
        ld a, $C2               ; display on, no cursors
        ld c, 8
        call vreg
        ld hl, 180              ; 3 s of frames
ss_w0:  in a, (V_STAT)          ; end of the vertical retrace
        and $40
        jr nz, ss_w0
ss_w1:  in a, (V_STAT)          ; start of the next one
        and $40
        jr z, ss_w1
        dec hl
        ld a, h
        or l
        jr nz, ss_w0
        ld a, $02               ; display off
        ld c, 8
        jp vreg

splash_regs:
        db 8, $02               ; display off while loading
        db 6, $81               ; B1: bitmap, 256 wide, 4 bpp
        db 7, $00               ; NTSC, non-interlaced
        db 9, $00               ; no interrupts
        db 13, $00              ; palette 0-15
        db 15, $00              ; backdrop = colour 0
        db 17, 0, 18, 0, 19, 0, 20, 0
        db $FF
endif

; register, value pairs; $FF ends
v9990_regs:
        db 6, $05               ; P1 mode
        db 7, $00               ; NTSC, non-interlaced
        db 8, $02               ; display off until the game enables it
        db 9, $01               ; vertical interrupt on
        db 13, $00              ; palette mode, layer A/B offset 0
        db 15, $00              ; backdrop = palette 0
        db 16, $00
        db 17, 0, 18, 0, 19, 0, 20, 0, 21, 0, 22, 0, 23, 0, 24, 0
        db 25, $08              ; sprite patterns at $20000
        db 27, $00, 28, $00
        db $FF

; ---------------------------------------------------------------------------
; Code banks

; A = bank. Maps it into pages 0-1.
set_bank:
        ld (cur_bank), a
        add a, a
        add a, SEG_BASE
        out (MAP_P0), a
        inc a
        out (MAP_P1), a
        ret

; Far jump from translated code: 6502 A/F are in AF', A = bank, HL = target.
; The routine now continues in another bank, so a plain return frame (one
; that returns into the bank being left) is routed through xret.
far_jump:
        di                      ; fc_tgt / fj_bank must survive the NMI
        ld (fc_tgt), hl
if FAITHFUL
        call set_bank
        ld hl, (fc_tgt)
        ex af, af'
        ei
        jp (hl)
far_call: equ far_jump          ; interrupt handlers only: they end by RTI
; A JMP or a branch to itself: the wait for the NMI.
spin_wait:
        call idle_poll
        jr spin_wait
else
        ld (fj_bank), a
        ld hl, 0
        add hl, sp
        ld a, l
        cp STACK_TOP & $FF
        jr nz, fj_frame
        ld a, h
        cp STACK_TOP >> 8
        jr z, fj_go             ; top level: no return frame
fj_frame:
        ld a, (hl)
        cp xret & $FF
        jr nz, fj_plain
        inc hl
        ld a, (hl)
        cp xret >> 8
        jr z, fj_go             ; already returns through xret
fj_plain:
        ld hl, (bstk)
        dec hl
        ld a, (cur_bank)
        ld (hl), a
        ld (bstk), hl
        ld hl, xret
        push hl
fj_go:  ld a, (fj_bank)
        call set_bank
        ld hl, (fc_tgt)
        ex af, af'
        ei                      ; game code always runs with interrupts on
        jp (hl)

; Multi-bank calls. A call within a bank is a plain CALL and RTS is a plain
; RET. A call into another bank goes through far_call, which keeps the
; caller's bank on the bank stack (bstk, one byte per frame, growing down
; from BSTK_TOP) and returns through xret, so the frame is [return][xret].
; far_call, far_jump, dyn_jump and drop_frame use fixed scratch variables
; that the NMI's own calls would overwrite, so they run with interrupts off.

; A = target bank, HL = target, return address on the stack; 6502 A/F in AF'.
far_call:
        di
        ld (fc_tgt), hl
        ld hl, (bstk)
        dec hl
        push af
        ld a, (cur_bank)
        ld (hl), a
        ld (bstk), hl
        pop af
        call set_bank
        ld hl, xret
        push hl
        ld hl, (fc_tgt)
        ex af, af'
        ei
        jp (hl)

; The callee returned: back to the caller's bank and return address.
xret:   ex af, af'
        ld hl, (bstk)
        ld a, (hl)
        inc hl
        ld (bstk), hl
        call set_bank
        ex af, af'
        ret

; PLA/PLA that drops the current return frame. If it was a cross-bank
; frame and the frame below returns into the caller's bank, that frame now
; needs the bank restored: the bank stack entry is kept and xret pushed.
; A dispatcher case's caller pushed its return address (PHA/PHA, then JSR
; dispatcher): eng_mark notes the stack pointer at those calls, newest first
; (cases nest). eng_find: Z (and the mark cleared) when s6_ptr is one of them
; and the pair above it is still the one pushed then. A case that returned by
; a plain RET leaves its mark; later pushes (an NMI's saved registers) can
; overwrite the pair, and a plain JSR at that same depth must not pop them
; (Castlevania: JSR $EF04 from $D25F, whose RTS jumped to $F00B).
; Preserves BC, DE; AF is the caller's scratch.
eng_mark:
        push af
        push bc
        push de
        push ix
        ld hl, 8
        add hl, sp
        ld e, (hl)
        inc hl
        ld d, (hl)              ; DE = the call site
        ld ix, eng_s6
        ld a, 6
em_l:   push af
        ld a, (ix+2)
        cp e
        jr nz, em_n
        ld a, (ix+3)
        cp d
        jr nz, em_n
        ld hl, (s6_ptr)         ; this site again: the case returned by a plain
                                ; RET and left the two bytes its caller pushed
                                ; (the main loop, once per pass)
        inc l
        inc l
        ld a, l
        cp (ix+0)
        jr nz, em_n             ; not the pair right below the new one
        ld hl, (s6_ptr)         ; slide the new pair over the leaked one
        inc l
        ld e, (hl)
        inc l
        ld d, (hl)
        ld (ix+4), e            ; the mark now guards the new pair
        ld (ix+5), d
        inc l
        ld (hl), e
        inc l
        ld (hl), d
        dec l
        dec l
        ld (s6_ptr), hl
        ld hl, 12               ; and the caller's SP now (+ the loop's push)
        add hl, sp
        ld (ix+6), l
        ld (ix+7), h
        pop af
        jr em_out
em_n:   ld bc, 8
        add ix, bc
        pop af
        dec a
        jr nz, em_l
        push bc
        push de
        ld hl, eng_s6 + 39
        ld de, eng_s6 + 47
        ld bc, 40
        lddr
        pop de
        pop bc
        ld hl, (s6_ptr)
        ld (eng_s6), hl
        inc l                   ; BC = the pair the caller pushed
        ld c, (hl)
        inc l
        ld b, (hl)
        ld (eng_s6 + 2), de
        ld (eng_s6 + 4), bc
        ld hl, 10               ; the caller's SP once this returns
        add hl, sp
        ld (eng_s6 + 6), hl
em_out: pop ix
        pop de
        pop bc
        pop af
        ret
; RTS at a negative stack depth (it returns past the routine's own frame): when
; a dispatcher mark sits at s6_ptr, the two bytes there are the return address
; this RTS pops. Without it they would stay on the 6502 stack for good.
; The pair is the case's return address only when the RTS runs at the case's
; own level (eng_chk): then it returns through it, as rts_eng.
rts_pop:
        jr rts_eng
rts_trace:                      ; debug (NES2MSX_RTSTRACE): break here, the caller is the RTS
        ret
eng_find:
        push bc
        push de
        ld de, (s6_ptr)
        ld hl, eng_s6
        ld b, 6
ef_l:   ld c, (hl)
        inc hl
        ld a, (hl)              ; mark below s6_ptr: its frame is gone, drop it
        cp d
        jr c, ef_old
        jr nz, ef_nx
        ld a, c
        cp e
        jr z, ef_hit
        jr nc, ef_nx
ef_old: xor a
        ld (hl), a
        dec hl
        ld (hl), a
        inc hl
ef_nx:  inc hl
        inc hl
        inc hl
        inc hl
        inc hl
        inc hl
        inc hl
        djnz ef_l
        ld a, 1
        or a
        pop de
        pop bc
        ret
ef_hit: push hl                 ; HL = mark + 1, DE = s6_ptr
        push de
        inc hl
        inc hl
        inc hl
        inc e
        ld a, (de)
        cp (hl)
        jr nz, ef_pair
        inc e
        inc hl
        ld a, (de)
        cp (hl)
ef_pair: pop de
        pop hl
        jr nz, ef_nx            ; the pair was overwritten: not this RTS's; the
                                ; mark stays for eng_mark's slide
        xor a
        ld (hl), a
        dec hl
        ld (hl), a
        pop de
        pop bc
        ret

drop_frame:
        di
        ex af, af'
        call eng_find
        jr nz, df_z80
        push de                 ; PLA/PLA in a routine the case called (JSR
        ex de, hl               ; $EEA7 in Castlevania's case $8ADA) drop
        ld hl, 4                ; that routine's Z80 frame, not the pair
        add hl, sp
        ex de, hl               ; DE = the 6502 code's Z80 SP
        call eng_chk
        pop de
        jr nz, df_z80
df_ps:  ld hl, (s6_ptr)         ; the caller pushed the case's return address:
        inc l                   ; pop those bytes, not a Z80 frame
        inc l
        ld (s6_ptr), hl
        ex af, af'
        ei
        ret
df_z80: pop hl                  ; our own return address
        ld (fc_tgt), hl
        pop hl                  ; the frame
        ld a, h
        cp xret >> 8
        jr nz, df_done
        ld a, l
        cp xret & $FF
        jr nz, df_done
        pop hl                  ; cross-bank frame: drop its return address
        ld a, l
        cp js_far & $FF
        jr nz, df_below
        ld a, h
        cp js_far >> 8
        jr nz, df_below
        pop hl                  ; an interpreted JSR's (T2 $CB0B): its saved IY too
        pop hl                  ; and S
df_below:
        pop hl                  ; look at the frame below
        push hl
        ld a, h
        cp xret >> 8
        jr nz, df_plain
        ld a, l
        cp xret & $FF
        jr z, df_pop            ; below is cross-bank too: describes itself
df_plain:
        ld hl, (bstk)
        ld a, (cur_bank)
        cp (hl)
        jr z, df_pop            ; same bank: a plain RET will do
        ld hl, xret
        push hl
        jr df_done
df_pop: ld hl, (bstk)
        inc hl
        ld (bstk), hl
df_done:
        ld hl, (fc_tgt)
        ex af, af'
        ei
        jp (hl)

; An NMI handler that pulls its interrupt frame and RTS returns from the
; routine it interrupted, a loop waiting for the NMI. nmi_rts (that RTS,
; A = the handler's A) only notes it and returns to the isr; the wait loop,
; which the translator turns into a jump to spin_wait, then returns from
; its routine with that A. Carry is the interrupted code's.
nmi_rts:
        ld (unw_a), a
        ld a, 1
        ld (unw_pend), a
        ret
spin_wait:
        call idle_poll
        ld a, (unw_pend)
        inc a
        dec a
        jr z, spin_wait
        ld a, 0
        ld (unw_pend), a
        ld (poll_seen), a       ; leaves the wait
        ld a, (unw_a)
        ld d, a
        jr rts_eng              ; the RTS of the routine, or of a dispatcher case
endif

if FAITHFUL
; A main program's loop that waits for vblank by $2002: an idle point, if the
; NMI is on. HL = its 6502 PC.
idle_vbl:
        push af
        ld a, (in_nmi)
        or a
        jr nz, iv_no
        ld a, (ppu_ctrl)
        rlca
        jr nc, iv_no
        pop af
        jr idle_poll
iv_no:  pop af
        ret
endif

; Idle points of the main loop: small loops that wait for the NMI (polling
; a RAM byte), as the translator marks them; idle_end is where they exit.
; A vblank while the main loop is busy (slower than the NES's) would run
; the NMI on a half-built frame: sprite buffer, CHR bank shadows, scroll.
; The isr holds it back instead (up to 8 frames), and it runs here, when
; the main loop waits, like a NES lag frame. Preserve all registers, and no
; interrupt inside: its handler sees A.
idle_poll:
        di
        push af
ip_in:
if IRQ_WAIT
        ld a, (irq_due)         ; the frame's IRQs, once the wait has looked at
        or a                    ; what the NMI left
        jr z, ip_noirq
        dec a
        jp z, nl_go
        ld (irq_due), a
ip_noirq:
endif
if FAITHFUL
        ld (idle_pc), hl
endif
        ld a, (nmi_pend)        ; passed once and nothing held: no wait, maybe a
        or a                    ; loop of the sound driver, while the main loop
        jr nz, ip_real          ; waits in a way nobody knows. When that has let
        ld a, (poll_seen)       ; the 8 frames run out 4 times, NMIs come at once
        or a                    ; (T&C Surf Designs 2 got one every 9 frames).
        jr nz, ip_real          ; HL stays: spin_wait
        ld a, (idle_age)
        cp 8
        jr c, ip_age
        ld a, (pass_n)
        cp 4
        jr nc, ip_set
        inc a
        jr ip_pn
ip_real:
        xor a
ip_pn:  ld (pass_n), a
ip_age: xor a
        ld (idle_age), a
if FAITHFUL
        dec a
        ld (hold_n), a
        inc a
endif
        ld (dma_skips), a       ; in a row: this ends it (Platoon: every 9th
        ld a, (nmi_pend)        ; NMI came in the middle of the frame's work)
        or a
        jr nz, nmi_late
ip_set:
if FAITHFUL
        ld a, (s6_ptr)
        ld (idle_s), a
endif
        ld a, 1
        jr ie_st
idle_end:
        di
        push af
if IRQ_WAIT
        ld a, (irq_due)
        or a
        jr nz, nl_go
endif
        xor a
ie_st:  ld (poll_seen), a
        pop af
        ei
        ret
if FAITHFUL
; The same in an NMI handler: it waits for a nested NMI (nmi_late), or for what
; a scanline IRQ sets (Bucky O'Hare $FBD9), and those run only after it. Then it
; is the main program from here on; its RTI brings back the code it interrupted.
idle_hnd:
        di
        push af
        ld a, (in_nmi)
        or a
        jr z, ip_in
if MMC3
        ld a, (irq_en)
        or a
        jr z, ih_nmi
        ld a, (p_id)
        and 4
        jr nz, ih_nmi
        pop af
        jp go_main
ih_nmi:
endif
        ld a, (nmi_pend)
        or a
        jr nz, nmi_late
        inc a
        jr ie_st
endif

; The held-back NMIs, one per vblank missed, from the main loop (AF
; pushed, interrupts off): an isr frame like the vblank one, so int_run finds the
; interrupted registers.
nmi_late:
if FAITHFUL
        ld a, (in_nmi)          ; in a handler the vblank may only have come while
        or a                    ; it worked: the NMI comes once it waits here a
        jr z, nl_go             ; second time
        ld a, (poll_seen)
        or a
        jr z, ip_set
        pop af
        jp go_main
nl_go:
endif
        ld a, 1
        ld (poll_seen), a
if FAITHFUL
        ld (idle_fr), a
endif
        pop af
        exx                     ; the shadow set, as in isr
        push bc
        push de
        push hl
        exx
        push hl                 ; bad_addr, as in isr
        ld hl, (bad_addr)
        ex (sp), hl
        push af
        push bc
        push de
        push hl
        ex af, af'
        push af
        ex af, af'
        push ix
        push iy
        ld a, (win_seg)
        push af
        ld (isr_sp), sp
if IRQ_WAIT
        ld a, (irq_due)
        or a
        jr z, nl_noirq
        call irq_run
        xor a
        ld (poll_seen), a
nl_noirq:
endif
        ld hl, nmi_pend         ; a vblank before the di may have run them:
        ld a, (hl)              ; dec from 0 would run 255 NMIs
        or a
        jp z, isr_exit
        ld (hl), 0              ; only these: one queued while they run waits,
if FAITHFUL                     ; the main loop runs first (Barbie $CF9B)
        ld b, a
        ld a, (s6_ptr)          ; not where the last idle point was, by S: a
        ld hl, idle_s           ; load, not the main loop. It waits for one NMI
        cp (hl)                 ; and tells the next ones what to do (Simpsons
        ld (hl), a              ; World: code in the sprite page)
        ld a, b
        jr z, nl_l
        ld a, 1
endif
nl_l:   push af
        call isr_nmi
        pop af
        dec a
        jr nz, nl_l
        jp isr_exit

if FAITHFUL
else
if INTERP
else
js_far: equ 0                   ; no frames of interpreted JSRs to look for
endif
; JMP / JSR into NES RAM, HL = address: code the game built there, like a
; sound driver's STA $40xx / RTS. Only STA / STX / STY abs and RTS are
; run; anything else stops (bad_addr = where).
ram_jump:
        push af
        ld a, h
        and 7
        or $C0
        ld h, a
rj_op:  ld a, (hl)
        cp $60
        jr z, rj_rts
        cp $8C
        jr z, rj_sty
        cp $8E
        jr z, rj_stx
        cp $8D
        jr nz, rj_bad
        pop af
        push af
        jr rj_st
rj_stx: ld a, c
        jr rj_st
rj_sty: ld a, e
rj_st:  ld (wr_val), a
        inc hl
        ld a, (hl)
        inc hl
        push hl
        ld h, (hl)
        ld l, a
        call mem_wr_v
        pop hl
        inc hl
        jr rj_op
rj_rts: pop af
if FAITHFUL
        ld hl, s6_ptr
        inc (hl)
        inc (hl)
endif
        ret
rj_bad: ld a, h
        and 7
        ld h, a
if INTERP
        pop af                  ; anything else: the interpreter runs the RAM code
        jr dyn_call
else
        ld (bad_addr), hl
        jr crash
endif
endif

; JMP (ind) with a runtime target: HL = NES address.
dyn_jump:
        di                      ; dj_key must survive the NMI (far_jump: ei)
        ex af, af'
        call dyn_find
        jp far_jump

; JSR from the fixed bank into $8000-$BFFF: the routine of the bank mapped
; there now. HL = NES address; 6502 A/F are live.
if FAITHFUL
dyn_call: equ dyn_jump          ; interrupt handlers only
else
dyn_call:
        di
        ex af, af'
        call dyn_find
        jr far_call
endif

; HL = NES address -> A = code bank, HL = Z80 address. The lookup table
; (dyn.asm, in segment DSEG_DYN) groups entries by the low byte of the NES
; address and dyn_bkt holds where each group starts. An entry is the high
; byte, the switchable bank it was traced in (0 outside the mapped PRG slot;
; MMC3: the 8K bank of the active slot), the
; Z80 address and the code bank. Preserves BC, DE. Interrupts off.
dyn_find:
        push bc
        push de
        ld (dj_key), hl
        ld e, 0                 ; E = bank key
if MMC1
        ld a, h
        cp $80
        jr c, df_m1_nonprg
        ld a, (m1_control)
        and $0C
        cp $0C
        jr z, df_m1_mode3
        cp $08
        jr z, df_m1_mode2
        ld a, (nes_bank)        ; modes 0/1 map an even 32K pair
        and $FE
        bit 6, h
        jr z, df_m1_pair
        inc a
df_m1_pair:
        ld e, a
        jr df_fixed
df_m1_mode2:
        bit 6, h
        jr z, df_m1_fixedlo
        ld a, (nes_bank)
        inc a                   ; keep bank 0 distinct from fixed code
        ld e, a
        jr df_fixed
df_m1_fixedlo:
        ld e, 0                 ; $8000-$BFFF is fixed to bank 0
        jr df_fixed
df_m1_mode3:
        jr df_m1_nonprg
df_m1_nonprg:
endif
if MMC3
        ld a, h
        cp $80
        jr c, df_m3_mode0
        ld a, (mm_sel)
        bit 6, a
        jr z, df_m3_mode0
        ld a, h
        and $E0
        cp $80
        jr z, df_m3_fixedlo
        cp $C0
        jr z, df_m3_r6
df_m3_mode0:
endif
        ld a, h
if PRG32
        and $80
else
        and $C0
endif
        cp $80
        jr nz, df_fixed
        ld a, (nes_bank)
if MMC3
        bit 5, h
        jr z, df_s0
        ld a, (nes_bank1)
df_s0:
endif
        ld e, a
if MMC3
        jr df_fixed
df_m3_fixedlo:
        ld e, PRG_MASK - 1      ; $8000 is fixed to the last bank but one
        jr df_fixed
df_m3_r6:
        ld a, (nes_bank)
        inc a                   ; avoid matching fixed code at $C000
        ld e, a
endif
df_fixed:
        ld d, h                 ; D = high byte
        ld a, (win_seg)
        push af
if DYN_SPLIT = 2
        ld a, l                 ; four tables, by the top two bits of the low byte
        rlca
        rlca
        and 3
        add a, DSEG_DYN
else
        ld a, DSEG_DYN
if DYN_SPLIT
        bit 7, l                ; low byte >= $80: second table (DSEG_DYN + 1)
        jr z, $+3
        inc a
endif
endif
        ld (win_seg), a
        out (MAP_P2), a
        ld h, 0
        add hl, hl
        ld bc, dyn_bkt
        add hl, bc
        ld c, (hl)
        inc hl
        ld b, (hl)
        inc hl
        ld a, (hl)
        inc hl
        ld h, (hl)
        ld l, a
        push hl
        ld h, b
        ld l, c                 ; HL = first entry
        pop bc                  ; BC = end of the group
dj_l:   ld a, l
        cp c
        jr nz, dj_cmp
        ld a, h
        cp b
        jr z, dj_miss
dj_cmp: ld a, (hl)
        inc hl
        cp d
        jr nz, dj_nx
        ld a, (hl)
        cp e
        jr z, dj_hit
dj_nx:  inc hl
        inc hl
        inc hl
        inc hl
        jr dj_l
dj_hit: inc hl
        ld c, (hl)
        inc hl
        ld b, (hl)
        inc hl
        ld a, (hl)
dj_hit2: ld h, b       ; (softmiss.tcl resumes here)
        ld l, c
        ld (dj_key), a
        pop af
        ld (win_seg), a
        out (MAP_P2), a
        ld a, (dj_key)
        pop de
        pop bc
        ret
dj_miss:
        pop af
        ld (win_seg), a
        out (MAP_P2), a
        ld a, e
        ld (bad_bank), a
        ld hl, (dj_key)
        ld (bad_addr), hl
if INTERP
        pop de                  ; no translated code there: the interpreter
        pop bc                  ; runs it (interp_entry reads bad_addr)
        ld a, INTERP_BANK
        ld hl, interp_entry
        ret
else
        jr crash
endif

if FAITHFUL
else
; RTS with two bytes pushed by the routine itself (PHA/PHA/RTS dispatch):
; pull the address and jump to it + 1.
rts_jump:
        ex af, af'
        push de
        ld hl, (s6_ptr)
        inc l
        ld e, (hl)
        inc l
        ld d, (hl)
        ld (s6_ptr), hl
        inc de
        ex de, hl
        pop de
        ex af, af'
        jr dyn_jump

; RTS of a dispatcher case that expects its return address pushed by the caller
; (PHA/PHA, JSR dispatcher; eng_s6 marks that). A case reached by a plain
; JSR has no such pair: return through the Z80 frame.
; A JSR at the mark's depth (Castlevania: case $8C51 does JSR $DD3D, itself a
; case) has a Z80 return frame; the case's own RTS has none since the
; dispatch, or only the xret far_jump pushed into another bank.
rts_eng:
        ex af, af'
        call eng_find           ; Z: HL = the mark (cleared)
        jr nz, re_plain
        push de
        ex de, hl
        ld hl, 2
        add hl, sp
        ex de, hl               ; DE = Z80 SP at this RTS
        call eng_chk
        pop de
        jr nz, re_plain
        ex af, af'
        jr rts_sw
endif

; rts_sw inside an interrupt handler. An RTS that reads above the handler's
; interrupt frame returns from the routine the interrupt stopped: the handler
; dropped its frame (TSX / ADC #k / TXS, Dragon Spirit $CE80) to leave a
; wait-for-NMI loop. End the interrupt as RTI would, with the handler's A, X,
; Y and flags put in the isr frame, and run the RTS there.
rs_inint:
if FAITHFUL
        exx
        di
else
        ld a, (s6_ptr)
        sub 2                   ; the RTS reads s6+1 and s6+2
        ld hl, ir_s6
        cp (hl)
        jr c, rs_main           ; within the handler's own stack
endif
        ex af, af'
if FAITHFUL
        ld hl, rs_resume
; The handler does not return to the code it interrupted: end the interrupt
; and go on at HL with the handler's registers. An RTI may come back to that
; code (ctx_save).
int_leave:
        ld (il_pc + 1), hl
endif
        push af
        push bc
        push de
if FAITHFUL
        xor a
        ld (idle_fr), a         ; another program is interrupted from here on
        ld (poll_seen), a       ; and it does not wait yet (Mega Man 3: the sound
                                ; driver its RTI runs is no place for the next NMI)
if INTERP
        ld a, INTERP_BANK
        call set_bank
        call ctx_save
endif                           ; (--no-interp: that code is lost)
        ld hl, (isr_sp)
        dec hl
        ld (hl), 1              ; B or A in the isr's loop: NMIs still held would
        inc hl                  ; hit the new main program before it ran at all
        ld bc, 16               ; (Skate or Die 2)
        add hl, bc
        pop de
        pop bc
        pop af
        ld sp, hl               ; as isr pushed them (IY: the interpreter's PC)
        push af
        push bc
        push de
        push hl
        ex af, af'
        push af
        push ix
        push iy
        ld bc, 8                ; over bad_addr and the shadow set
        add hl, bc
else
        ld hl, (isr_sp)         ; isr frame: +10 DE, +12 BC, +14 AF, +24 PC
        ld bc, 10
        add hl, bc
        pop bc
        ld (hl), c
        inc hl
        ld (hl), b
        inc hl
        pop bc
        ld (hl), c
        inc hl
        ld (hl), b
        inc hl
        pop bc
        ld (hl), c
        inc hl
        ld (hl), b
        ld bc, 9                ; over bad_addr and the shadow set
        add hl, bc
endif
il_pc:  ld bc, rs_resume
        ld (hl), c
        inc hl
        ld (hl), b
        ld sp, (ir_sp)
        jp ir_ret
; In_nmi is clear now: the normal return. The interrupt may have hit the
; interpreter or the runtime with words of their own above the JSR frame:
; drop up to 3 of them when the frame under them is the one this RTS uses.
; A stack-switch RTS with a runtime target searches the same way.
if FAITHFUL
rti_res:
        call rs_base
        jp rti_rt
rti_new:
        di
        call rs_base
        ei
        push ix
        pop hl
        jp dyn_jump
endif
rs_resume:
if FAITHFUL
        call rs_base
        jp rts_sw
; A handler that never returns (it dropped its frame, or waits for the next NMI,
; which would nest) is the main program from here on: end the interrupt and go
; on at the return address. 6502 registers live.
go_main:
        di
        pop ix
        ex af, af'
        ld a, (cur_bank)
        ex af, af'
        ld hl, gm_res
        jr int_leave
gm_res: di
        ex af, af'
        call set_bank
        ex af, af'
        call rs_base
        ei
        jp (ix)
rs_base:                        ; drop the Z80 frames of the interrupted code
        pop hl
        ld (rb_go + 1), hl
if MMC1
        ld hl, 0                ; and its unfinished serial write: Xexyz's NMI
        ld (m1_sr), hl          ; restarts the bank switch it hits ($F856)
endif
        ex af, af'
        ld hl, (ir_sp)          ; the bottom of the context this resumes in
        ld a, h
        or l
        jr nz, rsr_in
        ld hl, STACK_TOP + 2
rsr_in: dec hl
        dec hl
        ld sp, hl
        ex af, af'
rb_go:  jp 0
else
        ex af, af'
        di
        push de
        ld hl, (s6_ptr)
        inc l
        ld e, (hl)
        inc l
        ld d, (hl)
        ld (fc_tgt), de         ; peek: rts_sw pulls it
        ld hl, (bstk)
        ld (rr_bs), hl
        ld a, (cur_bank)
        ld (rr_cb), a
        ld a, 4
        ld (rr_n), a
        ld hl, 2
        add hl, sp
rr_loop:
        push hl
        call rs_test
        pop hl
        jr z, rr_hit
        ld a, (hl)
        inc hl
        cp xret & $FF
        jr nz, rr_next
        ld a, (hl)
        cp xret >> 8
        jr nz, rr_next
        push hl                 ; a dropped [xret] takes its bank entry along
        ld hl, (bstk)           ; (Dirty Harry yield: task frames above the
        ld a, (hl)              ; scheduler's far call) and the frames under
        inc hl                  ; it run in that bank
        ld (bstk), hl
        call set_bank
        pop hl
rr_next:
        inc hl
        ld a, (rr_n)
        dec a
        ld (rr_n), a
        jr nz, rr_loop
        ld hl, (rr_bs)          ; no such frame: rts_sw jumps instead
        ld (bstk), hl
        ld a, (rr_cb)
        call set_bank
        ld hl, 2
        add hl, sp
rr_hit: pop de
        ld sp, hl
        ex af, af'
        jr rts_sw

endif
if FAITHFUL
else
; HL = the mark eng_find hit (and cleared), DE = the Z80 SP of the 6502 code.
; Z when that code runs at the case's own level: no Z80 frame since the
; dispatch, or only the xret far_jump pushed. Else NZ and the mark is put
; back for the case's own RTS. Keeps BC, DE, HL.
eng_chk:
        push bc
        push hl
        ld bc, 6
        add hl, bc
        ld c, (hl)
        inc hl
        ld b, (hl)              ; BC = Z80 SP at the dispatch
        ld h, d
        ld l, e
        or a
        sbc hl, bc
        jr z, ec_out
        inc hl
        inc hl
        ld a, h
        or l
        jr nz, ec_bad
        ld a, (de)
        cp xret & $FF
        jr nz, ec_bad
        inc de
        ld a, (de)
        dec de
        cp xret >> 8
        jr z, ec_out
ec_bad: pop hl
        push de
        ld de, (s6_ptr)
        ld (hl), e
        inc hl
        ld (hl), d
        dec hl
        pop de
        or 1                    ; NZ
        pop bc
        ret
ec_out: pop hl
        pop bc
        ret
re_plain:
        ex af, af'
        ret
endif

if FAITHFUL
; TXS. A handler can switch to another stack: a table it pulls bytes from, or
; another task (Tecmo Super Bowl $CB9C). An RTS above where that stack stood
; leaves the interrupt (rs_inint). From ir_lo, where the handler's own stack
; stood, up to a bit above the interrupt frame it is on its own stack again,
; or drops that frame (Golf $DAE4, Marble Madness: LDX #$FF / TXS / JMP).
; AF, DE, BC kept.
txs_rt:
        push af
        ld a, (rs_cp + 1)
        or a
        jr z, tx_set            ; no handler running
        ld hl, ir_s6
        ld a, (rs_sub + 1)
        cp (hl)
        jr nz, tx_far
        ld a, (s6_ptr)
        ld (ir_lo), a
tx_far: ld a, (ir_lo)
        ld l, a
        ld a, c
        sub l
        ld b, a                 ; new S - lowest S
        ld a, (ir_s6)
        ld h, a
        sub l
        add a, $40
        cp b
        ld a, h
        jr nc, tx_own
        ld a, c
tx_own: ld (rs_sub + 1), a
        ld b, a
        ld a, c
        ld (s6_ptr), a
        sub b
        ld b, 0
        jr c, tx_ret            ; below the base
        sub 3
        jr c, tx_ret
        ld a, (tx_sv + 1)       ; after a TSX the handler only borrows S, to read
        or a                    ; bytes with PLA (Tiny Toon 2 $CCDB, Zen), or
        jr nz, tx_bor           ; changes task: its RTI or RTS tells
        pop af
        jr go_main              ; the frame is gone
tx_bor: ld a, c                 ; not its own stack: ir_lo stays for the way back
        ld (rs_sub + 1), a      ; (Bases Loaded 4 $C4CF)
tx_set: ld a, c
        ld (s6_ptr), a
tx_ret: pop af
        ret
ir_lo:  db 0
tx_sv:  dw 0                    ; s6_ptr at the last TSX; high byte 0: none in this handler

; Every 6502 RTS: the 6502 stack decides. The JSR that pushed this slot noted
; the Z80 address behind it in RC; it holds when the three bytes before that
; address (return address, bank key: translator rc_key) agree. Else look the
; address up, as the 6502 would: tricks with S or the pushed bytes just work.
rts_sw:
        ex af, af'
        exx
        ld hl, (s6_ptr)
        ld a, l                 ; in an interrupt handler (int_run sets both
rs_sub: sub 0                   ; operands, txs_rt the first): the RTS reads
rs_cp:  cp 0                    ; bytes the handler did not push
        jp c, rs_inint
rs_main:
        inc l
        ld c, (hl)              ; BC' = the return address - 1
        inc l
        ld b, (hl)
        ld (s6_ptr), hl
        ld h, RC >> 8
        ld d, (hl)
        dec l
        ld e, (hl)
        ex de, hl
        bit 7, h                ; not in translated code: a pair left over from two
        jr nz, rs_look          ; JSRs, its bytes may match by chance (Demon Sword)
        dec hl
        ld d, (hl)              ; D' = the bank key
        dec hl
        ld a, (hl)
        cp b
        jr nz, rs_look
        dec hl
        ld a, (hl)
        cp c
        jr nz, rs_look
        ld a, d
        or a
        jr nz, rs_key
rs_hit: inc hl
        inc hl
        inc hl
        push hl
        exx
        ex af, af'
        ret
rs_key:
if MMC3
        ld a, (mm_sel)
        bit 6, a
        jr nz, rs_look          ; PRG mode 1
        ld a, d
        cp $FE
        jr z, rs_hit
endif
        ld a, (nes_bank)
if MMC3
        bit 5, b
        jr z, rs_k8
        ld a, (nes_bank1)
rs_k8:
endif
        inc a
        cp d
        jr z, rs_hit
        push hl                 ; another bank is in, with no JSR at that place:
        ld h, b                 ; the caller runs from a copy in RAM (Wizardry
        ld l, c                 ; $876B), or the game leaves a wrong bank when it
        dec hl                  ; is slower than on a NES (Bigfoot $84E6)
        dec hl
        ex af, af'
        call rom_rd
        ex af, af'
        ld a, l
        pop hl
        cp $20
        jr nz, rs_hit
rs_look:
        inc bc
        push bc
        exx
        pop hl
        di
        call dyn_find
        jp far_jump
else
rts_sw:
        ex af, af'
        di
        ld a, (in_nmi)
        or a
        jr nz, rs_inint
rs_main:
        push de
        ld hl, (s6_ptr)
        inc l
        ld e, (hl)
        inc l
        ld d, (hl)
        ld (s6_ptr), hl
        ld (fc_tgt), de         ; 6502 return address - 1
        ld hl, 2
        add hl, sp
        call rs_test
        jr z, rs_go
        ld hl, 2                ; no match. A cross-bank frame whose callee dropped
        add hl, sp              ; its own return (PLA/PLA, Flying Warriors $B2D7)
        ld e, (hl)              ; stays behind: when the frame below it matches,
        inc hl                  ; unwind the stale one and return through that
        ld d, (hl)
        ld a, e
        cp xret & $FF
        jr nz, rs_go
        ld a, d
        cp xret >> 8
        jr nz, rs_go
        ld a, (cur_bank)
        push af
        ld hl, (bstk)           ; past the stale frame's entry: the frame below
        ld a, (hl)              ; may be a cross-bank one too (Baseball
        inc hl                  ; Simulator $EF51: JSR $E7E0 pulls its return)
        ld (bstk), hl
        call set_bank           ; the stale frame's caller bank
        ld hl, 6                ; a js_far frame is [xret][js_far][IY][S]: 8 bytes
        add hl, sp
        ld a, (hl)
        cp js_far & $FF
        jr nz, rs_f4
        inc hl
        ld a, (hl)
        cp js_far >> 8
        jr nz, rs_f4
        inc hl                  ; its S: this RTS pulls the slot its JSR pushed
        inc hl
        inc hl
        ld a, (s6_ptr)
        sub 2
        cp (hl)
        jr z, rs_dead
        ld hl, 12               ; saved bank, DE, the 4 words: next frame
        add hl, sp
        ld a, (hl)              ; (a js_far frame below: rs_test would rewrite its IY)
        cp js_far & $FF
        jr nz, rs_try6
        inc hl
        ld a, (hl)
        dec hl
        cp js_far >> 8
        jr z, rs_undo
rs_try6:
        call rs_test
        jr nz, rs_undo
        pop af                  ; drop its 2 extra words, then as a 4-byte frame
        pop de
        pop hl
        pop hl
        push de
        push af
        jr rs_drop
rs_f4:  ld hl, 8                ; DE, saved bank, xret, return: next frame
        add hl, sp
        ld a, (hl)              ; a js_far frame: rs_test would rewrite its IY
        cp js_far & $FF
        jr nz, rs_try
        inc hl
        ld a, (hl)
        dec hl
        cp js_far >> 8
        jr z, rs_undo
rs_try: call rs_test
        jr z, rs_drop
rs_undo:
        ld hl, (bstk)
        dec hl
        ld (bstk), hl
        pop af
        call set_bank
        or 1                    ; NZ: the original, no-match path
rs_go:  pop de
        jr nz, rs_far
        ex af, af'
        ei
        ret
rs_drop: pop af
        pop de
        pop hl
        pop hl
        ex af, af'
        ei
        ret
; The js_far frame's callee replaced its own return and RTSed to another
; address at the S its JSR left (Little Ninja Brothers $E2D3: an inline jump
; table, PLA/PLA then push the entry and RTS). That frame can't return any
; more: drop it with its bank stack entry, or each pass leaks 8 bytes.
rs_dead:
        pop af
        call set_bank
        pop de
        pop hl
        pop hl
        pop hl
        pop hl
rs_far: ld hl, (fc_tgt)
        inc hl
        ex af, af'
        jr dyn_jump

; A translated RTS ran with no Z80 frame left (its routine was entered by a
; jump: a bank-switch continuation, dyn_jump): return like the 6502, to the
; address that RTS just pulled from page 1. Its RET popped this address from
; STACK_TOP; put it back. 6502 A/F are live.
rts_empty:
        dec sp
        dec sp
        di
        push de
        ld hl, (s6_ptr)
        ld d, (hl)
        dec l
        ld e, (hl)
        ex de, hl
        inc hl
        pop de
        jr dyn_jump

; HL -> a Z80 frame. Z when it is the one a translated JSR (or js_ret) pushed
; with return address (fc_tgt). AF, DE, HL clobbered.
rs_test:
        ld e, (hl)
        inc hl
        ld d, (hl)              ; DE = the Z80 frame
        ld a, e
        cp xret & $FF
        jr nz, rs_near
        ld a, d
        cp xret >> 8
        jr nz, rs_near
        inc hl                  ; [return][xret]: the return address is in
        ld e, (hl)              ; the caller's bank, on the bank stack
        inc hl
        ld d, (hl)
        call rs_interp
        ret z
        ld a, (cur_bank)
        push af
        ld hl, (bstk)
        ld a, (hl)
        call set_bank
        call rs_match
        pop hl                  ; H = this bank
        push af                 ; Z = match
        ld a, h
        call set_bank
        pop af
        ret
rs_near:
        call rs_interp
        ret z
        jr rs_match

; DE = top Z80 return address, HL points after it. Z when js_far's (under
; xret) saved IY matches the NES return address, so the native interpreter
; frames can run. A callee that skipped inline bytes after its JSR
; (Terminator 2 JSR $D3C0) returns up to 3 bytes later: the frame's IY is
; moved there, as x_rts does for js_ret. js_ret frames are not matched: going
; back into the interpreter there left Cowboy Kid, Galaga, Star Wars and
; others black; rts_sw jumps to the translated code instead.
rs_interp:
        push de
        push hl
        ld a, e
        cp js_far & $FF
        jr nz, ri_no
        ld a, d
        cp js_far >> 8
        jr nz, ri_no
ri_iy:  inc hl
        ld e, (hl)
        inc hl
        ld d, (hl)
        push hl
        ld hl, (fc_tgt)
        inc hl
        or a
        sbc hl, de              ; NES return - IY: 0..3
        ld a, h
        or a
        jr nz, ri_x
        ld a, l
        cp 4
        jr nc, ri_x
        add a, e
        ld e, a
        ld a, d
        adc a, 0
        pop hl
        ld (hl), a
        dec hl
        ld (hl), e
        xor a
        jr ri_out
ri_x:   pop hl
ri_no:  or 1
ri_out: pop hl
        pop de
        ret

; DE = Z80 return address in the mapped code bank -> Z when it follows a
; translated JSR that pushed (fc_tgt): ld (hl),lo / inc l / ld (hl),hi /
; [ld hl,nn] / call nn. A JR $+2 at the return address marks a call to a
; routine that skips inline bytes: it pulls up to 3 more (Adventures of Lolo:
; JSR $D8DE from $807A returns to $807F). Clobbers DE, HL.
rs_match:
        ex de, hl
        ld a, (hl)
        cp $18                  ; jr $+2
        jr nz, rm_one
        inc hl
        ld a, (hl)
        dec hl
        or a
        ld a, 4
        jr z, rm_tol
rm_one: ld a, 1
rm_tol: push af                 ; A = 1 + the bytes it may skip
        dec hl
        dec hl
        dec hl
        ld a, (hl)
        cp $CD                  ; call nn
        jr nz, rm_no
        dec hl
        dec hl
        dec hl
        ld a, (hl)
        cp $21                  ; ld hl,nn before the call
        jr z, rm_ldhl
        inc hl
        inc hl
        jr rm_hi
rm_ldhl:
        dec hl
rm_hi:  ld d, (hl)
        dec hl
        ld a, (hl)
        cp $36                  ; ld (hl),n
        jr nz, rm_no
        dec hl
        ld a, (hl)
        cp $2C                  ; inc l
        jr nz, rm_no
        dec hl
        ld e, (hl)              ; DE = the address the JSR pushed
        dec hl
        ld a, (hl)
        cp $36
        jr nz, rm_no
        ld hl, (fc_tgt)
        or a
        sbc hl, de              ; pulled - pushed
        ld a, h
        or a
        jr nz, rm_no
        pop af
        ld h, a
        ld a, l
        cp h
        sbc a, a                ; $FF when below the limit
        inc a                   ; Z then
        ret
rm_no:  pop af
        or 1                    ; NZ
        ret
endif

; PHP: push N (D bit 7), V, B, I/D, Z (D = 0) and C as a 6502 status byte.
php_rt:
        push af
        ld l, 0
        rl l                    ; carry -> bit 0
        ld a, d
        or a
        jr nz, php_nz
        set 1, l
php_nz: bit 7, a
        jr z, php_pos
        set 7, l
php_pos:
        ld a, (vflag)
        or a
        jr z, php_nov
        set 6, l
php_nov:
        ld a, (p_id)
        or l
        or $30
        ld hl, (s6_ptr)
        dec l
        ld (s6_ptr), hl
        inc l
        ld (hl), a
        pop af
        ret

; BRK from translated code or the interpreter. HL = PC+2. Push
; high then low, save status with B set, then set interrupt disable.
brk_go:
        push de
        ex de, hl
        ld hl, (s6_ptr)
        dec l
        dec l
        ld (s6_ptr), hl
        inc l
        ld (hl), e
        inc l
        ld (hl), d
        pop de
        call php_rt
        ld hl, p_id
        set 2, (hl)
        call brk_mark
        ld hl, $FFFF
        call rom_rd
        ld b, l
        ld hl, $FFFE
        call rom_rd
        ld h, b
        ld b, 0
        jp dyn_jump

; BRK: counts the software interrupt (HL clobbered, A and flags kept).
brk_mark:
        ld hl, brk_n
        inc (hl)
        ld hl, brk_ctx
        push af
        ld a, (in_nmi)
        ld (hl), a
        pop af
        ret

; RTI. The one that ends a BRK handler (started from the same NMI state)
; jumps to the PC it pulls, which the handler may have moved on. Any other
; RTI (the NMI's) returns through the Z80 stack.
rti_rt:
        push af
        ld hl, (ir_sp)          ; 0: no handler running, RTI used as a jump
        ld a, h
        or l
        jr z, rti_jmp
        ld a, (brk_n)
        or a
        jr z, rti_ret
        ld a, (brk_ctx)
        ld hl, in_nmi
        cp (hl)
        jr nz, rti_ret
        ld hl, brk_n
        dec (hl)
rti_jmp:
        pop af
        call rti_pull
        jp dyn_jump
rti_pull:                       ; P (flags, A kept) and PC -> HL
        call plp_rt
        push af
        push de
        ld hl, (s6_ptr)
        inc l
        ld e, (hl)
        inc l
        ld d, (hl)
        ld (s6_ptr), hl
        ex de, hl
        pop de
        pop af
        ret
rti_ret:
if FAITHFUL
        push de
        ld hl, (s6_ptr)         ; not the frame int_run pushed: the handler goes on
        inc l                   ; with another task (Ikari Warriors 2, Thundercade)
        inc l
        ld e, (hl)
        inc l
        ld d, (hl)
        ld hl, (ctx_n)
        or a
        sbc hl, de
        jr z, rti_out
        ld a, (s6_ptr)          ; int_run's frame with another PC in it?
        ld hl, ir_s6
        cp (hl)
        jr nz, rti_out
        ld a, (idle_fr)
        dec a
        jr nz, rti_out          ; (carry clear)
        ld hl, (idle_pc)
        sbc hl, de
rti_out:
        pop de
        jr z, rti_own
; The handler sends the program elsewhere. The code it interrupted waits in a
; slot (ctx_save) for a jump to its handle, or is lost (Mad Max: back to the
; main loop $F2D4).
rti_lv: ld hl, (s6_ptr)
        inc l
        inc l
        inc l
        ld a, (hl)
        cp INT_PC
        jr nz, rti_pc
        dec l
        ld a, (hl)
        and $F8
        cp INT_PCL
        jr z, rti_hdl           ; to another stopped task
rti_pc: ld a, (s6_ptr)
        ld hl, ir_s6
        cp (hl)
        jr nz, rti_far
        ld a, (tail_ok)         ; that code came back once (ctx_go): it is still
        or a                    ; part of the interrupt, and the next NMI waits
        jr nz, rti_jmp          ; for it (the sound driver of Mega Man 3-5)
        ld a, (ctx_n)
        ld (tail_h), a
rti_far:
        pop af
        call rti_pull           ; now: an IRQ the isr still runs must find S as
        push hl                 ; the RTI leaves it (Bases Loaded 4: both
        pop ix                  ; handlers send the program back to $C871)
        ld hl, rti_new
        di
        jp int_leave
rti_hdl:
        pop af
        di
        ld hl, rti_res
        jp int_leave
rti_own:
endif
        pop af
; RTI that ends an interrupt handler: back to int_run. The Z80 stack, the
; code bank and the bank stack are restored to what they were at ir_call: a
; handler that switched 6502 stacks or returned through rts_jump leaves
; translated CALL frames (and cross-bank xret frames) behind.
rti_go:
        ld hl, s6_ptr
        inc (hl)
        inc (hl)
        inc (hl)
        ld sp, (ir_sp)
        jp ir_ret

; PLP: pull a 6502 status byte into carry, D (N/Z), vflag and p_id.
; Preserves A.
plp_rt:
        push af
        ld hl, (s6_ptr)
        inc l
        ld a, (hl)
        ld (s6_ptr), hl
        ld l, a
        and $0C
        ld (p_id), a
        ld a, l
        and $40
        ld (vflag), a
        ld d, 1
        bit 7, l
        jr z, plp_pos
        ld d, $80
plp_pos:
        bit 1, l
        jr z, plp_nz
        ld d, 0
plp_nz: pop af
        rr l                    ; bit 0 -> carry
        ret

; Unrecoverable: backdrop red, halt. bad_addr holds the NES address.
crash:
        di
if INTERP
        ld a, INTERP_BANK
        call set_bank
        jp crash_b
else
        ld a, 14
        out (V_REGS), a
        xor a
        out (V_REGD), a
        ld a, 31
        out (V_PAL), a
        xor a
        out (V_PAL), a
        out (V_PAL), a
        ld a, $82
        ld c, 8
        call vreg
crash_l:
        halt
        jr crash_l
endif

; ---------------------------------------------------------------------------
; Memory access helpers for addresses only known at run time.
; Bank-switch logic (rom_rd, mapper_w, MMC1/MMC3/WRAM registers, and the
; MMC3 scanline IRQ) is in mapper.asm.

; HL = any NES address -> L = byte. Preserves AF, BC, DE.
mem_rd:
        bit 7, h
        jp nz, rom_rd
        push af
        ld a, h
        cp $20
        jr nc, mr_io
        and $07
        or $C0
        ld h, a
        ld l, (hl)
        pop af
        ret
mr_io:
if WRAM
        cp $60
        jr nc, mr_wram
endif
        call io_rd_handler
        pop af
        jp (hl)
if WRAM
mr_wram:
        pop af
        jp wram_rd
endif

; HL = any NES address, A = value. Preserves AF, BC, DE.
mem_wr_a:
        ld (wr_val), a
; HL = any NES address, value in (wr_val).
mem_wr_v:
        push af                 ; flags too: INC/DEC abs + BNE reads Z after this
        bit 7, h
        jr z, mw_lo
        pop af
        jp mw_rom
mw_lo:  ld a, h
        cp $20
        jr nc, mw_io
        and $07
        or $C0
        ld h, a
        ld a, (wr_val)
        ld (hl), a
        pop af
        ret
mw_io:
if WRAM
        cp $60
        jr nc, mw_wram
endif
if NINA
        ld a, h
        cp $41
        jr c, mw_io_standard
        cp $60
        jr nc, mw_io_standard
        bit 0, a
        jr z, mw_io_standard
        ld a, (wr_val)
        ld l, a
        call mapper_w
        pop af
        ret
mw_io_standard:
endif
        call io_wr_handler
        pop af
        push hl
        ld hl, (wr_val)
        ret                     ; -> handler with L = value
if WRAM
mw_wram:
        ld a, (wr_val)
        call wram_wa
        pop af
        ret
endif

; HL = NES I/O address -> HL = read handler. Clobbers A.
io_rd_handler:
        ld a, h
        cp $40
        jr nc, ird_apu
        ld a, l
        and 7
        add a, a
        ld hl, ppu_rd_tab
        jr io_tab
ird_apu:
        jr nz, io_rd_none
        ld a, l
        cp $18
        jr nc, io_rd_none
        add a, a
        ld hl, apu_rd_tab
        jr io_tab
io_rd_none:
        ld hl, io_r_zero
        ret

; HL = NES I/O address -> HL = write handler. Clobbers A.
io_wr_handler:
        ld a, h
        cp $40
        jr nc, iwr_apu
        ld a, l
        and 7
        add a, a
        ld hl, ppu_wr_tab
        jr io_tab
iwr_apu:
        jr nz, io_wr_none
        ld a, l
        cp $18
        jr nc, io_wr_none
        add a, a
        ld hl, apu_wr_tab
        jr io_tab
io_wr_none:
        ld hl, io_nop
        ret

; HL = table, A = offset -> HL = word at table + A
io_tab:
        add a, l
        ld l, a
        adc a, h
        sub l
        ld h, a
        ld a, (hl)
        inc hl
        ld h, (hl)
        ld l, a
        ret

io_nop:
        ret
io_r_zero:
        ld l, 0
        ret
io_r_open:
        ld l, $40
        ret

; ---------------------------------------------------------------------------
; Interrupt handler (IM 1, via $0038 in every code bank).
isr:
        exx                     ; the shadow set: the interrupted code may be
        push bc                 ; between EXX pairs (x_jsr keeps the JSR target
        push de                 ; in HL', Terminator 2 $ECAB), and the NMI's
        push hl                 ; interpreter uses it
        exx
        push hl                 ; bad_addr under the frame: an NMI that misses in
        ld hl, (bad_addr)       ; dyn_find overwrites it, and the interrupted code
        ex (sp), hl             ; may be between its own miss and interp_entry /
        push af                 ; js_int reading it (both run after EI)
        push bc
        push de
        push hl
        ex af, af'
        push af
        ex af, af'
        push ix
        push iy
        ld a, (win_seg)
        push af
        out (MAP_P2), a         ; interrupted between setting win_seg and the
                                ; port (always in that order): match them now
        in a, (V_INT)
        out (V_INT), a          ; acknowledge
        push af
        bit 1, a
        call nz, isr_line
        pop af
        bit 0, a
        jp z, isr_exit

if FAITHFUL
        xor a                   ; a wait repeats within a frame: once in each of
        ld (ij_a + 5), a        ; three frames is work (Karnov $B0A0)
endif
        ld hl, frame_cnt
        inc (hl)
        ld l, ppu_status & $FF  ; same page as frame_cnt
        set 7, (hl)
if CHR_ROM_SWITCHED
        ld a, (in_nmi)
        or a
        ld hl, zone_vbl
        call z, vid_go
endif
if MMC3
else
        ld a, (in_nmi)
        or a
        ld a, (s0_main)
        jr nz, isr_s0
        or a
        call nz, ppu_apply      ; the main program's split: this frame
isr_s0:
endif
if MMC3
else
        ld a, (pal_spl)
        ld hl, bg_masked
        or a
        jr z, isr_pt
        ld a, (hl)
        ld hl, pal_top
        ld b, 96
        or a
        call z, pal_load
isr_pt:
endif
        call mask_apply         ; display enable and top-of-frame scroll from
        call write_scroll       ; the last ppu_apply, even if the NMI is skipped
if MMC3
        call irq_start          ; this frame's IRQ splits
endif
if CHR_SHADOW
        ld a, (chr_any)         ; tiles written since the last frame, also under
        or a                    ; NMIs longer than one, back to back (Ultimate
        call nz, chr_flush      ; Air Combat: no picture)
endif
        ld a, (in_nmi)
        or a
if DEFER_DMA
        jp nz, isr_busy         ; the NMI still running keeps its split state
else
        jr nz, isr_apu          ; the NMI still running keeps its split state
endif
if MMC3
else
        ld hl, s0_main
        cp (hl)
        jr z, isr_nos0
        ld (hl), a
        ld a, 8                 ; the NMI's scroll is the top's: not until the
        ld (s0_hold), a         ; program stops splitting
if CHR_ROM_SWITCHED
        ld hl, zone_first
        call vid_go
        call zone_fin
endif
        xor a
isr_nos0:
endif
        ld (s0_state), a
        ld (split_on), a
        ld (isr_sp), sp         ; int_run finds the interrupted registers here
if MMC3 + MMC1
        ld a, (mir_dirty)       ; the mapper changed the mirroring: rebuild the map
        or a
        jr z, isr_mir
        xor a
        ld (mir_dirty), a
        call nt_refresh_all
isr_mir:
endif
        ld a, (spr_dirty)
        or a
        call nz, spr_update
if DEFER_DMA
        ld a, (ppu_ctrl)        ; first: a load with the NMI off is no sign of a
        bit 7, a                ; game that doesn't wait (Ninja Gaiden: 8 frames,
if HAS_POLLS                    ; then an NMI amid an unnoted bank switch)
        jr z, isr_off
else
        jr z, isr_now
endif
if FAITHFUL
        ld a, (cur_bank)        ; interpreted main program: the NMI waits for an
        cp INTERP_BANK          ; idle point or a NES frame of work (ij)
        jr nz, isr_age
        ld hl, hold_n           ; (not after 255 vblanks without one: a game that
        ld a, (hl)              ; waits some other way, Castle of Dragon $C0C2)
        or a
        jr z, isr_age
        ld a, (poll_seen)
        or a
        jr nz, isr_now
        ld a, (ij_n + 1)
        or a
        jr z, isr_now
        dec (hl)
        ld a, 1
        ld (nmi_pend), a
        jp isr_apu
isr_age:
endif
        ld hl, idle_age         ; only while the game waits at idle points
        ld a, (hl)              ; (not on screens that wait some other way)
        cp 8
        jr nc, isr_old
        inc (hl)
        ld a, (poll_seen)       ; main loop busy: the NMI waits for its idle
        or a                    ; point (idle_poll), up to 8 frames in a row
        jr nz, isr_now
        ld a, (dma_skips)
        cp 8
        jr nc, isr_now
        inc a
        ld (dma_skips), a
        ld hl, nmi_pend
        inc (hl)
        jr isr_apu
isr_old:                        ; NMIs amid the program's work. After a handler
        ld a, (dma_skips)       ; longer than a frame (a vblank came in it) the
        or a                    ; program gets this frame: Devil World had 1 ms
        jr nz, isr_now          ; of every 65
        ld hl, nmi_pend
        or (hl)
        ld (hl), 0
        jr z, isr_now
        jr isr_apu
if HAS_POLLS
isr_off:                        ; the program gets 3 frames to reach its first
        ld hl, idle_age         ; wait after it turns the NMI on: its setup can
        ld a, 5                 ; take longer than the one frame it has on a NES
        cp (hl)                 ; (Spider-Man - Sinister Six $C128: a handler
        jr nc, isr_now          ; through a RAM pointer that is not there yet)
        ld (hl), a
endif
isr_now:
if FAITHFUL
        ld hl, 24               ; (SP = isr_sp) the code a handler has just left for
        add hl, sp              ; did not run at all yet: this vblank came in that
        ld e, (hl)              ; handler, and the sound driver of Mega Man 3 first
        inc hl                  ; takes the PC to go back to from $7C, set by the NMI
        ld d, (hl)
        ld hl, rti_new
        or a
        sbc hl, de
        jr z, isr_apu
endif
if LOW_S
        ld hl, low_s            ; S near 0: the program builds or reads data on
        ld a, (s6_ptr)          ; the stack page, and the NMI's pushes would wrap
        cp 32                   ; onto its real stack (Battletoads Double Dragon
        ld a, (hl)              ; $A089, within one frame on a NES): not this NMI.
        jr c, isr_low           ; Low at the next vblank too: S stays there (Star
        or a                    ; Force), so no more for 128 vblanks
        jr z, isr_s_ok
        dec (hl)
        jr isr_s_ok
isr_low:
        or a
        ld (hl), 128
        jr nz, isr_s_ok
        ld (hl), 1
        jr isr_apu
isr_s_ok:
endif
        xor a
        ld (dma_skips), a
        ld (nmi_pend), a        ; the held ones are lost if the program did not wait:
if FAITHFUL                     ; all at once amid its work, they emptied a queue
        call at_wait            ; it was still filling (Ms. Pac-Man $9B24)
        ld (idle_fr), a
endif
        push bc                 ; a word, as in nl_l: int_leave writes to it
        call isr_nmi
        pop bc
        jr isr_apu
endif
        call isr_nmi
        jr isr_apu
if DEFER_DMA
isr_busy:
if HAS_POLLS                    ; no known idle points: only while the handler
else                            ; waits at one the interpreter found
if FAITHFUL
        ld a, (poll_seen)
        or a
        jr z, isr_apu
endif
endif
if FAITHFUL                     ; (FAITHFUL games, Airwolf (E), want it queued)
else
        ld a, (poll_seen)       ; the main loop waits at an idle point: drop
        or a                    ; it, a lag frame. Queued, an NMI longer than
        jr nz, isr_apu          ; a frame ran back to back and starved the
endif                           ; main loop (Wolverine)
        ld hl, nmi_pend         ; this vblank's NMI runs after it. Only one: a
        ld a, (hl)              ; program that waits for each step of a frame
        or a                    ; counter must see them all. With two per wait
        jr nz, isr_apu          ; Bartman Meets Radioactive Man ($F0E0) saw odd
        inc (hl)                ; values only, and waited for an even one
endif
isr_apu:
        call apu_frame          ; after the NMI, so it gets the most frame time
isr_exit:
        pop af
        ld hl, win_seg
        cp (hl)
        jr z, isr_same
        ld (hl), a
        out (MAP_P2), a
isr_same:
        pop iy
        pop ix
        ex af, af'
        pop af
        ex af, af'
        pop hl
        pop de
        pop bc
        pop af
        ex (sp), hl             ; restore bad_addr (see isr)
        ld (bad_addr), hl
        pop hl
        exx
        pop hl
        pop de
        pop bc
        exx
        ei
        ret

if FAITHFUL
; A = 1 if the interrupted program is in the wait loop at idle_pc. BC kept.
at_wait:
        ld a, (poll_seen)
        or a
        ret z
        ld a, (s6_ptr)          ; and not in an RTS that has pulled its address
        ld hl, idle_s           ; already (Legends of the Diamond $80C8)
        cp (hl)
        ld a, 0
        ret nz
        ld a, (poll_seen)
if INTERP
        ld l, a
        ld a, (cur_bank)
        cp INTERP_BANK
        ld a, l
        jr z, aw_int
        and 1                   ; 2: an interpreted wait it has left since
        ret                     ; (King of Kings)
aw_int: ld hl, (isr_sp)         ; IY, the interpreter's PC
        inc hl
        inc hl
        ld a, (hl)
        inc hl
        ld h, (hl)
        ld l, a
        ld de, (idle_pc)
        or a
        sbc hl, de
        ld a, h
        or a
        ld a, 0
        ret nz
        ld a, l
        cp 16
        ld a, 0
        rla
endif
        ret
endif

; The NMI (if enabled), then the next frame's scroll and scanline IRQs.
if LOW_S
low_s:  db 0                    ; vblanks before an NMI may be left out again (isr)
endif
isr_nmi:
if AXROM
        ld a, (ax_page)         ; the page the program ends its frame on: a split may
        ld hl, ax_shown         ; show both in each (Digger T. Rock), and a vblank amid
        cp (hl)                 ; its work finds either (Ironsword)
        call nz, nt_refresh_all
endif
if IRQ_WAIT
        ld a, (irq_due)
        or a
        call nz, irq_run        ; the program did not get to its wait again
endif
if FAITHFUL
        ld hl, 8 * 256          ; a new share, also while the NMI is off: the game
        ld (ij_n), hl           ; may turn it on well ahead of its wait (Days of
endif                           ; Thunder, Skate or Die 2)
        ld a, (ppu_ctrl)
        bit 7, a
        jr z, isr_nonmi
if CHR_ROM_SWITCHED
if MMC3_CHR
else
        ld hl, zone_note
        call vid_go
endif
endif
        ld a, 1
        ld (in_nmi), a
if FAITHFUL
        dec a
        ld (poll_seen), a       ; of the handler now (nmi_late)
        ld (split_on), a        ; an NMI that comes late, right after the last one,
        ld (s0_state), a        ; is not below that one's split (Slalom)
endif
if MMC1
        ld hl, (m1_sr)          ; the NMI lands anywhere, not only where the
        push hl                 ; game waits for vblank: a serial MMC1 write it
        ld hl, 0                ; interrupts (Treasure Master $FFD1) resumes
        ld (m1_sr), hl          ; after it, the NMI's own writes start clean
endif
        ld a, (s6_ptr)
        push af
if FAITHFUL
        xor a                   ; an IRQ leaves it: one that waited for the end of
        ld (tail_h), a          ; the handler runs first (Mega Man 3 prototype)
endif
        ld hl, call_nmi
        call int_run
        pop af
if FAITHFUL
else
        sub 2
        ld hl, s6_ptr
        cp (hl)
        jr nz, nmi_nodfr
; The handler left a return address under its RTI frame: it defers its body to
; the interrupted routine's RTS (Flying Warriors $F4F4, NMI during the $FC97
; bank switch). A translated RTS can't take it: run the body now, int_run's
; frame standing in for the return address it pulls. S ends where the RTS finds
; it: Baseball Simulator's body $F0DB pulls 2 of the frame's 3 bytes.
        ld hl, (s6_ptr)
        inc l
        ld e, (hl)
        inc l
        ld d, (hl)
        ; shortcut: ROM returns only (Dance Aerobics pulled $0000 and ran
        ; zero page), widen if a handler defers into WRAM code
        bit 7, d
        jr z, nmi_nodfr
        ld (s6_ptr), hl
        push hl
        inc de
        ld (nmi_dfr + 1), de
        ld hl, nmi_dfr
        call int_run
        pop hl
        ld (s6_ptr), hl
nmi_nodfr:
endif
if MMC1
        pop hl
        ld (m1_sr), hl          ; with m1_cnt
endif
nmi_done:
        ld hl, ppu_status       ; vblank still set after the NMI, as when the
        set 7, (hl)             ; main loop's $2002 read wins the NES race
        xor a                   ; (All-Pro Basketball $C515: LDA $2002 / BPL,
        ld (in_nmi), a          ; NMI on, its handler reading $2002 too)
isr_nonmi:
if DMC_IRQ
        call dmc_run
endif
        ld a, (split_on)
        or a
        call z, pal_flush
if MMC3 + MMC1
        ld a, (mir_v)           ; the mapper changed the mirroring: the map as the
        ld hl, mir_m            ; handler left it. A line IRQ may change it again
        cp (hl)                 ; for a status bar (Top Gun - The Second Mission)
        jr z, in_mir
        ld (hl), a
        call nt_refresh_all
in_mir:
endif
if MMC3
else
        ld hl, s0_hold
        ld a, (hl)
        or a
        jr z, in_app
        dec (hl)
        ret
in_app:
endif
if DMC_IRQ
        call dmc_apply
else
        call ppu_apply
endif
if CHR_ROM_SWITCHED
        ld hl, zone_first
        call vid_go
endif
if IRQ_WAIT
        ld a, (idle_fr)         ; a program that waits looks first: twice, it may
        add a, a                ; be past the read already
        ld (irq_due), a
        ret nz
irq_run:
        xor a
        ld (irq_due), a
endif
if MMC3
        ld a, 1                 ; the scanline IRQs of the coming frame
        ld (in_nmi), a
        ld a, (ppu_mask)
        ld (mask_top), a
        xor a
        ld (irq_rdy), a
        call irq_frame
        ld a, 1
        ld (irq_rdy), a
        ld a, (ppu_mask)
        ld (mask_irq), a
        ld hl, ppu_status       ; the main program sees the flag before those IRQs,
        set 7, (hl)             ; which may read $2002 (Low G Man $D56F)
        xor a
        ld (in_nmi), a
endif
if CHR_ROM_SWITCHED
zone_fin:
        ld a, 1                 ; tiles and map for that frame: like a handler,
        ld (in_nmi), a          ; the line and vblank interrupts go on
        ei
        ld hl, zone_finish
        call vid_go
        di
        xor a
        ld (in_nmi), a
endif
        ret

; Run a 6502 interrupt handler as an interrupt of the code the vblank isr
; interrupted: HL = its call stub (call_nmi / call_irq). Its frame (PC
; unknown, P) goes on the 6502 stack, where RTI pulls it again, and I is
; set; the handler sees the interrupted A/X/Y and flags, and runs with
; interrupts enabled.
int_run:
        ld (ir_call + 1), hl
if FAITHFUL
        ld hl, (s6_ptr)         ; the 2 bytes an RTS just freed: the interrupt
        ld e, (hl)              ; can land between a translated RTS and js_far,
        dec l                   ; which rereads them, and the frame below
        ld d, (hl)              ; overwrites them (Pictionary: IY $0001)
        push de
endif
        ld hl, (s6_ptr)
if FAITHFUL
        ld de, (ctx_n)          ; the interrupted PC: a handle (ctx_save), or the
        ld a, (idle_fr)         ; real one if the program waits for this NMI:
        or a                    ; some handlers look for the wait loop there
        jr z, ir_pc             ; (Dragon Warrior $FE6D)
        ld de, (idle_pc)
ir_pc:  ld (hl), d
        dec l
        ld (hl), e
else
        ld (hl), 0
        dec l
        ld (hl), 0
endif
        dec l
        ld a, (p_id)
        push af
        or $20
        ld (hl), a
        dec l
        ld (s6_ptr), hl
        pop af
        push af
        or 4
        ld (p_id), a
        ld hl, (ir_sp)          ; rti_go restores these (see there)
        push hl
        ld a, (ir_s6)
        push af
        ld a, (s6_ptr)          ; the interrupt frame is just above this
        ld (ir_s6), a
if FAITHFUL
        ld (rs_sub + 1), a
        ld a, $40
        ld (rs_cp + 1), a
        xor a
        ld (tx_sv + 1), a
endif
        ld hl, (bstk)
        push hl
        ld a, (cur_bank)
        push af
        ld hl, (isr_sp)         ; reload DE, C, AF saved on isr entry
        ld de, 10
        add hl, de
        ld e, (hl)
        inc hl
        ld d, (hl)
        inc hl
        ld c, (hl)
        ld b, 0                 ; B = 0 invariant for translated code
        inc hl
        inc hl
        ld a, (hl)
        inc hl
        ld h, (hl)
        ld l, a
        push hl
        pop af
        ld hl, (wr_val)         ; the interrupted code may be mid-write
        push hl
if MMC3
        ; and between its $8000 and $8001 writes: handlers that switch banks
        ; without restoring $8000 rely on the NES main loop being idle when
        ; they run, which a slower main loop isn't
        ld hl, (mm_sel)
        push hl
if INTERP
        ld hl, (mm_regs + 6)    ; R6 and R7, for ir_back
        push hl
endif
endif
if MMC1
        ld hl, (m1_sr)          ; the interrupted code may be mid-way through a
        push hl                 ; 5-write MMC1 register load; the handler starts
        ld hl, 0                ; clean (a vblank NMI lands elsewhere on the
        ld (m1_sr), hl          ; NES; Flying Warriors $FC5x) and the load goes on
endif
        ld (ir_sp), sp
        ei
ir_call:
        call 0
ir_ret: di
if MMC1
        pop hl
        ld (m1_sr), hl
endif
if MMC3
if INTERP
        pop bc
endif
        pop hl
        ld a, (mm_sel)          ; the register number only: the two mode bits stay
        xor l                   ; as the handler left them (James Bond Jr)
        and $C0
        xor l
        ld (mm_sel), a
endif
        pop hl
        ld (wr_val), hl
        pop af
        call set_bank
if MMC3
if INTERP
if FAITHFUL
else
        ld a, (cur_bank)        ; its bank is mapped: see ir_back in interp.asm
        cp INTERP_BANK
        call z, ir_back
endif
endif
endif
        pop hl
        ld (bstk), hl
        pop af
        ld (ir_s6), a
        pop hl
        ld (ir_sp), hl
if FAITHFUL
        ld (rs_sub + 1), a
        ld a, h
        or l
        jr nz, $+5              ; an outer handler goes on
        ld (rs_cp + 1), a
endif
        pop af
        ld (p_id), a
if FAITHFUL
        pop de
        ld hl, (s6_ptr)
        ld (hl), e
        dec l
        ld (hl), d
endif
        ret
if FAITHFUL
ctx_exit:                       ; int_run returns here in a context ctx_pc brought back
if MMC1
        pop hl                  ; isr_nmi's saved S
        pop hl
        ld (m1_sr), hl          ; its unfinished serial write
endif
        ld sp, (isr_sp)
        jp isr_exit
ctx_n:  db INT_PCL, INT_PC      ; handle of the next context to save
tail_h: db 0                    ; handle (low byte) of the code the last handler left (rti_pc)
tail_ok: db 0                   ; not 0: a jump to it has come before any other interrupt
                                ; shortcut: for good; per target PC if a game also sends
                                ; its program elsewhere for good and never polls there
hold_n: db 255                  ; vblanks an interpreted main program can still hold (isr)
endif
if FAITHFUL
else
nmi_dfr:
        ld hl, 0                ; the deferred NMI body (isr_nmi)
        jr dyn_call
endif
pass_n: db 0                    ; idle points passed with idle_age run out
isr_sp: dw 0                    ; SP in the vblank isr after its pushes
ir_sp:  dw 0                    ; SP at ir_call (rti_go returns through it)
ir_s6:  db 0                    ; s6_ptr below the running handler's interrupt frame
rr_n:   db 0                    ; rs_resume: Z80 frames left to test
rr_cb:  db 0                    ; rs_resume: bank and bank stack to restore
rr_bs:  dw 0                    ; when no frame matches


; Split-screen line interrupt: switch to the below-split scroll.
isr_line:
        call hr_sync
if MMC3
        ld a, (irq_nact)
        or a
        jp nz, il_irq
endif
        ld a, 17
        out (V_REGS), a
        ld hl, bot_regs
        ld a, (hl)
        out (V_REGD), a
        inc hl
        ld a, (hl)
        out (V_REGD), a
        inc hl
        ld a, (hl)
        out (V_REGD), a
        inc hl
        ld a, (hl)
        out (V_REGD), a
if MMC3
        ret
else
        ld a, (mask_irq)        ; sprites off below the split
        and $18
        cp $08
        jr nz, il_pal
        ld a, 8
        out (V_REGS), a
        ld a, $C2
        out (V_REGD), a
il_pal: ld a, (pal_spl)
        or a
        ret z
        ld a, (bg_masked)
        or a
        ret nz
        ld hl, pal_bot
        ld b, 48
        jp pal_load
endif

; The line interrupt is taken a varying time after it comes (interrupts
; held off), often in the visible part of the line: a scroll written there
; tears that line. Wait for the horizontal retrace (now, if already in it).
hr_sync:
        in a, (V_STAT)
        and $20
        jr z, hr_sync
        ret
