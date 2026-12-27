"""A cache hit never needs a probe. A short head continues at its first missing byte."""
from pathlib import Path
from unittest import main
from unittest.mock import patch
import gzip
import io
import json
import os
import shutil
import subprocess
import tarfile
import tempfile

from fixtures import RARCH, System
from rarchlib import answer, command, guard, heads, records
from rarchlib.disk import Disk
from rarchlib.pacman import Target


def target(path):
    return Target("sample", "one", "2-1", path.name, path.stat().st_size, "any")


class PackageText(System):
    def test_archive_identity(self):
        self.assertEqual(heads.package(self.new("note+@_7", version="0:3@beta!-1.2"))[0].name, "note+@_7")
        for name in ("", ".hidden", "-option", "x y", "x\x1b[H", "a\u202e"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "package name"):
                heads.package(self.new(name))
        for version in ("", "2", "x:1-2", "1:2:3-4", "2-x", "1-2.3.4", "2<3-1", "2 3-1", "2-1\x1b[H", "2\u0085-1"):
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, "package version"):
                heads.package(self.new(version=version))

    def test_installed_identity(self):
        entry = self.db / "local/one-1-1\x1b"
        entry.mkdir()
        (entry / "desc").write_text("%NAME%\none\n\n%VERSION%\n1-1\x1b\n\n")
        (entry / "files").touch()
        with self.assertRaisesRegex(ValueError, "package version"):
            records.local(self.db)

    def test_folder_messages(self):
        archive = self.new(version="2-1\x1b[2J")
        archive.rename(archive.with_name("bad\n\u202e\x1b.pkg.tar"))
        run = subprocess.run([RARCH, "--config", self.config, archive.parent], capture_output=True, text=True, timeout=15)
        self.assertEqual(run.returncode, 2, run)
        self.assertIn("invalid package version", run.stderr)
        self.assertIn("not checked:", run.stderr)
        self.assertIn("NOT COMPLETE. See standard error.", run.stdout)
        self.assertIn(r"bad\n\u202e\x1b.pkg.tar", run.stderr)
        self.assertTrue((run.stdout + run.stderr).replace("\n", "").isprintable())

    def test_other_messages(self):
        target = "over\nthere\x1b\u009b\u202e\udcff"
        self.assertTrue(answer.shown(target).isprintable())
        with patch("os.getresuid", return_value=(65534,) * 3), patch("os.getresgid", return_value=(65534,) * 3), \
             patch("os.getgroups", return_value=[]), patch("sys.stdin", io.StringIO("one\n")), \
             patch("sys.argv", ["rarch", "--pacman-hook", "-Syu"]), patch("sys.stdout", io.StringIO()) as out, \
             patch.object(guard, "check", side_effect=ValueError(target)):
            self.assertEqual(guard.main(), 2)
        self.assertTrue(json.loads(out.getvalue())[2][0].isprintable())

    def test_copy_command(self):
        root = self.root / "a'\x1b[\u202e"
        root.mkdir()
        path = root / "an edit"
        path.write_text("keep")
        command = answer.copy_command(str(root) + "/", [(path.name, "")], Disk(root))
        self.assertTrue(command.isprintable())
        subprocess.run(["bash", "-ec", command], env=dict(os.environ, HOME=str(self.base)), check=True, timeout=10)
        saved, = self.base.glob("before-*")
        self.assertEqual((saved / path.relative_to("/")).read_text(), "keep")


