from collections import Counter
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import learn_jumps as learn
from nestrace import Mem


class LearnJumps(unittest.TestCase):
    def test_failed_group_keeps_candidates_that_pass_alone(self):
        mem = Mem(bytes([0xea]) * 0x10000, "uxrom")
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            rom, entries = out / "fixture.nes", out / "entries.txt"
            rom.write_bytes(b"fixture")
            run = out / ".learn0"
            run.mkdir()
            hits = Counter({(0, 0x8100): 2, (1, 0x8100): 9})
            attempts = []
            def build(*args, **kwargs):
                group = kwargs.get("candidates", [])
                if group: attempts.append(group)
                return mem, set(group), {"new warning"} if len(group) > 1 else set()
            def measure(path, *args, **kwargs):
                if path == out: return [hits]
                (path / ".learn0").mkdir(exist_ok=True)
                (path / ".learn0/misses.txt").write_text("0 33024 2\ndone 0\n")
                return [Counter({(0, 0x8100): 2})]
            with patch.dict(learn.os.environ, LEARN_UNRESOLVED="0"), \
                    patch.object(learn, "entry_path", return_value=entries), \
                    patch.object(learn, "measure", side_effect=measure), \
                    patch.object(learn, "save_edges", return_value={(0, 0x8100), (1, 0x8100)}), \
                    patch.object(learn.nes2msxtr, "build", side_effect=build):
                learn.main(rom, out)
            self.assertEqual(attempts, [[0x28100, 0x18100], [0x28100], [0x18100]])
            self.assertEqual(entries.read_text(), "1 8100\n")

    def test_routine_maps_a_miss_to_its_called_entry(self):
        rom = bytearray([0xea]) * 0x8000
        rom[0x0010:0x0013] = bytes([0x20, 0x00, 0xc1])   # JSR $C100
        rom[0x4105] = 0x60                                  # RTS at $C105
        mem = Mem(bytes(rom), "nrom")
        jsrs = {0xc100}
        self.assertEqual(learn.routine(mem, jsrs, 0xc103), 0xc100)
        self.assertEqual(learn.routine(mem, jsrs, 0xc100), 0xc100)
        self.assertIsNone(learn.routine(mem, jsrs, 0xc107))   # past the RTS
        rom[0x4102] = 0x4c                                  # JMP $EAEA: $C103 is mid-operand
        self.assertIsNone(learn.routine(Mem(bytes(rom), "nrom"), jsrs, 0xc103))

    def test_trial_requires_execution_in_the_observed_bank(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            (out / "game.lbl").write_text(
                "dj_miss: equ $da01\ndj_key: equ $da02\ncrash: equ $da03\n"
                "probe_0_18100: equ $0100\nprobe_1_28100: equ $0200\n"
                "probe_2_28100: equ $0300\n")
            run = out / ".learn0"
            run.mkdir()
            (run / "unverified.txt").write_text("")

            def replay(*args, **kwargs):
                self.assertEqual(kwargs["env"]["NES2MSX_VERIFY"],
                                 "{1 33024} {512 1 1 33024 768 2 1 33024}")
                (run / "misses.txt").write_text("done 0\n")

            with patch.dict(learn.os.environ, DISCOVER_POKES=""), \
                    patch.object(learn.subprocess, "run", side_effect=replay), \
                    self.assertRaisesRegex(SystemExit, "Native execution not confirmed"):
                learn.measure(out, "fixture.rom", "10", verify=[{(1, 0x8100)}, set()])

    def test_persistent_target_sets_keep_banks_and_roms_separate(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            for i in range(2):
                run = out / f".learn{i}"
                run.mkdir()
                (run / "edges.txt").write_text(f"-1 49152 {i} 33024 3\n")
            self.assertEqual(learn.save_edges(out, "first", 2), {(0, 33024), (1, 33024)})
            learn.save_edges(out, "first", 1)
            learn.save_edges(out, "second", 1)
            self.assertEqual((out / "jumps.first.csv").read_text().splitlines()[1:],
                             ["-1,c000,0,8100,6", "-1,c000,1,8100,3"])
            self.assertEqual((out / "jumps.second.csv").read_text().splitlines()[1:],
                             ["-1,c000,0,8100,3"])

    def test_hang_outside_runtime_crash_handler(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            (out / "game.lbl").write_text("dj_miss: equ $da01\ndj_key: equ $da02\ncrash: equ $da03\n")
            def halted(*args, **kwargs):
                run = out / ".learn0"
                run.mkdir()
                (run / "misses.txt").write_text("0 49152 10\ndone 0\n")
                (run / "omsx.log").write_text("warning: DI; HALT detected, which means a hang.")
            with patch.object(learn.subprocess, "run", side_effect=halted), \
                    self.assertRaisesRegex(SystemExit, "CPU hang"):
                learn.measure(out, "fixture.rom", "10")

    def test_only_observed_unresolved_destinations(self):
        mem = Mem(bytes([0xea]) * 0x10000, "uxrom")
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            rom, entries = out / "fixture.nes", out / "entries.txt"
            rom.write_bytes(b"fixture")
            def build(*args, **kwargs):
                if "unresolved" in kwargs:
                    kwargs["unresolved"].update([0x8123, 0x8456])
                    return mem, set(), {"bank warning"}
                self.assertEqual(kwargs["candidates"], [0x38123])
                return mem, {0x38123}, {"bank warning"}
            hits = Counter({(0, 0x8200): 90, (2, 0x8123): 5})
            with patch.dict(learn.os.environ, LEARN_UNRESOLVED="1"), \
                    patch.object(learn, "entry_path", return_value=entries), \
                    patch.object(learn, "measure", return_value=[hits]), \
                    patch.object(learn, "save_edges", return_value=set()), \
                    patch.object(learn.nes2msxtr, "build", side_effect=build), \
                    self.assertRaisesRegex(SystemExit, "No warnings resolved"):
                learn.main(rom, out)
            self.assertFalse(entries.exists())

    def test_mapper_keys(self):
        rom = bytes([0xea]) * 0x10000
        mem = Mem(rom, "mmc3")
        self.assertEqual(learn.entry(learn.target(mem, 6, 0xa123)), "6 a123")
        self.assertEqual(learn.entry(learn.target(mem, 6, 0xc123)), "- c123")
        self.assertIsNone(learn.target(mem, 8, 0x8123))
        self.assertIsNone(learn.target(mem, 0, 0x6000))
        self.assertEqual(learn.entry(learn.target(Mem(rom, "axrom"), 1, 0xc123)), "1 c123")
        self.assertIsNone(learn.target(Mem(bytes(0x4000), "nrom"), 0, 0xc123))

    def test_trial_rejection_preserves_entries(self):
        mem = Mem(bytes([0xea]) * 0x4000, "nrom")
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder)
            rom, entries = out / "fixture.nes", out / "entries.txt"
            rom.write_bytes(b"fixture")
            entries.write_bytes(b"- c000")
            before = (mem, {0xc000}, set())
            for trial in [(mem, {0xc000}, set()), (mem, {0xd000}, set()),
                          (mem, {0xc000, 0xd000}, {"new warning"})]:
                with patch.object(learn, "entry_path", return_value=entries), \
                        patch.object(learn, "measure", return_value=[Counter({(0, 0xd000): 5})]), \
                        patch.object(learn, "save_edges", return_value={(0, 0xd000)}), \
                        patch.object(learn.nes2msxtr, "build", side_effect=[before, trial]), \
                        self.assertRaisesRegex(SystemExit, "Entries unchanged"):
                    learn.main(rom, out)
                self.assertEqual(entries.read_bytes(), b"- c000")
