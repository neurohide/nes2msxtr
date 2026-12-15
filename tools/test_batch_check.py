import csv
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import batch_check as batch


class BatchCheck(unittest.TestCase):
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
                dict(name="broken.nes", sha="b", mapper=79, warnings=[], err="mapper 79 not supported"),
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
