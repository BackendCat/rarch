"""rarch: which of your edits would the next pacman -Syu undo?"""
from argparse import ArgumentParser
from contextlib import closing
from pathlib import Path
import os
import sqlite3
import subprocess
import sys
import time

from . import answer, heads, pacman, records
from .batches import Lists
from .children import temporary_folder
from .disk import Disk
from .progress import Progress
from .plan import JUDGE, Change

VERSION = "0.4.0"
ERRORS = (*heads.ERRORS, subprocess.SubprocessError, sqlite3.Error, OverflowError)


def write_error(error, what):
    # Python retries a failed flush at exit, overriding the status with 120.
    with open(os.devnull, "wb") as sink:
        if sys.stdout is not None:
            os.dup2(sink.fileno(), sys.stdout.fileno())
        if sys.stderr is not None and not isinstance(error, BrokenPipeError):
            try:
                print(f"rarch: cannot write {what}. {answer.escaped(str(error))}", file=sys.stderr, flush=True)
            except OSError:
                os.dup2(sink.fileno(), sys.stderr.fileno())
    return 2


class Parser(ArgumentParser):
    def error(self, message):
        super().error(answer.escaped(message))

    def _print_message(self, message, file=None):
        # argparse ignores write errors and exits immediately after help or version.
        if file is not sys.stdout:
            return super()._print_message(message, file)
        try:
            file.write(message)
            file.flush()
        except OSError as error:
            self.exit(write_error(error, "to standard output"))


def main():
    if sys.stdout is None:
        return write_error(OSError("The stream is closed."), "to standard output")
    parser = Parser(
        prog="rarch", description="Before pacman -Syu: which of your edits to installed files "
        "would it replace or put out of use? Reads only.",
        epilog="Run rarch --strict or rarch --strict FOLDER to get status 2 for the warnings above. "
        "Status 2 also covers a missing or incomplete answer. Known losses stay visible. "
        "Otherwise, status 1 means lost, off or refuse and status 0 means none reported. "
        "Merge advice alone does not change the status. "
        "Review hooks and possible missed edits even at 0. A later transaction can differ.")
    parser.add_argument("packages", nargs="?", type=Path, metavar="FOLDER",
                        help="ask about the packages in this folder, as for pacman -U FOLDER/*, instead of -Syu")
    parser.add_argument("--all", action="store_true", help="list each edit, also those that stay as they are")
    parser.add_argument("--strict", action="store_true",
                        help="read files even when size and date match. Return 2 for files in inaccessible "
                        "folders, denied reads, package install scripts, "
                        "reported pacman plan warnings or a pacman version outside 7.1")
    parser.add_argument("--root", type=Path, help="another system, still using the host /etc/pacman.conf unless you give --config")
    parser.add_argument("--dbpath", type=Path, help="as in pacman --dbpath")
    parser.add_argument("--cachedir", type=Path, help="as in pacman --cachedir")
    parser.add_argument("--config", type=Path, help="as in pacman --config")
    parser.add_argument("--version", action="version", version=f"rarch {VERSION}")
    args = parser.parse_args()

    try:
        if real_user() == 0:
            print("rarch: run it as an ordinary user, so that it can't change anything", file=sys.stderr)
            return 2
        with temporary_folder() as work:
            progress = Progress(sys.stderr)
            try:
                return check(args, work, progress)
            finally:
                progress.clear()
    except ERRORS as error:
        print(f"rarch: no answer. {answer.escaped(str(error))}", file=sys.stderr)
        return 2
    except Exception as error:
        # An uncaught exception would exit with 1, a completed report with losses.
        print(f"rarch: no answer. Unexpected {type(error).__name__} during the check.", file=sys.stderr)
        return 2


def real_user():
    """The user as the kernel sees it. fakeroot tells a program that it is root."""
    status = Path("/proc/self/status").read_text()
    return int(status.partition("\nUid:")[2].split()[1])


def check(args, work, progress):
    progress.show("Reading configuration")
    start = time.monotonic()
    if not JUDGE.is_file():
        raise ValueError(f"{JUDGE} is missing. The archives of a release have it, CONTRIBUTING.md says how to build it")
    options = pacman.settings(args.root, args.dbpath, args.cachedir, args.config)
    lock = options.db / "db.lck"
    if lock.exists():
        raise ValueError(f"pacman is at work ({lock} exists)")
    before = pacman.stamp(options.db)

    def holds(path):
        return pacman.matches(options.hold, path)

    disk = Disk(options.root, read_all=args.strict)
    report = answer.Report()
    with closing(Lists(work)) as lists:
        installed = records.local(options.db, progress, lists.defer)
        if args.packages:
            incoming, wrong = staged(args.packages, progress, lists.incoming)
            removed, notes, received = frozenset(), [], 0
        else:
            targets, removed, notes = pacman.plan(options, installed, work, progress)
            found, wrong, received = heads.fetch(targets, options.servers, options.caches, work, progress, lists.incoming)
            incoming = [found[t.name] for t in targets if t.name in found]

        if (running := pacman.version()) != pacman.MEASURED:
            notes = [*notes, f"this is version {running}, and rarch was tested with {pacman.MEASURED}"]
        change = Change(installed, removed, incoming, holds, lambda path: pacman.matches(options.skip, path))
        troubles = [f"{name}: {reason}" for name, reason in sorted(wrong.items())]
        lists.installed(options.db, change, progress)
        for part, answers in lists.check(change, disk, progress):
            report.collect(part, answers, disk)

    if pacman.stamp(options.db) != before:
        troubles.append("pacman changed the installed packages during the check, run rarch again")
    if lock.exists():
        troubles.append(f"pacman is at work ({lock} exists), run rarch again")
    progress.clear()
    try:
        status = answer.tell(options.root, change, report, disk, troubles, notes, args.all, received,
                             time.monotonic() - start, strict=args.strict)
        sys.stdout.flush()
        return status
    except OSError as error:
        return write_error(error, "the report")


def staged(folder, progress, keep):
    incoming, wrong = [], {}
    for path in progress.items("Reading archives", sorted(folder.iterdir())):
        if ".pkg.tar" not in path.name or path.name.endswith(".sig"):
            wrong[path.name] = "expected a package name containing .pkg.tar without a .sig suffix"
        elif not path.is_file():
            wrong[path.name] = "expected a regular file"
        else:
            try:
                package = heads.package(path)[0]
            except (heads.Short, *heads.ERRORS) as error:
                wrong[path.name] = str(error) if not isinstance(error, heads.Short) else "no package, or a damaged one"
            else:
                incoming.append(keep(package))
    if not incoming and not wrong:
        raise ValueError(f"no packages in {folder}")
    return incoming, wrong
