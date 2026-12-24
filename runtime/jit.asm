; Interpreter bank only. 128 direct-mapped slots, each beginning with a
; gateway to il, then a four-byte PC and mapper tag, a valid marker, up to 16
; bytes of native instructions and an exit to il. Nothing in a generated
; block can change the mapper or call another block.
jit_enter:
        push af
        ld a,(in_nmi)
        or a
        jr nz,jit_skip
        push iy
        pop hl
        bit 7,h
        jr z,jit_skip           ; RAM can change between executions
        ld a,h
        and $1f
        cp $1f
        jr nz,jit_lookup
        ld a,l
        cp $ec
        jr nc,jit_skip          ; even ten two-byte ops cannot cross a slot
jit_lookup:
        di
        push bc
        push de
        ld b,h
        ld c,l
        ld a,h
        xor l
        and $7f
        ld l,a
        ld h,0
        add hl,hl
        add hl,hl
        add hl,hl
        add hl,hl
        add hl,hl
        ld de,jit_cache
        add hl,de
        push hl
        ld de,3
        add hl,de
        ld a,(hl)
        cp b
        jr nz,jit_cold
        inc hl
        ld a,(hl)
        cp c
        jr nz,jit_cold
        inc hl
        call jit_bank
        cp (hl)
        jr nz,jit_cold
        inc hl
        ld a,(nes_bank1)
        cp (hl)
        jr nz,jit_cold
        inc hl
        ld a,(hl)               ; zero = seen once, awaiting compilation
        or a
        jr z,jit_build
jit_hit:
        pop hl
        ld de,8
        add hl,de
        pop de
        pop bc
        pop af
        jp (hl)
jit_skip:
        pop af
        jp il

jit_cold:
        pop hl
        push hl
        ld de,3
        add hl,de
        ld (hl),b
        inc hl
        ld (hl),c
        inc hl
        call jit_bank
        ld (hl),a
        inc hl
        ld a,(nes_bank1)
        ld (hl),a
        inc hl
        ld (hl),0               ; evict stale code, interpret first visit
        pop hl
        pop de
        pop bc
        pop af
        ei
        jp il

; A = nes_bank and the mapper's PRG mode, for the tag. DE clobbered.
jit_bank:
if MMC3
        ld a,(mm_sel)
        and $40
else
if MMC1
        ld a,(m1_control)
        and $0c
        add a,a
        add a,a
else
        xor a
endif
endif
        ld e,a
        ld a,(nes_bank)
        or e
        ret

jit_build:
        inc (hl)                ; valid from now on
        inc hl
        ex de,hl
jit_next:
        push iy
        pop hl
        call rom_rd
        ld h,0
        add hl,hl
        ld a,h
        add a,jit_ops >> 8
        ld h,a
        ld a,(hl)
        or a
        jr z,jit_end
        ld (de),a
        inc de
        inc hl
        ld c,(hl)
        inc iy
        cp $21                  ; LD HL,NES_RAM+zp followed by register op
        jr z,jit_index
        cp $32                  ; STA zp
        jr z,jit_zp
        cp $3a                  ; LDA zp
        jr z,jit_zp
        and $0f
        cp $0e                  ; LD A/C/E, immediate
        jr nz,jit_tail
        call jit_arg
        jr jit_tail
jit_index:
        call jit_arg
        ld a,NES_RAM >> 8
        ld (de),a
        inc de
        ld a,c
        ld (de),a
        inc de
        cp $4e                  ; LD C,(HL)
        jr z,jit_x
        cp $5e                  ; LD E,(HL)
        jr nz,jit_room          ; STX/STY preserve D
        ld c,$53
        jr jit_tail
jit_x:  ld c,$51
        jr jit_tail
jit_zp:
        call jit_arg
        ld a,NES_RAM >> 8
        ld (de),a
        inc de
jit_tail:
        ld a,c                  ; update D, or NOP for STA
        ld (de),a
        inc de
jit_room:
        ld a,e
        and 31                  ; 32-byte aligned slot, reserve 8 for exit
        cp 20                   ; offsets 8..19 leave room for a 5-byte op
        jr c,jit_next
jit_end:
        ld a,$fd                ; LD IY,next NES PC
        ld (de),a
        inc de
        ld a,$21
        ld (de),a
        inc de
        push iy
        pop hl
        ld a,l
        ld (de),a
        inc de
        ld a,h
        ld (de),a
        inc de
        ld a,$fb                ; EI just before leaving the cache
        ld (de),a
        inc de
        ld a,$c3                ; JP il (unsupported opcode still unconsumed)
        ld (de),a
        inc de
        ld hl,il
        ld a,l
        ld (de),a
        inc de
        ld a,h
        ld (de),a
        jp jit_hit
jit_arg:
        push iy
        pop hl
        inc iy
        call rom_rd
        ld a,l
        ld (de),a
        inc de
        ret

        defs $6e00 - $, 0
jit_ops:
;@JIT_OPS@
jit_cache:
; Each slot base is also a safe interpreter entry if a return or jump lands
; on the cache boundary instead of the generated-code entry at base + 8.
;@JIT_CACHE@
