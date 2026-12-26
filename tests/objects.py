"""Isolate refusals. One conflicting file can stop an entire transaction."""
from itertools import product
from unittest import main

from command import Fixture
from root import make_package, pacman


class Objects(Fixture):
    def setUp(self):
        super().setUp()
        self.x = self.root / "etc/x"
        self.pending = self.root / "etc/x.pacnew"

    def backup(self):
        flag = "backup = etc/x\n"
        self.install(files={"etc/x": "old"}, extra=flag)
        self.x.unlink()
        return make_package(self.incoming, "demo", "2-1", {"etc/x": "new"}, flag)

    def linked(self, content):
        archive = self.backup()
        destination = self.root / "etc/target"
        if content:
            destination.write_text(content)
        self.x.symlink_to("target")
        self.assertIn("Unknown 'etc/x'", self.check(2))
        pacman(self.base, "-U", archive)
        if content:
            self.assertEqual(destination.read_text(), content)
        else:
            self.assertFalse(destination.exists())
        if content == "old":
            self.assertFalse(self.x.is_symlink())
            self.assertEqual(self.x.read_text(), "new")
            self.assertFalse(self.pending.exists())
        else:
            self.assertEqual(self.x.readlink().as_posix(), "target")
            self.assertEqual(self.pending.read_text(), "new")

    def test_link_to_old(self):
        self.linked("old")

    def test_link_to_edit(self):
        self.linked("edit")

    def test_dangling_link(self):
        self.linked(None)

    def test_directory(self):
        archive = self.backup()
        self.x.mkdir()
        self.assertIn("Unknown 'etc/x'", self.check(2))
        self.assertIn("transaction aborted", pacman(self.base, "-U", archive, ok=False))
        self.assertTrue(self.x.is_dir())

    def test_side_directory(self):
        archive = self.backup()
        self.x.write_text("edit")
        self.pending.mkdir()
        self.assertIn("Unknown 'etc/x'", self.check(2))
        pacman(self.base, "-U", archive)
        self.assertEqual(self.x.read_text(), "edit")
        self.assertEqual(self.pending.read_text(), "new")

    def test_unowned_plain(self):
        archive = make_package(self.incoming, "demo", "1-1", {"etc/x": "new"})
        original = self.config.read_text()
        for upgrade, exclude, active, pending, saved in product(
                (False, True), (False, True), ("edit", "new"), ("", "review", "new"), ("", "prior")):
            self.x.write_text(active)
            backup = self.root / "etc/x.pacsave"
            for path, value in ((self.pending, pending), (backup, saved)):
                if value:
                    path.write_text(value)
                else:
                    path.unlink(missing_ok=True)
            self.config.write_text(original + upgrade * "NoUpgrade = etc/x\n" + exclude * "NoExtract = etc/x\n")
            self.assertIn("Unowned", self.check(1))
            self.assertIn("exists in filesystem", pacman(self.base, "-U", archive, ok=False))
            self.assertEqual(self.x.read_text(), active)
            for path, value in ((self.pending, pending), (backup, saved)):
                self.assertEqual(path.read_text() if path.exists() else "", value)


if __name__ == "__main__":
    main()
