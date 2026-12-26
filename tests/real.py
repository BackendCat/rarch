"""Real packages of Arch Linux, twenty made-up sets of edits, and pacman itself as the judge.

    python3 tests/real.py FOLDER

FOLDER keeps the packages (130 MB, from archive.archlinux.org, checked against packages.txt) and a scratch system.
For each set: rarch says what will happen, pacman upgrades the scratch system, and what is on the disk then has to be
what rarch said, line by line. This script knows nothing of the rule in files/specs: it compares the bytes before and after.
"""
from pathlib import Path
import hashlib
import os
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
from rarchlib import heads
from rarchlib.pacman import plan, settings
from rarchlib.records import local
from fixtures import make_package

HERE = Path(__file__).resolve().parent
RARCH = [HERE.parent / "rarch", "--all"]
MINE = "# mine\n"


def add(path, text=MINE):
    return lambda root: replace(root / path, (root / path).read_bytes() + text.encode())


def write(path, text=MINE):
    return lambda root: replace(root / path, text.encode())


def delete(path):
    return lambda root: (root / path).unlink()


def link(path, target):
    def run(root):
        (root / path).unlink(missing_ok=True)
        (root / path).symlink_to(target)
    return run


def shut(path):
    """Only root can read it."""
    def run(root):
        add(path)(root)
        (root / path).chmod(0)
    return run


def touch(path):
    return lambda root: replace(root / path, (root / path).read_bytes())


def replace(path, raw):
    # The scratch systems share their files by hard links, so never write into one.
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode if path.exists() else 0o644
    path.unlink(missing_ok=True)
    path.write_bytes(raw)
    path.chmod(mode)


UNITS = "usr/lib/systemd/system"
SETS = {
    "nothing edited": [],
    "pacman.conf and mirrorlist": [add("etc/pacman.conf"), add("etc/pacman.d/mirrorlist")],
    "sshd_config": [add("etc/ssh/sshd_config")],
    "sshd drop-in": [write("etc/ssh/sshd_config.d/10-mine.conf")],
    "sudoers drop-in": [write("etc/sudoers.d/wheel")],
    "sudoers itself, for root only": [shut("etc/sudoers")],
    "locale.gen, locale.conf, vconsole.conf": [
        add("etc/locale.gen"), write("etc/locale.conf"), write("etc/vconsole.conf")],
    "fstab, hosts, hostname, passwd": [
        add("etc/fstab"), add("etc/hosts"), write("etc/hostname"), add("etc/passwd"), add("etc/group"), shut("etc/shadow")],
    "resolv.conf as a link": [link("etc/resolv.conf", "../run/systemd/resolve/stub-resolv.conf")],
    "makepkg.conf and an old .pacnew nobody looked at": [add("etc/makepkg.conf"), write("etc/makepkg.conf.pacnew")],
    "journald, logind, mkinitcpio": [
        add("etc/systemd/journald.conf"), add("etc/systemd/logind.conf"), add("etc/mkinitcpio.conf")],
    "unit drop-ins and a masked unit": [
        write("etc/systemd/system/nginx.service.d/mine.conf"), link("etc/systemd/system/cups.service", "/dev/null")],
    "a unit edited in /usr": [add(f"{UNITS}/nginx.service")],
    "PAM": [add("etc/pam.d/system-auth"), add("etc/pam.d/sshd"), add("etc/security/limits.conf")],
    "shell and editor": [add("etc/bash.bashrc"), add("etc/nanorc"), add("etc/profile"), write("etc/profile.d/mine.sh")],
    "nginx, dnsmasq, postfix": [add("etc/nginx/nginx.conf"), add("etc/dnsmasq.conf"), add("etc/postfix/main.cf")],
    "printing and network": [
        add("etc/cups/cupsd.conf"), add("etc/NetworkManager/NetworkManager.conf"), add("etc/avahi/avahi-daemon.conf")],
    "files in /etc that aren't backups": [
        add("etc/avrdude.conf"), add("etc/xdg/autostart/at-spi-dbus-bus.desktop"), add("etc/ssh/ssh_config")],
    "deleted and saved again": [
        delete("etc/xdg/autostart/at-spi-dbus-bus.desktop"), delete("etc/nanorc"), touch("etc/bash.bashrc"),
        touch(f"{UNITS}/nginx.service")],
    "configuration that the new package dropped": [
        add("etc/containers/storage.conf"), add("etc/containers/policy.json"), add("etc/pam.d/gdm-password"),
        add("etc/apparmor.d/toybox"), add("etc/strongswan.d/charon/xauth-generic.conf")],
}


def fetch(folder):
    chosen = {"old": [], "new": []}
    for line in (HERE / "packages.txt").read_text().splitlines():
        when, digest, name = line.split()
        path = folder / when / name
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            package = name.rsplit("-", 3)[0]
            address = f"https://archive.archlinux.org/packages/{name[0]}/{package}/{name.replace(':', '%3A')}"
            subprocess.run(["curl", "-qsfL", "--retry", "3", "-o", path, address], check=True, timeout=300)
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            sys.exit(f"{path} isn't the package in packages.txt")
        chosen[when].append(path)
    return chosen


def world(folder, archives):
    """One made-up package that stands for all others that these need."""
    provided = set()
    for archive in archives:
        for line in heads.member(archive, ".PKGINFO").decode().split("\n"):
            if line.startswith("depend = "):
                name, relation, version = re.fullmatch(r"([^<>=]+)([<>=]*)(.*)", line[9:]).groups()
                version = "0" if relation == "<" else version + ".1" if relation == ">" else version
                provided.add(f"provides = {name}" + (f"={version}" if version else "") + "\n")
    return make_package(folder, "world", "1-1", {}, "".join(sorted(provided)))


