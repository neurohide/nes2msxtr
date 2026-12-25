"""Small PRG fixtures for indirect jumps and RTS dispatch."""
import unittest
from unittest.mock import patch

import nestrace
from artifacts import handle_window
from nes2msxtr import Translator


class JumpTables(unittest.TestCase):
    def trace(self, body, data, kind="nrom", extra=()):
        prg = bytearray(0x8000)
        for addr, hex_bytes in {0xc000: body, 0xc100: "40", 0xd010: "60", 0xd020: "60",
                                0xfffa: "00 c1 00 c0 00 c1", **data}.items():
            raw = bytes.fromhex(hex_bytes)
            prg[addr - 0x8000:addr - 0x8000 + len(raw)] = raw
        return nestrace.trace(prg, kind, extra)

    def test_branch_dense_pointer_probe(self):
        body = "bd 00 c2 85 10 bd 01 c2 85 11 60"
        # The fallthrough uses the whole initial probe before it reaches
        # the last byte. Each taken branch skips one instruction.
        prefix = "d0 02 " * 16 + "a9 01 " * 48
        for bias in (0, 1):
            words = b"".join((t - bias).to_bytes(2, "little")
                             for t in (0xd010, 0xd020, 0xd500))
            for end, valid in (("02", False), ("60", True), ("d0 02 " * 200, False)):
                with self.subTest(bias=bias, valid=valid, length=len(end)):
                    data = {0xc200: words.hex(), 0xd500: prefix + end}
                    p = self.trace(body, data)
                    targets = nestrace.ptr_tables(p)
                    self.assertTrue({0xd010, 0xd020} <= targets)
                    self.assertEqual(0xd500 in targets, valid)
                    explicit = nestrace.trace_with_pointers(p.mem.prg, "nrom", [0xd500])
                    self.assertIn(0xd500, explicit.code)

    def test_pending_branch_into_noncode(self):
        body = "bd 00 c2 bd 01 c2 60"
        for target, valid in (("20 20 20", False), ("02", False), ("60", True)):
            with self.subTest(target=target):
                p = self.trace(body, {0xc200: "10 d0 20 d0 00 d5",
                                      0xd4c5: target, 0xd500: "20 10 d0 " + "d0 c0 b8 " * 64})
                self.assertEqual(0xd500 in nestrace.ptr_tables(p), valid)

    def test_dense_probe_preserves_switchable_target(self):
        body = "bd 00 90 85 10 bd 01 90 85 11 60"
        p = self.trace(body, {0x9000: "10 d0 20 d0 00 95",
                              0x9500: "d0 02 " * 64 + "02"}, "uxrom")
        self.assertIn(0x19500, nestrace.ptr_tables(p))

    def test_overlapping_load_in_either_discovery_order(self):
        for body in ("20 10 c0 20 11 c0 60", "20 11 c0 20 10 c0 60"):
            with self.subTest(body=body):
                p = self.trace(body, {0xc010: "cd a9 01 85 10 60"})
                self.assertFalse(p.warnings)
                self.assertEqual(p.skips, {0xc010})
                self.assertIn(0xc013, p.labels)
                native = {a: lines for a, lines, _ in Translator(p, False).translate()}
                self.assertIn("sub (hl)", native[0xc010])
                self.assertEqual(native[0xc010][-1], ("JP", 0xc013))
                self.assertIn("ld a,1", native[0xc011])

    def test_branch_to_load_in_operand(self):
        p = self.trace("f0 03 a9 22 ae a9 11 85 10 60", {})
        self.assertEqual(p.skips, {0xc004})
        self.assertIn(0xc007, p.labels)
        self.assertFalse(p.warnings)

    def test_overlap_rechecks_branch_after_store(self):
        # LDA #1 alone makes BNE unconditional. CMP can set Z, even
        # when the tracer has already followed the load and the store.
        for body in ("20 10 c0 20 11 c0 60", "20 11 c0 20 10 c0 60"):
            with self.subTest(body=body):
                p = self.trace(body, {0xc010: "cd a9 01 85 10 d0 02 a2 10 60"})
                self.assertNotIn(0xc015, p.nofall)
                self.assertIn(0xc017, p.code)
                self.assertIn(0xc019, p.code)
                self.assertFalse(p.warnings)

    def test_overlap_from_rts_table(self):
        p = self.trace("bc 00 e0 bd 01 e0 48 98 48 60",
                       {0xe000: "0f d0 12 d0", 0xd010: "a9 05 cd a9 01 85 10 60"})
        self.check_targets(p, 0xc009, (0xd010, 0xd013))
        self.assertEqual(p.skips, {0xd012})
        self.assertFalse(p.warnings)

    def test_one_byte_entry_in_immediate(self):
        p = self.trace("20 10 c0 20 11 c0 60", {0xc010: "a9 e8 85 10 60"})
        self.assertEqual(p.skips, {0xc010})
        self.assertEqual(p.code[0xc011][1], "INX")
        self.assertFalse(p.warnings)

    def test_overlap_with_stack_mapper_or_unmapped_access(self):
        for data in ("a9 48 60", "8d a9 80 60", "0d a2 59 60", "9c a9 01 60"):
            with self.subTest(data=data):
                p = self.trace("20 10 c0 20 11 c0 60", {0xc010: data})
                self.assertNotIn(0xc010, p.skips)
                self.assertIn("overlapping instruction at $C010", p.warnings)

    def test_ambiguous_overlaps_still_warn(self):
        # A longer inner instruction crosses the join. A pair of
        # speculative pointers supplies no independent entry evidence.
        for p in (self.trace("20 10 c0 20 11 c0 60", {0xc010: "cd ad 01 85 10 60"}),
                  self.trace("60", {0xc010: "cd a9 01 85 10 60"}, extra=[0xc010, 0xc011])):
            self.assertNotIn(0xc010, p.skips)
            self.assertIn("overlapping instruction at $C010", p.warnings)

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

    def pointer_fixture(self, table="10 d0 11 d0 20 d0"):
        # Both $D010 (LDA #$20) and $D011 (JSR $C0C0) look like
        # code in isolation. The latter blocks the former when traced.
        return self.trace("bd 00 e0 bd 01 e0 60", {
            0xe000: table, 0xd00f: "ea a9 20 c0 c0 60", 0xc0c0: "60"}).mem.prg

    def test_revalidate_competing_static_pointers(self):
        prg = self.pointer_fixture()
        guesses = nestrace.ptr_tables(nestrace.trace(prg))
        self.assertEqual(guesses, {0xd010, 0xd011, 0xd020})
        original = nestrace.trace(prg, extra=sorted(guesses))
        p = nestrace.trace_with_pointers(prg, "nrom", [])
        self.assertEqual(p.rejected_pointers, {0xd010: 0xd011})
        self.assertEqual(p.static, {0xd011, 0xd020})
        self.assertEqual(p.extra, p.static)
        self.assertEqual(p.code, original.code)
        self.assertEqual(p.calls, original.calls)
        self.assertIn(0xc0c0, p.calls)
        self.assertFalse(p.warnings)

    def test_pointer_conflict_with_explicit_or_fallthrough_entry(self):
        for prg, extra in ((self.pointer_fixture(), [0xd010, 0xd011]),
                           (self.pointer_fixture("0f d0 10 d0 11 d0 20 d0"), [])):
            p = nestrace.trace_with_pointers(prg, "nrom", extra)
            self.assertFalse(p.rejected_pointers)
            self.assertIn(0xd010, p.extra)
            self.assertIn("overlapping instruction at $D010", p.warnings)

    def test_inline_word_reader_resumes_after_literal(self):
        reader = ("8d 01 01 68 85 06 68 85 07 a0 01 b1 06 85 04 c8 b1 06 85 05 "
                  "38 98 65 06 85 06 a5 07 69 00 85 07 ad 01 01 6c ")
        for ptr in ("06", "04"):
            p = self.trace("20 00 c2 10 d0 a9 01 60", {0xc200: reader + ptr + " 00"})
            if ptr == "04":
                self.assertIn(0xc200, p.engines)
                self.assertIn(0xd010, p.code)
                continue
            self.assertNotIn(0xd010, p.code)
            self.assertEqual(p.inline_cont, {0xc000: 0xc005})
            self.assertIn(0xc005, p.code)
            native = {a: lines for a, lines, _ in Translator(p, False).translate()}
            self.assertEqual(native[0xc000][-1], ("JP", 0xc200))

    def test_pointer_inside_leaf_call(self):
        for leaf, safe in (("a6 02 10 02 4a 60 60", True), ("68 60", False),
                           ("d0 fe 60", False), ("20 10 d0 60", False)):
            with self.subTest(leaf=leaf):
                prg = self.trace("bd 00 e0 bd 01 e0 60", {
                    0xe000: "21 d0 30 d0", 0xd030: "f0 ee 60",
                    0xd020: "20 84 f6 60", 0xf684: leaf}).mem.prg
                p = nestrace.trace_with_pointers(prg, "nrom", [])
                self.assertEqual(bool(p.alternates), safe)
                if safe:
                    native = {a: lines for a, lines, _ in Translator(p, False).translate()}
                    self.assertEqual(native[0xd020][-1], ("JP", 0xd023))
                    self.assertIn(0xd021, native)

    def test_native_pointer_and_embedded_return(self):
        prg = self.trace("bd 00 e0 bd 01 e0 60", {
            0xe000: "10 d0 20 d0", 0xd010: "f0 0f 60", 0xd020: "a9 60 60"}).mem.prg
        p = nestrace.trace_with_pointers(prg, "nrom", [])
        self.assertEqual(p.alternates, {0xd020: 0xd021})
        self.assertFalse(p.warnings)
        self.assertIn(0xd022, p.labels)
        for multi in (False, True):
            native = {a: lines for a, lines, _ in Translator(p, multi).translate()}
            self.assertEqual(native[0xd020][-1], ("JP", 0xd022))
            self.assertEqual(native[0xd021][-1], "ret")
        # With no proven pointer provenance, keep the diagnostic.
        supplied = nestrace.trace_with_pointers(prg, "nrom", [0xd010, 0xd020])
        self.assertFalse(supplied.alternates)
        self.assertIn("overlapping instruction at $D020", supplied.warnings)

    def test_conditional_entry_inside_store(self):
        # A table names BCS within STX $04B0. The carry-set path must
        # branch to $D027 and the carry-clear path joins at $D023.
        prg = self.trace("bd 00 e0 bd 01 e0 60", {
            0xe000: "21 d0 30 d0", 0xd030: "f0 ee 60",
            0xd020: "8e b0 04 98 ea ea ea 60"}).mem.prg
        p = nestrace.trace_with_pointers(prg, "nrom", [])
        self.assertEqual(p.alternates, {0xd020: 0xd021})
        native = {a: lines for a, lines, _ in Translator(p, False).translate()}
        self.assertEqual(native[0xd020][-1], ("JP", 0xd023))
        self.assertIn(("JPCC", "c", 0xd027), native[0xd021])

    def test_native_pointer_store_and_sbc_alias(self):
        for kind, data, handler in (("mmc3", "8d c9 fd", "call mm_e001"),
                                    ("mmc3", "8e 01 80", "call mm_8001"),
                                    ("mmc1", "8d d0 66", "call wram_wa"),
                                    ("nrom", "ad eb 83", None)):
            with self.subTest(data=data):
                prg = self.trace("bd 00 e0 bd 01 e0 60", {
                    0xe000: "10 d0 20 d0", 0xd010: "90 0f 60",
                    0xd020: data + " 60", 0xd089: "60"}).mem.prg
                ram = kind == "mmc1"
                p = nestrace.trace_with_pointers(prg, kind, [], has_wram=ram)
                self.assertEqual(p.alternates, {0xd020: 0xd021})
                self.assertFalse(p.warnings)
                native = {a: lines for a, lines, _ in Translator(p, True, ram).translate()}
                self.assertEqual(native[0xd020][-1], ("JP", 0xd023))
                if handler: self.assertIn(handler, native[0xd020])
                else: self.assertIn("sbc a,131", native[0xd021])
                if ram:
                    self.assertIn(("JPCC", "nz", 0xd089), native[0xd021])
                    unmapped = nestrace.trace_with_pointers(prg, kind, [])
                    self.assertIn("overlapping instruction at $D020", unmapped.warnings)

    def test_mmc3_branch_reads_flags_from_either_path(self):
        prg = self.trace("bd 00 e0 bd 01 e0 60", {
            0xe000: "10 d0 20 d0", 0xd010: "90 0f 60",
            0xd020: "8d c9 fd d0 03 a9 01 60 a9 02 60"}).mem.prg
        p = nestrace.trace_with_pointers(prg, "mmc3", [])
        self.assertIn(0xd023, p.labels)
        native = {a: lines for a, lines, _ in Translator(p, True).translate()}
        self.assertIn("ld d,l", native[0xd021])
        self.assertEqual(native[0xd023], ["inc d", "dec d", ("JPCC", "nz", 0xd028)])

    def test_mmc3_alternate_in_switchable_slot(self):
        for data, safe in (("8d c9 fd", True), ("8e 01 80", False), ("8d 01 a0", False)):
            with self.subTest(data=data):
                prg = self.trace("60", {0x8010: "f0 0f 60", 0x8020: data + " 60"}).mem.prg
                p = nestrace.trace(prg, "mmc3", [0x18010, 0x18020], inferred={0x18020})
                self.assertEqual(bool(p.alternates), safe)
                self.assertEqual("overlapping instruction at $18020" in p.warnings, not safe)

    def test_two_inferred_entries_need_independent_fallthrough(self):
        for prefix, safe in (("ea c8", True), ("60 c8", False), ("ea 48", False)):
            with self.subTest(prefix=prefix):
                prg = self.trace("60", {0xd01e: prefix + " b9 15 07 60"}).mem.prg
                guesses = [0xd021, 0xd020, 0xd01f]
                p = nestrace.trace(prg, "nrom", guesses + [0xd01e], inferred=set(guesses))
                self.assertEqual(bool(p.alternates), safe)
                self.assertEqual("overlapping instruction at $D020" in p.warnings, not safe)

    def test_unsafe_alternate_entries_still_warn(self):
        for data in ("a9 68 60", "a9 40 60", "8d a9 80 60", "a9 60 d0 02 ea ea 60"):
            with self.subTest(data=data):
                prg = self.trace("bd 00 e0 bd 01 e0 60", {
                    0xe000: "10 d0 20 d0", 0xd010: "f0 0f 60", 0xd020: data}).mem.prg
                p = nestrace.trace_with_pointers(prg, "nrom", [])
                self.assertFalse(p.alternates)
                self.assertIn("overlapping instruction at $D020", p.warnings)

    def test_retry_preserves_reconfirmed_pointer(self):
        prg = self.trace("60", {0xd010: "a9 e8 60", 0xd020: "a9 e8 60"}).mem.prg
        guesses = {0xd010, 0xd011, 0xd020, 0xd021}
        # A bank change in the first retry exposes the second pointer again.
        with patch.object(nestrace, "ptr_tables", side_effect=[guesses, set(), {0xd020}, set()]):
            p = nestrace.trace_with_pointers(prg, "nrom", [])
        self.assertEqual(p.rejected_pointers, {0xd010: 0xd011})
        self.assertIn(0xd020, p.static)
        self.assertIn("overlapping instruction at $D020", p.warnings)

    def test_pointer_retry_cannot_lose_native_code(self):
        prg = self.pointer_fixture()
        baseline = nestrace.trace(prg)
        conflict = nestrace.trace(prg, extra=[0xd010, 0xd011, 0xd020])
        trial = nestrace.trace(prg, extra=[0xd011, 0xd020])
        del trial.code[0xd020]
        with patch.object(nestrace, "trace", side_effect=[baseline, conflict, trial]):
            p = nestrace.trace_with_pointers(prg, "nrom", [])
        self.assertFalse(p.rejected_pointers)
        self.assertIn(0xd020, p.code)
        self.assertIn("overlapping instruction at $D010", p.warnings)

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

    def test_inc_return_in_nested_helper_skips_inline_byte(self):
        # Dragon Warrior 2 $FE97: PHA / PHP / JSR helper / TSX / INC $0105,X
        helper = "ba fe 05 01 d0 03 fe 06 01 60"
        p = self.trace("20 00 c2 c0 60", {0xc200: "48 08 20 00 c3 28 60", 0xc300: helper})
        self.assertEqual(p.inline_cont[0xc000], 0xc004)
        self.assertNotIn(0xc003, p.code)
        p = self.trace("20 00 c2 ea 60", {0xc200: "48 08 20 00 c3 28 60",
                                          0xc300: helper.replace("05 01", "04 01")})
        self.assertFalse(p.inline_cont)

    def test_return_carry_across_page_and_independent_entry(self):
        helper = ("85 26 84 25 68 85 21 68 85 22 85 27 a5 21 18 69 03 "
                  "85 28 90 02 e6 27 a5 27 48 a5 28 48 60")
        # JSR pushes $c2fe. The last argument is also an independent RTS.
        p = self.trace("4c fc c2", {0xc2fc: "20 00 c4 02 12 60 60", 0xc400: helper},
                       extra=[0xc301])
        self.assertEqual(p.inline_cont, {0xc2fc: 0xc302})
        self.assertIn(0xc301, p.code)
        self.assertIn(0xc302, p.labels)
        self.assertIn(0xc302, p.code)
        self.assertNotIn(0xc2ff, p.code)
        self.assertTrue(Translator(p, False).faithful)
        for bad in (helper.replace("90 02", "90 01"), helper.replace("e6 27", "e6 22"),
                    helper.replace("28", "27"), helper.replace("a5 28", "a5 21")):
            with self.subTest(bad=bad):
                p = self.trace("20 00 c2 ea ea ea 60", {0xc200: bad})
                self.assertFalse(p.inline_cont)
                self.assertIn(0xc003, p.code)

    def test_register_adjusted_return(self):
        for helper in ("68 85 16 68 85 17 a8 a5 16 18 69 02 aa 90 01 c8 98 48 8a 48 60",
                       "68 85 12 18 69 02 a8 68 85 13 69 00 48 98 48 a0 01 b1 12 60",
                       "68 85 12 18 69 02 a8 68 85 13 69 00 48 98 48 a5 16 48 20 00 c3 68 60"):
            with self.subTest(helper=helper):
                p = self.trace("20 00 c2 02 12 60", {0xc200: helper, 0xc300: "a0 02 b1 12 60"})
                self.assertEqual(p.inline_cont, {0xc000: 0xc005})
                self.assertNotIn(0xc003, p.code)
                self.assertIn(0xc005, p.code)
                self.assertFalse(p.warnings)

    def test_biased_table_base_after_loop_is_code(self):
        # LDA $C00A,X (table at $C00B) / DEX / BNE back / RTS: the RTS runs.
        p = self.trace("a2 03 bd 09 c0 ca d0 fa ea 60 02 1f", {})
        self.assertIn(0xc008, p.code)
        p = self.trace("a2 03 bd 08 c0 ca d0 fa 60 02 1f", {})
        self.assertIn(0xc008, p.code)
        # Data right after a store and branch back is still a table.
        p = self.trace("a2 03 bd 0a c0 85 10 e8 d0 f8 71 f2", {})
        self.assertNotIn(0xc00a, p.code)

    def test_rts_dispatcher_table_holds_case_minus_one(self):
        # Strider $C003: JMP to a routine that pushes the word and RTSes
        body = "0a a8 c8 c8 68 85 09 68 85 0a b1 09 f0 05 48 88 b1 09 48 60 68 68 60"
        p = self.trace("20 00 c2 ff ff 1f c1 00 00 2f c1 01 02",
                       {0xc200: "4c 10 c2", 0xc210: body, 0xc120: "ea 60", 0xc130: "ea 60"})
        self.assertEqual(p.tables[0xc000], [0xc120, 0xc130])
        self.assertIn(0xc130, p.code)
        self.assertNotIn(0xc003, p.code)

    def test_return_pushed_back_in_any_order(self):
        # Rod Land $DEE2 (H and L pushed between other work), Guardian Legend
        # $D5CC (reads the bytes, calls a helper, then adds)
        for helper, n in (("68 18 85 0c 69 07 85 0e 68 85 0d 69 00 48 a5 0e 48 a5 46 48 68 60", 7),
                          ("68 85 16 68 85 17 a0 01 b1 16 85 15 20 00 c3 a5 16 18 69 04 85 16 "
                           "90 02 e6 17 a5 17 48 a5 16 48 60", 4)):
            with self.subTest(helper=helper):
                p = self.trace("20 00 c2 " + "02 " * n + "60", {0xc200: helper, 0xc300: "60"})
                self.assertEqual(p.inline_cont, {0xc000: 0xc003 + n})
                self.assertNotIn(0xc003, p.code)
        # The carry never reaches the high byte: not a skip
        p = self.trace("20 00 c2 ea ea 60", {0xc200: "68 18 69 02 85 0e 68 48 a5 0e 48 60"})
        self.assertFalse(p.inline_cont)

    def test_shared_body_reads_then_adjusts_return(self):
        # Adventures of Lolo $DA54: entry stub joins the body, which reads
        # the inline word through the pulled PC before adding 2 to it.
        helper = ("85 1d a9 01 d0 00 85 18 86 1e 84 1f 68 85 0f 68 85 10 a0 01 b1 0f 85 13 "
                  "c8 b1 0f 85 14 a5 0f 18 69 02 85 0f 90 02 e6 10 a5 10 48 a5 0f 48 60")
        p = self.trace("20 00 c2 02 12 60", {0xc200: helper})
        self.assertEqual(p.inline_cont, {0xc000: 0xc005})
        self.assertNotIn(0xc003, p.code)
        p = self.trace("20 00 c2 02 12 60", {0xc200: helper.replace("69 02 85 0f", "69 02 85 11")})
        self.assertFalse(p.inline_cont)

    def test_mmc3_pair_selector_and_word_call(self):
        write = "8c 00 04 8c 00 80 8e 01 80 8d 00 04 "
        selector = ("8a 48 a2 10 8e 00 04 e6 20 a6 21 e6 21 ad 00 80 9d 00 01 "
                    "98 09 08 0a aa a9 06 05 22 a8 a9 10 " + write + "c8 e8 " +
                    write + "a9 00 85 20 68 aa 60")
        reader = ("68 85 30 68 85 31 48 a5 30 48 a0 02 b1 30 85 32 c8 b1 30 85 33 "
                  "a0 01 b1 30 a8 20 00 c3 20 00 c5 68 85 30 68 85 31 08 20 10 c5 "
                  "a9 04 a2 30 20 20 c5 28 6c 30 00")
        body = "01 00 a5 22 09 80 85 22 20 f0 c2 20 40 a0 20 00 c4 00 40 80 60"
        data = {0xc2f0: "a0 01 d0 0c", 0xc300: selector, 0xc400: reader,
                0xc500: "6c 32 00", 0xc510: "60", 0xc520: "18 75 00 95 00 90 02 f6 01 60",
                0x8040: "60", 0xe040: "60"}
        p = self.trace(body, data, "mmc3")
        self.assertEqual(p.xbank[0xc00b], {3})
        self.assertEqual(p.inline_cont[0xc00e], 0xc014)
        self.assertIn(0x18040, p.dispatch[0xc500])
        for bad in (selector.replace("c8 e8", "c8 ca"), selector.replace("05 22", "05 21")):
            p = self.trace(body, {**data, 0xc300: bad}, "mmc3")
            self.assertFalse(nestrace._mmc3_pair_setters(p.code, p.mem)[0])

        # Lose the mapping across a call. A long leaf in the selected pair
        # competes with a store operand in the wrong slot.
        restore = "8a 48 a2 10 8e 00 04 e6 20 c6 21 a6 21 bc 00 01 4c 13 c3"
        body = "01 00 a5 22 09 80 85 22 20 f0 c2 20 10 d0 20 40 a0 20 00 c6 60"
        leaf = "60 a2 03 ca d0 fd " + "ea " * 48 + "60"
        data = {**data, 0xc600: restore, 0x803f: "8d 20 03 60 60", 0xe03f: leaf}
        p = self.trace(body, data, "mmc3")
        self.assertIsNone(p.xbank[0xc00e])
        self.assertIn(0x4a040, p.code)
        self.assertNotIn(0x1a040, p.code)
        explicit = self.trace(body, data, "mmc3", [0x1a040])
        self.assertIn(0x1a040, explicit.code)
        for change in ({0xc600: "60"}, {0xe03f: leaf.replace("d0 fd", "d0 fc")}):
            p = self.trace(body, {**data, **change}, "mmc3")
            self.assertNotIn(0x4a040, p.code)
            self.assertIn(0x1a040, p.code)

    def test_independent_mmc3_slots_with_cached_selector(self):
        body = "a9 80 85 11 8d 00 80 20 00 c2 20 00 80 20 07 c2 4c 00 a0"
        data = {
            0xc200: "a9 00 a2 06 4c 00 c3 a9 01 a2 07 4c 00 c3",
            0xc300: "86 10 95 20 8a 05 11 8d 00 80 b5 20 8d 01 80 60",
            0x8000: "60", 0xa000: "60",
        }
        p = self.trace(body, data, "mmc3")
        self.assertEqual(p.xbank[0xc00a], {0})
        self.assertEqual(p.xbank[0xc010], {1})
        self.assertTrue({0x18000, 0x2a000} <= p.code.keys())
        # A second entry can bypass the selector. A changed reload
        # address or a non-mode bit also invalidates the proof.
        p = self.trace(body, data, "mmc3", extra=[0xc00a])
        self.assertIsNone(p.xbank.get(0xc00a))
        bad = {**data, 0xc300: data[0xc300].replace("b5 20", "b5 21")}
        self.assertIsNone(self.trace(body, bad, "mmc3").xbank.get(0xc00a))
        self.assertIsNone(self.trace(body.replace("a9 80", "a9 01"), data, "mmc3").xbank.get(0xc00a))

    def test_inline_mmc3_pair_via_direct_jump(self):
        body = "20 00 c2 00 00 80 20 00 c3 00 00 a0 60"
        data = {
            0xc200: "4c 00 c3",
            0xc300: ("85 26 84 25 68 85 21 68 85 22 85 27 a5 21 18 69 03 "
                     "85 28 90 02 e6 27 a5 27 48 a5 28 48 a0 01 b1 21 85 20 "
                     "c8 b1 21 85 23 c8 b1 21 85 24 ad 00 80 48 a5 20 20 00 c4 "
                     "a4 25 a5 26 20 00 c5 68 20 00 c4 60"),
            0xc400: "a0 06 8c 00 80 0a 8d 01 80 09 01 c8 8c 00 80 8d 01 80 60",
            0xc500: "6c 23 00", 0x8000: "60", 0xa000: "60",
        }
        p = self.trace(body, data, "mmc3")
        self.assertEqual(p.inline_cont, {0xc000: 0xc006, 0xc006: 0xc00c})
        self.assertEqual(set(p.dispatch[0xc500]), {0x18000, 0x2a000})
        self.assertTrue({0x18000, 0x2a000} <= p.code.keys())
        self.assertFalse(p.warnings)
        for addr, bad in [(0xc400, data[0xc400].replace("09 01", "09 02")),
                          (0xc500, "6c 24 00"), (0xc300, data[0xc300].replace("85 24", "85 20"))]:
            with self.subTest(bad=bad):
                p = self.trace(body, {**data, addr: bad}, "mmc3")
                self.assertNotIn(0xc500, p.dispatch)
                self.assertIn(0xc00c, p.code)

        # A saved pair ID and matching restore allow the tracer to
        # recover a lost slot. A known split mapping still takes priority.
        data[0xc300] = data[0xc300].replace("68 20 00 c4 60", "85 20 68 20 00 c4 a5 20 60")
        data.update({0x8000: "00", 0x8020: "60", 0xa020: "60"})
        for load, expected in [("a5 77", {1}), ("a9 00", {0})]:
            with self.subTest(load=load):
                data[0x8010] = "a0 07 8c 00 80 " + load + " 8d 01 80 20 20 a0 60"
                p = self.trace("20 00 c2 00 10 80 60", data, "mmc3")
                self.assertEqual(p.xbank[0x1801a], expected)
        data[0x8000] = "ff"
        data[0x8010] = "a0 07 8c 00 80 a5 77 8d 01 80 20 20 a0 60"
        p = self.trace("20 00 c2 00 10 80 60", data, "mmc3")
        self.assertIsNone(p.xbank[0x1801a])

    def test_mmc3_inline_table_through_jump_stub(self):
        body = "20 00 c2 10 d0 20 d0 02"
        data = {0xc200: "4c 00 c3",
                0xc300: "0a a8 c8 68 85 10 68 85 11 b1 10 48 c8 b1 10 85 11 68 85 10 6c 10 00"}
        p = self.trace(body, data, "mmc3")
        self.assertEqual(p.tables[0xc000], [0xd010, 0xd020])
        self.assertNotIn(0xc003, p.code)
        tr = Translator(p, False)
        self.assertIn(0xc303, tr.engine_body)
        native = {a: lines for a, lines, _ in tr.translate()}
        self.assertEqual(native[0xc000][-1], ("JP", 0xc200))
        data[0xc300] = data[0xc300].replace("6c 10", "6c 20")
        self.assertFalse(self.trace(body, data, "mmc3").engines)
        # Adventure Island 3 keeps the low byte in X.
        data[0xc300] = "0a a8 c8 68 85 10 68 85 11 b1 10 aa c8 b1 10 85 11 86 10 6c 10 00"
        p = self.trace(body, data, "mmc3")
        self.assertEqual(p.tables[0xc000], [0xd010, 0xd020])
        self.assertIn(0xc200, p.engines)
        data[0xc300] = data[0xc300].replace("86 10", "86 20")
        self.assertFalse(self.trace(body, data, "mmc3").engines)

    def test_inline_address_and_string(self):
        # Three Stooges $B3A3: JSR / .word $21EB / "Licensed by" / 0
        r = ("a6 25 e8 68 85 0d 68 85 0e a0 02 b1 0d 9d 00 02 e8 88 b1 0d 9d 00 02 e8 "
             "18 a5 0d 69 03 85 0d 90 02 e6 0e a0 00 b1 0d f0 08 c8 9d 00 02 e8 4c 25 c2 "
             "84 0f 98 a4 25 0a 6a 99 00 02 86 25 a5 0f 18 65 0d a8 a5 0e 69 00 48 98 48 60")
        body = "20 00 c2 eb 21 41 00 60"
        p = self.trace(body, {0xc200: r})
        self.assertEqual(p.inline_cont, {0xc000: 0xc007})
        self.assertNotIn(0xc003, p.code)
        self.assertIn(0xc007, p.code)
        for bad in (r.replace("69 03", "69 02"), r.replace("65 0d a8", "65 0e a8")):
            self.assertFalse(self.trace(body, {0xc200: bad}).inline_cont)

    def test_inline_bytes_at_unknown_bank_call(self):
        # WCW $C91F: JSR $8011 / .word, bank unknown; the routine's helper
        # moves the return with TSX / STA $0103,X
        data = {0x8010: "20 00 c3 60", 0xc300: "ba bd 03 01 18 69 02 9d 03 01 60"}
        body = "20 10 80 d2 90 60"
        p = self.trace(body, data, "mmc3", extra=[0x18010])
        self.assertEqual(p.inline_cont, {0xc000: 0xc005})
        self.assertNotIn(0xc003, p.code)
        # another bank traced there that skips nothing: no guess
        p = self.trace(body, {**data, 0xa010: "60"}, "mmc3", extra=[0x18010, 0x28010])
        self.assertFalse(p.inline_cont)

    def test_learned_entry_inside_called_routine_keeps_ret(self):
        # Monopoly $C804 inside JSR $C7F4
        code = {0xc200: "ea ea ea 60", 0xc300: "ea 60"}
        body = "a2 1f 9a 20 00 c2 4c 06 c0"        # LDX #$1F / TXS
        p = self.trace(body, code, extra=[0xc202])
        self.assertIn(0xc203, p.stack_switch_rts)
        tr = Translator(p, False)
        self.assertFalse(tr.faithful)
        self.assertEqual(tr.ret_lines(0xc203, "RTS", 0), ["ret"])
        # no JSR reaches $C300: its return is on the 6502 stack
        tr = Translator(self.trace(body, code, extra=[0xc202, 0xc300]), False)
        self.assertTrue(tr.faithful)
        self.assertEqual(tr.ret_lines(0xc301, "RTS", 0), ["jp rts_sw"])

    def test_inline_ppu_records(self):
        # Two-byte addresses may contain either delimiter. $FE starts
        # another record and only a payload $FF returns to the caller.
        direct = ("68 85 10 68 85 11 a0 01 ae 02 20 c8 b1 10 8d 06 20 "
                  "88 b1 10 8d 06 20 c8 c8 b1 10 c8 c9 fe b0 05 8d 07 20 "
                  "90 f4 c9 ff d0 e2 88 98 18 65 10 a8 a9 00 65 11 48 98 48 60")
        body = "20 00 c2 ff 20 02 fe fe 21 12 ff 60"
        p = self.trace(body, {0xc200: direct})
        self.assertEqual(p.inline_cont, {0xc000: 0xc00b})
        self.assertNotIn(0xc003, p.code)
        self.assertIn(0xc00b, p.code)
        self.assertTrue(Translator(p, False).faithful)
        self.assertFalse(p.warnings)
        # A mode switch may select a buffer writer with the same format.
        queued = ("68 85 10 68 85 11 a0 01 a6 19 86 1a b1 10 c8 9d 01 04 "
                  "b1 10 c8 9d 02 04 b1 10 c8 c9 fe b0 07 9d 03 04 e8 4c 1f c2 "
                  "48 8a 38 e5 1a a6 1a 9d 00 04 18 65 1a 69 03 aa 68 c9 ff "
                  "d0 cf 86 19 88 98 18 65 10 a8 a9 00 65 11 48 98 48 60")
        switch = "a5 12 f0 03 4c 00 c3 " + queued
        p = self.trace(body, {0xc200: switch, 0xc300: direct})
        self.assertEqual(p.inline_cont, {0xc000: 0xc00b})
        self.assertFalse(self.trace(body, {0xc200: switch, 0xc300: "60"}).inline_cont)
        for bad in (direct.replace("65 11", "65 12"), direct.replace("90 f4", "90 f5")):
            self.assertFalse(self.trace(body, {0xc200: bad}).inline_cont)
        p = self.trace("20 00 c2 ea ea 60", {0xc200: direct})
        self.assertFalse(p.inline_cont)
        self.assertIn(0xc003, p.code)

    def test_ppu_pointer_is_not_a_record(self):
        direct = ("68 85 10 68 85 11 a0 01 b1 10 85 14 c8 b1 10 85 15 "
                  "ae 02 20 a0 00 c8 b1 14 8d 06 20 88 b1 14 8d 06 20 "
                  "c8 c8 b1 14 c8 c9 fe b0 05 8d 07 20 90 f4 c9 ff d0 e2 "
                  "a5 10 18 69 02 85 10 a5 11 69 00 85 11 a5 11 48 a5 10 48 60")
        p = self.trace("20 00 c2 02 d0 60", {0xc200: direct})
        self.assertEqual(p.inline_cont, {0xc000: 0xc005})
        self.assertIn(0xc005, p.code)
        self.assertNotIn(0xc003, p.code)
        self.assertFalse(p.warnings)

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

        # A TXS reached at two depths is no conflict: the 6502 stack decides.
        p = self.trace("f0 01 48 9a 20 00 c2 60", switch)
        tr = Translator(p, False)
        self.assertTrue(tr.faithful)
        self.assertFalse(tr.warn)

    def test_switched_return_discards_provisional_conflict(self):
        p = self.trace("ba 20 00 c2 f0 01 48 60", {0xc200: "a2 f0 9a 60"})
        self.assertIn(0xc007, p.stack_switch_rts)
        self.assertNotIn(0xc007, p.stack_conflicts)
        self.assertFalse(p.warnings)
        self.assertEqual(Translator(p, False).ret_lines(0xc007, "RTS", 0), ["jp rts_sw"])

    def test_dispatch_to_its_own_rts_returns(self):
        # entry $C207 + 1 is the PHA/PHA/RTS itself: the lookup enters at _d, a plain return
        p = self.trace("a2 02 20 00 c2 60", {0xc200: "bd 11 c2 48 bd 10 c2 48 60",
                                             0xc210: "07 c2 1f c2", 0xc220: "60"})
        tr = Translator(p, False)
        self.assertEqual(tr.ret_lines(0xc208, "RTS", tr.rts_depth(0xc208)), ["jp rts_sw", ("LABEL",), "ret"])

    def test_jmp_table_slot_is_not_a_task_entry(self):
        # Ivan Ironman: JSR $8000 / JMP ($22) into a JMP table; with TSX in
        # the ROM the slot's routine still returns through its Z80 frame
        data = {0xc300: "6c 10 00", 0xc400: "4c 10 c5 4c 20 c5", 0xc510: "60", 0xc520: "60"}
        p = self.trace("ba 20 00 c3 60", data, extra=[0xc400, 0xc403])
        self.assertNotIn(0xc510, p.stack_switch_rts)
        self.assertNotIn(0xc520, p.stack_switch_rts)
        p = self.trace("ba 20 00 c3 60", {**data, 0xc403: "ea ea ea"}, extra=[0xc400])
        self.assertIn(0xc510, p.stack_switch_rts)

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

    def test_indexed_stack_save_and_restore(self):
        body = "a2 09 b5 0d 48 ca 10 fa 20 10 d0 a2 00 68 95 0d e8 e0 0a d0 f8 60"
        p = self.trace(body, {})
        self.assertEqual(p.data_stack, {0xc004, 0xc00d})
        self.assertEqual(p.depth[0xc015], 0)
        self.assertFalse(p.warnings)
        for altered in (body.replace("e0 0a", "e0 09"), body.replace("95 0d", "95 0e"),
                        body.replace("20 10 d0", "48 ea ea"), body.replace("d0 f8", "d0 f9")):
            self.assertFalse(self.trace(altered, {}).data_stack)
        for target in (0xc002, 0xc004, 0xc00d):
            self.assertFalse(self.trace(body, {}, extra=[target]).data_stack)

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
        # The handler drops its frame and waits for the next NMI at a JMP to
        # itself: the 6502 stack decides, and that JMP is an idle point.
        p = self.trace("4c 00 c0", {0xc100: "a2 28 9a 4c 03 c1"})
        tr = Translator(p, False)
        self.assertTrue(tr.faithful)
        lines = {a: l for a, l, _ in tr.translate()}
        self.assertIn("call txs_rt", lines[0xc102])
        self.assertEqual(lines[0xc103], ["ld hl,49411", "jp spin_wait"])

    def test_handle_window(self):
        # The PCs pushed for interrupted code: no instruction starts there, at
        # $8000 or above, not at $FFxx, and in filler bytes if there are any.
        p = self.trace("4c 00 c0", {0xfef8: "01 02 03 04 05 06 07 08"})
        self.assertEqual(handle_window(p), 0xfef0)
        code = self.trace("4c f0 fe", {0xfef0: "a9 01 a9 02 a9 03 a9 04 a9 05 4c f0 fe"})
        self.assertEqual(handle_window(code), 0xfee8)
        full = self.trace("4c 00 c0", {0x8000: bytes(range(256)).hex() * 0x7e, 0xfe00: bytes(range(256)).hex()})
        self.assertEqual(handle_window(full), 0xfef8)

    def test_wait_loops(self):
        # The runtime gets the 6502 PC of each wait; one inside the NMI handler
        # (Bucky O'Hare $FBD9) has its own entry.
        p = self.trace("a5 10 f0 fc c6 10 4c 00 c0", {0xc100: "e6 10 a5 11 d0 fc 40"})
        lines = {a: l for a, l, _ in Translator(p, False, force_faithful=True).translate()}
        self.assertEqual(lines[0xc000][:2], ["ld hl,49152", "call idle_poll"])
        self.assertEqual(lines[0xc102][:2], ["ld hl,49410", "call idle_hnd"])

    def test_always_taken_branch(self):
        # LDA #1 / BNE: what follows is data. Should the branch not be taken
        # after all, on at the next PC and not in whatever code comes after it.
        p = self.trace("a9 01 d0 02 02 02 60", {})
        self.assertNotIn(0xc004, p.code)
        lines = {a: l for a, l, _ in Translator(p, False).translate()}
        self.assertEqual(lines[0xc002][-2:], ["ld hl,49156", "jp dyn_jump"])
        # BEQ / BNE, but a BCC enters at the BNE with any Z (Little Samson $80A2)
        p = self.trace("a5 10 f0 06 d0 04 a9 02 85 11 a5 12 90 f6 60", {})
        self.assertIn(0xc006, p.code)
        self.assertNotIn(0xc004, p.nofall)

    def test_dispatcher_behind_a_jmp(self):
        # Bionic Commando $C727: JSR $D6A0 / words, $D6A0 is a JMP in a vector table
        body = "0a a8 c8 68 85 17 68 85 18 b1 17 aa c8 b1 17 86 19 85 1a 6c 19 00"
        p = self.trace("20 00 c2 10 d0 20 d0", {0xc200: "4c 10 c2", 0xc210: body}, "mmc1")
        self.assertEqual(p.tables[0xc000], [0xd010, 0xd020])
        self.assertNotIn(0xc003, p.code)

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
        # A routine that a separate interrupt calls consumes the pointer, outside
        # the local dispatcher walk and the handler's own JMP (ptr). Only the
        # pointer scan can recover this target.
        body = "a9 00 85 10 a9 d0 85 11 60"
        irq = {0xc100: "20 80 c1 40", 0xc180: "6c 10 00"}
        p = self.trace(body, {**irq, 0xd000: "a9 01 80 00 ea 60"})
        self.assertNotIn(0xd000, p.code)
        self.assertNotIn(0xd000, nestrace.ptr_tables(p))
        p = self.trace(body, {**irq, 0xd000: "a9 01 1a 60"})
        self.assertNotIn(0xd000, p.code)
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

    def test_ram_nmi_vector_install(self):
        # JMP $D050 written to the RAM NMI vector $07FD (Dudes With Attitude)
        p = self.trace("a9 4c 8d fd 07 a9 50 8d fe 07 a9 d0 8d ff 07 4c 0f c0",
                       {0xd050: "40", 0xfffa: "fd 07 00 c0 00 c1"})
        self.assertEqual(p.nmi_handlers, {0xd050})
        self.assertIn(0xd050, p.code)
        self.assertIn(0xd050, p.nmi_body)

    def test_nmi_vector_in_switchable_window(self):
        # Bases Loaded 2 $85F0: the bank mapped when the NMI comes decides. The
        # handler is traced in the banks where the vector points at a PHA.
        p = self.trace("4c 00 c0", {0x8010: "48 68 40", 0xfffa: "10 80"}, "uxrom")
        self.assertEqual((p.nmi_window, p.nmis), (0x8010, [0x18010]))
        self.assertIn(0x18012, p.code)
        # MMC1 in 32K mode: another bank pair has another vector (Sesame Street ABC)
        prg = bytearray(0x10000)
        prg[0xc000:0xc003] = b"\x4c\x00\xc0"
        prg[0xc100] = 0x40
        prg[0xfffa:0x10000] = bytes.fromhex("00c100c000c1")
        prg[0x7ffa:0x7ffc] = prg[0xfffa:0xfffc]
        self.assertFalse(nestrace.trace(bytes(prg), "mmc1").nmi_live)
        prg[0x7ffa:0x7ffc] = bytes.fromhex("ecfc")
        self.assertTrue(nestrace.trace(bytes(prg), "mmc1").nmi_live)

    def test_pushed_return_before_jmp_indirect_is_a_call(self):
        # LDA #$C0 / PHA / LDA #$08 / PHA / JMP ($0010): its RTS comes back at $C009
        p = self.trace("a9 c0 48 a9 08 48 6c 10 00 60", {})
        self.assertEqual(p.ind_call, {0xc006: 0xc009})
        self.assertIn(0xc009, p.code)

    def test_borrowed_stack_pointer_is_no_task_switch(self):
        # TSX / STX $10 / LDX #$1F / TXS / PLA / STA $2007 / LDX $10 / TXS / RTS
        # (Konami's VRAM buffer in page 1, Zen $CD33)
        p = self.trace("20 00 c2 60", {0xc200: "ba 86 10 a2 1f 9a 68 8d 07 20 a6 10 9a 60"})
        self.assertNotIn(0xc20d, p.stack_switch_rts)
        self.assertFalse(p.stack_conflicts)

    def test_no_nmi_inside_a_bank_write(self):
        # LDA #6 / STA $8000 / LDA $10 / STA $8001 (Sword Master $FFD1)
        p = self.trace("4c 00 e0", {0xe000: "a9 06 8d 00 80 a5 10 8d 01 80 60"}, "mmc3")
        out = [x for _, lines, _ in Translator(p, True).translate() for x in lines]
        di, write = out.index("di"), out.index("call mm_8001")
        self.assertLess(di, write)
        self.assertEqual(out[write + 1], "ei")
        # a constant bank number needs no protection
        p = self.trace("4c 00 e0", {0xe000: "a9 06 8d 00 80 a9 03 8d 01 80 60"}, "mmc3")
        out = [x for _, lines, _ in Translator(p, True).translate() for x in lines]
        self.assertNotIn("di", out[:out.index("call mm_8001")])


if __name__ == "__main__":
    unittest.main()
