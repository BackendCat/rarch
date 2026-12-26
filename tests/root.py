"""Synthetic packages only. Run under fakeroot with a fresh scratch path."""
from io import BytesIO
from pathlib import Path
from subprocess import run
import os
import sys
import tarfile


def make_package(folder, name, version, files, extra=""):
    archive = folder / f"{name}-{version}-any.pkg.tar"
    info = (
        f"pkgname = {name}\npkgver = {version}\npkgdesc = test\n"
        "builddate = 1700000000\npackager = Test\nsize = 12\narch = any\n" + extra
    )
    with tarfile.open(archive, "w", format=tarfile.USTAR_FORMAT) as stream:
        for path, content in {".PKGINFO": info, **files}.items():
            member = tarfile.TarInfo(path)
            member.size = len(content.encode())
            stream.addfile(member, BytesIO(content.encode()))
    return archive


def setup(base):
    base.mkdir()
    for folder in ("root/etc", "root/usr/bin", "db/local", "db/sync", "cache", "hooks", "incoming"):
        (base / folder).mkdir(parents=True)
    (base / "pacman.conf").write_text(
        f"[options]\nArchitecture = auto\nSigLevel = Never\nLocalFileSigLevel = Never\n"
        f"CacheDir = {base}/cache\nLogFile = {base}/log\nHookDir = {base}/hooks\n"
    )


def pacman(base, *args, ok=True):
    command = ["pacman", "--root", base / "root", "--dbpath", base / "db",
               "--config", base / "pacman.conf", "--noconfirm", *args]
    reply = run(command, text=True, capture_output=True, timeout=15, env=dict(os.environ, LC_ALL="C"))
    if (reply.returncode == 0) != ok:
        raise AssertionError((command, reply.stdout, reply.stderr))
    return reply.stdout + reply.stderr


def exercise(base):
    setup(base)
    archive = make_package(base / "incoming", "demo", "1-1", {"usr/bin/tool": "new"})
    target = base / "root/usr/bin/tool"
    target.write_text("private")
    preview = pacman(base, "-U", "--print", archive)
    assert str(archive) in preview and "exists in filesystem" not in preview, preview
    refused = pacman(base, "-U", archive, ok=False)
    assert "exists in filesystem" in refused and target.read_text() == "private", refused
    print("unowned destination: pacman -U --print listed it, pacman -U refused")


if __name__ == "__main__":
    exercise(Path(sys.argv[1]).resolve())
