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
; D holds N and Z together: A & M = 0 with M bit 7 set cannot be both. As
; the translator (bit_needs), a BPL / BMI next reads N, from the operand
; (Wolverine NMI $F9BD BIT $0484 / BMI with A = $07 skipped the palette).
; shortcut: only the next opcode is looked at; a BEQ before the BMI still gets Z.
x_bit:  call mem_rd
        push af
        ld a, l
        and $40
        ld (vflag), a
        pop af
        push af
        and l
        ld d, a
        jr z, bit_z
        ld a, l
        and $80
        or d
        ld d, a
bit_x:  pop af
        jp il
bit_z:  bit 7, l                ; Z and N both set: keep the one the next op reads
        jr z, bit_x
        push hl
        push iy
        pop hl
        call mem_rd             ; L = the next opcode
        ld a, l
        pop hl
        and $DF
        cp $10                  ; BPL / BMI
        jr nz, bit_x
        ld d, $80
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
if FAITHFUL
else
        ld (pha_pc), iy         ; x_rts: an RTS right after it is a dispatch
endif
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
if FAITHFUL
; PLA / PLA ... JMP (p) to the return address + 1 is the routine's RTS (Trolls
; $EBBF, a data stack on the 6502 one): drop the js_int frame, else it leaks.
        ex af, af'
        push de
        ex de, hl               ; DE = target
        ld hl, 2
        add hl, sp              ; the frame above the saved DE
        ld a, (hl)
        cp js_ret & $FF
        jr nz, xj_no
        inc hl
        ld a, (hl)
        cp js_ret >> 8
        jr nz, xj_no
        inc hl
        ld a, (hl)              ; the IY js_int saved: the return address + 1
        cp e
        jr nz, xj_no
        inc hl
        ld a, (hl)
        cp d
        jr nz, xj_no
        pop hl
        pop af                  ; js_ret
        pop af                  ; IY
        push hl
xj_no:  ex de, hl
        pop de
        ex af, af'
endif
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
        call inl_is             ; Z: an untraced routine that pulls it
        jr z, js_inl
        pop af
endif
        di
        ex af, af'
        call dyn_find
        cp INTERP_BANK
        jp z, js_int
        push iy                 ; the translated callee may jump back into the
        call far_call           ; interpreter (interp_entry reloads IY), whose
js_far: pop iy                  ; RTS returns here (xret restores this bank)
if FAITHFUL
js_pc:  push hl                 ; the PC that RTS pulled + 1: the callee may have
        push de                 ; changed it (World Games: JSR $FF31 skips 3
        ld hl, (s6_ptr)         ; inline argument bytes). Flags kept.
        ld d, (hl)
        dec l
        ld e, (hl)
        inc de
        push de
        pop iy
        pop de
        pop hl
endif
        jp il
if FAITHFUL
else
; JSR to a dispatcher (or an inline-table routine), as translated code does it:
; eng_mark when the caller pushed the case's return address (PHA/PHA), the
; 6502 return address pushed for the dispatcher to read, and a jump: the
; case's RTS returns through the pushed bytes. HL = target, AF on the stack.
; js_inl: an inline-argument routine found by inl_is. C: it pushes the
; adjusted return back and leaves by RTS (Wolverine $F63E); a js_nes frame
; under it sends that RTS (a plain RET: no js_ret on top) to the NES stack.
; NC: it leaves by JMP (p) ($F5E8), no Z80 frame, as js_eng.
js_inl: jr nc, js_eng
        pop af
        push hl
        ld hl, js_nes
        ex (sp), hl
        push af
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

; HL = JSR target: Z when it is ROM code that starts like an inline-argument
; routine the tracer never saw (MMC3 PRG mode 1 code is untraced): up to 4
; short register / zero-page ops, then PLA / STA p / PLA / STA p+-1
; (Wolverine $F5E8: LDA #0 / STA $08 / PLA / STA $0A / PLA / STA $0B, then
; JMP ($000A)). It consumes its return address: JSR it as js_eng does.
; Keeps BC, DE, HL; A is lost.
inl_is: push bc
        push de
        push hl
        ld a, h
        cp $80
        jp c, ii_no             ; RAM code can change
        call ii_rd
        cp $4C                  ; JMP abs: a jump table entry (Wolverine $A045)
        jr nz, ii_nj
        call ii_rd
        ld c, a
        call ii_rd
        ld h, a
        ld l, c
        cp $80
        jr c, ii_no
        jr ii_go
