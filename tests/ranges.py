"""Measure the first readable power of two and replay the downloader on the archives of real.py."""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

from real import fetch
from rarchlib import heads
from rarchlib.pacman import Target


def first(path, whole, prefix):
    with path.open("rb") as source:
        for power in range(12, 27):
            source.seek(0)
            prefix.write_bytes(source.read(1 << power))
            try:
                parsed = heads.package(prefix)
            except (heads.Short, *heads.ERRORS):
                continue
            assert parsed == whole, path
            return 1 << power
    raise ValueError(f"no readable prefix for {path}")


def measure(folder):
    counts = Counter()
    received = previous = requests = 0
    for paths in fetch(folder).values():
        with TemporaryDirectory() as work:
            work = Path(work)
            targets, expected = [], {}
            cache = paths[0].parent
            for path in paths:
                whole = heads.package(path)
                package, arch = whole
                expected[package.name] = package
                size = path.stat().st_size
                targets.append(Target("sample", package.name, package.version, path.name, size, arch))
                need = first(path, whole, work / "prefix")
                counts[need // 1024] += 1
                previous += min(size, next(1 << p for p in range(16, 27, 2) if 1 << p >= need))
                requests += 1 + sum(n < need for n in heads.STEPS)
            assert heads.fetch(targets, {}, [cache], work) == (expected, {}, 0)
            found, wrong, amount = heads.fetch(targets, {"sample": [cache.as_uri()]}, [], work)
            assert not wrong and found == expected, wrong
            received += amount
    print("First readable KiB, archives", sorted(counts.items()))
    print(f"{requests} ranges, {received} bytes, formerly {previous} bytes. Probes excluded.")


if __name__ == "__main__":
    measure(Path(sys.argv[1]).absolute())
