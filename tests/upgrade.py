"""rarch says what will happen, then pacman -Syu does it: python3 tests/upgrade.py"""
from unittest import main
from itertools import product
from pathlib import Path
import gzip
import os
import shutil
import signal
import socket
import subprocess
import tarfile
import time

from fixtures import B, RARCH, TIME, System, pacman

NEW = ".pacnew"
SAVED = ".pacsave"


class Edits(System):
    def test_ordinary_file(self):
        self.install()
        self.put("etc/x", "edit")
        self.publish(self.new())
        self.upgrade(1, [("lost", "etc/x")], {"x": "new"})

    def test_hidden_archive_directory(self):
        self.install(files={"etc/.demo": "old"})
        self.put("etc/.demo", "edit")
        self.put(".demo/entry", "mine")
        archive = self.new(files={"etc/.demo": "new", ".demo/entry": "unused"})
        rows = self.rarch(1, "--strict", archive.parent)
        self.assertEqual([row[:2] for row in rows], [("lost", "etc/.demo")])
        pacman(self.base, "-U", archive)
        self.assertEqual((self.root / "etc/.demo").read_text(), "new")
        self.assertEqual((self.root / ".demo/entry").read_text(), "mine")

    def test_long_ordinary_names(self):
        limit = os.pathconf(self.root, "PC_NAME_MAX")
        names = ["etc/" + "x" * (limit - gap) for gap in (0, 7, 8)]
        self.install(files=dict.fromkeys(names, "old"))
        for name in names:
            self.put(name, "edit")
        archive = self.new(files=dict.fromkeys(names, "new"))
        rows = self.rarch(1, "--strict", archive.parent)
        self.assertCountEqual([row[:2] for row in rows], [("lost", name) for name in names])
        pacman(self.base, "-U", archive)
        for name in names:
            self.assertEqual((self.root / name).read_text(), "new")

    def test_long_backup_name(self):
        name = "etc/" + "x" * os.pathconf(self.root, "PC_NAME_MAX")
        backup = f"backup = {name}\n"
        self.install(files={name: "old"}, extra=backup)
        self.put(name, "edit")
        archive = self.new(files={name: "new"}, extra=backup)
        self.rarch(2, "--strict", archive.parent)

    def test_nonbreaking_space(self):
        name = "etc/x\u00a0y"
        self.install(files={name: "old"})
        self.put(name, "edit")
        archive = self.new(files={name: "new"})
        row, = self.rarch(1, "--strict", archive.parent)
        self.assertEqual(row[0], "lost")
        self.assertIn(r"x\xa0y", row[2])
        run = subprocess.run([RARCH, "--config", self.config, archive.parent], text=True, capture_output=True, timeout=15)
        self.assertEqual(run.returncode, 1)
        self.assertTrue(run.stdout.replace("\n", "").isprintable())
        command = run.stdout.partition("Keep a copy first: ")[2]
        subprocess.run(["bash", "-ec", command], env=dict(os.environ, HOME=str(self.base)), check=True, timeout=10)
        saved, = self.base.glob("before-*")
        self.assertEqual((saved / str(self.root)[1:] / name).read_text(), "edit")
        pacman(self.base, "-U", archive)
        self.assertEqual((self.root / name).read_text(), "new")

    def test_outside_etc(self):
        self.install(files={"usr/lib/unit": "old", "usr/lib/other": "old"})
        self.put("usr/lib/unit", "own")  # The same size. Its date tells.
        self.publish(self.new(files={"usr/lib/unit": "old", "usr/lib/other": "new"}))
        self.upgrade(1, [("lost", "usr/lib/unit")], {})
        self.assertEqual((self.root / "usr/lib/unit").read_text(), "old")

    def test_same_size_within_the_recorded_second(self):
        name = "usr/lib/unit"
        self.install(files={name: "old"})
        archive = self.new(files={name: "new"})
        path = self.root / name
        path.write_text("own")
        later = TIME * 1_000_000_000 + 500_000_000
        os.utime(path, ns=(later, later))
        self.assertEqual([row[:2] for row in self.rarch(1, archive.parent)], [("lost", name)])

    def test_same_size_and_date(self):
        files = {"usr/lib/unit": "old", "usr/lib/other": "old"}
        self.install(files=files)
        self.publish(self.new(files=dict.fromkeys(files, "new")))
        path = self.root / "usr/lib/unit"
        path.write_text("own")
        os.utime(path, (TIME, TIME))
        # repo-add also wrote database files. Stage only the package for -U.
        staged = self.base / "staged"
        staged.mkdir()
        archive, = (self.base / "repo").glob("*.pkg.tar")
        shutil.copy(archive, staged)
        for args in [(), (staged,)]:
            self.assertEqual(self.rarch(0, *args), [])
            self.assertEqual(self.errors.count("size and date"), 1)
            self.assertIn("--strict", self.errors)
            self.assertEqual([row[:2] for row in self.rarch(1, "--strict", *args)], [("lost", "usr/lib/unit")])
            self.assertNotIn("size and date", self.errors)
        pacman(self.base, "-Syu")
        self.assertEqual(path.read_text(), "new")

    def test_strict_mixed_digests(self):
        self.install(files={"usr/lib/unit": "old"})
        self.install("two", files={"usr/lib/other": "old"}, mtree="md5")
        self.publish(self.new(files={"usr/lib/unit": "new"}), self.new("two", files={"usr/lib/other": "new"}))
        self.assertEqual(self.rarch(0, "--strict"), [])

    def test_backup(self):
        self.install(extra=B)
        self.put("etc/x", "edit")
        self.publish(self.new(extra=B))
        self.assertEqual([row[0] for row in self.rarch(0, "--strict")], ["merge"])
        self.upgrade(0, [("merge", "etc/x")], {"x": "edit", "x" + NEW: "new"})
        self.assertIn("Compare", self.errors)
        self.assertNotIn("No new .pacnew", self.errors)

    def test_same_default(self):
        self.install(extra=B)
        self.put("etc/x", "edit")
        self.publish(self.new(files={"etc/x": "old"}, extra=B))
        self.upgrade(0, [("stays", "etc/x")], {"x": "edit"})
        self.assertNotIn(".pacnew", self.errors)

    def test_edit_that_the_package_took_over(self):
        self.install()
        self.put("etc/x", "new")
        self.publish(self.new())
        self.upgrade(0, [], {"x": "new"})

    def test_backup_that_becomes_ordinary(self):
        self.install(extra=B)
        self.put("etc/x", "edit")
        self.publish(self.new())
        self.upgrade(1, [("off", "etc/x")], {"x": "new", "x" + SAVED: "edit"})

    def test_dropped_backup(self):
        self.install(files={"etc/x": "old", "etc/y": "y"}, extra=B)
        self.put("etc/x", "edit")
        self.publish(self.new(files={"etc/y": "y"}))
        self.upgrade(1, [("off", "etc/x")], {"y": "y", "x" + SAVED: "edit"})

    def test_dropped_ordinary_file(self):
        self.install(files={"etc/x": "old", "etc/y": "y"})
        self.put("etc/x", "edit")
        self.publish(self.new(files={"etc/y": "y"}))
        self.upgrade(1, [("lost", "etc/x")], {"y": "y"})

    def test_deleted_file(self):
        self.install()
        (self.root / "etc/x").unlink()
        self.publish(self.new())
        self.upgrade(0, [("back", "etc/x")], {"x": "new"})

    def test_ordinary_link(self):
        self.install(files={"etc/l": ("old",), "etc/m": ("old",), "etc/n": "old"})
        for name in ("l", "n"):
            (self.root / "etc" / name).unlink()
            (self.root / "etc" / name).symlink_to("/dev/null")
        self.publish(self.new(files={"etc/l": ("new",), "etc/m": ("new",), "etc/n": "new"}))
        self.upgrade(1, [("lost", "etc/l"), ("lost", "etc/n")], {"l": "-> new", "m": "-> new", "n": "new"})

    def test_backup_that_is_a_link(self):
        """docs/files.md, A link instead of a file."""
        for behind, code, word, left in (("edit", 0, "merge", {"x": "-> own", "x" + NEW: "new", "own": "edit"}),
                                         (None, 0, "merge", {"x": "-> own", "x" + NEW: "new"}),
                                         ("old", 2, "unknown", {"x": "new", "own": "old"})):
            with self.subTest(behind):
                self.setUp()
                self.install(extra=B)
                (self.root / "etc/x").unlink()
                (self.root / "etc/x").symlink_to("own")
                if behind:
                    self.put("etc/own", behind)
                self.publish(self.new(extra=B))
                self.upgrade(code, [(word, "etc/x")], left)

    def test_backup_link_to_another_file_in_the_upgrade(self):
        self.install(files={"etc/a": "own", "etc/x": "old"}, extra=B)
        (self.root / "etc/x").unlink()
        (self.root / "etc/x").symlink_to("a")
        archive = self.new(files={"etc/a": "old", "etc/x": "new"}, extra=B)
        self.assertEqual([row[:2] for row in self.rarch(2, "--strict", archive.parent)], [("unknown", "etc/x")])
        pacman(self.base, "-U", archive)
        self.assertFalse((self.root / "etc/x").is_symlink())
        self.assertEqual((self.root / "etc/x").read_text(), "new")
        self.assertFalse((self.root / "etc/x.pacnew").exists())

    def test_dangling_link_loses_backup_status(self):
        self.install(extra=B)
        (self.root / "etc/x").unlink()
        (self.root / "etc/x").symlink_to("missing")
        archive = self.new()
        self.assertEqual([row[:2] for row in self.rarch(2, "--strict", archive.parent)], [("unknown", "etc/x")])
        pacman(self.base, "-U", archive)
        self.assertEqual((self.root / "etc/x").read_text(), "new")
        self.assertFalse((self.root / "etc/x.pacsave").is_symlink())

    def test_backup_link_behind_closed_folder(self):
        self.install(extra=B)
        link = self.root / "etc/x"
        link.unlink()
        link.symlink_to("shut/own")
        self.put("etc/shut/own", "old")
        archive = self.new(extra=B)
        folder = self.root / "etc/shut"
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o755)
        lines = self.rarch(2, "--strict", archive.parent)
        self.assertEqual([row[:2] for row in lines], [("unknown", "etc/x")])
        folder.chmod(0o755)
        pacman(self.base, "-U", archive)
        self.assertFalse(link.is_symlink())
        self.assertEqual(link.read_text(), "new")
        self.assertFalse((self.root / "etc/x.pacnew").exists())

    def test_hidden_directory_link(self):
        files = {"etc/shut/sub/": None}
        self.install(files=files)
        folder = self.root / "etc/shut"
        link = folder / "sub"
        link.rmdir()
        (folder / "own").mkdir()
        link.symlink_to("own")
        archive = self.new(files=files)
        folder.chmod(0)
        self.addCleanup(folder.chmod, 0o755)
        self.assertEqual(self.rarch(2, "--strict", archive.parent), [])
        self.assertIn("only root can open", self.errors)
        self.assertNotIn("shut", self.errors)
        folder.chmod(0o755)
        pacman(self.base, "-U", archive)
        self.assertFalse(link.is_symlink())
        self.assertTrue(link.is_dir())

    def test_unreadable_folder_becomes_a_file(self):
        self.install(files={"etc/x/": None})
        archive = self.new()
        folder = self.root / "etc/x"
        folder.chmod(0)
        try:
            lines = self.rarch(2, "--strict", archive.parent)
            self.assertEqual([line[:2] for line in lines], [("unknown", "etc/x")])
        finally:
            folder.chmod(0o755)
        pacman(self.base, "-U", archive)
        self.assertEqual(folder.read_text(), "new")

    def test_folder_at_the_name_of_a_file(self):
        self.install(extra=B)
        (self.root / "etc/x").unlink()
        (self.root / "etc/x").mkdir()
        self.publish(self.new(extra=B))
        self.assertEqual([line[:2] for line in self.rarch(2)], [("unknown", "etc/x")])

    def test_name_with_letters_and_spaces(self):
        self.install(files={"etc/zażółć gęślą": "old"})
        self.put("etc/zażółć gęślą", "edit")
        self.publish(self.new(files={"etc/zażółć gęślą": "new"}))
        (_, _, line), = self.rarch(1)
        self.assertIn(f"'{self.root}/etc/zażółć gęślą'", line)

    def test_package_with_md5_only(self):
        self.install(mtree="md5", files={"etc/x": "old", "etc/y": "old"}, extra=B)
        self.put("etc/x", "edit")
        self.put("etc/y", "edit")
        self.publish(self.new(files={"etc/x": "new", "etc/y": "new"}, extra=B))
        self.upgrade(1, [("lost", "etc/y"), ("merge", "etc/x")], {"x": "edit", "x" + NEW: "new", "y": "new"})

    def test_package_without_mtree(self):
        self.install(mtree=None)
        self.put("etc/x", "edit")
        self.publish(self.new())
        self.upgrade(2, [("unknown", "etc/x")], {"x": "new"})

    def test_script(self):
        self.install()
        self.publish(self.new(files={"etc/x": "new", ".INSTALL": "post_upgrade() { :; }\n"}))
        self.assertEqual(self.rarch(2, "--strict"), [])
        self.assertIn("run a script", self.errors)
        self.upgrade(0, [], {"x": "new"})
        self.assertIn("1 of them run a script of their own", self.errors)

    def test_only_root_can_read(self):
        self.install(files={"etc/x": "old", "etc/y": "old", "etc/z": "old"}, extra=B)
        for name in "xyz":
            if name != "z":
                self.put(f"etc/{name}", "edit")
            (self.root / "etc" / name).chmod(0)
        self.publish(self.new(files={"etc/x": "new", "etc/y": "new", "etc/z": "new"}, extra=B))
        before = (self.root / "etc/x").stat()
        reply = subprocess.run([RARCH, "--config", self.config], capture_output=True, text=True)
        self.assertEqual(reply.returncode, 1, reply.stderr)
        self.assertIn("etc/x  one 2-1 puts its default in x.pacnew (only root can read it", reply.stdout)
        self.assertIn("etc/y  one 2-1 replaces it (only root can read it", reply.stdout)
        self.assertIn(" && sudo cp -a ", reply.stdout)
        self.assertNotIn("etc/z", reply.stdout)
        self.assertEqual(reply.stderr.count("could not read"), 1)
        self.assertIn("could not read 3 files", reply.stderr)
        self.assertNotIn("etc/", reply.stderr)
        self.assertEqual((self.root / "etc/x").stat(), before)

    def test_strict_unreadable_file(self):
        self.install(files={"etc/x": "old", "usr/lib/unit": "old"})
        self.publish(self.new(files={"etc/x": "new", "usr/lib/unit": "new"}))
        path = self.root / "etc/x"
        self.put("etc/x", "own")
        path.chmod(0)
        self.addCleanup(path.chmod, 0o644)
        for date, code in ((1, 1), (TIME, 0)):
            os.utime(path, (date, date))
            for flags, expected in (([], code), (["--strict"], 2)):
                reply = subprocess.run([RARCH, "--config", self.config, *flags], capture_output=True, text=True, timeout=60)
                self.assertEqual(reply.returncode, expected, reply.stderr)
                self.assertEqual("lost    " in reply.stdout, date != TIME)
                if flags and date == TIME:
                    self.assertIn("NOT COMPLETE", reply.stdout.splitlines()[0])
                    self.assertTrue(any(row.split()[:2] == ["unknown", str(path)] for row in reply.stdout.splitlines()))
                self.assertNotIn("etc/x", reply.stderr)
                self.assertIn("could not read 1 file", reply.stderr)
                self.assertEqual(reply.stderr.count("size and date"), 1)
                self.assertEqual("outside /etc" in reply.stderr, not flags)
                self.assertIn("--strict", reply.stderr)

    def test_folder_that_only_root_can_open(self):
        self.install(files={"etc/x": "old", "etc/shut/kept": "old"}, extra="backup = etc/shut/kept\n")
        self.put("etc/shut/kept", "edit")
        self.put("etc/shut/kept.pacnew", "unfinished")
        self.publish(self.new(files={"etc/x": "new", "etc/shut/kept": "new"}, extra="backup = etc/shut/kept\n"))
        (self.root / "etc/shut").chmod(0)
        self.addCleanup((self.root / "etc/shut").chmod, 0o755)
        self.assertEqual(self.rarch(0), [])
        self.assertIn("1 files are in folders that only root can open", self.errors)
        for options in ([], [self.base / "repo"]):
            self.assertEqual(self.rarch(2, "--strict", *options), [])
            self.assertIn("only root can open", self.errors)
            self.assertNotIn("shut", self.errors)
        self.put("etc/x", "visible")
        self.assertEqual([row[:2] for row in self.rarch(1)], [("lost", "etc/x")])
        self.assertEqual([row[:2] for row in self.rarch(2, "--strict")], [("lost", "etc/x")])
        self.assertNotIn("shut", self.errors)
        (self.root / "etc/shut").chmod(0o755)
        self.assertEqual([row[:2] for row in self.rarch(1, "--strict")],
                         [("lost", "etc/shut/kept.pacnew"), ("lost", "etc/x"), ("merge", "etc/shut/kept")])
        pacman(self.base, "-Syu")
        self.assertEqual((self.root / "etc/shut/kept").read_bytes(), b"edit")
        self.assertEqual((self.root / "etc/shut/kept.pacnew").read_bytes(), b"new")
        self.assertEqual((self.root / "etc/x").read_bytes(), b"new")

    def test_ordinary_file_where_only_root_can_look(self):
        self.install(files={"etc/x": "old", "etc/shut/plain": "old"})
        self.publish(self.new(files={"etc/x": "new", "etc/shut/plain": "new"}))
        (self.root / "etc/shut").chmod(0)
        self.addCleanup((self.root / "etc/shut").chmod, 0o755)
        self.assertEqual([line[:2] for line in self.rarch(2)], [("unknown", "etc/shut")])


