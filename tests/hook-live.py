"""Destructive. Run as root against a throwaway Arch chroot, never the host.
See CONTRIBUTING.md. The optional proc mirror is only for a container
which cannot mount proc. It supplies the two entries for our child.
"""
from argparse import ArgumentParser
from io import BytesIO
from pathlib import Path
import hashlib
import os
import pty
import select
import shutil
import subprocess
import sys
import tarfile
import time

from fixtures import make_package, TIME

parser = ArgumentParser(description=__doc__)
parser.add_argument("root", type=Path)
parser.add_argument("--mirror-proc", action="store_true")
parser.add_argument("--series", type=Path)
parser.add_argument("--baseline", action="store_true")
args = parser.parse_args()
ROOT = args.root.resolve()
MIRROR = args.mirror_proc
LAB = ROOT / "lab"
HOOK = ROOT / "etc/pacman.d/hooks/00-rarch.hook"
BIN = ROOT / "usr/local/lib/rarch"
PROMPT = b"Type yes"
if ROOT.samefile("/") or not (ROOT / ".rarch-disposable").is_file() or not (ROOT / "src/install-hook").is_file():
    sys.exit("need an expendable test root with /src/install-hook and /.rarch-disposable")
LAB.mkdir()
(ROOT / "cache").mkdir()


def switch(action, *, refuse=False):
    chroot = "/usr/bin/chroot" if Path("/usr/bin/chroot").exists() else "/usr/sbin/chroot"
    result = subprocess.run([chroot, ROOT, "/src/install-hook", action], capture_output=True, timeout=10)
    if refuse:
        assert result.returncode and not HOOK.exists(), result
        return
    result.check_returncode()
    assert HOOK.exists() == (action == "enable")


def enter(command):
    if MIRROR:
        parent = ROOT / "proc" / str(os.getpid())
        parent.mkdir()
        (parent / "exe").symlink_to(command[0])
        (parent / "cmdline").write_bytes(os.fsencode("\0".join(command) + "\0"))
        if MIRROR == "link":
            (parent / "cmdline").rename(parent / "other")
            (parent / "cmdline").symlink_to("other")
    os.chroot(ROOT)
    os.chdir("/")


def interactive(command, answer, *, expect=True):
    pid, master = pty.fork()
    if not pid:
        try:
            enter(command)
            os.execve(command[0], command, ENV)
        finally:
            os._exit(127)
    output = b""
    try:
        questions = [(b"Proceed with installation? [Y/n] ", b"y")]
        if expect:
            questions.append((PROMPT, answer))
        for question, response in [*questions, (None, None)]:
            while not question or question not in output:
                if not select.select([master], [], [], 15)[0]:
                    raise TimeoutError(output)
                try:
                    part = os.read(master, 4096)
                except OSError:
                    part = b""
                if not part:
                    assert not question, output
                    break
                output += part
                if not expect:
                    assert PROMPT not in output, output
            if question:
                if question == PROMPT:
                    parent = Path("/proc") / str(pid)
                    assert (parent / "exe").samefile(ROOT / "usr/bin/pacman")
                    assert (parent / "cmdline").read_bytes() == os.fsencode("\0".join(command) + "\0")
                if question != PROMPT:
                    time.sleep(0.05)  # pacman flushes its input as it prints the question.
                if response is None:
                    break  # Close the terminal at the hook's question.
                os.write(master, response + b"\n")
    finally:
        os.close(master)
        _, status = os.waitpid(pid, 0)
    if expect:
        assert output.index(b"lost") < output.index(PROMPT), output
    else:
        assert PROMPT not in output, output
    return os.waitstatus_to_exitcode(status), output.decode()


ENV = {"LC_ALL": "C.UTF-8", "PATH": "/usr/bin"}


def run(*args):
    cmd = ["/usr/bin/pacman", *args]
    return subprocess.run(cmd, preexec_fn=lambda: enter(cmd), capture_output=True, timeout=90, text=True, env=ENV)


if args.series:
    from hook_series import replay
    replay(ROOT, args.series, switch, run, args.baseline)
    sys.exit(0)