ii_nj:  dec hl
ii_go:  ld b, 5
ii_op:  call ii_rd
        cp $68                  ; PLA
        jr z, ii_pla
        ld de, ii_one
        call ii_in
        jr z, ii_nx
        ld a, c                 ; ii_in lost it
        ld de, ii_two
        call ii_in
        jr nz, ii_no
        inc hl                  ; the operand
ii_nx:  djnz ii_op
        jr ii_no
ii_pla: call ii_rd
        cp $85                  ; STA zp
        jr nz, ii_no
        call ii_rd
        ld c, a
        ld b, 4                 ; Wolverine $F63E: PLA / STA $0A / CLC / ADC #4 / TAY / PLA
ii_mid: call ii_rd
        cp $68
        jr z, ii_p2
        cp $18                  ; CLC
        jr z, ii_m1
        cp $A8                  ; TAY
        jr z, ii_m1
        cp $AA                  ; TAX
        jr z, ii_m1
        cp $69                  ; ADC #
        jr nz, ii_no
        inc hl
ii_m1:  djnz ii_mid
        jr ii_no
ii_p2:  call ii_rd
        cp $85
        jr nz, ii_no
        call ii_rd
        sub c
        inc a
        and $FD                 ; the two zero-page bytes are adjacent
        jr nz, ii_no
        ld b, 3                 ; a PHA next (after ADC #): C, it pushes the return back
ii_ph:  call ii_rd
        cp $48
        jr z, ii_rp
        cp $69
        jr nz, ii_jp
        inc hl
        djnz ii_ph
ii_jp:  xor a                   ; Z, NC
        jr ii_out
ii_rp:  xor a
        scf                     ; Z, C
        jr ii_out
ii_no:  ld a, 1
        or a
ii_out: pop hl
        pop de
        pop bc
        ret
js_nes: jp rts_jump              ; RTS of a js_inl routine, 6502 AF live

; HL = NES ROM address -> A = byte, HL + 1
ii_rd:  push hl
        call rom_rd
        ld a, l
        pop hl
        inc hl
        ret
; A = opcode in the zero-terminated list at DE: Z. C = the opcode.
ii_in:  ld c, a
ii_l:   ld a, (de)
        inc de
        or a
        jr z, ii_nf
        cp c
        ret z
        jr ii_l
ii_nf:  inc a                   ; NZ
        ret
ii_one: db $AA, $A8, $8A, $98, $18, $38, $EA, 0     ; TAX TAY TXA TYA CLC SEC NOP
ii_two: db $A9, $A2, $A0, $A5, $85, $86, $84, 0     ; LDA/LDX/LDY #, LDA zp, STA/STX/STY zp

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
js_ret:
if FAITHFUL
        inc sp                  ; a translated RET can land on a frame whose JSR
        inc sp                  ; callee pulled its return (JSR $CA46): resume at
        jp js_pc                ; the word the 6502 stack holds, not the saved IY
else
        pop iy
        jp il
endif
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
; PHA / RTS: the routine pushed its own target (Wolverine $814F, sound driver
; PHA/PHA/RTS jump table); the Z80 frame stays for the case's own RTS.
; shortcut: an NMI between the PHA and the RTS that runs an interpreted PHA hides it; track the last op if that shows up.
        push af
        push iy
        pop hl
        dec hl                  ; this RTS
        ld a, (pha_pc)
        cp l
        jr nz, xr_win
        ld a, (pha_pc + 1)
        cp h
        jr z, xr_hit
xr_win: ld a, h                 ; RAM code (Barbie $0252) pushes its target, runs
        cp 8                    ; a few instructions, then RTS: a PHA less than
        jr nc, xr_jsr           ; $40 bytes back counts too
        push de                 ; DE is live
        ld de, (pha_pc)
        ld a, d
        or e
        jr z, xr_no
        or a
        sbc hl, de
        jr c, xr_no
        ld a, h
        or a
        jr nz, xr_no
        ld a, l
        cp $40
        jr nc, xr_no
        pop de
        jr xr_hit
xr_no:  pop de
        jr xr_jsr
xr_hit: ld hl, 0
        ld (pha_pc), hl
        pop af
        jp rts_jump
xr_jsr: pop af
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
pha_pc: dw 0                    ; NES PC after the last interpreted PHA (bank is RAM)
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