def pacman(base, *options):
    command = ["fakeroot", "pacman", "--config", base / "pacman.conf", "--root", base / "root", "--dbpath", base / "db",
               "--noconfirm", "--noscriptlet", *options]
    reply = subprocess.run(command, text=True, capture_output=True, env=dict(os.environ, LC_ALL="C"), timeout=300)
    if reply.returncode:
        sys.exit(f"{reply.stdout[-2000:]}\n{reply.stderr[-2000:]}")
    return reply.stdout + reply.stderr


def prepare(folder, chosen):
    base = folder / "base"
    shutil.rmtree(base, ignore_errors=True)
    for name in ("root", "db", "hooks", "cache"):
        (base / name).mkdir(parents=True)
    repository = folder / "new"
    provided = world(folder, chosen["old"] + chosen["new"])
    for old in repository.glob("sample.*"):
        old.unlink()
    subprocess.run(["repo-add", "-q", repository / "sample.db.tar.gz", *chosen["new"]], check=True, capture_output=True)
    configure(base, repository)
    pacman(base, "-U", "--nodeps", "--nodeps", provided, *chosen["old"])
    return base


def configure(base, repository):
    (base / "pacman.conf").write_text(
        f"[options]\nArchitecture = x86_64\nSigLevel = Never\nLocalFileSigLevel = Never\nCacheDir = {base}/cache\n"
        f"RootDir = {base}/root\nDBPath = {base}/db\n"
        f"HookDir = {base}/hooks\nLogFile = {base}/log\nDisableSandbox\n[sample]\nServer = file://{repository}\n")


def content(path):
    if path.is_symlink():
        return "link " + os.readlink(path)
    if not path.is_file():
        return None
    mode = path.stat().st_mode
    path.chmod(mode | 0o400)
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    finally:
        path.chmod(mode)


def everything(root):
    return {str(p.relative_to(root)): content(p) for p in root.rglob("*") if p.is_symlink() or not p.is_dir()}


def happened(shipped, before, after, new):
    """What a person sees who compares the files of the old package, the disk before and the disk after."""
    found = set()
    for path in sorted(before.keys() | shipped.keys()):
        mine, theirs = before.get(path), shipped.get(path)
        if mine == theirs or path.endswith((".pacnew", ".pacsave")) and mine == shipped.get(path.rpartition(".")[0]):
            continue
        base = path.removesuffix(".pacnew")
        if path not in shipped and base == path:
            if after.get(path) != mine:
                found.add(("lost", path))
        elif mine is None:
            if after.get(path):
                found.add(("back", path))
        elif after.get(path) == mine:
            # An edit in a file that isn't part of the upgrade is no news.
            fresh = after.get(path + ".pacnew") not in (None, before.get(path + ".pacnew"))
            if base == path and (fresh or path in new):
                found.add(("merge" if fresh else "stays", path))
        elif after.get(path + ".pacsave") == mine:
            found.add(("off", path))
        elif after.get(path) != mine:
            found.add(("lost", path))
    return found


def main(folder):
    folder.mkdir(parents=True, exist_ok=True)
    chosen = fetch(folder)
    base = prepare(folder, chosen)
    options = settings(None, None, None, base / "pacman.conf")
    with TemporaryDirectory() as work:
        planned = [target.name for target in plan(options, local(options.db), Path(work))[0]]
    shipped = everything(base / "root")
    names = {p for a in chosen["old"] + chosen["new"] for p in heads.package(a)[0].files}
    alarms = wrong = 0
    for title, edits in SETS.items():
        case = folder / "case"
        shutil.rmtree(case, ignore_errors=True)
        subprocess.run(["cp", "-al", base, case], check=True)
        shutil.rmtree(case / "db")
        shutil.copytree(base / "db", case / "db")
        (case / "pacman.conf").unlink()
        (case / "log").unlink()
        configure(case, folder / "new")
        for edit in edits:
            edit(case / "root")
        before = everything(case / "root")
        reply = subprocess.run([*RARCH, "--config", case / "pacman.conf"],
                               text=True, capture_output=True, timeout=300)
        if everything(case / "root") != before:
            sys.exit("rarch changed a file")
        said = set()
        for line in reply.stdout.splitlines()[1:]:
            if not line.startswith("Keep a copy"):
                word, path = line.split()[:2]
                said.add((word, path.removeprefix(f"{case}/root/")))
        pacman(case, "-Syu")
        done = re.findall(r"\[ALPM\] upgraded (\S+) ", (case / "log").read_text())
        if done != planned:
            sys.exit(f"pacman upgraded in another order than it printed: {done}, {planned}")
        real = happened(shipped, before, everything(case / "root"), names)
        expected = 1 if any(w in ("lost", "off") for w, _ in real) else 0
        good = said == real and reply.returncode == expected
        alarms += reply.returncode != 0
        wrong += not good
        print(f"{'ok ' if good else 'BAD'} exit {reply.returncode}  {title}: "
              + (", ".join(f"{w} {p}" for w, p in sorted(real)) or "nothing to say"))
        if not good:
            print(f"    only rarch: {sorted(said - real)}\n    only pacman: {sorted(real - said)}\n{reply.stderr}")
        shutil.rmtree(case, ignore_errors=True)
    print(f"{len(SETS)} sets, {wrong} wrong predictions, {alarms} with something to do")
    return wrong > 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]).absolute()))
