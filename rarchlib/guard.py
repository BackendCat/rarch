"""Check only the transaction that called the hook. Never refresh a list."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import json
import os
import re
import sys

from . import answer, heads, pacman, records
from .batches import Lists
from .children import run
from .command import ERRORS
from .disk import Disk
from .plan import Change, JUDGE
from .progress import quiet

NAME = re.compile(r"[a-zA-Z0-9@_+][a-zA-Z0-9@._+-]*")


class GuardDisk(Disk):
    def __init__(self, root):
        super().__init__(root, read_all=True)
        self.verify = []

    def content(self, path, info, change):
        old, md5 = change.installed_default(path)
        found = super().content(path, info, change)
        if path in self.denied and old and old.sha256 and not old.link:
            # Conditional only. The supervisor must confirm this equality
            # after we exit. No protected bytes or digests come back.
            self.verify.append((path, old.sha256, md5))
            self.denied.remove(path)
            self.guessed.discard(path)
            return "sha256 " + old.sha256
        return found

    def link(self, path, change, defaults):
        # Pacman compares a backup through the link, possibly after
        # another write changed the target. Never assume it is dangling.
        if change.backup(path):
            return None
        return super().link(path, change, defaults)


def operation(args):
    words = [arg for arg in args if arg != "--noconfirm"]
    if words and words[0] == "-U":
        raise ValueError("the hook cannot identify local -U archives. Preview them with rarch --strict FOLDER")
    if words and re.fullmatch(r"-Sy{0,2}u{1,2}", words[0]) and len(words) == 1:
        return ["-Suu" if words[0].endswith("uu") else "-Su"]
    if len(words) > 1 and words[0] in ("-R", "-S") and all(map(NAME.fullmatch, words[1:])):
        return words
    raise ValueError("cannot identify the archives or file rules for this command")


def cached(caches, name, version, arch, filename, digest):
    if not filename.startswith(name + "-") or "/" in filename or not filename.isprintable():
        raise ValueError(f"{name} has an unusual archive name")
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError(f"{name} has no SHA-256")
    for cache in caches:
        path = cache / filename
        try:
            with path.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                    raise ValueError(f"{path} differs from the sync database")
        except FileNotFoundError:
            continue
        try:
            package, actual = heads.package(path)
        except heads.Short:
            raise ValueError(f"cannot read {path}") from None
        if (package.name, package.version, actual) != (name, version, arch):
            raise ValueError(f"{path} does not match the selected package")
        return package
    raise ValueError(f"{filename} is missing from the configured caches")


def plan(command, targets, options, installed, keep):
    old = {p.name: p.version for p in installed}
    if command[0] == "-R":
        if targets != set(command[1:]) or not targets <= old.keys():
            raise ValueError("the removals differ from the command")
        return [], targets

    # --print reads the already refreshed databases under the lock. No -y.
    reply = run("pacman", *command, "--print-format", "%n\t%v\t%a\t%f\t%h\t%R")
    for line in reply.stderr.splitlines():
        if not re.fullmatch(r"warning: [^:]+: (ignoring package upgrade|local .* is newer than .*).*", line):
            raise ValueError(f"cannot confirm the plan. {line}")
    if reply.returncode or not reply.stdout:
        raise ValueError("pacman did not identify the incoming packages")
    incoming = []
    remaining = targets.copy()
    replaces = set()
    for line in reply.stdout.splitlines():
        name, version, arch, filename, digest, retired = line.split("\t")
        replaces.update(re.split("[<=>]", field, maxsplit=1)[0] for field in retired.split())
        if name not in remaining:
            raise ValueError(f"{name} does not match the hook targets")
        remaining.remove(name)
        if name in old:
            pair = run("vercmp", version, old[name])
            if pair.returncode or pair.stderr or pair.stdout.strip() not in ("-1", "0", "1"):
                raise ValueError(f"cannot compare the versions of {name}")
            if command == ["-Su"] and pair.stdout.strip() != "1":
                raise ValueError(f"{name} is not a newer version")
        incoming.append(keep(cached(options.caches, name, version, arch, filename, digest)))
    if not remaining <= old.keys() & replaces:
        raise ValueError("cannot confirm the removal of " + ", ".join(sorted(remaining)))
    return incoming, remaining


def check(command, targets, work):
    if not targets or len(targets) != len(set(targets)) or not all(map(NAME.fullmatch, targets)):
        raise ValueError("missing, repeated or invalid hook targets")
    if not os.access(JUDGE, os.X_OK):
        raise ValueError("rarch's judge is missing")
    options = pacman.settings(None, None, None, None)
    if options.root != Path("/") or pacman.version() != pacman.MEASURED:
        raise ValueError("requires pacman 7.1 and RootDir = /")
    db = options.db
    lock = db / "db.lck"
    identity = lock.stat()
    before = pacman.stamp(db)

    def matches(patterns, path):
        if any("[" in p or ("?" in p and not path.isascii()) for p in patterns):
            raise ValueError(f"locale-dependent file rule at /{path}")
        return pacman.matches(patterns, path)

    def holds(path):
        return matches(options.hold, path)

    disk = GuardDisk(options.root)
    report = answer.Report()
    stops = set()
    with closing(Lists(work, holds)) as lists:
        installed = records.local(db, quiet, lists.defer)
        incoming, removed = plan(command, set(targets), options, installed, lists.incoming)
        change = Change(installed, removed, incoming, holds, lambda p: matches(options.skip, p))
        lists.installed(db, change, quiet)
        for part, answers in lists.check(change, disk, quiet):
            stops.update(part.stops)
            report.collect(part, answers, disk)

    troubles = []
    if not os.path.samestat(identity, lock.stat()) or before != pacman.stamp(db):
        troubles.append("pacman's lock or installed packages changed")
    for package in incoming:
        if package.script:
            troubles.append(f"{package.name} runs an install script")
    for name in removed:
        if (db / "local" / f"{name}-{change.old[name].version}" / "install").exists():
            troubles.append(f"{name} runs a removal script")
    for path in sorted(disk.denied | disk.closed):
        troubles.append(f"cannot read /{path}")
    lines = report.lines
    messages = []
    for kind in ("lost", "off", "unknown", "refuse"):
        for path, reason in sorted(lines[kind]):
            messages.append(f"{kind:<8}/{path}  {reason}")
    if stops and not messages and not troubles:
        troubles.append(f"cannot decide /{min(stops)}")
    if lines["unknown"] or lines["refuse"] or troubles:
        messages.append("rarch: incomplete. Check the files before proceeding.")
        messages.extend(troubles)
        return 2, disk.verify, messages
    if stops or disk.links:
        return 1, disk.verify, messages
    return 0, disk.verify, messages


def main():
    if os.getresuid() != (65534,) * 3 or os.getresgid() != (65534,) * 3 or os.getgroups():
        sys.exit("rarch: the hook must drop privileges first")
    try:
        targets = sys.stdin.read().splitlines()
        with TemporaryDirectory(prefix="rarch-") as folder:
            status, verify, messages = check(operation(sys.argv[2:]), targets, Path(folder))
    except ERRORS as error:
        status, verify, messages = 2, [], [f"rarch: incomplete. {error}"]
    print(json.dumps(["rarch", verify, messages]))
    return status
