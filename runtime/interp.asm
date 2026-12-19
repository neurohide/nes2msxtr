; 6502 interpreter: the last code bank (INTERP_BANK). dyn_find sends a jump or
; call to an address with no translated code here (a miss) instead of
; stopping: the original bytes are run one instruction at a time, until the
; flow reaches translated code again. Slow, but correct where the tracer
; found no entry. tools/nes2msxtr.py puts the preamble ($0000-$00FF), the
; opcode table at $0200 and the instruction stubs at the marked line.
;
; Registers as in translated code: A, carry, D = last N/Z result, C = X,
; E = Y, B = 0, (vflag), (p_id), s6_ptr. IY = the 6502 PC. HL is scratch
; (mem_rd / mem_wr_v take the address in it); the shadow set is scratch too.

; Entered through far_jump / far_call; bad_addr = the address that missed.
interp_entry:
        ld iy, (bad_addr)
if JIT
        jp jit_enter
endif

; Next instruction.
il:     push iy
        pop hl
        inc iy
        call mem_rd             ; L = opcode
        push af
        ld h, 0
        add hl, hl
        inc h                   ; the table is at $0200
        inc h
        ld a, (hl)
        inc hl
        ld h, (hl)
        ld l, a
        pop af
        jp (hl)

; PC (IY) changed by a jump or a taken branch: translated code starts there?
ij:     push iy
        pop hl
        di
        ex af, af'
        call dyn_find           ; A = bank, HL = Z80 address
        cp INTERP_BANK
        jr z, ij_stay
        jp far_jump
ij_stay: ex af, af'
        ei
if JIT
        jp jit_enter
else
        jp il
endif

        defs $0200 - $, $ff     ; the opcode table is at $0200

;@TABLE@

; ---------------------------------------------------------------------------
; Addressing modes -> HL = effective address. AF (carry) is preserved.

; L = next byte of the program
fetch:  push iy
        pop hl
        inc iy
        jp mem_rd

am_imm:  push iy
        pop hl
        inc iy
        ret
am_zp:   call fetch
        ld h, 0
        ret
am_zpx:  call fetch
        push af
        ld a, l
        add a, c
        ld l, a
        ld h, 0
        pop af
        ret
am_zpy:  call fetch
        push af
        ld a, l
        add a, e
        ld l, a
        ld h, 0
        pop af
        ret
am_abs:  push iy
        pop hl
        inc iy
        inc iy
        jr rdw
am_abx:  call am_abs
        push af
        ld b, 0
        add hl, bc
        pop af
        ret
am_aby:  call am_abs
        push af
        push de
        ld d, 0
        add hl, de
        pop de
        pop af
        ret
am_izx:  call fetch
        push af
        ld a, l
        add a, c
        ld l, a
        pop af
        ld h, 0
        jr rdwz
am_izy:  call fetch
        ld h, 0
        call rdwz
        push af
        push de
        ld d, 0
        add hl, de
        pop de
        pop af
        ret

; HL = address -> HL = the word there
rdw:    push af
        push hl
        call mem_rd
        ld a, l
        pop hl
        inc hl
        call mem_rd
        ld h, l
        ld l, a
        pop af
        ret
; ... in page 0 (the pointer wraps in it, like JMP ($xxFF))
rdwz:   push af
        push hl
        call mem_rd
        ld a, l
        pop hl
        inc l
        call mem_rd
        ld h, l
        ld l, a
        pop af
        ret

; ---------------------------------------------------------------------------
; Reads: HL = address.
x_lda:  call mem_rd
        ld a, l
        ld d, a
        jp il
x_ldx:  call mem_rd
        ld c, l
        ld d, l
        jp il
x_ldy:  call mem_rd
        ld e, l
        ld d, l
        jp il
x_and:  call mem_rd
        push af
        and l
        ld d, a
        pop af
        ld a, d
        jp il
x_ora:  call mem_rd
        push af
        or l
        ld d, a
        pop af
        ld a, d
        jp il
x_eor:  call mem_rd
        push af
        xor l
        ld d, a
        pop af
        ld a, d
        jp il
x_adc:  call mem_rd
        adc a, l
        jr adc_v
x_sbc:  call mem_rd
        ccf
        sbc a, l
        ccf
; V from the Z80 overflow flag; the carry goes on unchanged
adc_v:  ld d, a
        push af
        ld a, 0
        jp po, adc_nv
        ld a, $40
