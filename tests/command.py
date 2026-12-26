"""Run under fakeroot. All pacman paths point inside a new scratch tree."""
from io import BytesIO
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
from unittest import TestCase, main
import hashlib
import os
import tarfile

from root import make_package, pacman, setup

COMMAND = Path(__file__).resolve().parents[1] / "rarch"


class Fixture(TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name) / "fixture"
        setup(self.base)
        self.root = self.base / "root"
        self.cache = self.base / "cache"
        self.incoming = self.base / "incoming"
        self.db = self.base / "db"
        self.config = self.base / "pacman.conf"
        (self.db / "local/ALPM_DB_VERSION").write_text("9\n")

    def check(self, code, *args, sync=False, configured=False):
        command = [COMMAND, "check", "--root", self.root, "--dbpath", self.db,
                   "--cache", self.cache, "--config", self.config, *args]
        if configured:
            command = [COMMAND, "check", "--config", self.config, *args]
        if not sync:
            command.append(self.incoming)
        before = snapshot(self.base)
        env = {k: v for k, v in os.environ.items() if not k.startswith("FAKEROOT") and k != "LD_PRELOAD"}
        reply = run(command, capture_output=True, text=True, timeout=30, env=env)
        self.assertEqual(snapshot(self.base), before)
        self.assertEqual(reply.returncode, code, reply.stderr + reply.stdout)
        return reply.stdout + reply.stderr

    def install(self, version="1-1", files=None, extra=""):
        archive = make_package(self.cache, "demo", version, files or {"usr/bin/tool": "old"}, extra)
        pacman(self.base, "-U", archive)
        return archive


