# Put a NES state in the running cartridge and play on from it (tools/level_check.py
# writes the lv_* variables and sources this after run.tcl).
#
# At the first instruction of the game the state goes in through the runtime's
# own mem_wr_v, one call per 6502 write, so mapper, nametables, CHR RAM, palette
# and sprites end up as if the game had written them. Every call returns to
# nv_halt (EI / JR $), where a breakpoint starts the next one. Then the 2K of
# RAM and the registers are set and dyn_jump goes to the interrupted PC. The
# return addresses in the 6502 stack page need nothing: RTS looks up those that
# no translated JSR pushed.
set lv_i 0
set lv_reads 0
set lv_misses {}
set lv_done 0
proc lv_word {addr v} {
    debug write memory $addr [expr {$v & 255}]
    debug write memory [expr {$addr + 1}] [expr {($v >> 8) & 255}]
}
proc lv_result {text} {
    if {$::lv_done} return
    set ::lv_done 1
    set f [open "$::lv_out/result-$::lv_n.txt" w]
    puts $f $text
    close $f
    set f [open "$::lv_out/misses-$::lv_n.txt" w]
    foreach {key n} [lsort -stride 2 -index 1 -integer -decreasing $::lv_misses] { puts $f "$key $n" }
    close $f
    exit
}
# Translated code goes to an address without translation: note it. Bank 0 also for
# code that is always in (bad_bank).
proc lv_miss {} {
    set a [expr {[debug read memory $::lv_bad_addr] | ([debug read memory [expr {$::lv_bad_addr + 1}]] << 8)}]
    dict incr ::lv_misses [format "%d %04x" [debug read memory $::lv_bad_bank] $a]
}
proc lv_next {} {
    if {$::lv_i >= [llength $::lv_writes]} {
        debug remove_bp $::lv_bp
        # time for the tiles written to reach the V9990
        after time 2.5 { set ::lv_bp [debug set_bp $::lv_nv_halt {} lv_start] }
        return
    }
    debug write memory $::lv_wr_val [lindex $::lv_writes [expr {$::lv_i + 1}]]
    reg HL [lindex $::lv_writes $::lv_i]
    incr ::lv_i 2
    lv_word 0xFFE0 $::lv_nv_halt
    reg SP 0xFFE0
    reg PC $::lv_mem_wr_v
}
proc lv_start {} {
    debug remove_bp $::lv_bp
    array set r $::lv_regs
    debug write_block memory 0xC000 [binary format H* $::lv_ram]
    lv_word $::lv_s6_ptr [expr {0xC100 + $r(s)}]
    debug write memory $::lv_p_id [expr {$r(p) & 12}]
    debug write memory $::lv_vflag [expr {$r(p) & 64}]
    if {$r(nmi)} {
        debug write memory $::lv_ppu_ctrl [expr {[debug read memory $::lv_ppu_ctrl] | 128}]
    }
    reg AF [expr {($r(a) << 8) | ($r(p) & 1)}]
    reg BC $r(x)
    reg DE [expr {(($r(p) & 2) ? 0 : ($r(p) & 128) ? 0x8000 : 0x100) | $r(y)}]
    reg HL $r(pc)
    reg SP 0xFFF0
    reg PC $::lv_dyn_jump
    set ::lv_t0 [machine_info time]
    set ::lv_last $::lv_t0
    foreach why {crash zero} at [list $::lv_crash 0] {
        debug set_bp $at {} [list lv_stop $why]
    }
    if {$::lv_interp_entry} { debug set_bp $::lv_interp_entry {} lv_miss }
    debug set_bp $::lv_read_pad {[debug read memory $::lv_pad_strobe] == 0} lv_read
    lv_shot
}
# The n-th joypad read sees the buttons of the NES's n-th
proc lv_read {} {
    lv_pad [lindex $::lv_pads $::lv_reads]
    incr ::lv_reads
    set ::lv_last [machine_info time]
}
# Pictures once as many reads and as much time have passed as on the NES.
# Far slower than that: over. A game that reads no more while the NES does is stuck.
proc lv_shot {} {
    lassign $::lv_shots s reads
    set t [expr {[machine_info time] - $::lv_t0}]
    if {$::lv_reads < $reads && [machine_info time] - $::lv_last > 20} { lv_stop "no joypad read for 20 s"; return }
    if {$t > 45} { lv_result [format "ok, but before %d s of the NES after 45 s, pc=%04X" $s [reg PC]] }
    if {$t < $s || $::lv_reads < $reads} { after time 0.01 lv_shot; return }
    set ::lv_shots [lrange $::lv_shots 2 end]
    screenshot "$::lv_out/msx-$::lv_n-$s.png"
    if {[llength $::lv_shots]} { after time 0.01 lv_shot; return }
    lv_result [format "ok, %.2f times the NES's time" [expr {$t / $s}]]
}
proc lv_stop {why} {
    set t [expr {[machine_info time] - $::lv_t0}]
    set bad [expr {[debug read memory $::lv_bad_addr] | ([debug read memory [expr {$::lv_bad_addr + 1}]] << 8)}]
    set n [expr {0x10000 - [reg SP]}]       ;# openMSX's Tcl has no min()
    binary scan [debug read_block memory [reg SP] [expr {$n < 24 ? $n : 24}]] H* stack
    screenshot "$::lv_out/msx-$::lv_n-stop.png"
    lv_result [format "STOP %s at %.2f s, bank=%d sp=%04X bad_addr=\$%04X bad_bank=%d stack=%s" $why $t \
        [debug read memory $::lv_cur_bank] [reg SP] $bad [debug read memory $::lv_bad_bank] $stack]
}
# NES pad bits (A B Select Start Up Down Left Right) on the MSX keyboard
proc lv_pad {m} {
    if {$m eq ""} { set m 0 }
    foreach {bit row key} {1 5 0x80  2 5 0x20  4 7 0x40  8 7 0x80  16 8 0x20  32 8 0x40  64 8 0x10  128 8 0x80} {
        if {$m & $bit} { keymatrixdown $row $key } else { keymatrixup $row $key }
    }
}
after time 1 {
    set ::videosource GFX9000
    set ::lv_bp [debug set_bp $::lv_go_reset {} {
        debug remove_bp $::lv_bp
        set ::lv_bp [debug set_bp $::lv_nv_halt {} lv_next]
        reg PC $::lv_nv_halt
    }]
}
