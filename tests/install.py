"""Exercise only the installer, in a marked disposable Arch root. See CONTRIBUTING.md."""
from pathlib import Path
import os
import shutil
import stat
import subprocess
import sys

root = Path(sys.argv[1]).resolve()
if root.samefile("/") or not (root / ".rarch-disposable").is_file():
    sys.exit("need a marked, empty test root")
source = root / "src"
hook = root / "etc/pacman.d/hooks/00-rarch.hook"
private = root / "usr/local/lib/rarch"
assert not hook.exists() and not private.exists()


def switch(action, ok=True):
    result = subprocess.run([shutil.which("chroot"), root, "/src/install-hook", action],
                            capture_output=True, timeout=10)
    assert (result.returncode == 0) == ok, result


def snapshot():
    def value(p):
        s = p.lstat()
        data = os.readlink(p) if p.is_symlink() else p.read_bytes() if stat.S_ISREG(s.st_mode) else None
        return s.st_mode, s.st_uid, s.st_gid, data
    return {p: value(p) for d in ("etc", "usr/local") for p in (root / d).rglob("*")}


before = snapshot()
switch("enable")
assert hook.is_file()
switch("disable")
assert not hook.exists() and (private / "rarch").is_file()
switch("enable")
switch("remove")
switch("remove")
assert snapshot() == before

# Empty directories and other people's files belong to them.
hook.parent.mkdir(parents=True, exist_ok=True)
private.parent.mkdir(parents=True, exist_ok=True)
before = snapshot()
switch("enable")
installed = snapshot()
judge = source / "rarchlib/judge"
judge.rename(source / "away")
try:
    switch("enable", ok=False)
    assert snapshot() == installed
finally:
    (source / "away").rename(judge)
# Recover a missing checker without deleting the rest by hand.
(private / "rarchlib/judge").unlink()
switch("enable")
assert snapshot() == installed
extra = private / "mine"
extra.write_text("keep")
switch("enable", ok=False)
switch("remove", ok=False)
assert extra.read_text() == "keep"
extra.unlink()
entry = private / "rarch"
saved = entry.read_bytes()
entry.write_text("changed")
for action in ("enable", "remove"):
    switch(action, ok=False)
    assert entry.read_text() == "changed"
entry.write_bytes(saved)
entry.unlink()
switch("remove")
assert snapshot() == before
for target in (private, hook):
    target.symlink_to(source)
    prior = snapshot()
    for action in ("enable", "remove"):
        switch(action, ok=False)
        assert snapshot() == prior
    target.unlink()
for path in (private.parent, hook.parent):
    mode = path.stat().st_mode
    path.chmod(0o775)
    switch("enable", ok=False)
    path.chmod(mode)
    assert snapshot() == before
hook.write_text("another hook")
for action in ("enable", "disable", "remove"):
    switch(action, ok=False)
    assert hook.read_text() == "another hook"
print("Installation, disabled update, removal, failed update and existing files checked.")
