import tempfile
import unittest
from pathlib import Path

from entry_store import entry_path, migrate_all


class EntryStore(unittest.TestCase):
    def test_merge_and_reuse_across_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sha = "a" * 40
            name = f"entries.{sha}.txt"
            for folder, data in [("samples", "1 80AA"), ("build/game", "1 80aa\n2 8010\n"),
                                 ("build/renamed", "3 8123\n")]:
                (root / folder).mkdir(parents=True)
                (root / folder / name).write_text(data)
            migrate_all(root)
            migrate_all(root)
            path = entry_path(sha, root / "build/new", root)
            self.assertEqual(path, root / "entries" / name)
            self.assertCountEqual(path.read_text().lower().splitlines(), ["1 80aa", "2 8010", "3 8123"])
            self.assertFalse(list((root / "build").glob("*/entries.*.txt")))

    def test_build_migrates_only_its_signature(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "build/game"
            out.mkdir(parents=True)
            sha = "b" * 40
            old = out / f"entries.{sha}.txt"
            old.write_text("0 8003\n")
            self.assertFalse(entry_path("c" * 40, out, root).exists())
            self.assertEqual(entry_path(sha, out, root).read_text(), "0 8003\n")
            self.assertFalse(old.exists())