class Beside(System):
    """The .pacnew and .pacsave files that somebody still wants to read."""

    def test_pending_default_again(self):
        # The active edit and a year-old .pacnew both survive. No new merge.
        self.install(extra=B)
        self.put("etc/x", "edit")
        pacman(self.base, "-U", self.new(extra=B))
        os.utime(self.root / "etc/x.pacnew", (1, 1))
        self.publish(self.new(extra=B, version="3-1"))
        self.assertEqual([row[0] for row in self.rarch(0, "--strict")], ["stays"])
        self.upgrade(0, [("stays", "etc/x")], {"x": "edit", "x.pacnew": "new"})
        self.assertIn("Existing .pacnew matches", self.errors)
        self.assertIn("Compare", self.errors)
        self.assertNotIn("No new .pacnew", self.errors)

    def test_unrelated_pending_file(self):
        self.install(extra=B)
        self.put("etc/x", "edit")
        self.put("etc/x.pacnew", "notes")
        self.publish(self.new(extra=B), policy="NoExtract = etc/x\n")
        self.upgrade(0, [("stays", "etc/x")], {"x": "edit", "x.pacnew": "notes"})
        self.assertNotIn(".pacnew", self.errors)

    def test_unlisted_in_staged_package(self):
        self.install("widget-git")
        self.put("etc/x", "edit")
        package = self.new("widget-git")
        self.assertEqual([line[:2] for line in self.rarch(1, self.base / "repo")], [("lost", "etc/x")])
        self.assertIn("No new .pacnew", self.errors)
        self.assertIn("list the file as a backup", self.errors)
        pacman(self.base, "-U", package)
        self.assertEqual((self.root / "etc/x").read_text(), "new")
        self.assertFalse((self.root / "etc/x.pacnew").exists())

    def test_pending_copy_in_first_numbered_save(self):
        self.install(extra=B)
        self.put("etc/x.pacnew", "hand")
        self.put("etc/x.pacsave", "saved")
        self.put("etc/x.pacsave.1", "hand")
        self.publish(self.new(extra=B))
        self.upgrade(0, [], {"x": "new", "x.pacsave": "saved", "x.pacsave.1": "hand"})

    def test_unfinished_merge(self):
        for kept, now, left in (("old", "new", {}), ("edit", "edit", {"x" + NEW: "new"})):
            with self.subTest(kept):
                self.setUp()
                self.install(extra=B)
                self.put("etc/x", kept)
                self.put("etc/x.pacnew", "half merged")
                self.publish(self.new(extra=B))
                said = [("lost", "etc/x.pacnew")] + ([("merge", "etc/x")] if left else [])
                self.upgrade(1, said, {"x": now, **left})

    def test_same_default_over_an_unfinished_merge(self):
        self.install(extra=B)
        self.put("etc/x", "edit")
        self.put("etc/x.pacnew", "half merged")
        self.publish(self.new(files={"etc/x": "old"}, extra=B))
        self.upgrade(1, [("lost", "etc/x.pacnew"), ("merge", "etc/x")], {"x": "edit", "x" + NEW: "old"})
        self.assertIn("older default", self.errors)

    def test_untouched_default_outlives_two_packages(self):
        self.install(extra=B)
        self.put("etc/x", "edit")
        pacman(self.base, "-U", self.new(extra=B, files={"etc/x": "vendor two"}))
        side = self.root / "etc/x.pacnew"
        original = self.config.read_text()
        self.config.write_text(original + "NoExtract = etc/x\n")
        for v in (3, 4):
            pacman(self.base, "-U", self.new(extra=B, version=f"{v}-1", files={"etc/x": f"vendor {v}"}))
            self.assertEqual(side.read_text(), "vendor two")
        self.config.write_text(original)
        self.publish(self.new(extra=B, version="5-1"))
        rows = self.upgrade(1, [("lost", "etc/x.pacnew"), ("merge", "etc/x")], {"x": "edit", "x.pacnew": "new"})
        self.assertTrue(rows[0][2].endswith("one 5-1 replaces it, with your changes in it"))
        self.assertIn("differ from known defaults", self.errors)
        self.assertIn("older default", self.errors)

    def test_pacnew_that_nobody_touched_is_quiet(self):
        """Year after year: an edit, a .pacnew that is never read, and the next one."""
        self.install(extra=B)
        self.put("etc/x", "edit")
        for version in range(2, 5):
            pacman(self.base, "-U", self.new(files={"etc/x": f"default {version}"}, extra=B, version=f"{version}-1"))
        self.publish(self.new(extra=B, version="9-1"))
        self.upgrade(0, [("merge", "etc/x")], {"x": "edit", "x" + NEW: "new"})

    def test_ordinary_file_leaves_pacnew_alone(self):
        self.install()
        self.put("etc/x.pacnew", "notes")
        self.publish(self.new())
        self.upgrade(0, [], {"x": "new", "x" + NEW: "notes"})

    def test_copy_survives(self):
        self.install()
        self.put("etc/x", "edit")
        self.put("etc/x.pacnew", "edit")
        self.publish(self.new())
        lines = self.upgrade(1, [("off", "etc/x")], {"x": "new", "x" + NEW: "edit"})
        self.assertIn("x.pacnew", lines[0][2])
        self.assertNotIn("x.pacsave", lines[0][2])

    def test_older_saves_move_up(self):
        self.install(extra=B)
        for name, value in (("x", "edit"), ("x.pacsave", "earlier"), ("x.pacsave.1", "earliest")):
            self.put(f"etc/{name}", value)
        self.publish(self.new())
        self.upgrade(1, [("off", "etc/x")], {
            "x": "new", "x.pacsave": "edit", "x.pacsave.1": "earlier", "x.pacsave.2": "earliest"})

    def test_folder_at_pacnew(self):
        self.install(extra=B)
        self.put("etc/x", "edit")
        (self.root / "etc/x.pacnew").mkdir()
        self.publish(self.new(extra=B))
        self.upgrade(2, [("unknown", "etc/x")], {"x": "edit", "x" + NEW: "new"})


