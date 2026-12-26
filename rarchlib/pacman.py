"""Ask pacman for the plan of `pacman -Syu`, on a copy of its lists in a folder of our own."""
from dataclasses import dataclass
from pathlib import Path
import ctypes
import os
import re
import shutil
import subprocess

ENV = dict(os.environ, LC_ALL="C.UTF-8")
FNMATCH = ctypes.CDLL(None).fnmatch
FNMATCH.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int)
QUESTION = ":: Proceed with installation? [Y/n]"
MEASURED = "7.1"  # The rule in docs/files.md was measured with this version.
REPLACE = re.compile(r":: Replace [^\n?]+ with [^\n?]+\? \[Y/n\]")


@dataclass(frozen=True)
class Settings:
    root: Path
    db: Path
    caches: tuple[Path, ...]
    config: Path
    lines: tuple[str, ...]
    servers: dict[str, list[str]]
    hold: tuple[str, ...]
    skip: tuple[str, ...]


@dataclass(frozen=True)
class Target:
    repo: str
    name: str
    version: str
    file: str
    size: int
    arch: str


def version():
    reply = subprocess.run(["pacman", "--version"], text=True, capture_output=True, env=ENV, timeout=30)
    found = re.search(r"Pacman v(\d+\.\d+)", reply.stdout)
    return found[1] if found else "unknown"


def configured(root, config):
    command = ["pacman-conf", "--config", config, *(["--rootdir", root] if root else []), "-v"]
    reply = subprocess.run(command, text=True, capture_output=True, stdin=subprocess.DEVNULL, env=ENV, timeout=30)
    if reply.returncode or reply.stderr:
        raise ValueError(f"pacman-conf failed: {reply.stderr.strip()}")
    return tuple(reply.stdout.splitlines())


def settings(root, db, cache, config) -> Settings:
    root = root.absolute() if root else None
    config = (config or (root or Path("/")) / "etc/pacman.conf").absolute()
    lines = configured(root, config)
    options, servers, section = {}, {}, None
    for line in lines:
        if line.startswith("["):
            section = line[1:-1]
            if section != "options":
                servers[section] = []
            continue
        key, _, value = line.partition(" = ")
        if section == "options":
            options.setdefault(key, []).append(value)
        elif key == "Server":
            servers[section].append(value)
    return Settings(
        root=Path(options["RootDir"][0]),
        db=(db or Path(options["DBPath"][0])).absolute(),
        caches=(cache.absolute(),) if cache else tuple(map(Path, options["CacheDir"])),
        config=config, lines=lines, servers=servers,
        hold=tuple(options.get("NoUpgrade", ())), skip=tuple(options.get("NoExtract", ())),
    )


def matches(patterns, path):
    """The last pattern that fits decides, and ! turns it round (pacman.conf, NoExtract)."""
    return next((not p.startswith("!") for p in reversed(patterns)
                 if FNMATCH(p.removeprefix("!").encode(), path.encode(), 0) == 0), False)


def stamp(db: Path):
    """Changes when a package is installed, removed or upgraded."""
    return tuple(sorted((e.name, e.stat().st_mtime_ns) for e in os.scandir(db / "local")))


def run(command, *options, answers="", timeout=300):
    return subprocess.run([*command, *options], input=answers, text=True, capture_output=True, env=ENV, timeout=timeout)


def plan(options: Settings, installed, work: Path):
    """What -Syu would bring in, in its order, and which packages it would take away."""
    command = private(options, work)
    refresh = run(command, "-Sy", "--noconfirm")
    if refresh.returncode:
        raise ValueError(f"the package lists could not be fetched: {refresh.stderr.strip()}")
    # pacman goes on without a list that it can't read, and then sees no upgrades in it.
    absent = [repo for repo in options.servers if not (work / "db/sync" / f"{repo}.db").is_file()]
    if absent or not options.servers:
        raise ValueError(f"no package list for {', '.join(absent) or 'any repository'}")

    # %l, the address, would tell of a cached file. Size and architecture are in the lists only.
    reply = run(command, "-Su", "--print-format", "%r\t%n\t%v\t%f\t%s")
    if reply.returncode:
        raise ValueError(f"pacman can't plan the upgrade: {reply.stderr.strip()}")
    targets = []
    for line in reply.stdout.splitlines():
        repo, name, version, file, size = line.split("\t")
        if "/" in file or not file.isprintable() or '"' in file or "\\" in file:
            raise ValueError(f"unusual file name {file!r}")
        targets.append(Target(repo, name, version, file, int(size), os.uname().machine))
    return targets, *removals(command, installed, targets)


def private(options, work):
    for name in ("root", "cache", "hooks", "db/sync"):
        (work / name).mkdir(parents=True)
    for entry in os.scandir(options.db / "local"):
        copy = work / "db/local" / entry.name
        if entry.name == "ALPM_DB_VERSION":
            copy.parent.mkdir(exist_ok=True)
            shutil.copyfile(entry.path, copy)
        else:
            copy.mkdir(parents=True)
            for name in ("desc", "files"):
                shutil.copyfile(f"{entry.path}/{name}", copy / name)
    # With the date of the list pacman can ask the server for a newer one only.
    for path in (options.db / "sync").glob("*.db"):
        shutil.copy2(path, work / "db/sync" / path.name)

    # The caller isn't root and can't change to DownloadUser.
    leave = ("RootDir = ", "DBPath = ", "CacheDir = ", "LogFile = ", "HookDir = ", "DownloadUser = ", "VerbosePkgLists")
    lines = [line.rstrip("/") if line.startswith("GPGDir = ") else line
             for line in options.lines if not line.startswith(leave)]
    (work / "pacman.conf").write_text("\n".join(lines) + "\n")
    return ["fakeroot", "pacman", "--root", work / "root", "--dbpath", work / "db", "--config", work / "pacman.conf",
            "--cachedir", work / "cache", "--logfile", work / "log", "--hookdir", work / "hooks"]


def removals(command, installed, targets):
    """--print doesn't name the packages that others replace. The question before the start does, and gets no answer."""
    answers = ""
    while True:
        preview = run(command, "-Su", "--dbonly", "--noscriptlet", answers=answers)
        questions = REPLACE.findall(preview.stderr)
        if len(questions) <= len(answers):
            break
        answers += "\n"  # Yes, as is the default, to one more replacement.

    notes = [line for line in preview.stderr.splitlines() if line.startswith("warning:")]
    if not targets and not preview.returncode:
        return frozenset(), notes
    listed = re.search(r"^Packages \((\d+)\)\s+(.+?)\n\n", preview.stdout, re.M | re.S)
    if preview.returncode != 1 or not preview.stderr.rstrip().endswith(QUESTION) or not listed:
        raise ValueError(f"pacman can't prepare the upgrade: {preview.stderr.strip()[-600:]}")
    names = {f"{p.name}-{p.version}": p.name for p in installed}
    words, removed, added = listed[2].split(), [], []
    for word, following in zip(words, [*words[1:], ""]):
        if word != "[removal]":
            (removed if following == "[removal]" else added).append(word)
    # The question sorts by name, --print has the order of installation.
    if sorted(added) != sorted(f"{t.name}-{t.version}" for t in targets) or not names.keys() >= set(removed):
        raise ValueError("pacman's list of targets and its question disagree")
    return frozenset(names[word] for word in removed), notes