def pacman(*args, stop=None, answer=None):
    cmd = ["/usr/bin/pacman", *args]
    if answer is None:
        reply = run(*args, "--noconfirm")
        code, output = reply.returncode, reply.stdout + reply.stderr
        assert PROMPT.decode() not in output, output
    else:
        code, output = interactive(cmd, answer)
    if stop:
        assert code and "00-rarch.hook" in output and stop in output, output
    else:
        assert code == 0, output
        if HOOK.exists() and answer is None:
            assert "00-rarch.hook" in output and "rarch:" not in output, output
    return output


def package(name, version, value="old", backup=False, replaces=None, script=False):
    path = {"locale": "etc/\u00e4.conf", "hide": "etc/closed/hide"}.get(name, "etc/" + name)
    extra = f"backup = {path}\n" if backup else ""
    if replaces:
        extra += f"replaces = {replaces}\nconflict = {replaces}\n"
    files = {}
    if name == "python":
        target = os.readlink(ROOT / "usr/bin/python3")
        files["usr/bin/python3"] = (target if version == "1-1" else "./" + target,)
    if name == "link":
        files["etc/a"] = "other" if version == "1-1" else "old"
    files[path] = value
    if script:
        files[".INSTALL"] = "post_upgrade() { :; }\n"
    archive = make_package(LAB, name, version, files, extra)
    fields = dict(NAME=name, VERSION=version, ARCH="any", FILENAME=archive.name,
                  ISIZE=1, CSIZE=archive.stat().st_size, SHA256SUM=hashlib.sha256(archive.read_bytes()).hexdigest())
    if replaces:
        fields.update(REPLACES=replaces, CONFLICTS=replaces)
    return archive, fields


def publish(*packages, policy=""):
    conf = f"""[options]
Architecture = auto
SigLevel = Never
DisableSandbox
CacheDir = /cache
{policy}
[lab]
Server = file:///lab
"""
    (ROOT / "etc/pacman.conf").write_text(conf)
    with tarfile.open(LAB / "lab.db", "w:gz") as db:
        for _, fields in packages:
            entry = tarfile.TarInfo(f"{fields['NAME']}-{fields['VERSION']}/desc")
            data = "".join(f"%{key}%\n{val}\n\n" for key, val in fields.items()).encode()
            entry.size = len(data)
            db.addfile(entry, BytesIO(data))
    global stamp
    stamp += 10
    os.utime(LAB / "lab.db", (stamp, stamp))


def edit(name):
    path = ROOT / "etc" / name
    path.write_text("own")
    os.utime(path, (TIME, TIME))
    return path


stamp = int(time.time())
switch("disable")
publish(policy="HookDir = /custom")
switch("enable", refuse=True)
publish()
names = "unit merge pending retired held skip ignored normal private shut hide oldname down link script clean off locale uninstall".split()
old = [package(n, "3-1" if n == "down" else "1-1", backup=n in ("pending", "merge", "link", "off"),
               script=n == "uninstall") for n in names]
pacman("-U", *("/lab/" + a.name for a, _ in old))
switch("enable")
unit = edit("unit")
new = package("unit", "2-1", "new")
publish(new)
# A newer, unselected archive would make this edit look like a default.
decoy, fields = package("unit", "8-1", "own")
os.link(decoy, ROOT / "cache" / decoy.name)
# A different list at hook time selects the same name and makes the edit look safe.
# The original transaction still contains unit 2-1.
publish((decoy, fields))
(LAB / "lab.db").rename(LAB / "other.db")
publish(new)
before = HOOK.with_name("00-before.hook")
try:
    for target, replacement in (("/var/lib/pacman/sync/lab.db", "/lab/other.db"),
                                ("/etc/pacman.conf", "/lab/other.conf")):
        (LAB / "other.conf").write_text((ROOT / "etc/pacman.conf").read_text().replace(
            "[lab]", "NoUpgrade = etc/unit\n[lab]"))
        before.write_text(HOOK.read_text().partition("Exec =")[0] +
                          f"Exec = /usr/bin/cp {replacement} {target}\nAbortOnFail\n")
        pacman("-Syyu", stop="changed")
        assert unit.read_text() == "own"
        publish(new)
    # Changing just a link leaves the older target's timestamps untouched.
    synced = ROOT / "var/lib/pacman/sync/lab.db"
    before.write_text(HOOK.read_text().partition("Exec =")[0] +
                      "Exec = /usr/bin/ln -sf /lab/other.db /var/lib/pacman/sync/lab.db\nAbortOnFail\n")
    pacman("-Syyu", stop="link")
    assert synced.is_symlink() and unit.read_text() == "own"
    synced.unlink()