class Owners(System):
    """Files that go from one package to another."""

    def hand_over(self, extra):
        self.install(extra=B)
        self.put("etc/x", "edit")
        self.install("two", {"etc/y": "y"})
        self.publish(self.new(files={}), self.new("two", extra=extra))

    def test_to_an_ordinary_file(self):
        self.hand_over("")
        self.upgrade(1, [("lost", "etc/x")], {"x": "new"})

    def test_to_a_backup(self):
        self.hand_over(B)
        self.upgrade(0, [("merge", "etc/x")], {"x": "edit", "x" + NEW: "new"})

    def test_replaced_package(self):
        self.install(extra=B)
        self.put("etc/x", "edit")
        self.publish(self.new("two", extra="replaces = one\nconflict = one\n"))
        self.upgrade(1, [("off", "etc/x")], {"x": "new", "x" + SAVED: "edit"})

    def test_missing_shared_folder(self):
        for name in ("one", "two"):
            self.install(name, files={"site/": None})
        path = self.root / "site"
        path.rmdir()
        one = self.new("one", files={"site": "new"})
        two = self.new("two", files={})
        row, = self.rarch(2, "--strict", one.parent)
        self.assertEqual(row[:2], ("unknown", "site"))
        self.assertIn("may remove the new file", row[2])
        pacman(self.base, "-U", one, two)
        self.assertFalse(path.exists())

    def test_two_packages_with_one_file(self):
        self.install()
        self.install("two", {"etc/y": "y"})
        self.publish(self.new("two"))
        self.upgrade(1, [("refuse", "etc/x")], {"x": "old", "y": "y"}, refused=True)

    def test_file_of_nobody(self):
        self.install(files={"etc/y": "y"})
        self.put("etc/x", "mine")
        self.publish(self.new(files={"etc/x": "new", "etc/y": "y"}))
        self.upgrade(1, [("refuse", "etc/x")], {"x": "mine", "y": "y"}, refused=True)

    def test_folder_behind_a_link(self):
        """/opt on another disk, or a folder of /etc in a git repository. pacman puts a folder in place of the link."""
        for shared in (False, True):
            with self.subTest(shared=shared):
                self.setUp()
                self.install(files={"opt/tool/conf": "old", "opt/tool/kept": "old"}, extra="backup = opt/tool/kept\n")
                if shared:
                    self.install("two", {"opt/two": "two"})
                (self.root / "opt").rename(self.root / "srv")
                (self.root / "opt").symlink_to("srv")
                self.put("srv/tool/conf", "edit")
                self.put("srv/tool/kept", "edit")
                self.publish(self.new(files={"opt/tool/conf": "new", "opt/tool/kept": "new"},
                                      extra="backup = opt/tool/kept\n"))
                self.upgrade(1, [("lost", "opt"), ("lost", "opt/tool/conf"), ("off", "opt/tool/kept")], {})
                self.assertFalse((self.root / "opt").is_symlink())
                self.assertEqual((self.root / "opt/tool/conf").read_text(), "new")
                self.assertEqual((self.root / "opt/tool/kept").read_text(), "new")
                self.assertEqual((self.root / "srv/tool/kept").read_text(), "edit")

    def test_local_files_at_retired_folder_names(self):
        self.install(files={"etc/x/": None, "etc/y/": None, "etc/z/": None})
        for name in ("etc/x", "etc/y", "etc/z"):
            (self.root / name).rmdir()
            self.put(name, "mine")
        archive = self.new(files={"etc/x": "new", "etc/z": "new"}, extra=B + "backup = etc/z\n")
        with self.config.open("a") as stream:
            stream.write("NoExtract = etc/z\n")
        lines = self.rarch(2, "--strict", archive.parent)
        self.assertEqual([line[:2] for line in lines], [("unknown", "etc/" + name) for name in "xyz"])
        for _, _, message in lines:
            self.assertIn("Keep a copy", message)
        pacman(self.base, "-U", archive)
        self.assertEqual((self.root / "etc/x").read_text(), "new")
        self.assertFalse((self.root / "etc/x.pacnew").exists())
        self.assertFalse((self.root / "etc/y").exists())
        self.assertFalse((self.root / "etc/z").exists())

    def test_new_backup_at_a_retired_folder_link(self):
        self.install(files={"etc/x/": None})
        path = self.root / "etc/x"
        path.rmdir()
        path.symlink_to("missing")
        archive = self.new(extra=B)
        lines = self.rarch(2, "--strict", archive.parent)
        self.assertEqual([line[:2] for line in lines], [("unknown", "etc/x")])
        pacman(self.base, "-U", archive)
        self.assertFalse(path.is_symlink())
        self.assertEqual(path.read_text(), "new")

    def test_links_at_retired_folder_names(self):
        files = {"etc/a/": None, "etc/b/": None}
        self.install(files=files)
        self.put("etc/target", "mine")
        for name, target in (("a", "missing"), ("b", "target")):
            path = self.root / "etc" / name
            path.rmdir()
            path.symlink_to(target)
        archive = self.new(files={"etc/a/": None})
        lines = self.rarch(1, "--strict", archive.parent)
        self.assertEqual([line[:2] for line in lines], [("lost", "etc/a"), ("lost", "etc/b")])
        pacman(self.base, "-U", archive)
        self.assertTrue((self.root / "etc/a").is_dir())
        self.assertFalse((self.root / "etc/a").is_symlink())
        self.assertFalse((self.root / "etc/b").is_symlink())
        self.assertEqual((self.root / "etc/target").read_text(), "mine")

    def test_new_package_over_a_linked_folder(self):
        self.install()
        (self.root / "opt").symlink_to("usr")
        pacman(self.base, "-U", self.new(files={"etc/x": "new", "opt/tool": "new"}), ok=False)
        self.publish(self.new(files={"etc/x": "new", "opt/tool": "new"}))
        self.upgrade(1, [("refuse", "opt")], {"x": "old"}, refused=True)


