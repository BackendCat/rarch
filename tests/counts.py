"""Print aggregate shapes only. Never print a package identity."""
from pathlib import Path
import sys

from rarchlib import readers


def count(database):
    packages = readers.local(database)
    print(len(packages), "installed records,", sum(len(p.files) for p in packages), "entries")
    print(sum(p.digest is not None for p in packages), "installed digest records")
    print(sum(value == "(null)" for p in packages for value in p.backup.values()), "unknown backup digests")
    counts = sorted(len(readers.sync(path)) for path in (database / "sync").glob("*.db"))
    print(len(counts), "sync databases,", sum(counts), "records")


try:
    count(Path(sys.argv[1]))
except Exception as error:
    sys.exit(f"incomplete count - {type(error).__name__}")