adc_nv: ld (vflag), a
        pop af
        jp il
x_cmp:  call mem_rd
        ld d, a
        sub l
        jr cmp_e
x_cpx:  call mem_rd
        ld d, a
        ld a, c
        sub l
        jr cmp_e
x_cpy:  call mem_rd
        ld d, a
        ld a, e
        sub l
cmp_e:  ccf
        ld l, a
        ld a, d
        ld d, l
        jp il
; Z from A & operand, V and N from the operand (N is lost if the AND is 0)
x_bit:  call mem_rd
        push af
        and l
        ld d, a
        jr z, bit_z
        ld a, l
        and $80
        or d
        ld d, a
bit_z:  ld a, l
        and $40
        ld (vflag), a
        pop af
        jp il

; Writes: HL = address.
x_sta:  ld (wr_val), a
        call mem_wr_v
        jp il
x_stx:  push af
        ld a, c
        ld (wr_val), a
        pop af
        call mem_wr_v
        jp il
x_sty:  push af
        ld a, e
        ld (wr_val), a
        pop af
        call mem_wr_v
        jp il

; Read-modify-write: HL = address.
x_asl:  push hl
        call mem_rd
        sla l
        jr rmw_w
x_lsr:  push hl
        call mem_rd
        srl l
        jr rmw_w
x_rol:  push hl
        call mem_rd
        rl l
        jr rmw_w
x_ror:  push hl
        call mem_rd
        rr l
        jr rmw_w
x_inc:  push hl
        call mem_rd
        inc l
        jr rmw_w
x_dec:  push hl
        call mem_rd
        dec l
rmw_w:  ld d, l
        push af
        ld a, l
        ld (wr_val), a
        pop af
        pop hl
        call mem_wr_v
        jp il

; Accumulator forms
x_asl_a: sla a
        ld d, a
        jp il
x_lsr_a: srl a
        ld d, a
        jp il
x_rol_a: rla
        ld d, a
        jp il
x_ror_a: rra
        ld d, a
        jp il

; Operand skipped, nothing read (the unofficial NOPs)
x_nop_m: jp il

; ---------------------------------------------------------------------------
; Implied
x_nop:  jp il
x_inx:  inc c
        ld d, c
        jp il
x_dex:  dec c
        ld d, c
        jp il
x_iny:  inc e
        ld d, e
        jp il
x_dey:  dec e
        ld d, e
        jp il
x_tax:  ld c, a
        ld d, a
        jp il
x_tay:  ld e, a
        ld d, a
        jp il
x_txa:  ld a, c
        ld d, a
        jp il
x_tya:  ld a, e
        ld d, a
        jp il
x_tsx:  ld hl, (s6_ptr)
        ld c, l
        ld d, c
        jp il
x_txs:  ld hl, s6_ptr
        ld (hl), c
        jp il
x_clc:  scf
        ccf
        jp il
x_sec:  scf
        jp il
x_clv:  ld hl, vflag
        ld (hl), 0
        jp il
x_cli:  ld hl, p_id
        res 2, (hl)
        jp il
x_sei:  ld hl, p_id
        set 2, (hl)
        jp il
x_cld:  ld hl, p_id
        res 3, (hl)
        jp il
x_sed:  ld hl, p_id
        set 3, (hl)
        jp il
x_pha:  ld hl, (s6_ptr)         ; move S first: an NMI in between pushes
        dec l                   ; below the byte, not over it
        ld (s6_ptr), hl
        inc l
        ld (hl), a
        jp il
x_pla:  ld hl, (s6_ptr)
        inc l
        ld a, (hl)
        ld (s6_ptr), hl
        ld d, a
        jp il
x_php:  call php_rt
        jp il
x_plp:  call plp_rt
        jp il

; Branches: the offset follows
x_bne:  inc d
        dec d
        jr nz, br_do
        jr br_no
x_beq:  inc d
        dec d
        jr z, br_do
        jr br_no
x_bmi:  inc d
        dec d
        jp m, br_do
        jr br_no
x_bpl:  inc d
        dec d
        jp p, br_do
        jr br_no
x_bcc:  jr nc, br_do
        jr br_no
x_bcs:  jr c, br_do
        jr br_no
x_bvc:  ld hl, vflag
        bit 6, (hl)
        jr z, br_do
        jr br_no
x_bvs:  ld hl, vflag
        bit 6, (hl)
        jr nz, br_do
br_no:  inc iy
        jp il
