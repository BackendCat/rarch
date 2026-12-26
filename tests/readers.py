from io import BytesIO
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
from unittest import TestCase, main
import gzip
import hashlib
import tarfile

from rarchlib import readers
from root import make_package, setup


class Readers(TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name) / "fixture"
        setup(self.base)
        self.local = self.base / "db/local"
        (self.local / "ALPM_DB_VERSION").write_text("9\n")
        self.record = self.local / "demo-1-1"
        self.record.mkdir()
        (self.record / "desc").write_text("%NAME%\ndemo\n\n%VERSION%\n1-1\n\n")
        (self.record / "files").write_text("%FILES%\netc/\netc/tool\n\n")

    def test_absent_backup_evidence(self):
        with (self.record / "files").open("a") as stream:
            stream.write("%BACKUP%\netc/tool\t(null)\n\n")
        installed, = readers.local(self.base / "db")
        self.assertEqual(installed.backup, {"etc/tool": "(null)"})

    def test_unknown_and_repeated_sections(self):
        for key in ("NAME", "EXTRA"):
            with self.assertRaisesRegex(ValueError, key):
                readers.sections(f"%NAME%\na\n\n%{key}%\nb\n\n".encode(), readers.LOCAL)

    def test_unknown_file(self):
        (self.record / "future").touch()
        with self.assertRaisesRegex(ValueError, "future"):
            readers.local(self.base / "db")

    def test_zstd(self):
        path = make_package(self.base, "demo", "1-1", {"usr/tool": "a"})
        output = path.with_suffix(".tar.zst")
        run(["zstd", "-q", path, "-o", output], timeout=10, check=True)
        self.assertEqual(readers.package(output).files, ("usr/tool",))

    def test_backup_and_regular_digests(self):
        archive = make_package(self.base, "demo", "1-1", {"etc/a": "A", "etc/b": "B"}, "backup = etc/b\n")
        package = readers.package(archive)
        a, b = (hashlib.md5(body).hexdigest() for body in (b"A", b"B"))
        self.assertEqual(package.backup, {"etc/b": b})
        self.assertEqual(package.hashes, {"etc/a": a, "etc/b": b})

    def test_recorded_default(self):
        digest = hashlib.md5(b"vendor").hexdigest()
        raw = f"#mtree\n./etc/a\\040b type=file md5digest={digest}\n"
        (self.record / "mtree").write_bytes(gzip.compress(raw.encode()))
        db = self.base / "db"
        package, = readers.local(db)
        self.assertEqual(readers.defaults(db, package), {"etc/a b": digest})

    def test_pkginfo(self):
        for key in ("pkgver", "unknown"):
            path = make_package(self.base, "demo", "1-1", {}, f"{key} = 2-1\n")
            with self.assertRaisesRegex(ValueError, key):
                readers.package(path)

    def test_unmodeled_member(self):
        for entry in ("../tool", "a/./b", "/bin/tool", ".INSTALL"):
            path = make_package(self.base, "demo", "1-1", {entry: "body"})
            with self.assertRaisesRegex(ValueError, "path escapes|unsupported package member"):
                readers.package(path)

    def test_archive_tail(self):
        path = make_package(self.base, "demo", "1-1", {})
        raw = path.read_bytes()
        for broken in (raw[:1024], raw + raw, raw + b"extra"):
            path.write_bytes(broken)
            with self.assertRaisesRegex(ValueError, "truncated|extra"):
                readers.package(path)

    def test_duplicate_metadata(self):
        path = self.base / "bad.tar"
        with tarfile.open(path, "w") as stream:
            for _ in range(2):
                stream.addfile(tarfile.TarInfo(".PKGINFO"), BytesIO())
        with self.assertRaisesRegex(ValueError, "duplicate"):
            readers.package(path)

    def test_sync_unknown_member(self):
        path = self.base / "demo.db"
        with tarfile.open(path, "w:gz") as stream:
            stream.addfile(tarfile.TarInfo("demo-1-1/unknown"), BytesIO())
        with self.assertRaisesRegex(ValueError, "unknown"):
            readers.sync(path)


if __name__ == "__main__":
    main()