class Damaged(System):
    def archive(self, rows):
        path = self.base / "repo/bad.pkg.tar"
        info = b"pkgname = bad\npkgver = 1-1\narch = any\n"
        with tarfile.open(path, "w") as tar:
            for name, data in ((".MTREE", gzip.compress(b"#mtree\n" + rows)), (".PKGINFO", info)):
                member = tarfile.TarInfo(name)
                member.size = len(data)
                tar.addfile(member, io.BytesIO(data))
        return path

    def test_link_without_target(self):
        self.install()
        self.put("etc/x", "my edit")
        self.new()
        for row in (b"./x type=link\n", b"./x type=link link=\n", b"/set type=link\n./x\n"):
            with self.subTest(row=row):
                archive = self.archive(row)
                lines = self.rarch(2, archive.parent)
                self.assertIn(("lost", "etc/x"), [(kind, name) for kind, name, _ in lines])
                self.assertEqual([s for s in self.errors.splitlines() if s.startswith("not checked:")],
                                 ["not checked: bad.pkg.tar: the .MTREE link 'x' has no target"])
                self.assertNotIn("Traceback", self.errors)

    def test_pacman_starts_during_preview(self):
        archive = self.new()

        def version():
            (self.db / "db.lck").touch()
            return command.pacman.MEASURED

        with patch.object(command, "temporary_folder") as temporary, \
             patch.object(command.pacman, "version", version), \
             patch("sys.argv", ["rarch", "--config", str(self.config), str(archive.parent)]), \
             patch("sys.stdout", io.StringIO()), patch("sys.stderr", io.StringIO()) as errors:
            temporary.return_value.__enter__.return_value = self.base
            self.assertEqual(command.main(), 2)
        self.assertIn("pacman is at work", errors.getvalue())

    def test_unexpected_failure(self):
        with patch.object(command, "temporary_folder"), patch.object(command, "check", side_effect=KeyError("x")), \
             patch("sys.argv", ["rarch"]), \
             patch("sys.stderr", io.StringIO()) as errors:
            self.assertEqual(command.main(), 2)
        self.assertIn("no answer", errors.getvalue())
        self.assertEqual(len(errors.getvalue().splitlines()), 1)

    def test_deep_path(self):
        for path, reason in ((b"a/" * 100000 + b"x", "4095 bytes"), (b"a/" * 64 + b"x", "64 components"),
                             (b"x" * 4094 + b"\\303\\251", "4095 bytes")):
            with self.subTest(reason=reason):
                archive = self.archive(b"./" + path + b" type=file\n")
                # Check the reader first. Never expand an unchecked path into parent claims.
                with self.assertRaisesRegex(ValueError, reason):
                    heads.package(archive)
                self.rarch(2, archive.parent)
                lines = [s for s in self.errors.splitlines() if s.startswith("not checked: bad.pkg.tar:")]
                self.assertEqual(len(lines), 1)
                self.assertIn(reason, lines[0])
                self.assertLess(len(lines[0]), 120)

    def test_list_limits(self):
        rows = b"./a/b type=file\n./x type=dir\n"
        for limit, value in (("MAX_ENTRIES", 2), ("MAX_WORK", 2 * (3 + 64) + (1 + 64))):
            with patch.object(records, limit, value):
                self.assertEqual(len(records.mtree(gzip.compress(rows))), 2)
                with self.assertRaises(ValueError):
                    records.mtree(gzip.compress(rows + b"./z type=file\n"))
        self.assertEqual(records.check("a/" * 63 + "x"), "a/" * 63 + "x")
        self.assertEqual(records.check("x" * 4095), "x" * 4095)

    def test_path_controls(self):
        for control in ("\t", "\n", "\x1b", "\u2028", "\u2029", "\u202e"):
            with self.assertRaisesRegex(ValueError, "unusual path"):
                records.check("x" + control + "y")

    def test_installed_path(self):
        entry = self.db / "local/one-1-1"
        entry.mkdir()
        (entry / "desc").write_text("%NAME%\none\n\n%VERSION%\n1-1\n\n")
        (entry / "files").write_text("%FILES%\n" + "a/" * 65 + "\n\n")
        with self.assertRaisesRegex(ValueError, "64 components"):
            records.local(self.db)


class Fetch(System):
    def test_renamed_package(self):
        folder = self.base / "repo"
        self.new("extra", files={"etc/y": "new"})
        self.new().rename(folder / "build.tar")
        self.assertEqual(self.rarch(2, "--strict", folder), [])
        self.assertIn("not checked: build.tar:", self.errors)
        (folder / "build.tar").rename(folder / "one.pkg.tar.sig")
        self.rarch(2, folder)
        self.assertIn("not checked: one.pkg.tar.sig:", self.errors)

    def test_all_unreadable_packages_are_named(self):
        folder = self.base / "repo"
        names = [f"bad{i}.pkg.tar" for i in range(12)]
        for name in names:
            (folder / name).touch()
        self.rarch(2, folder)
        for name in names:
            self.assertIn(f"not checked: {name}:", self.errors)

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

    def test_no_more_mirrors_preserves_the_error(self):
        archive = self.new()
        archive.write_bytes(archive.read_bytes().replace(b"pkgname = one", b"pkgname = two"))
        for servers in ({}, {"sample": [archive.parent.as_uri()]}):
            with self.subTest(servers=servers), tempfile.TemporaryDirectory() as folder:
                found, wrong, _ = heads.fetch([target(archive)], servers, [], Path(folder))
                self.assertFalse(found)
                self.assertIn(".PKGINFO" if servers else "not fetched", wrong["one"])

    def test_silent_then_working_mirror(self):
        archive = self.new()
        first = (self.base / "silent").as_uri()
        mirrors = {"sample": [first, archive.parent.as_uri()]}
        with patch.object(heads, "silent", side_effect=[{first}, set(), set()]):
            found, wrong, _ = heads.fetch([target(archive)], mirrors, [], self.base)
        self.assertEqual(wrong, {})
        self.assertEqual(found["one"], heads.package(archive)[0])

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