br_do:  call fetch              ; L = offset
        push af
        ld a, l
        exx
        ld e, a
        ld d, 0
        bit 7, e
        jr z, br_pos
        dec d
br_pos: push iy
        pop hl
        add hl, de
        push hl
        pop iy
        exx
        pop af
        jp ij

; ---------------------------------------------------------------------------
; Jumps
x_jmp:  call am_abs
        push hl
        pop iy
        jp ij
x_jmpi: call am_abs              ; HL = the pointer; the 6502 wraps its low byte
        call rdwz
interp_indirect:
        push hl
        pop iy
        jp ij
x_jsr:  call am_abs              ; HL = target, IY = after the operand
if FAITHFUL
        push af
        exx
        push iy
        pop de
        dec de
        ld hl, (s6_ptr)         ; S first, as x_pha (Rescue: an NMI here
        dec l                   ; overwrote the return, RTS went to $0001)
        dec l
        ld (s6_ptr), hl
        inc l
        ld (hl), e
        inc l
        ld (hl), d
        exx
        pop af
else
        push af
        call eng_is             ; Z: a dispatcher, which reads its return address
        jr z, js_eng
        pop af
endif
        di
        ex af, af'
        call dyn_find
        cp INTERP_BANK
        jr z, js_int
        push iy                 ; the translated callee may jump back into the
        call far_call           ; interpreter (interp_entry reloads IY), whose
js_far: pop iy                  ; RTS returns here (xret restores this bank)
        jp il
if FAITHFUL
else
; JSR to a dispatcher (or an inline-table routine), as translated code does it:
; eng_mark when the caller pushed the case's return address (PHA/PHA), the
; 6502 return address pushed for the dispatcher to read, and a jump: the
; case's RTS returns through the pushed bytes. HL = target, AF on the stack.
js_eng: push hl
        exx
        pop bc                  ; BC' = target
        push iy
        pop de
        dec de                  ; DE' = the return address - 1, as JSR pushes it
        exx
        push iy
        pop hl
        dec hl
        dec hl
        dec hl                  ; HL = this JSR
        call eng_site
        jr nz, js_e1
        pop af                  ; eng_mark notes the Z80 SP the case runs at
        call eng_mark
        push af
js_e1:  exx
        ld hl, (s6_ptr)         ; push after eng_mark, as translated code
        dec l
        dec l
        ld (s6_ptr), hl
        inc l
        ld (hl), e
        inc l
        ld (hl), d
        push bc
        exx
        pop hl                  ; target
        pop af
        jp dyn_jump

; HL = NES address: Z when it is in eng_tab / site_tab (count, then words).
; Keeps BC, DE, HL; A is lost.
eng_is: push de
        ld de, eng_tab
        jr il_has
eng_site:
        push de
        ld de, site_tab
il_has: push bc
        ld a, (de)
        ld c, a
        inc de
        ld a, (de)
        ld b, a
        inc de
ih_l:   ld a, b
        or c
        jr z, ih_no
        ld a, (de)
        inc de
        cp l
        jr nz, ih_n
        ld a, (de)
        cp h
        jr z, ih_out
ih_n:   inc de
        dec bc
        jr ih_l
ih_no:  inc a                   ; A = 1: NZ
ih_out: pop bc
        pop de
        ret
endif
js_int: ex af, af'
        ei
        push iy                 ; interpreted routine: nested, its RTS returns
        ld iy, (bad_addr)
if JIT
        call jit_enter
else
        call il
endif
js_ret: pop iy
        jp il
x_rts:
if FAITHFUL
        ex af, af'
        pop hl                  ; distinguish an interpreted JSR from a jump
        push hl
        ld a, h
        cp js_ret >> 8
        jr nz, xr_faith_dyn
        ld a, l
        cp js_ret & $FF
        jr nz, xr_faith_dyn
        push de
        ld hl, (s6_ptr)
        inc l
        ld e, (hl)
        inc l
        ld d, (hl)
        ld (s6_ptr), hl
        inc de                  ; the callee may have changed the NES return PC
        ld hl, 4
        add hl, sp
        ld (hl), e              ; replace the IY restored by js_ret
        inc hl
        ld (hl), d
        pop de
        ex af, af'
        ret
xr_faith_dyn:
        ex af, af'
        jp rts_sw                ; no js_ret frame: a translated JSR's Z80 frame, or the 6502 stack