class Command(Fixture):
    def test_locked(self):
        (self.db / "db.lck").touch()
        self.assertIn("database locked", self.check(2))

    def test_unknown_config(self):
        self.assertIn("pacman-conf failed", self.check(2, "--config", self.base / "absent"))

    def test_folder_keeps_independent_findings(self):
        self.install(files={"etc/tool": "old"}, extra="backup = etc/tool\n")
        (self.root / "etc/tool.pacnew").write_text("notes")
        make_package(self.incoming, "demo", "2-1", {"etc/tool": "new"}, "backup = etc/tool\n")
        make_package(self.incoming, "zzscript", "1-1", {".INSTALL": "extra"})
        result = self.check(2)
        self.assertIn("partial findings", result)
        self.assertIn("lost  'etc/tool.pacnew'", result)
        self.assertIn(".INSTALL", result)

    def test_clear(self):
        archive = make_package(self.incoming, "demo", "1-1", {"usr/bin/tool": "new"})
        self.assertIn("clear", self.check(0))
        pacman(self.base, "-U", archive)
        self.assertEqual((self.root / "usr/bin/tool").read_text(), "new")

    def test_unowned(self):
        target = self.root / "usr/bin/tool"
        target.write_text("local")
        archive = make_package(self.incoming, "demo", "1-1", {"usr/bin/tool": "new"})
        self.assertIn(str(archive), pacman(self.base, "-U", "--print", archive))
        self.assertIn("Unowned  demo  'usr/bin/tool'", self.check(1))
        self.assertIn("exists in filesystem", pacman(self.base, "-U", archive, ok=False))

    def test_same_file(self):
        packages = [make_package(self.incoming, name, "1-1", {"usr/bin/tool": name}) for name in ("a", "b")]
        self.assertIn("TwoOwners  a, b", self.check(1))
        self.assertIn("exists in both", pacman(self.base, "-U", *packages, ok=False))

    def test_parent_link(self):
        (self.root / "usr/out").symlink_to(self.base)
        make_package(self.incoming, "demo", "1-1", {"usr/out/test": "new"})
        self.assertIn("Escape", self.check(1))

    def test_implicit_parent(self):
        make_package(self.incoming, "a", "1-1", {"opt/tool": "leaf"})
        make_package(self.incoming, "b", "1-1", {"opt/tool/x": "child"})
        self.assertIn("FileAndDirectory  a, b  'opt/tool'", self.check(1))

    def test_transfer(self):
        self.install()
        make_package(self.incoming, "successor", "1-1", {"usr/bin/tool": "new"})
        self.assertIn("TwoOwners  demo, successor", self.check(1))
        self.assertIn("unrecognized arguments", self.check(2, "--remove", "demo"))

    def test_unmodified_config(self):
        self.install(files={"etc/tool": "old"}, extra="backup = etc/tool\n")
        make_package(self.incoming, "demo", "2-1", {"etc/tool": "new"}, "backup = etc/tool\n")
        self.assertIn("clear", self.check(0))

    def test_changed_config(self):
        self.install(files={"etc/tool": "old"}, extra="backup = etc/tool\n")
        (self.root / "etc/tool").write_text("edited")
        archive = make_package(self.incoming, "demo", "2-1", {"etc/tool": "new"}, "backup = etc/tool\n")
        self.assertIn("kept beside  'etc/tool'  incoming at 'etc/tool.pacnew'", self.check(0))
        pacman(self.base, "-U", archive)
        self.assertEqual((self.root / "etc/tool.pacnew").read_text(), "new")

    def test_rollback(self):
        self.install("2-1")
        archive = make_package(self.incoming, "demo", "1-1", {"usr/bin/tool": "new"})
        self.assertIn("Downgrade  demo  2-1 -> 1-1", self.check(1))
        self.assertIn("downgrading", pacman(self.base, "-U", archive))

    def test_rebuild(self):
        original = self.install()
        make_package(self.incoming, "demo", "1-1", {"usr/bin/tool": "new"})
        self.assertIn("Unverified  demo", self.check(1))
        history = self.base / "history"
        digest = hashlib.sha256(original.read_bytes()).hexdigest()
        history.write_text(f"demo 1-1 {digest}\n")
        self.assertIn("Rebuilt  demo", self.check(1, "--history", history))

    def test_printed_upgrade(self):
        self.install()
        archive = make_package(self.cache, "demo", "2-1", {"usr/bin/tool": "new"})
        repository(self.base, archive)
        self.assertIn("demo", pacman(self.base, "-Su", "--print"))
        self.assertIn("1 incoming", self.check(0, sync=True))
        pacman(self.base, "-Su")
        self.assertIn("0 incoming", self.check(0, sync=True))
        self.assertEqual((self.root / "usr/bin/tool").read_text(), "new")

    def test_missing_sync_database_is_not_an_empty_plan(self):
        with self.config.open("a") as config:
            config.write(f"\n[unavailable]\nServer = file://{self.cache}\n")
        self.assertIn("unavailable.db", self.check(2, sync=True))

    def test_missing_cached_archive(self):
        self.install()
        archive = make_package(self.incoming, "demo", "2-1", {"usr/bin/tool": "new"})
        repository(self.base, archive)
        self.assertIn(archive.name, self.check(2, sync=True))

    def test_tampered_cache(self):
        self.install()
        archive = make_package(self.cache, "demo", "2-1", {"usr/bin/tool": "new"})
        repository(self.base, archive)
        make_package(self.cache, "demo", "2-1", {"usr/bin/tool": "other"})
        self.assertIn("differs from sync record", self.check(2, sync=True))


def snapshot(base):
    return {p.relative_to(base): (p.lstat().st_mtime_ns, os.readlink(p) if p.is_symlink()
            else p.read_bytes() if p.is_file() else None) for p in base.rglob("*")}


def repository(base, archive):
    raw = archive.read_bytes()
    fields = {
        "FILENAME": archive.name, "NAME": "demo", "BASE": "demo", "VERSION": "2-1",
        "DESC": "test", "ARCH": "any", "CSIZE": len(raw), "ISIZE": 12,
        "SHA256SUM": hashlib.sha256(raw).hexdigest(),
    }
    content = "".join(f"%{key}%\n{value}\n\n" for key, value in fields.items()).encode()
    with tarfile.open(base / "db/sync/test.db", "w:gz") as stream:
        member = tarfile.TarInfo("demo-2-1/desc")
        member.size = len(content)
        stream.addfile(member, BytesIO(content))
    (base / "cache/test.db").write_bytes((base / "db/sync/test.db").read_bytes())
    with (base / "pacman.conf").open("a") as config:
        config.write(f"\n[test]\nServer = file://{base}/cache\n")


if __name__ == "__main__":
    main()