finally:
    before.unlink()
print("Changed list with matching names and changed file rules stopped.")
for missing in (BIN / "rarch", BIN / "rarchlib/judge", BIN / "pretransaction.py", ROOT / "usr/bin/python3"):
    moved = missing.with_suffix(".absent")
    missing.rename(moved)
    try:
        pacman("-Syu", stop="failed to run transaction hooks")
        assert unit.read_text() == "own"
        code, output = interactive(["/usr/bin/pacman", "-Syu"], None, expect=False)
        assert code and unit.read_text() == "own", output
    finally:
        moved.rename(missing)
# An empty reply, even with exit 0, must never pass.
worker = BIN / "rarch"
original = worker.read_bytes()
try:
    worker.write_text("""import ctypes, json, os, sys
assert ctypes.CDLL(None).prctl(39, 0, 0, 0, 0) == 1  # PR_GET_NO_NEW_PRIVS
assert os.getresuid() == os.getresgid() == (65534,) * 3 and not os.getgroups()
assert os.getsid(0) == os.getpid() and sys.flags.isolated
assert not os.access('/var/lib/pacman', os.W_OK)
print(json.dumps(['rarch', [], ['checked privileges']]))
sys.exit(2)
""")
    pacman("-Syu", stop="checked privileges")
    worker.write_text("""print('["rarch", [], [""]]')\nraise SystemExit(2)""")
    pacman("-Syu", stop="invalid checker response")
    # Feed a disk failure through the real worker after the privilege drop.
    worker.write_bytes(original.replace(b"from rarchlib.guard import main", b"""from rarchlib.guard import main
    import sqlite3
    def full(*args):
        raise sqlite3.OperationalError("database or disk is full")
    sqlite3.connect = full"""))
    code, output = interactive(["/usr/bin/pacman", "-Syu"], None, expect=False)
    assert code and "database or disk is full" in output and unit.read_text() == "own", output
    # Test the root comparison independently of the worker's own link policy.
    safe = ROOT / "etc/safe"
    safe.mkdir()
    file = safe / "private"
    file.write_text("old")
    file.chmod(0o600)
    sha = hashlib.sha256(b"old").hexdigest()
    alias = ROOT / "etc/alias"
    alias.symlink_to("safe", target_is_directory=True)
    for name in ("alias/private", "safe/private", "safe/../safe/private", "via-link"):
        if name == "safe/private":
            safe.chmod(0o777)
        else:
            safe.chmod(0o755)
        if name == "via-link":
            (ROOT / "etc/via-link").symlink_to("safe/private")
        worker.write_text(f"""print('["rarch", [["etc/{name}", "{sha}", null]], []]')""")
        pacman("-Syu", stop="Cannot confirm")
    alias.unlink()
    worker.write_bytes(b"")
    pacman("-Syu", stop="checker failed")
    worker.write_text("raise SystemExit(9)\n")
    pacman("-Syu", stop="checker failed")
    worker.write_text("print(['bad'])\n")
    pacman("-Syu", stop="incomplete")
    assert unit.read_text() == "own"
finally:
    worker.write_bytes(original)
# Another front end using the same transaction code is not the known pacman.
front = ROOT / "usr/bin/frontend"
shutil.copyfile(ROOT / "usr/bin/pacman", front)
front.chmod(0o755)
cmd = ["/usr/bin/frontend", "-Syu", "--noconfirm"]
reply = subprocess.run(cmd, preexec_fn=lambda: enter(cmd), start_new_session=True, capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=30, env=ENV)
assert reply.returncode and b"caller is not pacman" in reply.stdout + reply.stderr, reply
front.unlink()
if MIRROR:
    # The arguments must not be read through a link, even to the right bytes.
    try:
        MIRROR = "link"
        pacman("-Syu", stop="incomplete")
        MIRROR = False
        pacman("-Syu", stop="incomplete")
    finally:
        MIRROR = True
