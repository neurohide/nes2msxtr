"""Shared, ROM-specific jump targets for builds, discovery and releases."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def migrate(source, dest):
    """Move a legacy list, preserving any additional targets in either copy."""
    if not source.is_file() or source.resolve() == dest.resolve():
        return
    if not dest.exists():
        source.rename(dest)
        return
    existing = dest.read_bytes()
    seen = {tuple(line.lower().split()) for line in existing.splitlines()}
    with dest.open("ab") as out:
        if existing and not existing.endswith(b"\n"):
            out.write(b"\n")
        for line in source.read_bytes().splitlines():
            key = tuple(line.lower().split())
            if key and key not in seen:
                out.write(line + b"\n")
                seen.add(key)
    source.unlink()


def entry_path(signature, out, root=ROOT):
    folder = root / "entries"
    folder.mkdir(exist_ok=True)
    dest = folder / f"entries.{signature}.txt"
    # Only migrate project-owned build files. A caller may use an arbitrary
    # output directory containing files from another project.
    if Path(out).resolve().parent == (root / "build").resolve():
        migrate(Path(out) / dest.name, dest)
    return dest


def migrate_all(root=ROOT):
    """Collect old per-game lists before distribution or make clean."""
    folder = root / "entries"
    folder.mkdir(exist_ok=True)
    for pattern in ("samples/entries.*.txt", "build/*/entries.*.txt"):
        for source in root.glob(pattern):
            if re.fullmatch(r"entries\.[0-9a-f]{40}\.txt", source.name):
                migrate(source, folder / source.name)


if __name__ == "__main__":
    migrate_all()
