"""Ask pacman about a disposable root. No writes to the selected DB or cache."""
from dataclasses import dataclass
from pathlib import Path
import ctypes
import hashlib
import os
import re
import shutil
import subprocess

from . import readers

PRINT = "%r\t%n\t%v\t%f\t%h"
ENV = dict(os.environ, LC_ALL="C")
FNMATCH = ctypes.CDLL(None).fnmatch
FNMATCH.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int)


@dataclass(frozen=True)
class Settings:
    root: Path
    db: Path
    caches: tuple[Path, ...]
    config: Path
    effective: tuple[str, ...]
    upgrade: tuple[str, ...]
    exclude: tuple[str, ...]


def settings(args):
    root = args.root.absolute() if args.root else None
    config = (args.config or (root or Path("/")) / "etc/pacman.conf").absolute()
    effective = tuple(configured(root, config, "-v"))
    fields = {"RootDir": [], "DBPath": [], "CacheDir": [], "NoUpgrade": [], "NoExtract": []}
    for line in effective:
        key, sep, value = line.partition(" = ")
        if key in fields:
            if not sep or not value:
                raise ValueError(f"unexpected configuration line {line!r}")
            fields[key].append(value)
    if len(fields["RootDir"]) != 1 or len(fields["DBPath"]) != 1 or not fields["CacheDir"]:
        raise ValueError("ambiguous root, database or cache directory")
    root = Path(fields["RootDir"][0])
    db = (args.dbpath or Path(fields["DBPath"][0])).absolute()
    caches = (args.cache.absolute(),) if args.cache else tuple(map(Path, fields["CacheDir"]))
    if not all(c.is_absolute() for c in caches):
        raise ValueError("relative cache directory")
    return Settings(root, db, caches, config, effective, tuple(fields["NoUpgrade"]), tuple(fields["NoExtract"]))


def configured(root, config, *options):
    override = ["--rootdir", root] if root else []
    reply = subprocess.run(["pacman-conf", "--config", config, *override, *options],
                           text=True, capture_output=True, stdin=subprocess.DEVNULL, env=ENV, timeout=30)
    if reply.returncode or reply.stderr:
        raise ValueError(f"pacman-conf failed {reply.stderr.strip()}")
    return reply.stdout.splitlines()


def matches(patterns, path):
    enabled = False
    for pattern in patterns:
        inverted = pattern.startswith("!")
        if FNMATCH(pattern.removeprefix("!").encode(), path.encode(), 0) == 0:
            enabled = not inverted
    return enabled


def run(command, *options, replies="", timeout=90):
    return subprocess.run([*command, *options], input=replies, text=True,
                          capture_output=True, env=ENV, timeout=timeout)


def transaction(lines):
    omit = ("CacheDir = ", "DBPath = ", "RootDir = ", "LogFile = ", "HookDir = ", "VerbosePkgLists")
    # The real uid under fakeroot cannot switch to another account.
    if os.geteuid() != 0:
        omit += ("DownloadUser = ",)
    return [line.rstrip("/") if line.startswith("GPGDir = ") else line
            for line in lines if not line.startswith(omit)]


def inventory(db):
    """Include dependency metadata and the evidence for ordinary files."""
    stamp = hashlib.sha256()
    for entry in sorted((db / "local").iterdir()):
        if entry.name == "ALPM_DB_VERSION":
            continue
        for key in ("desc", "files", "mtree"):
            path = entry / key
            if key == "mtree" and not path.exists():
                continue
            with readers.regular(path) as stream:
                stamp.update(f"{entry.name}/{key}\0".encode())
                stamp.update(hashlib.file_digest(stream, "sha256").digest())
    return stamp.hexdigest()


