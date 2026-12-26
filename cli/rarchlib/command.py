"""Read an existing plan. Only pacman decides the sync target list."""
from argparse import ArgumentParser
from dataclasses import replace
from pathlib import Path
import os
import re
import subprocess
import sys
import tarfile

from . import readers
from .disk import observe
from .plan import Change, Checked, Package, project, review

ARCHIVES = (".pkg.tar", ".pkg.tar.zst", ".pkg.tar.gz", ".pkg.tar.xz")
PRINT = "%r\t%n\t%v\t%f\t%h"


def main():
    parser = ArgumentParser(prog="rarch", description="Read-only Arch package preflight. No signature checks.")
    check = parser.add_subparsers(required=True).add_parser("check", help="check an upgrade")
    check.add_argument("folder", nargs="?", type=Path, help="staged packages instead of pacman -Su --print")
    check.add_argument("--root", type=Path, default=Path("/"))
    check.add_argument("--dbpath", type=Path)
    check.add_argument("--cache", type=Path)
    check.add_argument("--config", type=Path, help="pacman.conf used for the print operation")
    check.add_argument("--remove", action="append", default=[], metavar="NAME")
    check.add_argument("--history", type=Path, help="trusted installed name, version and SHA-256 per line")
    args = parser.parse_args()
    try:
        return preflight(args)
    except (ValueError, OSError, subprocess.SubprocessError, tarfile.TarError, RecursionError) as error:
        print(f"incomplete check - {ascii(str(error))}", file=sys.stderr)
        return 2


def preflight(args):
    root = args.root.absolute()
    db = (args.dbpath or root / "var/lib/pacman").absolute()
    cache = args.cache or root / "var/cache/pacman/pkg"
    installed = readers.local(db)
    if args.history:
        installed = history(installed, args.history)
    if args.folder:
        added = staged(args.folder)
    else:
        added = targets(root, db, cache, args.config)
    old = {package.name for package in installed}
    remove = frozenset(args.remove) | old.intersection(package.name for package in added)
    change = Change(installed, remove, added)

    if not args.folder:
        for package in added:
            for relation in package.replaces:
                target = re.split(r"[<>=]", relation, maxsplit=1)[0]
                if target in old and target not in remove:
                    raise ValueError(f"{package.name} may replace {target}. Specify the removal explicitly")

    disk = observe(root, change, project(change))
    outcome = review(change, disk)
    if not isinstance(outcome, Checked):
        for issue in outcome:
            print(f"{issue.reason}  {', '.join(issue.packages)}  {issue.path}")
        return 1

    print(f"clear - {len(added)} incoming, {len(remove)} retired, {len(disk)} paths checked on disk")
    return 0


def staged(folder):
    packages = []
    for path in sorted(folder.iterdir()):
        if path.name.endswith(".sig") and path.name[:-4].endswith(ARCHIVES):
            print(f"signature unchecked {path.name!r}", file=sys.stderr)
        elif path.name.endswith(ARCHIVES):
            packages.append(read_archive(path))
        else:
            raise ValueError(f"unsupported staged entry {path.name!r}")
    if not packages:
        raise ValueError("no staged packages")
    return tuple(packages)


def read_archive(path, expected=None):
    try:
        return readers.package(path, expected)
    except (ValueError, OSError, tarfile.TarError) as error:
        raise ValueError(f"{path.name!r} - {error}") from error


def configured(root, db, config):
    # An empty print result can also mean the sync database was missing.
    reply = subprocess.run(["pacman-conf", "--config", config, "--rootdir", root, "--repo-list"],
                           text=True, capture_output=True, stdin=subprocess.DEVNULL,
                           env=dict(os.environ, LC_ALL="C"), timeout=30)
    if reply.returncode or reply.stderr:
        raise ValueError(f"pacman-conf failed {reply.stderr.strip()}")
    databases = {}
    for name in reply.stdout.splitlines():
        if name in databases or not readers.NAME.fullmatch(name):
            raise ValueError(f"invalid or duplicate repository {name!r}")
        path = db / "sync" / (name + ".db")
        try:
            databases[name] = readers.sync(path)
        except (ValueError, OSError, tarfile.TarError) as error:
            raise ValueError(f"{path.name!r} - {error}") from error
    if not databases:
        raise ValueError("no sync repositories configured")
    return databases


def targets(root, db, cache, config):
    config = config or root / "etc/pacman.conf"
    databases = configured(root, db, config)
    command = ["pacman", "--root", root, "--dbpath", db, "--cachedir", cache,
               "--config", config, "-Su", "--print", "--print-format", PRINT]
    reply = subprocess.run(command, text=True, capture_output=True, stdin=subprocess.DEVNULL,
                           env=dict(os.environ, LC_ALL="C"), timeout=90)
    if reply.returncode:
        raise ValueError(f"pacman --print failed {reply.stderr.strip()}")
    if reply.stderr:
        print(f"pacman {reply.stderr.strip()!r}", file=sys.stderr)

    packages = []
    for line in reply.stdout.split("\n"):
        if not line:
            continue
        fields = line.split("\t")
        if len(fields) != 5:
            raise ValueError(f"unexpected pacman output {line!r}")
        repo, name, version, filename, digest = fields
        if repo not in databases:
            raise ValueError(f"unconfigured repository {repo!r}")
        record = databases[repo].get(name)
        if not record or (record.version, record.filename, record.digest) != (version, filename, digest):
            raise ValueError(f"pacman and sync database disagree for {name}")
        packages.append(read_archive(cache / filename, record))
    return tuple(packages)


def history(installed: tuple[Package, ...], path):
    packages = {p.name: p for p in installed}
    seen = set()
    for line in readers.decode(readers.read(path)).splitlines():
        fields = line.split()
        if len(fields) != 3:
            raise ValueError("expected name, installed version and archive SHA-256")
        name, version, digest = fields
        previous = packages.get(name)
        if name in seen or not previous or previous.version != version or not readers.SHA256.fullmatch(digest):
            raise ValueError(f"invalid installed history for {name}")
        if previous.digest and previous.digest != digest:
            raise ValueError(f"digest disagreement for {name}")
        seen.add(name)
        packages[name] = replace(previous, digest=digest)
    return tuple(packages.values())
