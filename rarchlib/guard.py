"""Check only the transaction that called the hook. Never refresh a list."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import glob
import hashlib
import json
import os
import re
import sqlite3
import stat
import subprocess
import sys

from . import answer, heads, pacman, records
from .batches import Lists
from .children import run
from .command import ERRORS
from .disk import Disk
from .plan import Change, JUDGE, JudgeFailure
from .progress import quiet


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
    if len(words) > 1 and words[0] in ("-R", "-S") and all(map(records.NAME.fullmatch, words[1:])):
        return words
    raise ValueError("cannot identify the archives or file rules for this command")


def identity(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def inputs(options, lock):
    # Names alone cannot detect a different version selected by a later resolver.
    # A sync refresh precedes the transaction lock. The timestamps can coincide.
    paths = set()
    configs = [options.config]
    while configs:
        conf = configs.pop()
        if conf in paths:
            continue
        paths.add(conf)
        for line in conf.read_text().splitlines():
            key, _, value = line.partition("#")[0].partition("=")
            if key.strip() == "Include":
                pattern = value.strip()
                matches = glob.glob(pattern)
                if not matches or not os.path.isabs(pattern):
                    raise ValueError(f"cannot confirm included configuration {pattern}")
                configs.extend(map(Path, matches))
    paths.update(options.db / "sync" / (repo + ".db") for repo in options.servers)
    local = options.db / "local"
    paths.add(local)
    for entry in local.iterdir():
        paths.add(entry)
        if entry.is_dir():
            paths.update(entry.iterdir())
    # stat() alone misses a new link to an older list. Check each
    # directory once as well, including parents of configured paths.
    parents = set()
    for path in paths:
        for parent in path.parents:
            if parent in parents:
                break
            parents.add(parent)
    for parent in parents - paths:
        if stat.S_ISLNK(parent.lstat().st_mode):
            raise ValueError(f"cannot confirm package data through the link {parent}")
    state = {}
    for path in paths:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode):
            raise ValueError(f"cannot confirm package data through the link {path}")
        if info.st_ctime_ns > lock.st_ctime_ns:
            raise ValueError(f"{path} changed after pacman took the lock")
        state[path] = identity(info)
    return state


def cached(caches, name, version, arch, filename, digest, archives):
    if not filename.startswith(name + "-") or "/" in filename or not filename.isprintable():
        raise ValueError(f"{name} has an unusual archive name")
    if not re.fullmatch("[0-9a-f]{64}", digest):
        raise ValueError(f"{name} has no SHA-256")
    for cache in caches:
        path = cache / filename
        try:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode):
                raise ValueError(f"{path} is not a regular package archive")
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
        if identity(path.lstat()) != identity(info):
            raise ValueError(f"{path} changed during the check")
        archives[name] = (path, identity(info))
        return package
    raise ValueError(f"{filename} is missing from the configured caches")


def plan(command, targets, options, installed, keep, archives):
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
        records.identity(name, version)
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
        incoming.append(keep(cached(options.caches, name, version, arch, filename, digest, archives)))
    if not remaining <= old.keys() & replaces:
        raise ValueError("cannot confirm the removal of " + ", ".join(sorted(remaining)))
    return incoming, remaining


def check(command, targets, work):
    if not targets or len(targets) != len(set(targets)) or not all(map(records.NAME.fullmatch, targets)):
        raise ValueError("missing, repeated or invalid hook targets")
    if not os.access(JUDGE, os.X_OK):
        raise JudgeFailure("rarch's judge is missing")
    options = pacman.settings(None, None, None, None)
    if options.root != Path("/") or pacman.version() != pacman.MEASURED:
        raise ValueError("requires pacman 7.1 and RootDir = /")
    db = options.db
    lock = db / "db.lck"
    locked = lock.stat()
    before = inputs(options, locked)
    archives = {}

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
        incoming, removed = plan(command, set(targets), options, installed, lists.incoming, archives)
        change = Change(installed, removed, incoming, holds, lambda p: matches(options.skip, p))
        lists.installed(db, change, quiet)
        for part, answers in lists.check(change, disk, quiet):
            stops.update(part.stops)
            report.collect(part, answers, disk)

    troubles = []
    if (before != inputs(options, locked) or options.lines != pacman.configured(None, options.config)
            or identity(locked) != identity(lock.stat())):
        troubles.append("pacman's lock, configuration or package lists changed")
    for archive, stamp in archives.values():
        if identity(archive.lstat()) != stamp:
            troubles.append(f"{archive} changed during the check")
    scripts = []
    for package in incoming:
        if package.script:
            archive, _ = archives[package.name]
            scripts.append(f"{package.name} {package.version} runs an install script. Read it with")
            scripts.append(f"  bsdtar -xOf {answer.shell_path(str(archive))} .INSTALL")
    for name in sorted(removed):
        version = change.old[name].version
        script = db / "local" / f"{name}-{version}" / "install"
        if script.exists():
            scripts.append(f"{name} {version} runs a removal script. Read {script}.")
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
    if scripts:
        if not (messages or disk.verify or disk.links or stops):
            messages.append("rarch: No edit at risk found in the package files.")
        messages.append("rarch: incomplete. Scripts can still change files. Stop and review them first.")
        messages.extend(scripts)
    if lines["unknown"] or lines["refuse"] or troubles or scripts:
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
    except (JudgeFailure, OSError, sqlite3.Error, subprocess.SubprocessError) as error:
        # The supervisor must not offer consent for a broken check.
        status, verify, messages = 3, [], [f"rarch: Check failed. {error}"]
    except ERRORS as error:
        status, verify, messages = 2, [], [f"rarch: incomplete. {error}"]
    except Exception as error:
        status, verify, messages = 3, [], [f"rarch: Check failed. Unexpected {type(error).__name__}."]
    print(json.dumps(["rarch", verify, [answer.escaped(m) for m in messages]]))
    return status