def refresh(options, work, installed, stamp):
    repos = [line[1:-1] for line in options.effective if line.startswith("[") and line != "[options]"]
    if not repos or len(set(repos)) != len(repos) or not all(readers.NAME.fullmatch(r) for r in repos):
        raise ValueError("missing, duplicate or invalid sync repository")
    db = work / "db"
    for folder in ("root", "cache", "db/sync"):
        (work / folder).mkdir(parents=True)
    shutil.copytree(options.db / "local", db / "local", symlinks=True)
    if readers.local(db) != installed or inventory(db) != stamp:
        raise ValueError("installed database changed during snapshot")

    # --cachedir adds a directory. A CacheDir in the config remains
    # eligible even for a download intended for the private cache.
    config = work / "pacman.conf"
    effective = options.effective
    if os.geteuid() != 0 and any(line.startswith("DownloadUser = ") for line in effective):
        print("private downloads run as the calling user, without the configured DownloadUser")
    config.write_text("\n".join(transaction(effective)) + "\n")
    if transaction(configured(options.root, config, "-v")) != transaction(effective):
        raise ValueError("cannot reproduce the effective configuration")
    command = ["pacman", "--root", work / "root", "--dbpath", db, "--config", config,
               "--cachedir", work / "cache", "--logfile", work / "log"]
    if os.geteuid() != 0:
        command.insert(0, "fakeroot")
    sync = run(command, "-Sy", "--noconfirm")
    if sync.returncode:
        raise ValueError(f"private refresh failed {sync.stderr.strip()}")

    databases = {}
    for repo in repos:
        path = db / "sync" / (repo + ".db")
        databases[repo] = readers.sync(path)
        with readers.regular(path) as stream:
            print(f"sync {repo} sha256 {hashlib.file_digest(stream, 'sha256').hexdigest()}")
    return command, databases


def targets(command, databases):
    reply = run(command, "-Su", "--print-format", PRINT)
    if reply.returncode:
        raise ValueError(f"pacman --print failed {reply.stderr.strip()}")
    if reply.stderr:
        print(f"pacman {reply.stderr.strip()!r}")

    selected = {}
    for line in reply.stdout.splitlines():
        fields = line.split("\t")
        if len(fields) != 5:
            raise ValueError(f"unexpected pacman output {line!r}")
        repo, name, version, filename, digest = fields
        record = databases.get(repo, {}).get(name)
        if name in selected or not record or (record.version, record.filename, record.digest) != (
                version, filename, digest):
            raise ValueError(f"pacman and sync database disagree for {name!r}")
        selected[name] = (repo, record)
        print(f"target {repo}/{name} {version} sha256 {digest}")
    return tuple(selected.values())


def removals(command, installed, selected):
    # --print gives replacement predicates, not the removal set. At EOF
    # pacman declines the pending question. Answer only replacement prompts
    # seen in a prior run on this same private copy.
    replies = ""
    while True:
        preview = run(command, "-Su", "--dbonly", "--noscriptlet", replies=replies)
        prompts = re.findall(r":: Replace [^\n?]+ with [^\n?]+\? \[Y/n\]", preview.stderr)
        if len(prompts) <= len(replies):
            break
        if len(prompts) > len(installed) or not preview.stderr.rstrip().endswith(prompts[-1]):
            raise ValueError(f"unexpected resolver question {preview.stderr!r}")
        replies += "\n"

    for line in preview.stderr.splitlines():
        if line.startswith("warning:"):
            print(f"pacman {line!r}")
    if not selected and not preview.returncode and "there is nothing to do" in preview.stdout:
        return frozenset()
    if preview.returncode != 1 or not preview.stderr.rstrip().endswith(":: Proceed with installation? [Y/n]"):
        raise ValueError(f"could not confirm printed plan {preview.stderr.strip()!r}")
    match = re.search(r"^Packages \((\d+)\)\s+(.+?)\n\n", preview.stdout, re.M | re.S)
    if not match:
        raise ValueError("unsupported pacman confirmation list")
    old = {f"{p.name}-{p.version}": p.name for p in installed}
    tokens = match[2].split()
    additions, removed = [], []
    for token in tokens:
        if token == "[removal]":
            if not additions or additions[-1] not in old:
                raise ValueError("unrecognized removal")
            removed.append(old[additions.pop()])
        else:
            additions.append(token)
    expected = [f"{r.name}-{r.version}" for _, r in selected]
    if (additions != expected or len(removed) != len(set(removed))
            or len(additions) + len(removed) != int(match[1])):
        raise ValueError("pacman confirmation and --print disagree")
    for name in removed:
        print(f"remove {name}")
    return frozenset(removed)


def archive(options, command, work, repo, record, download):
    paths = [folder / record.filename for folder in options.caches]
    for path in paths:
        if path.exists() or path.is_symlink():
            return readers.package(path, record)
    if download:
        reply = run(command, "-Swdd", "--noconfirm", f"{repo}/{record.name}", timeout=300)
        if reply.returncode:
            raise ValueError(f"download failed {reply.stderr.strip()}")
        return readers.package(work / "cache" / record.filename, record)
    raise ValueError(f"missing {record.filename!r} in selected caches")