pacman("-U", "/lab/" + new[0].name, stop="incomplete")
pacman("-Syu", "--cachedir", "/cache", stop="incomplete")
pacman("-Syu", stop="lost    /etc/unit")
pacman("-S", "unit", stop="lost    /etc/unit")
assert unit.read_text() == "own"
# Even with a second yes on stdin, a run with no controlling tty must stop.
cmd = ["/usr/bin/pacman", "-Syu"]
reply = subprocess.run(cmd, preexec_fn=lambda: enter(cmd), start_new_session=True, capture_output=True,
                       input=b"y\nyes\n", timeout=15, env=ENV)
assert reply.returncode and b"lost    /etc/unit" in reply.stdout + reply.stderr, reply
code, output = interactive(cmd, None)
assert code and unit.read_text() == "own", output
lock = ROOT / "var/lib/pacman/db.lck"
print("Closed terminal at approval, pacman status", code, "stale test lock", lock.exists())
# We waited for this one test process. No other package manager uses this root.
lock.unlink(missing_ok=True)
for answer in (b"", b"no", b"y"):
    pacman("-Syu", answer=answer, stop="lost")
    assert unit.read_text() == "own"
pacman("-Syu", answer=b"yes")
assert unit.read_text() == "new"
# Install a fixture that owns the real interpreter link in this expendable root.
switch("disable")
python = package("python", "1-1")
executable = ROOT / "usr/bin/python3"
if not executable.is_symlink() or os.readlink(executable).startswith("/"):
    sys.exit("use the ordinary Arch python3 link")
