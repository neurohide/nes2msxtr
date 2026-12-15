"""Small PRG fixtures for indirect jumps and RTS dispatch."""
import unittest
from unittest.mock import patch

import nestrace
from nes2msxtr import Translator


class JumpTables(unittest.TestCase):
    def trace(self, body, data, kind="nrom", extra=()):
        prg = bytearray(0x8000)
        for addr, hex_bytes in {0xc000: body, 0xc100: "40", 0xd010: "60", 0xd020: "60",
                                0xfffa: "00 c1 00 c0 00 c1", **data}.items():
            raw = bytes.fromhex(hex_bytes)
            prg[addr - 0x8000:addr - 0x8000 + len(raw)] = raw
        return nestrace.trace(prg, kind, extra)

    def test_reset_in_switchable_window(self):
        p = self.trace("60", {0x8000: "78 d8 4c 00 c0", 0xfffc: "00 80"}, "mmc1")
        self.assertEqual(p.vectors["RESET"], 0x18000)
        self.assertIn(0x18000, p.code)

    def test_analysis_cycle_reports_unstable_targets(self):
        # A guessed RAM copy appears and disappears on alternate passes.
        with patch.object(nestrace, "_ram_copies", side_effect=[{1: 0xc000}, {}, {1: 0xc000}]):
            p = self.trace("60", {})
        self.assertIn(0xc000, p.code)
        self.assertTrue(any("repeated a previous state" in w for w in p.warnings))

    def test_unresolved_call_uses_destination_until_bank_is_observed(self):
        body = "a5 10 8d 00 80 20 23 81 60"
        data = {0x8123: "ea " * 50 + "60"}
        self.assertEqual(self.trace(body, data, "uxrom").unresolved_calls, {0x8123})
        observed = self.trace(body, data, "uxrom", [0x18123])
        self.assertFalse(observed.unresolved_calls)
        self.assertIn(0x18123, observed.code)

    def test_bank_guess_inside_operand(self):
        # The second guessed entry at $8003 is the operand of LDA #$60.
        # It looks like a valid RTS in isolation.
        p = self.trace("20 00 80 20 03 80 60", {0x8000: "a9 01 a9 60 60"}, "uxrom")
        p.code = {a: d for a, d in p.code.items() if a < 0x10000}
        p.xbank.clear()
        targets = nestrace.ptr_tables(p)
        self.assertIn(0x18000, targets)
        self.assertNotIn(0x18003, targets)

    def test_banked_call_reaches_shared_return(self):
        body = "a5 10 8d 00 80 20 00 82 20 23 81 60"
        # A loop with a conditional exit into a return before the entry.
        data = {0x8200: "a9 01 60", 0x8122: "60 20 50 81 d0 fa 4c 23 81",
                0x8150: "a9 02 60"}
        p = self.trace(body, data, "uxrom")
        self.assertIn(0x8123, p.unresolved_calls)
        self.assertIn(0x18123, nestrace.ptr_tables(p))
        # Without the neighboring call there is no independent bank evidence.
        unanchored = self.trace("a5 10 8d 00 80 20 23 81 60", data, "uxrom")
        self.assertNotIn(0x18123, nestrace.ptr_tables(unanchored))
        # Check the callee and both branches, even beyond the linear scan.
        for invalid in ({0x8150: "02"}, {0x8122: "02"}, {0x8127: "fc"}):
            p = self.trace(body, {**data, **invalid}, "uxrom")
            self.assertNotIn(0x18123, nestrace.ptr_tables(p))

    def test_two_plausible_banks_remain_unresolved(self):
        prg = bytearray(0x10000)
        for offset, raw in [(0xc000, "a5 10 8d 00 80 20 00 82 20 23 81 60"),
                            (0x0200, "a9 01 60"), (0xc100, "40"),
                            (0xfffa, "00 c1 00 c0 00 c1")]:
            data = bytes.fromhex(raw)
            prg[offset:offset+len(data)] = data
        for offset in (0x123, 0x4123):
            prg[offset:offset+51] = bytes([0xea]*50 + [0x60])
        p = nestrace.trace(prg, "uxrom")
        self.assertIn(0x8123, p.unresolved_calls)
        self.assertNotIn(0x18123, nestrace.ptr_tables(p))

    def test_store_preserves_load_flags(self):
        p = self.trace("a9 00 8d 01 20 f0 01 ff 60", {})
        self.assertNotIn(0xc007, p.code)
        self.assertIn(0xc008, p.code)
        self.assertFalse(p.warnings)
        p = self.trace("a9 00 8d 01 20 f0 01 ea 60", {}, extra=[0xc005])
        self.assertIn(0xc007, p.code)

    def test_adjusted_return_skips_inline_bytes(self):
        p = self.trace("20 00 c2 00 a0 18 60",
                       {0xc200: "68 85 16 68 85 17 a5 16 18 69 03 a8 a5 17 69 00 48 98 48 60"})
        self.assertEqual(p.inline_cont[0xc000], 0xc006)
        self.assertNotIn(0xc003, p.code)
        self.assertTrue(Translator(p, False).faithful)

    def test_bit_branch_chain(self):
        p = self.trace("24 10 70 04 30 02 f0 00 60", {})
        tr = Translator(p, False)
        tr.zs = False
        self.assertIn("ld d,l", tr.insn(0xc000)[0])
        self.assertIn("and d", tr.insn(0xc006)[0])
        self.assertFalse(tr.warn)

    def test_bit_branch_across_store(self):
        tr = Translator(self.trace("24 6a 30 04 85 81 f0 00 60", {}), False)
        tr.zs = False
        self.assertIn("ld d,l", tr.insn(0xc000)[0])
        tr.insn(0xc004)
        self.assertIn("and d", tr.insn(0xc006)[0])
        self.assertFalse(tr.warn)

    def test_pull_after_conditional_push(self):
        p = self.trace("f0 01 48 68 60", {})
        tr = Translator(p, False)
        self.assertTrue(tr.faithful)
        self.assertIn(0xc003, tr.dynamic_pulls)
        self.assertNotIn(p.stack_conflicts[0xc003], tr.warn)
        self.assertTrue(any("pull via page 1" in w for w in tr.recovered))

    def test_stack_reanalysis_reports_only_final_conflicts(self):
        switch = {0xc200: "a2 f0 9a 60"}
        # A conditional push before a pull needs page-1 recovery, even
        # when a later call forces a second traversal.
        p = self.trace("f0 01 48 68 20 00 c2 60", switch)
        self.assertIn(0xc200, p.yielders)
        self.assertEqual(p.warnings, [p.stack_conflicts[0xc003]])
        tr = Translator(p, False)
        self.assertFalse(tr.warn)
        self.assertTrue(any("pull via page 1" in w for w in tr.recovered))

        # A real conflict at TXS remains visible exactly once.
        p = self.trace("f0 01 48 9a 20 00 c2 60", switch)
        self.assertEqual(Translator(p, False).warn, [p.stack_conflicts[0xc003]])

    def test_switched_return_discards_provisional_conflict(self):
        p = self.trace("ba 20 00 c2 f0 01 48 60", {0xc200: "a2 f0 9a 60"})
        self.assertIn(0xc007, p.stack_switch_rts)
        self.assertNotIn(0xc007, p.stack_conflicts)
        self.assertFalse(p.warnings)
        self.assertEqual(Translator(p, False).ret_lines(0xc007, "RTS", 0), ["jp rts_sw"])

    def test_brk_inline_callback(self):
        data = {
            0xfffa: "00 85 00 c0 00 83",
            0x8300: "68 48 29 10 d0 01 40 28 68 38 e9 01 85 15 68 e9 00 85 16 "
                    "a0 00 b1 15 0a aa bd 00 c4 85 09 bd 01 c4 85 0a c8 20 3e 83 "
                    "18 65 15 85 15 90 02 e6 16 a5 15 18 69 01 85 15 90 02 e6 16 6c 15 00 6c 09 00",
            0xc402: "00 84",
            0x8400: "b1 15 85 20 c8 b1 15 85 21 a9 02 60",
            0x8500: "48 8a 48 98 48 a9 85 48 a9 0d 48 6c 20 00 68 a8 68 aa 68 40",
            0x8602: "60",
        }
        body = "00 01 02 86 60"
        p = self.trace(body, data, "mmc1")
        self.assertEqual(p.brk_services[0xc000], (0x18308, 0x18400, 0xc004, 0x18602))
        self.assertIn(0x18602, p.code)
        self.assertNotIn(0xc002, p.code)
        tr = Translator(p, False)
        tr.zs = False
        self.assertIn(("JP", 0x18308), tr.insn(0xc000)[0])
        data[0x8400] = "a9 02 f0 02 a9 03 60"
        self.assertFalse(self.trace(body, data, "mmc1").brk_services)

    def test_counted_stack_copy(self):
        body = "a2 0c b9 60 b4 48 88 ca d0 f8 a9 06 85 00 68 85 09 68 c6 00 d0 f8 60"
        p = self.trace(body, {})
        self.assertEqual(p.data_stack, {0xc005, 0xc00e, 0xc011})
        self.assertFalse(p.warnings)
        self.assertFalse(self.trace(body.replace("a9 06", "a9 07"), {}).data_stack)

    def test_indirect_interrupt_unwind_and_plain_return(self):
        # A separate routine sets the NMI pointer. Its handler discards
        # three bytes, then borrows an RTS also used by a regular branch.
        p = self.trace("bd 00 e0 85 10 bd 01 e0 85 11 20 f8 cf 60",
                       {0xc100: "6c 10 00", 0xe000: "00 d0 10 d0",
                        0xcff8: "f0 09 60", 0xd000: "68 68 68 60"}, extra=[0xd000])
        tr = Translator(p, False)
        self.assertIn(0xd003, tr.unwind)
        self.assertEqual(tr.rts_edge(0xcff8, 0xd003), ["ret"])
        self.assertIn("jp nmi_rts", self.emit(p, 0xd003)[0])
        self.assertFalse(p.warnings)

    def test_interrupt_resets_stack_and_waits(self):
        p = self.trace("4c 00 c0", {0xc100: "a2 28 9a 4c 03 c1"})
        self.assertEqual(p.nmi_waits, {0xc103})
        wait, falls = self.emit(p, 0xc103)
        self.assertFalse(falls)
        self.assertIn("ld (in_nmi),a", wait)
        self.assertEqual(wait[-1], "jp spin_wait")
        self.assertNotIn("ld (in_nmi),a", self.emit(p, 0xc000)[0])

    def test_command_stream_literal_terminator(self):
        # $fc consumes a literal $ff. Only the next $ff returns to code.
        p = self.trace("20 00 c2 fc ff 00 ff 60",
                       {0xc200: "68 85 10 68 85 11 20 30 c2 c9 fc f0 0a c9 ff d0 03 6c 10 00 "
                                "4c 06 c2 20 30 c2 4c 06 c2",
                        0xc230: "a0 00 b1 10 e6 10 d0 02 e6 11 60"})
        self.assertEqual(p.inline_cont, {0xc000: 0xc007})
        self.assertFalse(p.tables)
        self.assertIn(0xc007, p.code)

    def test_conditional_data_save(self):
        p = self.trace("a5 12 f0 06 a5 10 48 a5 11 48 a5 12 f0 06 68 85 11 68 85 10 60", {})
        self.assertEqual(p.data_stack, {0xc006, 0xc009, 0xc00e, 0xc011})
        self.assertFalse(p.warnings)
        tr = Translator(p, False)
        tr.translate()
        self.assertFalse(tr.warn)
        # A nearby save using an unrelated flag is not a match.
        p = self.trace("a5 13 f0 06 a5 10 48 a5 11 48 a5 12 f0 06 68 85 11 68 85 10 60", {})
        self.assertFalse(p.data_stack)
        self.assertTrue(p.warnings)

    def test_axrom_gateway(self):
        p = self.trace("20 00 80 60", {0x8000: "6c 22 00 4c 10 d0 4c 20 d0 4c 10 d0 60"}, "axrom")
        self.assertEqual(nestrace.ptr_tables(p), {0x18003, 0x18006, 0x18009})

    def test_unknown_mmc3_call(self):
        # Both banks decode through RTS, but bank zero hits an unofficial
        # opcode that is not valid on this fall-through path.
        p = self.trace("20 40 80 60", {0x8040: "a9 01 44 00 ea 60", 0xa040: "60"}, "mmc3")
        self.assertIn(0x28040, p.calls)
        self.assertNotIn(0x18040, p.code)
        self.assertFalse(p.warnings)

    def test_mmc3_operand_and_stack(self):
        # $8041 is an operand, $8043 consumes a byte pushed at $8042.
        p = self.trace("20 41 80 20 43 80 60",
                       {0x8040: "a9 ea 48 ea 68 60", 0xa041: "60 00 60"}, "mmc3", [0x18040])
        self.assertNotIn(0x18041, p.code)
        self.assertNotIn(0x18043, p.calls)
        self.assertEqual(p.depth[0x18044], 1)
        self.assertTrue({0x28041, 0x28043} <= p.calls)
        self.assertFalse(p.warnings)

    def test_mmc3_alias_and_observed_target(self):
        data = {0x8040: "ea 60", 0xa040: "60"}
        p = self.trace("20 40 a0 60", data, "mmc3", [0x18040])
        self.assertNotIn(0x1a040, p.code)
        self.assertIn(0x2a040, p.calls)
        p = self.trace("20 40 a0 60", data, "mmc3", [0x18040, 0x1a040])
        self.assertIn(0x1a040, p.calls)

    def test_mmc3_ambiguous_padding(self):
        p = self.trace("20 40 80 60", {0x8040: "04 00 60", 0xa040: "04 01 60"}, "mmc3")
        self.assertTrue({0x18040, 0x28040} <= p.calls)

    def test_pointer_fallthrough(self):
        # A separate interrupt consumes the pointer, outside the local
        # dispatcher walk. Only the pointer scan can recover this target.
        body = "a9 00 85 10 a9 d0 85 11 60"
        p = self.trace(body, {0xc100: "6c 10 00", 0xd000: "a9 01 80 00 ea 60"})
        self.assertNotIn(0xd000, nestrace.ptr_tables(p))
        p = self.trace(body, {0xc100: "6c 10 00", 0xd000: "a9 01 1a 60"})
        self.assertIn(0xd000, nestrace.ptr_tables(p))

    def test_observed_invalid_path_still_warns(self):
        p = self.trace("60", {0x8040: "a9 01 44 00 ea 60"}, "mmc3", [0x18040])
        self.assertTrue(any("invalid opcode $44 at $18042" in w for w in p.warnings))

    def check_targets(self, p, site, expected=(0xd010, 0xd020)):
        self.assertEqual(p.dispatch.get(site), list(expected))
        for t in expected:
            self.assertIn(t, p.code)
            self.assertIn(t, p.labels)

    def emit(self, p, site):
        tr = Translator(p, p.mem.ux)
        tr.zs = False
        return tr.insn(site)

    def test_split_table_x_and_a(self):
        # LDX low,Y / LDA high,Y / STX $ff / STA $00 / JMP ($08ff)
        p = self.trace("be 00 e0 b9 03 e0 86 ff 85 00 6c ff 08",
                       {0xe000: "00 10 20 00 d0 d0"})
        self.check_targets(p, 0xc00a)

    def test_rts_via_y(self):
        # LDY low,X / LDA high,X / PHA / TYA / PHA / RTS
        p = self.trace("bc 00 e0 bd 01 e0 48 98 48 60", {0xe000: "0f d0 1f d0"})
        self.check_targets(p, 0xc009)

    def test_clobbered_register(self):
        p = self.trace("bc 00 e0 c8 84 00 bd 01 e0 85 01 6c 00 00",
                       {0xe000: "10 d0 20 d0"})
        self.assertFalse(p.dispatch)

    def test_reload_and_transfer(self):
        # Save low in RAM, transfer high through X, then recover low.
        p = self.trace("bd 00 e0 85 10 bd 01 e0 aa a5 10 85 00 86 01 6c 00 00",
                       {0xe000: "10 d0 20 d0"})
        self.check_targets(p, 0xc00f)

    def test_modified_pointer(self):
        p = self.trace("bd 00 e0 85 00 bd 01 e0 85 01 e6 00 6c 00 00",
                       {0xe000: "10 d0 20 d0"})
        self.assertFalse(p.dispatch)

    def test_rom_page_wrap(self):
        p = self.trace("6c ff e0", {0xe0ff: "10 c1", 0xe000: "d0"})
        self.check_targets(p, 0xc000, (0xd010,))
        self.assertEqual(self.emit(p, 0xc000), ([("JP", 0xd010)], False))

    def test_banked_table(self):
        # Select bank zero before reading the switchable window.
        p = self.trace("a9 00 8d 00 80 bd 00 90 85 00 bd 01 90 85 01 6c 00 00",
                       {0x9000: "10 d0 20 d0"}, "uxrom")
        self.check_targets(p, 0xc00f)

    def test_uxrom_dispatch_bank_and_return_word(self):
        prg = bytearray(0x10000)
        # A fixed-bank dispatcher pushes a continuation stored just after
        # four switched cases. Only bank one implements the whole table.
        body = bytes.fromhex("ad 14 c0 48 ad 13 c0 48 20 00 c1 00 80 10 80 20 80 30 80 1f c1")
        prg[0xc000:0xc000 + len(body)] = body
        prg[0xc100:0xc105] = bytes.fromhex("68 68 6c 00 00")
        prg[0xfffa:] = bytes.fromhex("20 c1 00 c0 20 c1")
        prg[0xc11f:0xc121] = bytes.fromhex("ea 60")
        prg[0] = 0x60
        for offset in range(0, 64, 16): prg[0x4000 + offset] = 0x60
        p = nestrace.trace(prg, "uxrom")
        self.assertEqual(p.tables[0xc008], [0x28000, 0x28010, 0x28020, 0x28030])
        self.assertNotIn(0xc11f, p.code)

    def test_shared_dispatch_pulls(self):
        # The case can also be called directly. Its PLA pair must check
        # whether a dispatcher mark is present before popping the frame.
        p = self.trace("20 10 d0 a9 c1 48 a9 1f 48 20 00 c2 10 d0",
                       {0xc200: "68 68 6c 00 00", 0xd010: "68 68 60"}, "uxrom")
        self.assertIn(0xd010, p.shared_pulls)
        self.assertIn("call drop_frame", self.emit(p, 0xd010)[0])

    def test_shared_dispatch_return(self):
        # A plain JSR and an inline case reach the same RTS. The caller
        # can only be distinguished by the runtime dispatcher mark.
        p = self.trace("20 10 d0 a9 c1 48 a9 1f 48 20 00 c2 10 d0",
                       {0xc200: "68 68 6c 00 00"}, "uxrom")
        self.assertIn(0xd010, p.shared_returns)
        self.assertEqual(self.emit(p, 0xd010)[0], ["jp rts_eng"])

    def test_banked_vector(self):
        p = self.trace("a9 00 8d 00 80 6c ff 90",
                       {0x90ff: "10 c1", 0x9000: "d0"}, "uxrom")
        self.check_targets(p, 0xc005, (0xd010,))
        lines, fall = self.emit(p, 0xc005)
        self.assertFalse(fall)
        self.assertEqual(lines[0], f"ld hl,{0x9000}")
        self.assertEqual(lines.count("call rom_rd"), 2)
        self.assertEqual(lines[-1], "jp dyn_jump")


if __name__ == "__main__":
    unittest.main()
