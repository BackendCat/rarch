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


def project(change: Change) -> dict[str, str]:
    rows = {}
    for packages, added in ((change.installed, False), (change.add, True)):
        names = set()
        for package in packages:
            if package.name in names:
                raise ValueError(f"duplicate package {package.name}")
            names.add(package.name)
            removed = not added and package.name in change.remove
            role = "a" if added else ("r" if removed else "k")

            folders = set()
            for entry in package.files:
                path = entry.removesuffix("/")
                validate(path)
                if entry.endswith("/"):
                    folders.add(path)
                else:
                    rows[path] = rows.get(path, "") + role

                if not removed:
                    while "/" in path:
                        path = path.rsplit("/", 1)[0]
                        if path in folders:
                            break
                        folders.add(path)

            for path in folders:
                rows[path] = rows.get(path, "") + role.upper()
        if not added and change.remove - names:
            raise ValueError(f"unknown removal {sorted(change.remove - names)}")
    return rows


def validate(path: str) -> None:
    if any(part in ("", ".", "..") for part in path.split("/")) or not path.isprintable():
        raise ValueError(f"path escapes or aliases the root {path!r}")


def judge(lines: Iterable[str]) -> list[str]:
    request = "".join(line + "\n" for line in lines)
    reply = run([JUDGE], input=request, capture_output=True, text=True, timeout=120, check=True)
    return reply.stdout.splitlines()


def conflicts(change: Change, rows: dict[str, str], disk: dict[str, str]) -> list[Conflict]:
    issues = []
    paths = sorted(rows)
    for offset in range(0, len(paths), 16384):
        batch = paths[offset:offset + 16384]
        answers = judge("@" + disk.get(path, "-") + rows[path] for path in batch)
        for path, reason in zip(batch, answers, strict=True):
            if reason != CLEAR:
                names = claimants(change, path)
                issues.append(Conflict(path, reason, names))
    return issues


def claimants(change: Change, path: str) -> tuple[str, ...]:
    prefix = path + "/"
    return tuple(sorted({
        package.name for package in (*change.installed, *change.add)
        if any(entry == path or entry.startswith(prefix) for entry in package.files)
    }))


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