else
        pop hl                  ; the RTS of a nested interpreted JSR: back to js_ret
        push hl
        push af
        ld a, h
        cp js_ret >> 8
        jr nz, xr_eng
        ld a, l
        cp js_ret & $FF
        jr nz, xr_eng
        pop af
        ret
; Otherwise the code was reached by a jump (e.g. a dispatcher case that jumps
; into untranslated code: Castlevania $F546 JMP $80E3) or called from
; translated code: rts_eng pops the pair a dispatcher call pushed, if any.
xr_eng: pop af
        jp rts_eng
endif

x_brk:  push iy
        pop hl
        inc hl
        jp brk_go
x_rti:  jp rti_rt

; Stable NMOS compound instructions. Keep the modified byte in D
; through the write, avoiding a second read of a mapped register.
x_slo:  push hl
        call mem_rd
        sla l
        jr compound_or
x_rla:  push hl
        call mem_rd
        rl l
        call compound_write
        push af
        and d
        jr compound_nz
x_sre:  push hl
        call mem_rd
        srl l
        call compound_write
        push af
        xor d
        jr compound_nz
compound_or:
        call compound_write
        push af
        or d
compound_nz:
        ld d, a
        pop af
        ld a, d
        jp il
x_rra:  push hl
        call mem_rd
        rr l
        call compound_write
        adc a, d
        jp adc_v
x_isc:  push hl
        call mem_rd
        inc l
        call compound_write
        ccf
        sbc a, d
        ccf
        jp adc_v
x_dcp:  push hl
        call mem_rd
        dec l
        call compound_write
        ld l, d
        ld d, a
        sub l
        jp cmp_e
compound_write:
        ld d, l
        push af
        ld a, l
        ld (wr_val), a
        pop af
        pop hl                  ; return PC
        ex (sp), hl             ; restore effective address
        jp mem_wr_v
x_lax:  call mem_rd
        ld a, l
        ld c, l
        ld d, l
        jp il
x_sax:  push af
        and c
        ld (wr_val), a
        pop af
        call mem_wr_v
        jp il
x_anc:  call mem_rd
        and l
        ld d, a
        rlca                    ; carry = sign of the result
        ld a, d
        jp il
x_alr:  call mem_rd
        and l
        srl a
        ld d, a
        jp il
x_axs:  call mem_rd
        ld d, a
        and c
        sub l
        ccf
        ld c, a
        ld a, d
        ld d, c
        jp il
x_arr:  call mem_rd
        push af
        and l
        ld d, a
        pop af
        rr d                    ; NES has no decimal adjustment
        ld a, d
        add a, a
        xor d
        and $40                 ; V = result bit 6 XOR bit 5
        ld (vflag), a
        ld a, d
        rlca
        rlca                    ; carry = result bit 6
        ld a, d
        jp il
x_las:  call mem_rd
        push hl
        ld hl, (s6_ptr)
        ld a, l
        pop hl
        push af
        and l
        ld d, a
        ld c, a
        ld (s6_ptr), a
        pop af
        ld a, d
        jp il

; Unstable immediate opcodes. Use the $EE model from the NES 6502
; single-step tests. Preserve carry and update only N/Z.
x_xaa:  call mem_rd
        push af
        or $ee
        and c
        and l
        jr x_unstable_nz
x_lxa:  call mem_rd
        push af
        or $ee
        and l
        ld c, a
x_unstable_nz:
        ld d, a
        pop af
        ld a, d
        jp il

; Masked stores. HL already includes the index. If the low byte is
; smaller than the index, H already equals the base high byte plus one
; and the masked value replaces the high byte of the write address.
x_tas:  push af
        and c
        ld (s6_ptr), a          ; S = A & X before applying the address mask
        jr x_mask_y
x_ahx:  push af
        and c
        jr x_mask_y
x_shx:  push af
        ld a, c
x_mask_y:
        ld b, a
        ld a, l
        cp e
        jr x_mask_store
x_shy:  push af
        ld b, e
        ld a, l
        cp c
x_mask_store:
        ld a, h
        jr c, x_mask_cross
        inc a
        and b
        jr x_mask_write
x_mask_cross:
        and b
        ld h, a
x_mask_write:
        ld b, 0
        ld (wr_val), a
        pop af
        call mem_wr_v
        jp il

; Jam opcode. bad_addr = the opcode's address.
x_bad:  push iy
        pop hl
        dec hl
        ld (bad_addr), hl
        jp crash