executable.unlink()
pacman("-U", "/lab/" + python[0].name)
switch("enable")
unit = edit("unit")
publish(package("python", "2-1"), package("unit", "3-1", "next"))
pacman("-Syu", stop="lost    /etc/unit")
assert unit.read_text() == "own" and not os.readlink(executable).startswith("./")
unit.write_text("new")
pacman("-Syu")
assert unit.read_text() == "next" and os.readlink(executable).startswith("./")
print("Different caller, full scratch database and an upgrade of the interpreter link checked.")
print("Missing components, -U, alternate arguments, two versions, dated edit and terminal consent checked.")
edit("pending.pacnew")
publish(package("pending", "2-1", "new", backup=True))
pacman("-Syu", stop="lost    /etc/pending.pacnew")
assert (ROOT / "etc/pending.pacnew").read_text() == "own"
active = edit("merge")
publish(package("merge", "2-1", "new", backup=True))
pacman("-Syu")
assert active.read_text() == "own" and (ROOT / "etc/merge.pacnew").read_text() == "new"
edit("off")
publish(package("off", "2-1", "new"))
pacman("-Syu", stop="off     /etc/off")
held, skipped = edit("held"), edit("skip")
publish(package("held", "2-1", "new"), policy="NoUpgrade = etc/held")
pacman("-Syu")
assert held.read_text() == "own" and (ROOT / "etc/held.pacnew").read_text() == "new"
publish(package("skip", "2-1", "new"), policy="NoExtract = etc/skip")
pacman("-Syu", stop="lost    /etc/skip")
assert skipped.read_text() == "own"
ignored = edit("ignored")
publish(package("ignored", "2-1", "new"), package("normal", "2-1", "new"), policy="IgnorePkg = ignored")
pacman("-Syu")
assert ignored.read_text() == "own" and (ROOT / "etc/normal").read_text() == "new"
print("One approval did not carry over. Backup, pending, off, NoUpgrade, NoExtract and IgnorePkg checked.")
publish(package("clean", "2-1", "new"), policy="NoUpgrade = etc/[a-z]*")
pacman("-Syu", stop="locale-dependent")
publish(package("clean", "2-1", "new"))
pacman("-Syu")
assert (ROOT / "etc/clean").read_text() == "new"
locale_file = edit("\u00e4.conf")
publish(package("locale", "2-1", "new"), policy="NoUpgrade = etc/?.conf")
ENV["LC_ALL"] = "C"
pacman("-R", "locale", stop="locale-dependent")
ENV["LC_ALL"] = "C.UTF-8"
assert locale_file.read_text() == "own"
private = edit("private")
private.chmod(0o600)
publish(package("private", "2-1", "new"))
pacman("-Syu", stop="contents of /etc/private")
assert private.read_text() == "own"
private.write_text("old")
alias = ROOT / "etc/alias"
os.link(private, alias)
pacman("-Syu", stop="contents of /etc/private")
alias.unlink()
os.chown(private, 1004, 1004)
pacman("-Syu", stop="contents of /etc/private")
os.chown(private, 0, 0)
private.chmod(0o620)
pacman("-Syu", stop="contents of /etc/private")
private.chmod(0o600)
pacman("-Syu")
assert private.read_text() == "new"
secret = edit("shut.pacnew")
secret.chmod(0o600)
publish(package("shut", "2-1", "new", backup=True))
pacman("-Syu", stop="cannot read /etc/shut.pacnew")
assert secret.read_text() == "own"
link = ROOT / "etc/link"
link.unlink()
closed = ROOT / "etc/closed"
closed.chmod(0o700)
hidden = edit("closed/hide")
publish(package("hide", "2-1", "new"))
pacman("-Syu", stop="cannot read /etc/closed")
assert hidden.read_text() == "own"
(closed / "target").write_text("old")
link.symlink_to("closed/target")
publish(package("link", "2-1", "new", backup=True))
pacman("-Syu", stop="incomplete")
assert link.is_symlink()
# The target would become the old backup default before extraction of the link.
link.unlink()
link.symlink_to("a")
pacman("-Syu", stop="incomplete")
assert link.is_symlink() and (ROOT / "etc/a").read_text() == "other"
archive, fields = package("script", "2-1", "new", script=True)
publish((archive, fields))
notice = pacman("-Syu", stop="install script")
assert "script 2-1" in notice and f"bsdtar -xOf /cache/{archive.name} .INSTALL" in notice, notice
assert "No edit at risk" in notice and "can still change files" in notice, notice
edit("script")
notice = pacman("-Syu", stop="lost    /etc/script")
assert "install script" in notice and "No edit at risk" not in notice, notice
notice = pacman("-R", "uninstall", stop="removal script")
assert "/var/lib/pacman/local/uninstall-1-1/install" in notice, notice
print("Unreadable contents, link into a private directory and install script checked.")
edit("retired")
pacman("-R", "retired", stop="lost    /etc/retired")
edit("oldname")
publish(package("replacement", "1-1", replaces="oldname"))
pacman("-Syu", stop="lost    /etc/oldname")
# The second cache and DBPath are both in an included configuration.
db = ROOT / "var/lib/pacman"
other = ROOT / "other-db"
db.rename(other)
second = ROOT / "other-cache"
second.mkdir()
unit = edit("unit")
incoming = package("unit", "4-1", "newer")
os.link(incoming[0], second / incoming[0].name)
(LAB / "paths").write_text("DBPath = /other-db\nCacheDir = /other-cache\n")
publish(incoming, policy="Include = /lab/paths")
pacman("-Syu", stop="lost    /etc/unit")
assert unit.read_text() == "own"
other.rename(db)
print("An included database path and a second cache checked.")
edit("down")
publish(package("down", "2-1", "new"))
pacman("-Syuu", stop="lost    /etc/down")
switch("disable")
pacman("-Syuu")
assert (ROOT / "etc/down").read_text() == "new"
print("Removal, replacement, downgrade and disable checked.")
# Broken Python must not prevent emergency removal.
switch("enable")
moved = executable.with_suffix(".absent")
executable.rename(moved)
try:
    pacman("-R", "down", stop="failed to run transaction hooks")
    subprocess.run([shutil.which("chroot"), ROOT, "/usr/bin/rm", "--", "/etc/pacman.d/hooks/00-rarch.hook"],
                   check=True, timeout=10)
    pacman("-R", "down")
finally:
    moved.rename(executable)
switch("remove")
assert not BIN.exists() and not HOOK.exists()
print("A single command disabled the hook without Python. Removal checked.")
