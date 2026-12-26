"""Compare the ordinary user's preview to a subsequent disposable -Syu."""
from subprocess import run
from unittest import main
import os
import tarfile

from command import Fixture
from root import make_package, pacman

B = "backup = etc/x\n"


class Upgrade(Fixture):
    def old(self, name="zzone", files=None, extra="", mtree=True):
        files = {"etc/x": "old"} if files is None else files
        pacman(self.base, "-U", make_package(self.cache, name, "1-1", files, extra, mtree=mtree))

    def new(self, name="zzone", files=None, extra=""):
        files = {"etc/x": "new"} if files is None else files
        return make_package(self.cache, name, "2-1", files, extra)

    def repo(self, *archives, policy=""):
        run(["repo-add", "-q", self.cache / "sample.db.tar.gz", *archives], timeout=30, check=True)
        with self.config.open("a") as stream:
            stream.write(policy + f"\n[sample]\nServer = file://{self.cache}\n")

    def put(self, value, name="x"):
        (self.root / "etc" / name).write_text(value)

    def compare(self, code, expected, *messages, refused=False):
        output = self.check(code, sync=True)
        for message in messages:
            self.assertIn(message, output)
        if not code:
            self.assertNotIn("lost  ", output)
        committed = pacman(self.base, "-Syu", ok=not refused)
        if refused:
            self.assertIn("exists in filesystem", committed)
        self.assertEqual({p.name: p.read_text() for p in (self.root / "etc").iterdir()}, expected)
        return output

    def test_clean_backup_deletes_pending(self):
        self.old(extra=B)
        self.put("review", "x.pacnew")
        self.repo(self.new(extra=B))
        self.compare(1, {"x": "new"}, "lost  'etc/x.pacnew'")

    def test_even_a_kept_owners_file_is_deleted(self):
        self.old(extra=B)
        self.old("zztwo", {"etc/x.pacnew": "theirs"})
        self.repo(self.new(extra=B))
        self.compare(1, {"x": "new"}, "0 losses", "side file replaced  'etc/x.pacnew'  owned by zztwo")
        self.assertIn("missing", pacman(self.base, "-Qk", "zztwo", ok=False))

    def test_edit_to_a_kept_owners_file(self):
        self.old(extra=B)
        self.old("zztwo", {"etc/x.pacnew": "theirs"})
        self.put("review", "x.pacnew")
        self.repo(self.new(extra=B))
        self.compare(1, {"x": "new"}, "lost  'etc/x.pacnew'", "owned by zztwo", "1 loss")

    def test_plain_control(self):
        self.old()
        self.put("review", "x.pacnew")
        self.repo(self.new())
        self.compare(0, {"x": "new", "x.pacnew": "review"}, "safe  'etc/x.pacnew'")

    def test_local_copy_survives(self):
        self.old()
        self.put("edit")
        self.put("edit", "x.pacnew")
        self.repo(self.new())
        self.compare(0, {"x": "new", "x.pacnew": "edit"}, "bytes remain at 'etc/x.pacnew'")

    def test_old_vendor_copy_removed(self):
        self.old(extra=B)
        self.put("old", "x.pacnew")
        self.repo(self.new(extra=B))
        self.compare(0, {"x": "new"}, "safe bytes  'etc/x.pacnew'  removed")

    def test_unknown_still_names_pending(self):
        self.old(mtree=False)
        self.put("review", "x.pacnew")
        self.repo(self.new(), policy="NoUpgrade = etc/x\n")
        self.compare(2, {"x": "old", "x.pacnew": "new"}, "unknown  'etc/x.pacnew'")

    def test_newly_marked_backup(self):
        self.old()
        self.put("edit")
        self.put("review", "x.pacnew")
        self.repo(self.new(extra=B))
        self.compare(1, {"x": "edit", "x.pacnew": "new"}, "lost  'etc/x.pacnew'", "kept beside")

    def test_no_upgrade(self):
        self.old()
        self.put("review", "x.pacnew")
        self.repo(self.new(), policy="NoUpgrade = etc/x\n")
        self.compare(1, {"x": "old", "x.pacnew": "new"}, "lost  'etc/x.pacnew'")

    def test_equal_defaults_replace_only_an_existing_pending_file(self):
        self.old(extra=B)
        self.put("edit")
        self.put("review", "x.pacnew")
        self.repo(self.new(files={"etc/x": "old"}, extra=B))
        self.compare(1, {"x": "edit", "x.pacnew": "old"}, "lost  'etc/x.pacnew'")

    def test_equal_defaults_without_pending(self):
        self.old(extra=B)
        self.put("edit")
        self.repo(self.new(files={"etc/x": "old"}, extra=B))
        self.compare(0, {"x": "edit"}, "safe  'etc/x'")

    def test_pacsave_rotates(self):
        self.old(extra=B)
        self.put("edit")
        self.put("review", "x.pacsave")
        self.put("earlier", "x.pacsave.1")
        self.repo(self.new())
        self.compare(0, {"x": "new", "x.pacsave": "edit", "x.pacsave.1": "review",
                         "x.pacsave.2": "earlier"}, "saved at 'etc/x.pacsave'", "moved to 'etc/x.pacsave.1'")

    def test_numbered_save_across_gap(self):
        self.old(extra=B)
        self.put("edit")
        self.old("zztwo", {"etc/x.pacsave.2": "earlier"})
        self.repo(self.new())
        self.compare(2, {"x": "new", "x.pacsave": "edit", "x.pacsave.3": "earlier"},
                     "numbered save 'etc/x.pacsave.2' claimed by zztwo")

    def test_owned_rotation_target(self):
        self.old(extra=B)
        self.put("edit")
        self.put("review", "x.pacsave")
        self.old("zztwo", {"etc/x.pacsave.1": "earlier"})
        self.repo(self.new())
        self.compare(2, {"x": "new", "x.pacsave": "edit", "x.pacsave.1": "review",
                         "x.pacsave.2": "earlier"}, "Unknown 'etc/x'", "owned by zztwo")

    def handoff(self, extra):
        self.old(extra=B)
        self.put("edit")
        self.old("zztwo", {"etc/y": "y"})
        self.repo(self.new(files={}), self.new("zztwo", extra=extra))

    def test_plain_receiver(self):
        self.handoff("")
        self.compare(1, {"x": "new"}, "lost  'etc/x'  zzone (backup) -> zztwo (plain)")

    def test_backup_receiver(self):
        self.handoff(B)
        self.compare(0, {"x": "edit", "x.pacnew": "new"}, "kept beside", "zzone (backup) -> zztwo (backup)")

    def test_ordered_no_extract(self):
        self.old(files={"etc/x": "old", "etc/y": "old"})
        self.put("edit")
        self.repo(self.new(files={"etc/x": "new", "etc/y": "new"}), policy="NoExtract = etc/* !etc/y\n")
        self.compare(1, {"y": "new"}, "lost  'etc/x'", "NoExtract  'etc/x'  absent")

    def test_unowned_still_conflicts(self):
        self.old(files={})
        self.put("edit")
        self.repo(self.new(), policy="NoExtract = etc/x\n")
        self.compare(1, {"x": "edit"}, "Unowned", refused=True)

    def test_fresh_skipped(self):
        self.old(files={})
        self.repo(self.new(), policy="NoExtract = etc/x\n")
        self.compare(0, {}, "NoExtract  'etc/x'  absent")
        self.assertIn("etc/x", pacman(self.base, "-Ql", "zzone"))

    def test_stale_empty_database(self):
        self.old()
        self.put("edit")
        self.repo(self.new())
        stale = self.db / "sync/sample.db"
        with tarfile.open(stale, "w:gz"):
            pass
        os.utime(stale, (1, 1))
        self.compare(1, {"x": "new"}, "sync sample sha256", "target sample/zzone 2-1", "lost  'etc/x'")

    def test_ignore(self):
        self.old()
        self.repo(self.new(), policy="IgnorePkg = zzone\n")
        self.compare(0, {"x": "old"}, "0 incoming", "ignoring")

    def test_replacement(self):
        self.old(extra=B)
        self.put("edit")
        self.repo(self.new("zztwo", extra="replaces = zzone\n"))
        self.compare(0, {"x": "new", "x.pacsave": "edit"}, "remove zzone", "saved at 'etc/x.pacsave'")

    def test_false_replacement_predicate(self):
        self.old()
        self.old("zztwo", {"etc/y": "y"})
        self.repo(self.new("zztwo", extra="replaces = zzone<1\n"))
        output = self.compare(1, {"x": "old", "y": "y"}, "TwoOwners  zzone, zztwo", refused=True)
        self.assertNotIn("remove zzone", output)

    def test_absolute_link_does_not_hide_a_loss(self):
        self.old()
        self.put("edit")
        self.old("zztwo", {})
        self.repo(self.new(), self.new("zztwo", {"etc/link": ("/usr",)}))
        output = self.check(2, sync=True)
        self.assertIn("lost  'etc/x'", output)
        self.assertIn("partial findings", output)
        self.assertIn("zztwo -", output)
        pacman(self.base, "-Syu")
        self.assertEqual((self.root / "etc/x").read_text(), "new")
        self.assertEqual(os.readlink(self.root / "etc/link"), "/usr")

    def test_missing_baseline(self):
        self.old(mtree=False)
        self.put("edit")
        self.repo(self.new())
        self.compare(2, {"x": "new"}, "Unknown 'etc/x'")

    def test_effective_config(self):
        self.old()
        self.put("edit")
        self.repo(self.new(), policy=f"RootDir = {self.root}\nDBPath = {self.db}\nVerbosePkgLists\n"
                  "CheckSpace\nParallelDownloads = 4\nColor\nDownloadUser = nobody\n")
        result = self.check(1, sync=True, configured=True)
        self.assertIn(f"root {str(self.root)!r}  db {str(self.db)!r}", result)
        self.assertIn("lost  'etc/x'", result)
        self.assertIn("effective configuration sha256", result)
        self.assertIn("private downloads run as the calling user", result)

    def test_private_download(self):
        self.old()
        self.put("edit")
        self.repo(self.new())
        output = self.check(1, "--cache", self.incoming, "--download", sync=True)
        self.assertIn("lost  'etc/x'", output)

    def replace_directory(self, same):
        self.old(files={"etc/dir/": None, "etc/dir/z": "x"})
        self.old("zztwo", {})
        link = {"etc/dir": ("other",)}
        self.repo(self.new(files=link if same else {}), self.new("zztwo", {} if same else link))

    def test_directory_transfer(self):
        self.replace_directory(False)
        self.assertIn("DirectoryTransfer", self.check(1, sync=True))
        self.assertIn("exists in filesystem", pacman(self.base, "-Syu", ok=False))
        self.assertEqual((self.root / "etc/dir/z").read_text(), "x")

    def test_directory_same_owner(self):
        self.replace_directory(True)
        self.assertIn("Unknown 'etc/dir'", self.check(2, sync=True))
        pacman(self.base, "-Syu")
        self.assertEqual(os.readlink(self.root / "etc/dir"), "other")


if __name__ == "__main__":
    main()
