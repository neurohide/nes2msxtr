import csv
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import batch_check as batch
from PIL import Image


def pic(path, bg, fg="white"):
    """4x4 shot, fg on the top-left quarter: the same layout in any colours."""
    im = Image.new("RGB", (4, 4), bg)
    im.paste(fg, (0, 0, 2, 2))
    im.save(path)


class BatchCheck(unittest.TestCase):
    def test_screens_and_reference_comparison(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "sourcerom"
            source.mkdir()
            rom = source / "game.nes"
            cartridge = root / "game.rom"
            report = root / "report.txt"
            cartridge.write_bytes(b"rom")
            report.write_text("report")
            refs = root / "refs"
            refs.mkdir()

            def run(args, **kwargs):
                dest = Path(args[2])
                for name in ("screen-6s.png", "screen-12s.png", "screen-20s.png", "screen-30s.png", "screen.png"):
                    pic(dest / name, "black")
                return unittest.mock.Mock(returncode=0)

            with patch.object(batch, "ROOT", root), patch.object(batch, "SOURCE", source), \
                    patch.object(batch.subprocess, "run", side_effect=run):
                for n, (color, expected) in enumerate(((None, "No reference"), ("red", "Similar (1.00)"),
                                                        ("blue", "Similar (1.00)"))):
                    if color:
                        pic(refs / "game.png", color)
                    row = {}
                    with patch.object(batch.nes_ref, "capture", return_value=[]):
                        batch.capture(row, rom, cartridge, report, root / f"capture-{n}", refs)
                    self.assertEqual(row["intro"], expected)
                    self.assertTrue((root / row["screen_path"]).is_file())
                    self.assertEqual(row["screen"],
                                     "Captured (6, 12, 20, 30 s); low detail at 6, 12, 20, 30 s (review)")
                row = {}
                with patch.object(batch.nes_ref, "capture", return_value=[]) as made:
                    batch.capture(row, rom, cartridge, report, root / "skip", root / "none", skip_intro=True)
                self.assertEqual(made.call_args.kwargs["play"], True)
                self.assertEqual(row["screen_times"], (12, 20, 30, 45))
                shots = root / "screenshots/skip-intro/game.nes"
                self.assertTrue((shots / "msx-45s.png").is_file())
                for t in (12, 20, 30, 45):
                    pic(shots / f"nes-{t}s.png", "red")
                row = {}
                with patch.object(batch.nes_ref, "capture") as made:
                    batch.capture(row, rom, cartridge, report, root / "skip2", None, skip_intro=True)
                made.assert_not_called()        # the kept NES shots are reused
                self.assertEqual(row["intro"], "Similar (1.00)")
                (root / "game.lbl").write_text("crash:\tequ $dfec\ncrash_l:\tequ $e004\n")
                for pc, expected in ((0xE005, "Crash"), (0x1644, "Similar (1.00)")):
                    def stopped(args, **kwargs):
                        (Path(args[2]) / "cpu.txt").write_text(f"pc={pc} sp=65464\n")
                        return run(args, **kwargs)
                    row = {}
                    with patch.object(batch.subprocess, "run", side_effect=stopped):
                        batch.capture(row, rom, cartridge, report, root / f"crash-{pc}", None, skip_intro=True)
                    self.assertEqual(row["intro"], expected)
                def red(args, **kwargs):        # crash backdrop, without game.lbl
                    run(args, **kwargs)
                    pic(Path(args[2]) / "screen.png", (255, 0, 0), "black")
                    return unittest.mock.Mock(returncode=0)
                row = {}
                with patch.object(batch.subprocess, "run", side_effect=red):
                    batch.capture(row, rom, cartridge, report, root / "red", None, skip_intro=True)
                self.assertEqual(row["intro"], "Crash")

    def test_similarity_ignores_colour_not_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            def shot(name, box, bg, fg, size=(256, 224)):
                im = Image.new("RGB", size, bg)
                im.paste(fg, box)
                im.save(Path(tmp) / name)
                return Path(tmp) / name
            a = shot("a.png", (40, 52, 120, 112), "black", "orange", (256, 212))
            same = shot("b.png", (40, 60, 120, 120), "blue", "white")
            moved = shot("c.png", (150, 20, 230, 70), "blue", "white")
            self.assertGreater(batch.similarity(a, same), batch.SIMILAR)
            self.assertLess(batch.similarity(a, moved), batch.SIMILAR)

    def test_opcode_diagnostics_keep_banks_and_paths_distinct(self):
        rows = list(batch.opcode_diagnostics([
            "invalid opcode $02 at $18000 (path from $18000)",
            "invalid opcode $02 at $18000 (path from $18002)",
            "invalid opcode $FF at $28000 (path from $28000)",
            "invalid opcode $E2 at $C003 (path from $C000)",
            "invalid opcode $C4 at $FFFF (path from $FFFF)",
            "jump to $18000, which was not traced as code (no verified fallback)",
        ]))
        self.assertEqual([r[3:] for r in rows], [
            ("JAM", "CPU halt", "yes"), ("JAM", "CPU halt", "yes"),
            ("ISC", "Interpreter-only opcode", "no"),
            ("NOP", "Guarded unofficial opcode", "no"),
            ("CPY", "Instruction crosses $FFFF", "no")])

    def test_folder_reports_and_readme_refresh(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "sourcerom"
            (src / "A,B").mkdir(parents=True)
            readme = root / "README.md"
            readme.write_text(f"before\n{batch.START}\nold\n{batch.END}\nafter\n")
            rows = [
                dict(name="A,B/Test [!].NES", sha="a", mapper=1,
                     warnings=["$C001: BRK", "invalid opcode $02", "invalid opcode $03"], err=""),
                dict(name="second.nes", sha="c", mapper=1, warnings=["invalid opcode $04"], err=""),
                dict(name="broken.nes", sha="b", mapper=228, warnings=[], err="mapper 228 not supported"),
            ]
            for row in rows:
                (src / row["name"]).write_bytes(bytes(16))
            with patch.object(batch, "ROOT", root), patch.object(batch, "SOURCE", src), patch("builtins.print"):
                batch.reports(rows)
                batch.reports(rows)
            text = readme.read_text()
            self.assertEqual(text.count("Test [!].NES"), 1)
            self.assertNotIn("broken.nes", text)
            self.assertTrue(text.startswith("before\n") and text.endswith("after\n"))
            with (src / "unsupported-mappers.csv").open(encoding="utf-8-sig") as f:
                record, = csv.DictReader(f)
                self.assertEqual(record["A,B"], "0")
                self.assertEqual(record["Top level"], "1")
            with (src / "batch-warnings.csv").open(encoding="utf-8-sig") as f:
                details = list(csv.DictReader(f))
                self.assertEqual([r["Category"] for r in details], ["Invalid opcode"] * 3 + ["BRK"])
                self.assertEqual(details[-1]["ROM"], rows[0]["name"])
                self.assertEqual(details[-1]["Warning"], "$C001: BRK")
            with (src / "warnings-by-type.csv").open(encoding="utf-8-sig") as f:
                self.assertEqual(list(csv.reader(f))[1:], [["Invalid opcode", "3", "2"], ["BRK", "1", "1"]])
