# openMSX test driver: run, then dump NES RAM / V9990 state and a screenshot.
# env: NES2MSX_OUT (output dir), NES2MSX_SECS (emulated seconds before dump),
#      NES2MSX_PLAY (1: press Start, then run right, jump and fire; 2: press
#      Start every 4 s up to 40 s, for games with an intro and menus, then
#      walk right (now and then up or down too, for paths that turn) and
#      fire, pressing Start again when the sprites stand still for 3 s: a
#      press that paused the game),
#      NES2MSX_POKE ("addr=val,..." hex: NES RAM bytes kept at those values,
#      e.g. lives or the level number, so scripted play gets further)
set out $env(NES2MSX_OUT)
set secs $env(NES2MSX_SECS)
if {[info exists env(NES2MSX_PID_FILE)]} {
    set f [open $env(NES2MSX_PID_FILE) w]
    puts $f [pid]
    close $f
    set mute on                 ;# hidden run: no sound while the user works
    catch {set vsync off}       ;# with the display asleep vsync blocks forever
    # SDL shows the window even under open -j: hide the app (no Accessibility
    # permission needed), again later in case the window came up after.
    set hide "ObjC.import('AppKit'); \$.NSRunningApplication.runningApplicationWithProcessIdentifier([pid]).hide"
    foreach ms {300 1500 4000} {
        after realtime [expr {$ms / 1000.0}] [list catch [list exec osascript -l JavaScript -e $hide &]]
    }
    exec renice -n 10 -p [pid]
    after realtime 110 {exit}
}
set throttle off
if {[info exists env(NES2MSX_SCREEN_TIMES)] && $env(NES2MSX_SCREEN_TIMES) ne ""} {
    foreach t [split $env(NES2MSX_SCREEN_TIMES) ","] {
        after time $t [list apply {{out t} {
            set ::videosource GFX9000
            after time 0.2 [list screenshot [file join $out "screen-${t}s.png"]]
        }} $out $t]
    }
}
if {[info exists env(NES2MSX_LEARN)]} {
    # Observe the lookup key before dj_miss restores the mapper. Leave
    # registers and PC untouched so the interpreter runs the real code.
    lassign $env(NES2MSX_LEARN) miss ::learn_key crash
    set ::learn_crash 0
    proc lookup_key {} {
        set pc [expr {[debug read memory $::learn_key] |
                      ([debug read memory [expr {$::learn_key + 1}]] << 8)}]
        set bank [reg E]
        if {[info exists ::switched]} {
            set expected [edge_bank $pc]
            if {$expected < 0} { set expected 0 }
            if {$bank != $expected} {
                set ::learn_crash 1
                puts stderr "PRG bank mismatch at lookup $pc"
            }
        }
        return [list $bank $pc]
    }
    proc learn_miss {} {
        dict incr ::learn_counts [lookup_key]
    }
    if {[info exists env(NES2MSX_VERIFY)]} {
        lassign $env(NES2MSX_VERIFY) keys probes
        set ::pending {}
        foreach {bank pc} $keys { dict set ::pending [list $bank $pc] 1 }
        proc learn_hit {codebank bank pc} {
            if {[debug read memory $::cur] != $codebank} { return }
            set active [edge_bank $pc]
            if {$active < 0} { set active 0 }
            if {$active != $bank} { return }
            dict unset ::pending [list $bank $pc]
            if {![dict size $::pending]} {
                foreach bp $::hit_bps { debug remove_bp $bp }
            }
        }
        set ::hit_bps {}
        foreach {addr codebank bank pc} $probes {
            lappend ::hit_bps [debug set_bp $addr {} [list learn_hit $codebank $bank $pc]]
        }
    }
    debug set_bp $miss {} {learn_miss}
    debug set_bp $crash {} {set ::learn_crash 1}
    set ::edges {}
    if {[info exists env(NES2MSX_SITES)]} {
        set sites [open $env(NES2MSX_SITES) r]
        lassign [gets $sites] ::cur ::bank0 ::bank1 ::full ::mmc3 ::switched
        proc edge_bank {pc} {
            if {$pc < 0x8000 || !$::switched || (!$::full && $pc >= 0xc000)} { return -1 }
            if {$::mmc3 && $pc >= 0xa000} { return [debug read memory $::bank1] }
            return [debug read memory $::bank0]
        }
        proc record_edge {bank site} {
            if {[debug read memory $::cur] != $bank} { return }
            if {$site < 0} {
                if {[debug read memory [reg PC]] != 0xe5} { return }
                set site [expr {([reg IY] - 3) & 65535}]
                set src [edge_bank $site]
            } else {
                if {[debug read memory [reg PC]] ni {195 205}} { return }
                set src [expr {($site >> 16) - 1}]
            }
            set dest [reg HL]
            dict incr ::edges [list $src [expr {$site & 65535}] [edge_bank $dest] $dest]
        }
        while {[gets $sites line] >= 0} {
            lassign $line pc bank site
            debug set_bp $pc {} [list record_edge $bank $site]
        }
        close $sites
    }
    set ::learn_counts {}
}
if {[info exists env(NES2MSX_POKE)] && $env(NES2MSX_POKE) ne ""} {
    set ::nes2msx_pokes {}
    foreach p [split $env(NES2MSX_POKE) ","] {
        lassign [split $p "="] a v
        lappend ::nes2msx_pokes [expr {0xC000 + ([scan $a %x] & 0x7FF)}] [scan $v %x]
    }
    proc nes2msx_poke {} {
        foreach {a v} $::nes2msx_pokes { debug write memory $a $v }
        after time 0.1 nes2msx_poke
    }
    after time 1 nes2msx_poke
}
if {[info exists env(NES2MSX_PLAY)] && $env(NES2MSX_PLAY) ne "" && $env(NES2MSX_PLAY) == 2} {
    for {set t 8.0} {$t <= 40} {set t [expr {$t + 4}]} {
        after time $t { keymatrixdown 7 0x80 }
        after time [expr {$t + 0.3}] { keymatrixup 7 0x80 }
    }
    after time 44.0 { keymatrixdown 8 0x80 }
    for {set t 44.5} {$t < $secs} {set t [expr {$t + 0.7}]} {
        after time $t { keymatrixdown 5 0x20 }
        after time [expr {$t + 0.2}] { keymatrixup 5 0x20 }
    }
    # paths that turn: up for 1.5 s every 6 s, down every 12 s
    for {set t 47.0} {$t < $secs} {set t [expr {$t + 6}]} {
        set k [expr {int($t) % 12 == 5 ? 0x40 : 0x20}]
        after time $t "keymatrixdown 8 $k"
        after time [expr {$t + 1.5}] "keymatrixup 8 $k"
    }
    # a Start press that landed in the game paused it: when the sprites
    # stop moving for 3 s, press Start once more
    set ::nes2msx_still 0
    set ::nes2msx_sig ""
    proc nes2msx_unpause {} {
        set pos {}
        foreach {y t a x} [split [debug read_block memory 0xD000 256] ""] {
            if {[scan $y %c] < 0xEF} { lappend pos "[scan $y %c],[scan $x %c]" }
        }
        set sig [lsort $pos]
        if {$sig eq $::nes2msx_sig} { incr ::nes2msx_still } else { set ::nes2msx_still 0 }
        set ::nes2msx_sig $sig
        if {$::nes2msx_still >= 3} {
            set ::nes2msx_still 0
            keymatrixdown 7 0x80
            after time 0.3 { keymatrixup 7 0x80 }
        }
        after time 1 nes2msx_unpause
    }
    after time 46 nes2msx_unpause
} elseif {[info exists env(NES2MSX_PLAY)] && $env(NES2MSX_PLAY) ne "" && $env(NES2MSX_PLAY)} {
    foreach t {8.0 9.5} {
        after time $t { keymatrixdown 7 0x80 }
        after time [expr {$t + 0.3}] { keymatrixup 7 0x80 }
    }
    after time 12.0 { keymatrixdown 8 0x80 }
    for {set t 12.5} {$t < $secs} {set t [expr {$t + 0.9}]} {
        after time $t { keymatrixdown 5 0x80 }
        after time [expr {$t + 0.45}] { keymatrixup 5 0x80 }
        after time [expr {$t + 0.2}] { keymatrixdown 5 0x20 }
        after time [expr {$t + 0.4}] { keymatrixup 5 0x20 }
    }
}
proc dumpblk {debuggable addr len file} {
    set f [open $file w]
    fconfigure $f -translation binary
    puts -nonewline $f [debug read_block $debuggable $addr $len]
    close $f
}
after time $secs {
    if {[info exists ::learn_counts]} {
        set log [open [file join $out misses.txt] w]
        dict for {key count} $::learn_counts { puts $log "$key $count" }
        puts $log "done $::learn_crash"
        close $log
        if {[info exists ::pending]} {
            set log [open [file join $out unverified.txt] w]
            foreach key [dict keys $::pending] { puts $log $key }
            close $log
        }
        set log [open [file join $out edges.txt] w]
        dict for {key count} $::edges { puts $log "$key $count" }
        close $log
    }
    dumpblk memory 0xC000 0x800 "$out/msx_ram.bin"
    dumpblk memory 0xD100 0x100 "$out/msx_vars.bin"
    dumpblk {PSG regs} 0 16 "$out/psg_regs.bin"
    set f [open "$out/cpu.txt" w]
    puts $f "pc=[reg pc] sp=[reg sp] a=[reg a] bc=[reg bc] de=[reg de] hl=[reg hl]"
    puts $f "debuggables: [debug list]"
    close $f
    dumpblk {Sunrise GFX9000 VRAM} 0 0x80000 "$out/v9990_vram.bin"
    catch { dumpblk {Main RAM} 0 [debug size {Main RAM}] "$out/mapper_ram.bin" }
    dumpblk {Sunrise GFX9000 palette} 0 [debug size {Sunrise GFX9000 palette}] "$out/v9990_pal.bin"
    dumpblk {Sunrise GFX9000 regs} 0 [debug size {Sunrise GFX9000 regs}] "$out/v9990_regs.bin"
    set f [open "$out/video.txt" w]
    catch { puts $f "videosource values: [set videosource]" } e1
    puts $f "set: [catch {set videosource GFX9000} e2] $e2"
    puts $f "now: [set videosource]"
    close $f
    after time 0.2 {
        catch { screenshot "$out/screen.png" }
        exit
    }
}
