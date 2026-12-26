"""Transport per-owner entries and keyed observations to the Rattle judge."""
from dataclasses import dataclass, field
from pathlib import Path
from subprocess import run
from typing import Iterable

JUDGE = Path(__file__).resolve().parents[2] / ".cache/judge"


@dataclass(frozen=True)
class Package:
    name: str
    version: str
    files: tuple[str, ...]
    backup: dict[str, str] = field(default_factory=dict)
    digest: str | None = None
    replaces: tuple[str, ...] = ()
    hashes: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Change:
    installed: tuple[Package, ...]
    remove: frozenset[str]
    add: tuple[Package, ...]


@dataclass(frozen=True, order=True)
class Conflict:
    path: str
    reason: str
    packages: tuple[str, ...]


@dataclass(frozen=True)
class Mark:
    role: str
    owner: str
    backup: bool


@dataclass(frozen=True)
class Projection:
    entries: tuple[str, ...]
    rows: dict[str, tuple[Mark, ...]]
    content: frozenset[str]
    names: dict[int, str]
    digests: dict[str, int]


@dataclass(frozen=True)
class Observation:
    kind: str
    digest: str | None = None
    skip: bool = False


@dataclass(frozen=True)
class Outcome:
    old: int
    original: int
    new: int
    incoming: int
    active: int
    pending: int
    saved: int
    final: int
    pacnew: int
    pacsave: int
    rotated: int
    active_lost: int
    pending_lost: int
    saved_lost: int


def identity(digests, digest):
    if not digest or digest == "(null)":
        return 0
    return digests.setdefault(digest, len(digests) + 1)


def project(change: Change, hold=lambda path: False) -> Projection:
    steps = {p.name: i for i, p in enumerate(change.add, 1)}
    kept = {p.name for p in change.installed} - change.remove
    if kept.intersection(steps):
        raise ValueError("old package still present")

    owners = {}
    digests = {}
    entries = []
    for package, role in packages(change):
        owner = owners.setdefault(package.name, len(owners) + 1)
        step = steps.get(package.name, 0)
        for entry in package.files:
            path = entry.removesuffix("/")
            validate(path)
            backup = path in package.backup
            digest = package.backup.get(path, package.hashes.get(path))
            key = identity(digests, digest)
            directory = int(entry.endswith("/"))
            held = int(role != "k" and not directory and hold(path))
            entries.append(f"+{role} {owner} {step} {int(backup)} {key} {directory} {held}\t{path}")

    names = {index: name for name, index in owners.items()}
    rows = {}
    content = set()
    for path, labels in keyed(judge([*entries, "?"])).items():
        read, *claims = labels.split()
        if not claims or read not in ("+", "-"):
            raise ValueError(f"bad observation request at {path!r}")
        if read == "+":
            content.add(path)
        marks = set()
        for label in claims:
            owner = names.get(int(label[1:].removesuffix("*")))
            if owner is None or label[0] not in "karKARpst":
                raise ValueError(f"bad claim at {path!r}")
            marks.add(Mark(label[0], owner, label.endswith("*")))
        rows[path] = tuple(sorted(marks, key=lambda m: (m.role, m.owner, m.backup)))
    return Projection(tuple(entries), rows, frozenset(content), names, digests)


def keyed(lines):
    records = {}
    for line in lines:
        value, tab, path = line.partition("\t")
        if not tab or path in records:
            raise ValueError(f"malformed or repeated judge row {line!r}")
        validate(path)
        records[path] = value
    return records


def review(plan: Projection, disk: dict[str, Observation]) -> dict[str, str | Outcome]:
    lines = list(plan.entries)
    for path, obs in disk.items():
        validate(path)
        digest = "?" if obs.digest is None else identity(plan.digests, obs.digest)
        lines.append(f":{obs.kind} {digest} {int(obs.skip)}\t{path}")
    answers = keyed(judge([*lines, "="]))
    if answers.keys() != plan.rows.keys():
        raise ValueError("judge paths changed between observation and review")

    outcomes = {}
    for path, answer in answers.items():
        if answer.startswith("Files "):
            values = answer.split()[1:]
            if len(values) != 14:
                raise ValueError(f"bad file answer at {path!r}")
            outcomes[path] = Outcome(*map(int, values))
        else:
            outcomes[path] = answer
    return outcomes


def packages(change: Change):
    for group, added in ((change.installed, False), (change.add, True)):
        names = set()
        for package in group:
            if package.name in names:
                raise ValueError(f"duplicate package {package.name}")
            names.add(package.name)
            yield package, "a" if added else ("r" if package.name in change.remove else "k")
        if not added and change.remove - names:
            raise ValueError(f"unknown removal {sorted(change.remove - names)}")


def validate(path: str) -> None:
    if any(part in ("", ".", "..") for part in path.split("/")) or not path.isprintable():
        raise ValueError(f"path escapes or aliases the root {path!r}")


def judge(lines: Iterable[str]) -> list[str]:
    request = "".join(line + "\n" for line in lines)
    reply = run([JUDGE], input=request, capture_output=True, text=True, timeout=120, check=True)
    return reply.stdout.splitlines()


def transitions(change: Change) -> list[Conflict]:
    old = {package.name: package for package in change.installed}
    pairs = sorted((package.name, package) for package in change.add if package.name in old)
    lines = []
    for name, package in pairs:
        previous = old[name]
        identity = "?"
        if previous.digest and package.digest:
            identity = "=" if previous.digest == package.digest else "#"
        if sorted(previous.files) != sorted(package.files):
            identity = "#"
        lines.append(f"!{identity} {package.version} {previous.version}")

    issues = []
    for (name, package), answer in zip(pairs, judge(lines), strict=True):
        if answer not in ("Upgrade", "Identical"):
            issues.append(Conflict(f"{old[name].version} -> {package.version}", answer, (name,)))
    return issues
