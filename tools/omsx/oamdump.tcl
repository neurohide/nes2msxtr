# Extra script, loaded after view.tcl: F10 writes oam-<n>.txt in NES2MSX_OUT
# (NES OAM at $D000 decoded to y/tile/attr/x, NES RAM $0000-$07FF, regs).
proc nes2msx_oam {} {
    global env
    set n 1
    while {[file exists "$env(NES2MSX_OUT)/oam-$n.txt"]} { incr n }
    set f [open "$env(NES2MSX_OUT)/oam-$n.txt" w]
    puts $f [format "time %.3f s" [machine_info time]]
    binary scan [debug read_block memory 0xD000 256] c* o
    for {set i 0} {$i < 64} {incr i} {
        foreach {y t a x} [lrange $o [expr {$i*4}] [expr {$i*4+3}]] break
        puts $f [format "spr%02d y=%02X tile=%02X attr=%02X x=%02X" $i \
            [expr {$y&255}] [expr {$t&255}] [expr {$a&255}] [expr {$x&255}]]
    }
    for {set a 0} {$a < 0x800} {incr a 16} {
        puts $f [format "ram%04X: %s" $a [nes2msx_hex [expr {0xC000+$a}] 16]]
    }
    close $f
    catch { reverse savereplay "$env(NES2MSX_OUT)/oam-$n.omr" }
    message "nes2msxtr: wrote oam-$n.txt (+ .omr replay)"
}
bind F10 nes2msx_oam
