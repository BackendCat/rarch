"""Prepare the sync fixture as fakeroot for a separate unprivileged check."""
from pathlib import Path
import sys

from command import repository
from root import setup, make_package, pacman

base = Path(sys.argv[1]).absolute()
setup(base)
old = make_package(base / "cache", "demo", "1-1", {"usr/bin/tool": "old"})
pacman(base, "-U", old)
new = make_package(base / "cache", "demo", "2-1", {"usr/bin/tool": "new"})
repository(base, new)
