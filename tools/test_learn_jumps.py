from collections import Counter
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import learn_jumps as learn
from nestrace import Mem


class LearnJumps(unittest.TestCase):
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
                        patch.object(learn.nes2msxtr, "build", side_effect=[before, trial]), \
                        self.assertRaisesRegex(SystemExit, "Entries unchanged"):
                    learn.main(rom, out)
                self.assertEqual(entries.read_bytes(), b"- c000")
