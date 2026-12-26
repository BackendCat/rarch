"""Prepare a disposable offline handoff with an edit at risk."""
from pathlib import Path
import sys

from root import make_package, setup, pacman


def prepare(base):
    setup(base)
    (base / "db/local/ALPM_DB_VERSION").write_text("9\n")
    first = make_package(base / "cache", "zzone", "1-1", {"etc/x": "old"}, "backup = etc/x\n")
    second = make_package(base / "cache", "zztwo", "1-1", {})
    pacman(base, "-U", first, second)
    (base / "root/etc/x").write_text("my edit")
    make_package(base / "incoming", "zzone", "2-1", {})
    make_package(base / "incoming", "zztwo", "2-1", {"etc/x": "new"})


if __name__ == "__main__":
    prepare(Path(sys.argv[1]).absolute())