class Policy(System):
    def test_no_upgrade(self):
        self.install()
        self.put("etc/x", "edit")
        self.publish(self.new(), policy="NoUpgrade = etc/x\n")
        self.upgrade(0, [("merge", "etc/x")], {"x": "edit", "x" + NEW: "new"})
        self.assertNotIn("No new .pacnew", self.errors)
        self.assertIn("Compare", self.errors)

    def test_held_child_does_not_protect_parent(self):
        self.install()
        self.put("etc/x", "edit")
        archive = self.new(files={"etc/x/child": "new"})
        with self.config.open("a") as stream:
            stream.write("NoUpgrade = etc/x/child\n")
        lines = self.rarch(1, "--strict", archive.parent)
        self.assertEqual([line[:2] for line in lines], [("lost", "etc/x")])
        pacman(self.base, "-U", archive)
        self.assertEqual((self.root / "etc/x/child").read_text(), "new")
        self.assertFalse((self.root / "etc/x.pacsave").exists())

    def test_held_file_becomes_a_directory(self):
        self.install(extra=B)
        self.put("etc/x", "edit")
        archive = self.new(files={"etc/x/child": "new"})
        with self.config.open("a") as stream:
            stream.write("NoUpgrade = etc/x\n")
        lines = self.rarch(2, "--strict", archive.parent)
        self.assertEqual([line[:2] for line in lines], [("unknown", "etc/x")])
        self.assertIn("NoUpgrade", lines[0][2])
        pacman(self.base, "-U", archive)
        self.assertEqual((self.root / "etc/x/child").read_text(), "new")
        self.assertFalse((self.root / "etc/x.pacsave").exists())

    def test_no_extract_still_deletes(self):
        self.install(files={"etc/x": "old", "etc/y": "old"})
        self.put("etc/x", "edit")
        (self.root / "etc/y").unlink()
        self.publish(self.new(files={"etc/x": "new", "etc/y": "new"}), policy="NoExtract = etc/* !etc/y\n")
        lines = self.upgrade(1, [("back", "etc/y"), ("lost", "etc/x")], {"y": "new"})
        self.assertIn("deletes it", lines[0][2])
        self.assertNotIn("No new .pacnew", self.errors)

    def test_no_extract_leaves_no_replacement(self):
        self.install(files={"etc/x": "old", "etc/y/": None}, extra=B)
        self.put("etc/x", "edit")
        link = self.root / "etc/y"
        link.rmdir()
        link.symlink_to("missing")
        self.publish(self.new(files={"etc/x": "new", "etc/y/": None}), policy="NoExtract = etc/x etc/y/")
        lost, off = self.upgrade(1, [("lost", "etc/y"), ("off", "etc/x")], {"x.pacsave": "edit"})
        self.assertFalse(link.exists())
        self.assertIn("deletes it", lost[2])
        self.assertIn("no replacement", off[2])
        self.assertIn("x.pacsave", off[2])

    def test_ignored_package(self):
        self.install()
        self.put("etc/x", "edit")
        self.publish(self.new(), policy="IgnorePkg = one\n")
        self.assertEqual(self.rarch(2, "--strict"), [])
        self.assertIn("ignoring package upgrade", self.errors)
        self.upgrade(0, [], {"x": "edit"})
        self.assertIn("ignoring package upgrade", self.errors)
        self.assertNotIn(".pacnew", self.errors)


