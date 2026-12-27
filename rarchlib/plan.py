"""Hand the plan and what is on the disk to the judge, and read its answers."""
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from subprocess import PIPE, run
from typing import Literal

from .records import Package

JUDGE = Path(__file__).resolve().parent / "judge"


@dataclass(frozen=True)
class Observation:
    kind: str
    content: str | None = None
    skip: bool = False


@dataclass(frozen=True)
class Outcome:
    """Numbers stand for contents, 0 for no file. The names follow Change in files/src/lib.rt."""
    old_owner: int
    old: int
    new_owner: int
    new: int
    active: int
    pending: int
    saved: int
    active_after: int
    pending_after: int
    saved_after: int
    rotated_after: int
    active_lost: int
    pending_lost: int
    saved_lost: int

    def side_copy(self) -> Literal[".pacsave", ".pacnew", ".pacsave.1"] | None:
        """A surviving copy of the active bytes. A clear loss flag alone names no file."""
        if self.active:
            if self.active == self.saved_after:
                return ".pacsave"
            if self.active == self.pending_after:
                return ".pacnew"
            if self.active == self.rotated_after:
                return ".pacsave.1"
        return None


class Change:
    """The installed packages, the names that go or are upgraded, and the packages that come, in pacman's order."""

    def __init__(self, installed: list[Package], removed: frozenset[str], incoming: list[Package],
                 holds=lambda path: False, skips=lambda path: False):
        self.old = {p.name: p for p in installed}
        self.new = {p.name: p for p in incoming}
        if len(self.new) != len(incoming):
            raise ValueError("a package comes twice")
        self.retired = removed | (self.old.keys() & self.new.keys())
        self.holds, self.skips = holds, skips
        self.stops = set()
        self.owner = {name: i for i, name in enumerate([*self.old, *(self.new.keys() - self.old.keys())], 1)}

    def touching(self):
        for name in self.retired:
            yield self.old[name], "r"
        for package in self.new.values():
            yield package, "a"

    @cached_property
    def leaving(self):
        return {f: name for name in self.retired for f in self.old[name].files if not f.endswith("/")}

    @cached_property
    def leaving_folders(self):
        return {f[:-1] for name in self.retired for f in self.old[name].files if f.endswith("/")}

    @cached_property
    def coming_folders(self):
        return {f[:-1] for p in self.new.values() for f in p.files if f.endswith("/")}

    @cached_property
    def coming(self):
        return {f: p.name for p in self.new.values() for f in p.files if not f.endswith("/")}

    @cached_property
    def leaves(self):
        """All files whose bytes matter. The judge asks for these again, and says so if one is missing."""
        found = {}
        for path in [*self.leaving, *self.coming]:
            for name in (path, path + ".pacnew", path + ".pacsave"):
                found[name] = None
            if path in self.leaving and path in self.old[self.leaving[path]].backup:
                found[path + ".pacsave.1"] = None
        return found

    @cached_property
    def paths(self):
        """The leaves and all folders above them or named by a package."""
        folders = set()
        for package, _ in self.touching():
            for path in package.files:
                folder = path[:-1] if path.endswith("/") else path.rpartition("/")[0]
                while folder and folder not in folders:
                    folders.add(folder)
                    folder = folder.rpartition("/")[0]
        return {**self.leaves, **dict.fromkeys(folders)}

    def installed_default(self, path):
        """The .MTREE's line and the MD5 that pacman recorded for a backup."""
        package = self.old.get(self.leaving.get(path))
        return (package.defaults.get(path), package.backup.get(path)) if package else (None, None)

    def incoming_default(self, path):
        return self.new[self.coming[path]].defaults.get(path) if path in self.coming else None

    def held_file_to_folder(self, path):
        return path in self.leaving and path in self.coming_folders and self.holds(path)

    def backup(self, path):
        return any(path in packages[owners[path]].backup
                   for owners, packages in ((self.leaving, self.old), (self.coming, self.new)) if path in owners)


class JudgeFailure(ValueError):
    """There is no reliable report to approve."""


def judge(change: Change, disk: dict[str, Observation], word) -> dict[str, str | Outcome]:
    numbers = {"": 0}

    def number(content):
        return numbers.setdefault(content, len(numbers)) if content else 0

    steps = {name: i for i, name in enumerate(change.new, 1)}
    lines = []

    def tell(package, role):
        owner, step = change.owner[package.name], steps.get(package.name, 0)
        for path in package.files:
            folder = path.endswith("/")
            path = path.removesuffix("/")
            content = 0 if folder else number(word(package.defaults.get(path), package.backup.get(path)))
            hold = int(role != "k" and not folder and change.holds(path))
            lines.append(f"+{role} {owner} {step} {int(path in package.backup)} {content} {int(folder)} {hold}\t{path}")

    for package in change.old.values():
        tell(package, "r" if package.name in change.retired else "k")
    for package in change.new.values():
        tell(package, "a")
    for path, seen in disk.items():
        content = "?" if seen.content is None else number(seen.content)
        lines.append(f":{seen.kind} {content} {int(seen.skip)}\t{path}")
    lines.append(".\n")

    reply = run([JUDGE], input="\n".join(lines).encode(), stdout=PIPE, stderr=PIPE, timeout=300)
    if reply.returncode:
        raise JudgeFailure(f"the judge stopped: {reply.stderr.decode(errors='replace').strip()[-300:]}")
    try:
        rows = reply.stdout.decode().split("\n")
    except UnicodeDecodeError as error:
        raise JudgeFailure("invalid text from the judge") from error
    if rows[-2:] != [".", ""]:
        raise JudgeFailure("missing or misplaced end of the judge's answer")
    answers = {}
    for row in rows[:-2]:
        answer, _, path = row.partition("\t")
        decision, _, answer = answer.partition(" ")
        if decision not in ("go", "stop") or not answer or not path:
            raise JudgeFailure("missing decision from the judge")
        if path in answers:
            raise JudgeFailure(f"two answers for {path!r}")
        if answer.startswith("Files "):
            fields = answer.split(" ")[1:]
            if not all(x.isascii() and x.isdecimal() for x in fields) or any(x not in ("0", "1") for x in fields[-3:]):
                raise JudgeFailure("invalid numbers from the judge")
            try:
                outcome = Outcome(*map(int, fields))
            except (ValueError, TypeError) as error:
                raise JudgeFailure("invalid file outcome from the judge") from error
            # The two parts of the reply must agree on review::permits.
            displaced = outcome.active not in (0, outcome.old, outcome.new, outcome.active_after)
            allowed = not (outcome.active_lost or outcome.pending_lost or outcome.saved_lost or displaced)
            answers[path] = outcome
        elif answer in ("Unobserved", "TwoOwners", "FileAndDirectory", "Unowned", "DirectoryTransfer",
                        "Overlap", "OwnershipOnly", "Unknown"):
            allowed = answer == "OwnershipOnly"
            answers[path] = answer
        else:
            raise JudgeFailure("unknown answer from the judge")
        if (decision == "go") != allowed:
            raise JudgeFailure("the judge's decision contradicts its answer")
        if decision == "stop" and path in change.paths:
            change.stops.add(path)
    return answers
