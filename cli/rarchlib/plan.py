"""Project package lists onto paths. A directory has a final slash."""
from dataclasses import dataclass, field
from pathlib import Path
from subprocess import run
from typing import Iterable

JUDGE = Path(__file__).resolve().parents[2] / ".cache/judge"
CLEAR = "Clear"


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
class Checked:
    final: tuple[Package, ...]
    retired: tuple[str, ...]


def review(change: Change, disk: dict[str, str]) -> Checked | tuple[Conflict, ...]:
    rows = project(change)
    for path, claims in rows.items():
        if affected(claims) and path not in disk:
            raise ValueError(f"missing disk observation for {path!r}")
    problems = transitions(change) + conflicts(change, rows, disk)
    if problems:
        return tuple(sorted(problems))

    kept = [p for p in change.installed if p.name not in change.remove]
    final = sorted([*kept, *change.add], key=lambda p: p.name)
    return Checked(tuple(final), tuple(sorted(change.remove)))


def affected(claims: str) -> bool:
    return any(role in claims for role in "arAR")


def project(change: Change) -> dict[str, str]:
    kept = {p.name for p in change.installed} - change.remove
    for package in change.add:
        if package.name in kept:
            raise ValueError(f"old package still present {package.name}")
    rows = {}
    for package, role in packages(change):
        for path, claim in contributions(package, role):
            rows[path] = rows.get(path, "") + claim
    return rows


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


def contributions(package: Package, role: str):
    folders = set()
    for entry in package.files:
        path = entry.removesuffix("/")
        validate(path)
        if entry.endswith("/"):
            folders.add(path)
        else:
            yield path, role

        if role != "r":
            while "/" in path:
                path = path.rsplit("/", 1)[0]
                if path in folders:
                    break
                folders.add(path)
    for path in folders:
        yield path, role.upper()


def validate(path: str) -> None:
    if any(part in ("", ".", "..") for part in path.split("/")) or not path.isprintable():
        raise ValueError(f"path escapes or aliases the root {path!r}")


def judge(lines: Iterable[str]) -> list[str]:
    request = "".join(line + "\n" for line in lines)
    reply = run([JUDGE], input=request, capture_output=True, text=True, timeout=120, check=True)
    return reply.stdout.splitlines()


def conflicts(change: Change, rows: dict[str, str], disk: dict[str, str]) -> list[Conflict]:
    rejected = {}
    paths = sorted(rows)
    for offset in range(0, len(paths), 16384):
        batch = paths[offset:offset + 16384]
        answers = judge("@" + disk.get(path, "-") + rows[path] for path in batch)
        for path, reason in zip(batch, answers, strict=True):
            if reason != CLEAR:
                rejected[path] = reason
    if not rejected:
        return []

    names = {path: set() for path in rejected}
    for package, role in packages(change):
        for path, claim in contributions(package, role):
            if path not in rejected:
                continue
            if rejected[path] == "TwoOwners" and claim not in ("k", "a"):
                continue
            names[path].add(package.name)
        for path in package.backup:
            if rejected.get(path) == "Configuration":
                names[path].add(package.name)
    return [Conflict(path, reason, tuple(sorted(names[path]))) for path, reason in rejected.items()]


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
