"""Made-up packages in the shape that makepkg gives them, and a small system to install them in."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import gzip
import hashlib
import os
import subprocess
import sys
import tarfile

# The tests in the workflow run on the program out of the archive.
RARCH = Path(os.environ.get("RARCH", Path(__file__).resolve().parent.parent / "rarch")).resolve()
sys.path.insert(0, str(RARCH.parent))
TIME = 1700000000
B = "backup = etc/x\n"


def make_package(folder, name, version, files, extra="", *, mtree="sha256"):
    """A value in files is a text, None for a folder or (target,) for a link. mtree can be sha256, md5 or None."""
    info = (f"pkgname = {name}\npkgbase = {name}\npkgver = {version}\npkgdesc = made up\nurl = https://example.org\n"
            f"builddate = {TIME}\npackager = Nobody\nsize = 1\narch = any\n{extra}")
    entries = {}
    for path, value in files.items():
        parts = path.rstrip("/").split("/")
        for depth in range(1, len(parts)):
            entries.setdefault("/".join(parts[:depth]) + "/", None)
        entries[path] = value
    scripts = {path: entries.pop(path) for path in [*entries] if path == ".INSTALL"}
    entries = {**scripts, ".PKGINFO": info, **entries}
    if mtree:
        lines = ["#mtree", f"/set type=file uid=0 gid=0 mode=644 time={TIME}.0"]
        for path, value in entries.items():
            name_there = "./" + "".join(c if c.isalnum() or c in "./_-@" else "".join(f"\\{b:03o}" for b in c.encode())
                                        for c in path.rstrip("/"))
            if value is None:
                lines.append(f"{name_there} mode=755 type=dir")
            elif isinstance(value, tuple):
                lines.append(f"{name_there} mode=777 type=link link={value[0]}")
            else:
                raw = value.encode()
                lines.append(f"{name_there} size={len(raw)} {mtree}digest={hashlib.new(mtree, raw).hexdigest()}")
        entries = {".MTREE": gzip.compress("\n".join([*lines, ""]).encode(), mtime=0), **entries}

    archive = folder / f"{name}-{version}-any.pkg.tar"
    with tarfile.open(archive, "w", format=tarfile.PAX_FORMAT) as stream:
        for path, value in entries.items():
            member = tarfile.TarInfo(path.rstrip("/"))
            member.mtime = TIME
            if value is None:
                member.type, member.mode = tarfile.DIRTYPE, 0o755
                stream.addfile(member)
            elif isinstance(value, tuple):
                member.type, (member.linkname,) = tarfile.SYMTYPE, value
                stream.addfile(member)
            else:
                raw = value if isinstance(value, bytes) else value.encode()
                member.size = len(raw)
                stream.addfile(member, BytesIO(raw))
    return archive


def setup(base):
    for name in ("root/etc", "root/usr", "db/local", "db/sync", "old", "repo", "cache", "hooks"):
        (base / name).mkdir(parents=True)
    (base / "db/local/ALPM_DB_VERSION").write_text("9\n")
    (base / "pacman.conf").write_text(
        f"[options]\nArchitecture = auto\nSigLevel = Never\nLocalFileSigLevel = Never\nRootDir = {base}/root\n"
        f"DBPath = {base}/db\nCacheDir = {base}/cache\nLogFile = {base}/log\nHookDir = {base}/hooks\n")


def pacman(base, *options, ok=True):
    command = ["fakeroot", "pacman", "--config", base / "pacman.conf", "--noconfirm", *options]
    reply = subprocess.run(command, text=True, capture_output=True, timeout=60, env=dict(os.environ, LC_ALL="C.UTF-8"))
    if (reply.returncode == 0) != ok:
        raise AssertionError((command, reply.stdout, reply.stderr))
    return reply.stdout + reply.stderr


def content(path):
    return ("-> " + os.readlink(path) if path.is_symlink() else None if path.is_dir() else path.read_text())


def snapshot(folder):
    return {str(p.relative_to(folder)): (p.lstat().st_mtime_ns, p.lstat().st_mode, None if p.is_symlink() or p.is_dir()
            else hashlib.sha256(p.read_bytes()).digest()) for p in folder.rglob("*")}


class System(TestCase):
    """One scratch system for each test. The methods read like the story of a computer."""

    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name) / "system"
        setup(self.base)
        self.root, self.db, self.config = self.base / "root", self.base / "db", self.base / "pacman.conf"

    def install(self, name="one", files=None, extra="", version="1-1", **options):
        files = {"etc/x": "old"} if files is None else files
        pacman(self.base, "-U", make_package(self.base / "old", name, version, files, extra, **options))

    def new(self, name="one", files=None, extra="", version="2-1", **options):
        files = {"etc/x": "new"} if files is None else files
        return make_package(self.base / "repo", name, version, files, extra, **options)

    def publish(self, *archives, policy=""):
        subprocess.run(["repo-add", "-q", self.base / "repo/sample.db.tar.gz", *archives], check=True, timeout=60)
        with self.config.open("a") as stream:
            stream.write(f"{policy}\n[sample]\nServer = file://{self.base}/repo\n")

    def put(self, path, value):
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_text(value)

    def rarch(self, code, *options, env=None):
        """The answer. Whatever happens, no file of the system may change."""
        before = snapshot(self.base)
        reply = subprocess.run([RARCH, "--all", "--config", self.config, *options], text=True, capture_output=True,
                               timeout=120, env=env)
        self.assertEqual(snapshot(self.base), before, "rarch changed something")
        self.assertEqual(reply.returncode, code, reply.stdout + reply.stderr)
        self.errors = reply.stderr
        return [(line.split()[0], line.split()[1].removeprefix(f"{self.root}/"), line)
                for line in reply.stdout.splitlines()[1:] if not line.startswith("Keep a copy")]

    def upgrade(self, code, said, files, refused=False):
        """rarch says this, then pacman upgrades and /etc holds these files."""
        lines = self.rarch(code)
        self.assertEqual(sorted((word, path) for word, path, _ in lines), sorted(said), self.errors)
        pacman(self.base, "-Syu", ok=not refused)
        there = {str(p.relative_to(self.root / "etc")): content(p) for p in (self.root / "etc").rglob("*")}
        self.assertEqual({k: v for k, v in there.items() if v is not None}, files)
        return lines
