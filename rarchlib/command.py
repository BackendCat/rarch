"""rarch: which of your edits would the next pacman -Syu undo?"""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import signal
import subprocess
import sys
import time

from . import answer, heads, pacman, records
from .disk import Disk, word
from .plan import Change, judge

VERSION = "0.1.0"
ERRORS = (*heads.ERRORS, subprocess.SubprocessError)


def main():
    parser = ArgumentParser(prog="rarch", description="Before pacman -Syu: which of your edits to installed files "
                            "would it replace or put out of use? Reads only.")
    parser.add_argument("packages", nargs="?", type=Path, metavar="FOLDER",
                        help="ask about the packages in this folder, as for pacman -U FOLDER/*, instead of -Syu")
    parser.add_argument("--all", action="store_true", help="list each edit, also those that stay as they are")
    parser.add_argument("--root", type=Path, help="another system, as in pacman --root")
    parser.add_argument("--dbpath", type=Path, help="as in pacman --dbpath")
    parser.add_argument("--cachedir", type=Path, help="as in pacman --cachedir")
    parser.add_argument("--config", type=Path, help="as in pacman --config")
    parser.add_argument("--version", action="version", version=f"rarch {VERSION}")
    args = parser.parse_args()

    if real_user() == 0:
        print("rarch: run it as an ordinary user, so that it can't change anything", file=sys.stderr)
        return 2
    # A kill or a closed terminal also leaves through the cleanup of the temporary folder.
    for number in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(number, lambda *_: sys.exit(2))
    try:
        return check(args)
    except ERRORS as error:
        print(f"rarch: no answer. {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 2


def real_user():
    """The user as the kernel sees it. fakeroot tells a program that it is root."""
    status = Path("/proc/self/status").read_text()
    return int(status.partition("\nUid:")[2].split()[1])


def check(args):
    start = time.monotonic()
    options = pacman.settings(args.root, args.dbpath, args.cachedir, args.config)
    if (options.db / "db.lck").exists():
        raise ValueError(f"pacman is at work ({options.db / 'db.lck'} exists)")
    before = pacman.stamp(options.db)
    installed = records.local(options.db)

    with TemporaryDirectory(prefix="rarch-") as folder:
        work = Path(folder)
        if args.packages:
            incoming, wrong = staged(args.packages)
            removed, notes, received = frozenset(), [], 0
        else:
            targets, removed, notes = pacman.plan(options, installed, work)
            found, wrong, received = heads.fetch(targets, options.servers, options.caches, work)
            incoming = [found[t.name] for t in targets if t.name in found]

    if (running := pacman.version()) != pacman.MEASURED:
        notes = [*notes, f"this is version {running}, and rarch was tested with {pacman.MEASURED}"]
    change = Change(installed, removed, incoming, lambda path: pacman.matches(options.hold, path),
                    lambda path: pacman.matches(options.skip, path))
    troubles = [f"{name}: {reason}" for name, reason in sorted(wrong.items())]
    for package in installed:
        side = any(path.endswith((".pacnew", ".pacsave", ".pacsave.1")) for path in package.files)
        if package.name in change.retired or side:
            package.defaults = records.installed_defaults(options.db, package)

    disk = Disk(options.root)
    disk.old_md5 = {w for p in installed for path, d in p.defaults.items()
                    if (w := word(d, p.backup.get(path))) and w.startswith("md5 ")}
    seen = {path: found for path in change.paths if (found := disk.look(path, change)) is not None}
    answers = judge(change, seen, word)
    if pacman.stamp(options.db) != before:
        troubles.append("pacman changed the installed packages during the check, run rarch again")
    return answer.tell(options.root, change, answers, disk, troubles, notes, args.all, received, time.monotonic() - start)


def staged(folder):
    incoming, wrong = [], {}
    for path in sorted(folder.iterdir()):
        if ".pkg.tar" in path.name and not path.name.endswith(".sig"):
            try:
                incoming.append(heads.package(path)[0])
            except (heads.Short, *heads.ERRORS) as error:
                wrong[path.name] = str(error) if not isinstance(error, heads.Short) else "no package, or a damaged one"
    if not incoming and not wrong:
        raise ValueError(f"no packages in {folder}")
    return incoming, wrong