class Plan(System):
    """The lists, the network, and what is left behind."""

    def test_nothing_to_do(self):
        self.install()
        self.publish(self.new(version="1-1", files={"etc/x": "old"}))
        self.upgrade(0, [], {"x": "old"})

    def test_newer_list_on_the_server(self):
        self.install()
        self.put("etc/x", "edit")
        self.publish(self.new())
        with tarfile.open(self.db / "sync/sample.db", "w:gz"):
            pass
        os.utime(self.db / "sync/sample.db", (1, 1))
        self.upgrade(1, [("lost", "etc/x")], {"x": "new"})

    def test_no_list(self):
        self.install()
        with self.config.open("a") as stream:
            stream.write(f"\n[absent]\nServer = file://{self.base}/repo\n")
        self.assertEqual(self.rarch(2), [])
        self.assertIn("no answer", self.errors)

    def test_damaged_and_missing_packages_hide_nothing(self):
        self.install()
        self.put("etc/x", "edit")
        for name in ("two", "three"):
            self.install(name, {f"etc/{name}": "old"})
        damaged, gone = (self.new(name, {f"etc/{name}": "new"}) for name in ("two", "three"))
        self.publish(self.new(), damaged, gone)
        damaged.write_bytes(damaged.read_bytes()[:700])
        gone.unlink()
        self.assertEqual([line[:2] for line in self.rarch(2)], [("lost", "etc/x")])
        self.assertIn("not checked: three: not fetched", self.errors)
        self.assertIn("not checked: two: ", self.errors)

    def test_second_server(self):
        self.install()
        self.put("etc/x", "edit")
        self.publish(self.new())
        text = self.config.read_text()
        self.config.write_text(text.replace("[sample]\n", f"[sample]\nServer = file://{self.base}/absent\n"))
        self.assertEqual([line[:2] for line in self.rarch(1)], [("lost", "etc/x")])

    def test_server_that_never_answers(self):
        """Forty packages that each wait for it would take minutes."""
        for number in range(40):
            self.install(f"p{number}", {f"etc/p{number}": "old"})
        self.put("etc/p7", "edit")
        self.publish(*(self.new(f"p{number}", {f"etc/p{number}": "new"}) for number in range(40)))
        text = self.config.read_text()
        with socket.create_server(("127.0.0.1", 0), backlog=100) as server:
            self.config.write_text(text.replace("[sample]\n", f"[sample]\nServer = http://127.0.0.1:{server.getsockname()[1]}\n"))
            start = time.monotonic()
            self.assertEqual([line[:2] for line in self.rarch(1)], [("lost", "etc/p7")])
            self.assertLess(time.monotonic() - start, 45)

    def test_damaged_lists_from_the_server(self):
        """pacman says "there is nothing to do" about them, with status 0."""
        self.install()
        self.put("etc/x", "edit")
        self.publish(self.new(files={f"etc/{'x' * n}": "new" for n in range(1, 99)}))
        file = (self.base / "repo/sample.db").resolve()
        raw = file.read_bytes()
        for damaged in (b"", b"<html>Please log in</html>", raw[:len(raw) // 2], gzip.compress(gzip.decompress(raw)[:700])):
            with self.subTest(damaged[:20]):
                file.write_bytes(damaged)
                self.assertEqual(self.rarch(2), [])

    def test_long_lists(self):
        """The lists of a package with many files go on behind the first 64 KiB."""
        many = {f"usr/share/{os.urandom(16).hex()}": str(i) for i in range(20000)}
        self.install(files={"etc/x": "old"})
        self.put("etc/x", "edit")
        self.publish(self.new(files={**many, "etc/x": "new"}))
        self.assertEqual([line[:2] for line in self.rarch(1)], [("lost", "etc/x")])

    def test_older_package_on_the_server(self):
        self.install(version="5-1")
        self.publish(self.new(version="4-1"))
        self.upgrade(0, [], {"x": "old"})

    def test_the_copy_that_it_proposes(self):
        self.install(files={"etc/x y": "old", "etc/l": ("old",)})
        self.put("etc/x y", "edit")
        (self.root / "etc/l").unlink()
        (self.root / "etc/l").symlink_to("mine")
        self.publish(self.new(files={"etc/x y": "new", "etc/l": ("new",)}))
        answer = subprocess.run([RARCH, "--config", self.config], text=True, capture_output=True).stdout
        command, = (line.partition(": ")[2] for line in answer.splitlines() if line.startswith("Keep a copy first: "))
        home = self.base.parent / "home"
        home.mkdir()
        subprocess.run(["bash", "-ec", command], env=dict(os.environ, HOME=str(home)), check=True)
        kept, = home.iterdir()
        kept = kept / str(self.root / "etc")[1:]
        self.assertEqual(((kept / "x y").read_text(), os.readlink(kept / "l")), ("edit", "mine"))

    def test_copy_through_folder_link(self):
        """Do what the last line says, let pacman upgrade, and look for each edit in the copies."""
        name = "opt/site/config file"
        for case, link, others in (("no link", None, ()), ("relative", "store", ()), ("absolute", "/store", ()),
                                   ("another file after it", "store", ("usr/lib/z",)), ("nested", "store", ("opt/site/deep/f",)),
                                   ("only the link", "store", None)):
            with self.subTest(case):
                self.doCleanups()
                self.setUp()
                edited = [] if others is None else [name, *others]
                files = {name: "old", **{path: "old" for path in edited}}
                self.install(files=files)
                if link:
                    (self.root / "opt").rename(self.root / "store")
                    (self.root / "opt").symlink_to(f"{self.root}{link}" if link.startswith("/") else link)
                if case == "nested":
                    (self.root / "store/site").rename(self.root / "store/inner")
                    (self.root / "store/site").symlink_to("inner")
                for path in edited:
                    self.put(path, f"edit of {path}")
                self.publish(self.new(files=dict.fromkeys(files, "new")))
                answer = subprocess.run([RARCH, "--config", self.config], text=True, capture_output=True, timeout=60).stdout
                command, = (line.partition(": ")[2] for line in answer.splitlines() if line.startswith("Keep a copy first: "))
                home = self.base.parent / "home"
                home.mkdir()
                env = dict(os.environ, HOME=str(home))
                saved = subprocess.run(["bash", "-ec", command], env=env, text=True, capture_output=True)
                self.assertEqual((saved.returncode, saved.stderr), (0, ""))
                pacman(self.base, "-Syu")
                kept = [folder / str(self.root)[1:] for folder in sorted(home.iterdir())]
                for path in edited:
                    self.assertEqual((self.root / path).read_text(), "new")
                    copies = [(folder / path).read_text() for folder in kept if (folder / path).is_file()]
                    self.assertEqual(copies, [f"edit of {path}"])
                if link:
                    self.assertTrue(os.readlink(kept[0] / "opt").endswith("store"))
                if case == "nested":
                    self.assertEqual(os.readlink(kept[1] / "opt/site"), "inner")

    def test_second_copy_on_the_same_day(self):
        """Two upgrades, an edit before each. The second copy, or the first command given again, must not take the first copy."""
        self.install()
        home = self.base.parent / "home"
        home.mkdir()
        env = dict(os.environ, HOME=str(home))
        commands = []
        for version in ("2-1", "3-1"):
            self.put("etc/x", f"edit before {version}")
            archive = self.new(files={"etc/x": f"new {version}"}, version=version)
            folder = self.base / version
            folder.mkdir()
            archive = archive.rename(folder / archive.name)
            answer = subprocess.run([RARCH, "--config", self.config, folder], text=True, capture_output=True, timeout=60).stdout
            commands.append(answer.partition("Keep a copy first: ")[2])
            copied = subprocess.run(["bash", "-ec", commands[-1]], env=env, text=True, capture_output=True)
            self.assertEqual(copied.returncode, 0, copied.stderr)
            pacman(self.base, "-U", archive)
            time.sleep(1)  # The name of the folder counts in seconds.
        again = subprocess.run(["bash", "-c", commands[0]], env=env, text=True, capture_output=True)
        self.assertNotEqual(again.returncode, 0)
        kept = [(folder / str(self.root)[1:] / "etc/x").read_text() for folder in sorted(home.iterdir())]
        self.assertEqual(kept, ["edit before 2-1", "edit before 3-1"])

    def test_other_version_of_pacman(self):
        self.install()
        self.publish(self.new())
        tools = self.base.parent / "tools"
        tools.mkdir()
        (tools / "pacman").write_text('#!/bin/sh\n[ "$1" = --version ] && echo " .--.  Pacman v8.0.1 - libalpm v17.0.0" && exit\n'
                                      'exec /usr/bin/pacman "$@"\n')
        (tools / "pacman").chmod(0o755)
        env = dict(os.environ, PATH=f"{tools}:{os.environ['PATH']}")
        self.rarch(0, env=env)
        self.assertIn("this is version 8.0, and rarch was tested with 7.1", self.errors)
        self.assertEqual(self.rarch(2, "--strict", env=env), [])
        self.assertIn("this is version 8.0, and rarch was tested with 7.1", self.errors)

    def test_answer_that_cannot_be_written(self):
        self.install()
        self.publish(self.new())
        with open("/dev/full", "wb") as full:
            reply = subprocess.run([RARCH, "--config", self.config], stdout=full, stderr=subprocess.PIPE, text=True, timeout=60)
        self.assertEqual(reply.returncode, 2)
        self.assertIn("cannot write the report", reply.stderr)

    def test_root_is_refused(self):
        """In a user namespace the kernel says that we are root, though we are not."""
        reply = subprocess.run(["unshare", "--map-root-user", RARCH, "--config", self.config], text=True, capture_output=True)
        self.assertEqual((reply.returncode, reply.stdout), (2, ""))
        self.assertIn("run it as an ordinary user", reply.stderr)

    def test_folder_of_packages(self):
        self.install()
        self.put("etc/x", "edit")
        self.new()
        self.assertEqual([line[:2] for line in self.rarch(1, self.base / "repo")], [("lost", "etc/x")])

    def test_locked(self):
        (self.db / "db.lck").touch()
        self.rarch(2)
        self.assertIn("pacman is at work", self.errors)

    def test_nothing_is_left_behind(self):
        self.install()
        self.publish(self.new())
        scratch = self.base.parent / "tmp"
        scratch.mkdir()
        env = dict(os.environ, TMPDIR=str(scratch))
        self.rarch(0, env=env)
        self.assertEqual(list(scratch.iterdir()), [])
        for number, wait in product((signal.SIGINT, signal.SIGTERM, signal.SIGHUP), (0, 0.02, 0.05, 0.1, 0.15)):
            process = subprocess.Popen([RARCH, "--config", self.config], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            while not list(scratch.iterdir()):
                self.assertIsNone(process.poll())
            time.sleep(wait)
            process.send_signal(number)
            process.communicate(timeout=30)
            self.assertEqual(list(scratch.iterdir()), [], (number, wait))
            # It can be ready before the signal, or already on its way out of Python.
            self.assertIn(process.returncode, (0, -number) if wait else (-number,))
        self.assertEqual(self.children(str(scratch)), {})

    def test_nothing_is_left_behind_while_pacman_works(self):
        """The same without luck: a pacman that never ends, under fakeroot, whose helper would live on."""
        self.install()
        self.publish(self.new())
        scratch, ready, waits = (self.base.parent / name for name in ("tmp", "ready", "bin/pacman"))
        scratch.mkdir()
        waits.parent.mkdir()
        waits.write_text(f"""#!/bin/sh
case "$*" in *--dbpath*) touch '{ready}'; exec sleep 600;; esac
exec {shutil.which("pacman")} "$@"
""")
        waits.chmod(0o755)
        env = dict(os.environ, TMPDIR=str(scratch), PATH=f"{waits.parent}:{os.environ['PATH']}")
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            process = subprocess.Popen([RARCH, "--config", self.config], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            while not ready.exists():
                self.assertIsNone(process.poll())
                time.sleep(0.01)
            ready.unlink()
            # The marker can be visible before the shell has become sleep.
            deadline = time.monotonic() + 5
            before = b" ".join(self.children(str(scratch)).values())
            while (b"faked" not in before or b"sleep" not in before) and time.monotonic() < deadline:
                time.sleep(0.01)
                before = b" ".join(self.children(str(scratch)).values())
            process.send_signal(number)
            process.communicate(timeout=30)
            left = self.children(str(scratch))
            for each in left:
                os.kill(each, signal.SIGKILL)
            self.assertTrue(b"faked" in before and b"sleep" in before, before)
            self.assertEqual((process.returncode, left, list(scratch.iterdir())), (-number, {}, []), number)

    def test_interrupt_ends_the_loop_of_a_script(self):
        """Ctrl-C reaches the shell and rarch. The shell goes on with its loop unless rarch ends by the signal."""
        ready, turns, tool = (self.base.parent / name for name in ("ready", "turns", "bin/pacman-conf"))
        tool.parent.mkdir()
        tool.write_text(f"#!/bin/sh\ntouch '{ready}'\nexec sleep 600\n")
        tool.chmod(0o755)
        loop = 'for _ in 1 2; do echo turn >> "$1"; "$2" --config "$3"; done'
        env = dict(os.environ, PATH=f"{tool.parent}:{os.environ['PATH']}")
        with subprocess.Popen(["bash", "-c", loop, "bash", turns, RARCH, self.config], env=env, stderr=subprocess.DEVNULL,
                              start_new_session=True) as shell:
            while not ready.exists():
                self.assertIsNone(shell.poll())
                time.sleep(0.01)
            ready.unlink()
            os.killpg(shell.pid, signal.SIGINT)
            try:
                shell.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(shell.pid, signal.SIGKILL)
        self.assertEqual(turns.read_text(), "turn\n")
        self.assertEqual(shell.returncode, -signal.SIGINT)

    def children(self, scratch):
        """Processes that know the temporary folder, by number."""
        found = {}
        for environment in Path("/proc").glob("[0-9]*/environ"):
            try:
                if scratch.encode() in environment.read_bytes():
                    found[int(environment.parent.name)] = (environment.parent / "cmdline").read_bytes()
            except OSError:
                pass
        return found

    def test_everything_is_read_only(self):
        """Works where no file but those in its own temporary folder can be written."""
        self.install()
        self.put("etc/x", "edit")
        self.publish(self.new())
        scratch = self.base.parent / "tmp"
        scratch.mkdir()
        command = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--bind", scratch, scratch,
                   "--setenv", "TMPDIR", scratch, RARCH, "--config", self.config]
        reply = subprocess.run(command, text=True, capture_output=True, timeout=60)
        self.assertIn("lost ", reply.stdout, reply.stderr)


if __name__ == "__main__":
    main()
