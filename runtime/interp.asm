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
; $0000 is the PC int_run fakes in the RTI frame: a handler that jumps to the
; interrupted PC (Ghoul School $C2C3: TSX / LDA $0105,X ... JMP ($0023), NMI
; during the $C14E MMC1 write) returns at once; the interrupted code resumes
; after RTI. Carry is kept, Z is not 6502 state.
if FAITHFUL
        ex af, af'
        ld hl, (bad_addr)
        ld a, h
        cp INT_PC
        jr nz, ie_pc
        ld a, l
        and $F8
        cp INT_PCL
        jp z, ctx_pc
ie_pc:
        ex af, af'
else
        ld hl, (bad_addr)
        inc h
        dec h
        jr nz, ie_pc
        inc l
        dec l
        jp z, rts_sw
ie_pc:
endif
ie_go:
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
; In the main program an interpreted loop that comes back to the same place with
; the same A, X, Y waits for the NMI: an idle point, like those the translator
; marks. And interpreted work is slower than the NES's: an NMI held back
; meanwhile (isr) runs after 2048 jumps, what a NES frame holds of the shortest
; loops (Flight of the Intruder $CAB7: LDA (zp),Y / STA $2007 / INY / BNE, 1024
; rounds with a bank in that the NMI handler doesn't expect).
ij:
if FAITHFUL
        push af
        ld a, (in_nmi)          ; a handler runs to its end, or waits for a
        or a                    ; nested NMI (Fantasy Zone $C6AD)
        jr z, ij_w
        ld a, (nmi_pend)
        or a
        jp z, ij_go
ij_w:
        push iy
        pop hl
        ld a, (ij_a)            ; the jump noted last
        cp l
        jr nz, ij_new
        ld a, (ij_a + 1)
        cp h
        jr nz, ij_new
        ld a, (ij_a + 2)
        cp c
        jr nz, ij_new
        ld a, (ij_a + 3)
        cp e
        jr nz, ij_new
        pop af
        push af
        ld hl, ij_a + 4
        cp (hl)
        jr nz, ij_new
        inc hl
        inc (hl)                ; third time in a row: not two calls of a routine
        ld a, (in_nmi)          ; with the same registers (a multiply, Castle of
        or a                    ; Dragon $F5C7). In a handler 64 times: not a loop
        ld a, (hl)              ; that reads the joypad (Mickey's Safari $E445)
        jr z, ij_3
        sub 61
        jr c, ij_go
ij_3:   cp 3
        jr c, ij_go
        pop af
        push iy
        pop hl
        call idle_hnd
        push af
        ld a, (poll_seen)       ; still waiting: 2, see at_wait. Not if the held
        add a, a                ; NMI ran just now (Xexyz, Days of Thunder)
        ld (poll_seen), a
        pop af
        jr ij_run
ij_new: ld hl, ij_n
        dec (hl)
        jr z, ij_256
        ld a, (hl)
        and 15
        jr nz, ij_go
        ld (poll_seen), a       ; note this one: loops of up to 5 jumps
        ld (ij_a + 5), a
        ld (ij_a), iy
        ld a, c
        ld (ij_a + 2), a
        ld a, e
        ld (ij_a + 3), a
        pop af
        push af
        ld (ij_a + 4), a
        jr ij_go
ij_256: inc hl
        ld a, (hl)
        or a
        jr z, ij_go
        dec (hl)
        jr nz, ij_go
        ld a, (nmi_pend)
        or a
        jr z, ij_go
        pop af
        call ij_nmi
        jr ij_run
ij_nmi: di
        push af
        ld (idle_pc), iy        ; between two instructions: a real PC too
        jp nmi_late
ij_go:  pop af
ij_run:
endif
        push iy
        pop hl
        di
        ex af, af'
if FAITHFUL
        ld a, h
        cp INT_PC
        jr nz, ij_pc
        ld a, l
        and $F8
        cp INT_PCL
        jp z, ctx_pc
ij_pc:
endif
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
; mem_rd for LDA and BIT. $2002 read by an instruction that a branch right after
; its test goes back to: a wait for sprite 0, as the translator knows them
; (io_rd). IY = after the instruction.
; shortcut: a loop of the read, its test and the branch only, no timeout count.
poll_rd:
        push af
        ld a, h
        cp $20
        jr nz, pr_no
        ld a, l
        cp 2
        jr z, pr_go
pr_no:  pop af
        jp mem_rd
pr_go:  pop af
        push af
        push bc
        ld c, a
        ld b, 0                 ; bytes of the test before the branch
        xor a
        call pr_b
        cp $29                  ; AND #$40 / #$C0
        jr z, pr_and
        cp $0A                  ; ASL
        jr z, pr_asl
        cp $50                  ; BIT: BVC, BVS
        jr z, pr_hit
        cp $70
        jr z, pr_clr
        bit 6, c                ; or BEQ, BNE with the mask in A
        jr z, pr_pl
        jr pr_z
pr_and: ld a, 1
        call pr_b
        and $7F
        cp $40
        jr nz, pr_pl
        ld b, 2
        ld a, b
        call pr_b
pr_z:   cp $F0
        jr z, pr_hit
        cp $D0
        jr z, pr_clr
        jr pr_pl
pr_asl: ld b, 1
        ld a, b
        call pr_b
        cp $10
        jr z, pr_hit
        cp $30
        jr nz, pr_pl
pr_clr: ld a, b
        inc a
        call pr_b
        add a, b
        cp $FB                  ; back to the read
        jr nz, pr_pl
        pop bc
        pop af
        jp io_r_2002_s0clr
pr_hit: ld a, b
        inc a
        call pr_b
        add a, b
        cp $FB
        jr nz, pr_pl
        pop bc
        pop af
        jp io_r_2002_s0hit
pr_pl:  pop bc
        pop af
        jp io_r_2002
; A = the program's byte at IY + A
pr_b:   push iy
        pop hl
        add a, l
        ld l, a
        adc a, h
        sub l
        ld h, a
        call mem_rd
        ld a, l
        ret

; Reads: HL = address.
x_lda:  call poll_rd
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
x_bit:  call poll_rd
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
        ld (wr_val), hl
        pop hl
if MMC1
        push af                 ; MMC1 takes the first of the two writes, the old
        bit 7, h                ; value (INC $FFFF clears its shift register)
        jr z, rmw_ram
        push hl
        call rom_rd
        ld (wr_val), hl
        pop hl
rmw_ram:
        pop af
endif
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
if FAITHFUL
        ld (tx_sv), hl          ; see txs_rt
endif
        ld c, l
        ld d, c
        jp il
x_txs:
if FAITHFUL
        call txs_rt
else
        ld hl, s6_ptr
        ld (hl), c
endif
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
        jr z, br_no
        call fetch              ; L = offset; -3 to DEX or DEY: a delay loop, not
        push af                 ; worth 256 rounds here (Bionic Commando $C7BA:
        ld a, l                 ; 15 frames of them), it ends with X or Y = 0
        cp $FD
        jr nz, br_off
        push iy
        pop hl
        dec hl
        dec hl
        dec hl
        call mem_rd
        ld a, l
        cp $CA
        jr z, bn_x
        cp $88
        ld a, $FD
        jr nz, br_off
        ld e, b
        jr bn_end
bn_x:   ld c, b
bn_end: ld d, b
        pop af
        jp il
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
br_off: exx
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
if FAITHFUL
        push af
        push de
        push iy
        pop de                  ; past the operand
        push hl
        pop iy
        ex de, hl
        or a
        sbc hl, de
        ld a, l
        sub 3
        or h
        pop de
        jr z, xj_self
        pop af
        jp ij
xj_self:
        pop af
        push iy
        pop hl
        call idle_poll          ; JMP to itself: waits for the NMI
else
        push hl
        pop iy
endif
        jp ij
x_jmpi: call am_abs              ; HL = the pointer; the 6502 wraps its low byte
        call rdwz
if FAITHFUL
else
; PHA / PHA / JMP (p) with the address after the JMP - 1 pushed: a call, as
; translated code takes it (Mario is Missing $F006, $C0F9). The callee's RTS
; returns through jp_ret, which pulls the pair; a js_ret below stays put. A
; table can sit between the two (Simpsons Space Mutants $D737 returns to
; $D73E): up to 31 bytes on is a call too.
        ex af, af'
        exx
        ld hl, (s6_ptr)
        inc l
        ld e, (hl)
        inc l
        ld d, (hl)
        inc de
        push iy
        pop hl
        or a
        sbc hl, de              ; PC after the JMP - the pushed address
        jr z, xj_c
        ld a, h
        inc a
        jr nz, xj_x
        ld a, l
        cp $E1
        jr c, xj_x
xj_c:   push de
        ld hl, jp_ret
        push hl
xj_x:   exx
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
        jr interp_indirect
x_rts:  jp rts_sw
else
        push af
        call eng_is             ; Z: a dispatcher, which reads its return address
        jr z, js_eng
        call inl_is             ; Z: an untraced routine that pulls it
        jr z, js_inl
        pop af
        di
        ex af, af'
        call dyn_find
        cp INTERP_BANK
        jp z, js_int
; The frame is [xret][js_far][IY][S]: S = the 6502 stack pointer at the JSR.
; A js_far frame on top from this same JSR, at the current S or below it, is
; dead: its callee left by a jump and the 6502 code came round again (Panic
; Restaurant $FA01: $F859 dispatches to $F410, which JMPs to $ACA5). Drop it,
; or each pass leaks. Only the same site: a callee can move its return higher
; on the 6502 stack and still RTS to it (Adventures of Lolo 3 JSR $CE2C).
js_fd:  push af
        push hl
        ld hl, 4
        add hl, sp
        ld a, (hl)
        cp xret & $FF
        jr nz, js_fk
        inc hl
        ld a, (hl)
        cp xret >> 8
        jr nz, js_fk
        inc hl
        ld a, (hl)
        cp js_far & $FF
        jr nz, js_fk
        inc hl
        ld a, (hl)
        cp js_far >> 8
        jr nz, js_fk
        inc hl
        inc hl
        inc hl                  ; its S
        ld a, (s6_ptr)
        cp (hl)
        jr c, js_fk             ; S now < its S: still live
        push de
        push iy
        pop de
        dec hl
        ld a, (hl)
        cp d
        jr nz, js_fi
        dec hl
        ld a, (hl)
        cp e
js_fi:  pop de
        jr nz, js_fk
        pop hl
        pop af
        ld (fc_tgt), hl
        ld hl, 8
        add hl, sp
        ld sp, hl
        ld hl, (bstk)           ; and its bank stack entry
        inc hl
        ld (bstk), hl
        ld hl, (fc_tgt)
        jr js_fd
js_fk:  pop hl
        pop af
        push hl
        ld hl, (s6_ptr)
        ex (sp), hl
        push iy                 ; the translated callee may jump back into the
        call far_call           ; interpreter (interp_entry reloads IY), whose
js_far: pop iy                  ; RTS returns here (xret restores this bank)
        inc sp                  ; the S
        inc sp
        jp il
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
        jp c, ii_no
        jr ii_go
ii_nj:  dec hl
ii_go:  ld b, 6                 ; Gumshoe $A89D: STX / STY / ASL / TAY / INY / PLA
ii_op:  call ii_rd
        cp $68                  ; PLA
        jr z, ii_pla
        cp $08                  ; PHP / PLA saves P (AD&D Pool of Radiance $EA11)
        jr nz, ii_o1
        call ii_rd
        cp $68
        jr z, ii_nx
        jp ii_no
ii_o1:  ld de, ii_one
        call ii_in
        jr z, ii_nx
        ld a, c                 ; ii_in lost it
        cp $20                  ; Swamp Thing $DD43: JSR / BCS / BCC / JSR / BCS / PLA
        jr z, ii_o2
        ld de, ii_two
        call ii_in
        jp nz, ii_no
        dec hl
ii_o2:  inc hl                  ; the operand
        inc hl
ii_nx:  djnz ii_op
        jp ii_no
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
ii_one: db $AA, $A8, $8A, $98, $18, $38, $EA, $0A, $C8, $E8, 0 ; TAX TAY TXA TYA CLC SEC NOP ASL INY INX
ii_two: db $A9, $A2, $A0, $A5, $85, $86, $84, $90, $B0, 0 ; LDA/LDX/LDY #, LDA zp, STA/STX/STY zp, BCC, BCS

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
        pop iy
        jp il
jp_ret: pop iy                  ; x_jmpi's call: the RTS pulls the pushed pair
        push af
        ld hl, s6_ptr
        inc (hl)
        inc (hl)
        pop af
        jp il
x_rts:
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
        jr nz, xr_emp
        ld a, l
        cp js_ret & $FF
        jr nz, xr_emp
        pop af
        ret
xr_emp: ld a, h
        cp jp_ret >> 8
        jr nz, xr_em2
        ld a, l
        cp jp_ret & $FF
        jr nz, xr_em2
        pop af
        ret
xr_em2: ld a, h                 ; the empty Z80 stack: rts_empty expects S already
        cp rts_empty >> 8       ; moved by a translated RTS, this one hasn't; pull the
        jr nz, xr_eng           ; return from page 1 (Mario is Missing $C183: JMP ($4C)
        ld a, l                 ; after PHA/PHA, the routine's own PHA/PLA in between)
        cp rts_empty & $FF
        jr z, xr_hit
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

crash_b:                        ; the rest of crash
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

; Jam opcode. bad_addr = the opcode's address.
x_bad:  push iy
        pop hl
        dec hl
        ld (bad_addr), hl
        jp crash

if MMC3
; Map the PRG banks the interrupted code had again (C = R6, B = R7).
; ctx_go: the stopped code goes on. Mega Man 4 runs its sound driver in the main
; program when the NMI came amid a bank switch; the next NMI runs it too and
; leaves the banks of the main program, not the driver's ($88A2).
; Without FAITHFUL: ir_ret, when the interpreter was interrupted. Mario is
; Missing $CCF1 maps bank 6 behind $042F, its NMI restores from $042F: a window
; the NES main loop closes long before vblank, interpreted code doesn't.
; Translated code keeps the handler's banks (Kabuki Quantum Fighter switches
; them for its waiting main loop).
ir_back:
        ld a, (mm_sel)
        push af
        ld a, 6
        ld (mm_sel), a
        ld l, c
        call mm_8001
        ld a, 7
        ld (mm_sel), a
        ld l, b
        call mm_8001
        pop af
        ld (mm_sel), a
        ret
endif
if FAITHFUL
; The PC an interrupt pushes is a handle, not the real one: the Z80 code it
; stopped can be in the middle of a 6502 instruction. When the handler leaves
; for another task, ctx_save keeps the Z80 stack of the stopped code (its
; registers, bank and pending writes are on it, see int_run) in that slot. A
; jump to INT_PC:(INT_PCL + slot), whoever makes it, brings it back.
ctx_save:
        ld a, (ctx_n)
        call ctx_at
        ex de, hl
        inc a
        and 7                   ; shortcut: 8 stopped tasks, the oldest is lost
        or INT_PCL
        ld (ctx_n), a
        ld hl, (ir_sp)
        ld a, STACK_TOP & $FF
        sub l
        ld c, a
        cp 127                  ; too long for a slot: not saved, a jump to it stops
        ld a, 0
        jr nc, cs_len
        ld a, l
cs_len: ld (de), a
        ret nc
        inc de
        ld a, (isr_sp)
        ld (de), a
        inc de
        ld b, 0
        ldir
        ret

; A = slot: HL = its 128 bytes. DE clobbered.
ctx_at:
        and 7
        ld h, a
        ld l, b                 ; (B = 0)
        srl h
        rr l
        ld de, ctx_buf
        add hl, de
        ret

; Jump to HL = a handle, 6502 A/F in AF'.
ctx_pc:
        di
        ld a, (ir_sp + 1)
        or a
        jr z, ctx_go
        ex af, af'              ; a handler jumps to the PC it interrupted
        ei                      ; (Ghoul School $C2C3: TSX / LDA $0105,X ...
        jp rts_sw               ; JMP ($0023), NMI during the $C14E MMC1 write):
ctx_go:                         ; return at once, its RTI runs that code
        ld a, (tail_h)
        cp l
        jr nz, cg_ctx
        ld (tail_ok), a
cg_ctx: ld a, l
        ld b, 0
        call ctx_at
        ld d, STACK_TOP >> 8
        ld e, (hl)
        ld a, e
        or a
        jp z, crash             ; never saved
        inc hl
        ld a, (hl)
        inc hl
        ld (isr_sp), a
        ld a, d
        ld (isr_sp + 1), a
        ld (ir_sp), de
        ld a, STACK_TOP & $FF
        sub e
        ld c, a
        ldir
        ld hl, (ir_sp)
        ld sp, hl
        ld c, 14 + 2 * MMC1 + 4 * MMC3  ; past int_run's pushes: its return
        add hl, bc
        ld (hl), ctx_exit & $FF
        inc hl
        ld (hl), ctx_exit >> 8
if MMC3
        ld hl, (ir_sp)          ; int_run's last push
        ld c, (hl)
        inc hl
        ld b, (hl)
        call ir_back
endif
        jp ir_ret
ctx_buf: defs 8 * 128, 0
endif
