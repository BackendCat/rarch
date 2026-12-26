"""A cache hit never needs a probe. A short head continues at its first missing byte."""
from pathlib import Path
from unittest import main
from unittest.mock import patch
import shutil
import tarfile
import tempfile

from fixtures import System
from rarchlib import heads
from rarchlib.pacman import Target


def target(path):
    return Target("sample", "one", "2-1", path.name, path.stat().st_size, "any")


class Fetch(System):
    def test_single_pass_and_reverse_order(self):
        archive = self.new()
        with patch.object(heads, "Popen", wraps=heads.Popen) as started:
            expected = heads.package(archive)
        self.assertEqual(started.call_count, 1)
        reverse = self.base / "reverse"
        with tarfile.open(archive) as source, tarfile.open(reverse, "w") as dest:
            for name in (".PKGINFO", ".MTREE"):
                dest.addfile(source.getmember(name), source.extractfile(name))
        self.assertEqual(heads.package(reverse), expected)

    def test_changed_package_info(self):
        archive = self.new()
        archive.write_bytes(archive.read_bytes().replace(b"pkgname = one", b"pkgname = two"))
        with self.assertRaises(ValueError):
            heads.package(archive)

    def test_second_cache_before_network(self):
        archive = self.new()
        cache = self.base / "cache"
        broken = cache / archive.name
        broken.write_bytes(b"!" * archive.stat().st_size)
        with patch.object(heads, "run", side_effect=AssertionError("unneeded network request")):
            found, wrong, received = heads.fetch([target(archive)], {}, [cache, archive.parent], self.base)
        self.assertEqual((wrong, received), ({}, 0))
        self.assertEqual(found["one"], heads.package(archive)[0])

    def test_resume(self):
        archive = self.new(files={f"usr/lib/file{i}": str(i) for i in range(1900)})
        expected = heads.package(archive)[0]
        with tempfile.TemporaryDirectory() as folder:
            found, wrong, received = heads.fetch([target(archive)], {"sample": [archive.parent.as_uri()]}, [], Path(folder))
        self.assertEqual(wrong, {})
        self.assertEqual(found["one"], expected)
        self.assertEqual(received, 128 << 10)

    def test_bad_cache_then_mirror(self):
        archive = self.new()
        cache = self.base / "cache"
        other = self.new(name="two")
        shutil.copyfile(other, cache / archive.name)
        found, wrong, received = heads.fetch([target(archive)], {"sample": [archive.parent.as_uri()]}, [cache], self.base)
        self.assertEqual(wrong, {})
        self.assertEqual(found["one"], heads.package(archive)[0])
        self.assertEqual(received, archive.stat().st_size)


if __name__ == "__main__":
    main()
