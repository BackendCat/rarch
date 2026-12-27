"""The table of docs/files.md, row by row: this script's own reading of it, the judge, and pacman have to agree.

    python3 tests/outcomes.py

Each row has its own path in one upgrade of a scratch system. About a minute.
"""
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory

from fixtures import RARCH, make_package, pacman, setup


@dataclass(frozen=True)
class Row:
    mode: str
    old_backup: bool
    new_backup: bool
    upgrade: bool
    exclude: bool
    old: str
    new: str
    disk: str
    pending: str
    saved: str

    def expected(self):
        # An independent reading of docs/files.md. The five positions are
        # the active file, .pacnew, .pacsave, .pacsave.1 and .pacsave.2.
        active, pending, saved = self.disk, self.pending, self.saved
        first, second = ("w" if saved else ""), ""
        transfer = self.mode in ("give", "receive")
        retained = self.upgrade or (self.mode == "same" and self.new_backup)
        late = self.mode == "receive" and not active
        remove = self.old and not retained and not transfer

        if remove:
            if active and self.old_backup and self.old != active:
                saved, first, second = active, saved, first
            active = ""

        if self.new and not self.exclude:
            if active and self.upgrade:
                pending = self.new
            elif active and self.new_backup:
                pending = ""
                known = self.mode == "same" and self.old_backup
                if active == self.new or (known and active == self.old):
                    active = self.new
                elif not known or self.old != self.new or self.pending:
                    pending = self.new
            else:
                active = self.new

        if late and active and not self.upgrade:
            if self.old_backup and self.old != active:
                saved, first, second = active, saved, first
            active = ""
        return (active, pending, saved, first, second)


def rows(mode, refusals=False):
    old = "" if mode == "fresh" else "o"
    defaults = [""] if mode in ("drop", "remove") else (["n", "o"] if old else ["n"])
    flags = (False, True)
    for new in defaults:
        for before, after, upgrade, exclude in product(
                flags if old else [False], flags if new else [False], flags, flags):
            for disk in dict.fromkeys(["", old, new, "x"]):
                if (not old and bool(disk) and not after) != refusals:
                    # A single unowned plain file aborts the whole batch.
                    continue
                # Each slot can match any previous value, be absent or
                # introduce a new value. This enumerates equality classes.
                for pending in dict.fromkeys(["", old, new, disk, "p"]):
                    for saved in dict.fromkeys(["", old, new, disk, pending, "v"]):
                        yield Row(mode, before, after, upgrade, exclude, old, new, disk, pending, saved)


def transaction(base, mode, cases):
    setup(base)
    cache = base / "cache"
    root = base / "root"
    config = base / "pacman.conf"

    def package(owner, version, field=None, extra=""):
        files = {}
        if field:
            for path, row in cases.items():
                if body := getattr(row, field):
                    files[path] = body
                    if getattr(row, field + "_backup"):
                        extra += f"backup = {path}\n"
        return make_package(cache, owner, version, files, extra)

    pacman(base, "-U", package("zzone", "1-1", "old"), package("zztwo", "1-1"))
    with config.open("a") as stream:
        for name, row in cases.items():
            path = root / name
            if row.disk:
                path.write_text(row.disk)
            elif path.exists():
                path.unlink()
            if row.pending:
                path.with_suffix(".pacnew").write_text(row.pending)
            if row.saved:
                path.with_suffix(".pacsave").write_text(row.saved)
                path.with_suffix(".pacsave.1").write_text("w")
            if row.upgrade:
                stream.write(f"NoUpgrade = {name}\n")
            if row.exclude:
                stream.write(f"NoExtract = {name}\n")

    if mode in ("remove", "replace"):
        archive = package("zzthree", "2-1", "new", "replaces = zzone\n")
        run(["repo-add", "-q", cache / "sample.db.tar.gz", archive], timeout=30, check=True)
        with config.open("a") as stream:
            stream.write(f"\n[sample]\nServer = file://{cache}\n")
        pacman(base, "-Syu")
    elif mode in ("give", "receive"):
        pair = [package("zzone", "2-1"), package("zztwo", "2-1", "new")]
        pacman(base, "-U", *(pair if mode == "give" else reversed(pair)))
    else:
        owner = "zzthree" if mode == "fresh" else "zzone"
        pacman(base, "-U", package(owner, "2-1", "new"))


def judge(lines):
    reply = run([RARCH.parent / "rarchlib/judge"], input="\n".join([*lines, ".\n"]), text=True, capture_output=True, check=True)
    *rows, end = reply.stdout.splitlines()
    assert end == "."
    return rows


def predictions(cases):
    # The wire uses independent nonzero identities for distinct contents.
    alphabet = ["", "o", "n", "p", "x", "v", "w"]
    lines = [":D ? 0\tetc"]
    for path, row in cases.items():
        retire = 0 if row.mode in ("replace", "remove") else 2 if row.mode == "receive" else 1
        owner = 1 if row.mode == "same" else 2
        step = 2 if row.mode == "give" else 1
        hold = int(row.upgrade)
        if row.old:
            lines.append(f"+r 1 {retire} {int(row.old_backup)} {alphabet.index(row.old)} 0 {hold}\t{path}")
        if row.new:
            lines.append(f"+a {owner} {step} {int(row.new_backup)} {alphabet.index(row.new)} 0 {hold}\t{path}")
        slots = [("", row.disk), (".pacnew", row.pending), (".pacsave", row.saved)]
        if row.old_backup:
            slots.append((".pacsave.1", "w" if row.saved else ""))
        for suffix, content in slots:
            kind = "f" if content else "-"
            lines.append(f":{kind} {alphabet.index(content)} {int(row.exclude)}\t{path}{suffix}")
    answers = {}
    for line in judge(lines):
        answer, name = line.split("\t")
        if name in answers:
            raise AssertionError(f"duplicate answer for {name!r}")
        answers[name] = answer
    if len(answers) != 3 * len(cases) + 1 + sum(row.old_backup for row in cases.values()):
        raise AssertionError(f"incomplete path coverage, got {len(answers)} rows")
    for path, row in cases.items():
        decision, verdict, *values = answers[path].split()
        if verdict != "Files":
            raise AssertionError((row, verdict))
        active, pending, saved, rotated = (alphabet[int(i)] for i in values[7:11])
        expected = row.expected()
        # Only an old backup makes .pacsave.1 part of the observation.
        if (active, pending, saved) != expected[:3] or rotated != (expected[3] if row.old_backup else ""):
            raise AssertionError((row, expected, answers[path]))
        retained = {*expected, "", row.old, row.new}
        lost = [int(x not in retained) for x in (row.disk, row.pending, row.saved)]
        off = row.disk not in ("", row.old, row.new, expected[0])
        if decision != ("stop" if any(lost) or off else "go"):
            raise AssertionError((row, expected, decision))
        if lost != list(map(int, values[11:])):
            raise AssertionError((row, expected, lost, answers[path]))


def compare(mode):
    cases = {f"etc/t{i}": row for i, row in enumerate(rows(mode))}
    with TemporaryDirectory() as work:
        base = Path(work) / "case"
        transaction(base, mode, cases)
        actual = {p.name: p.read_text() for p in (base / "root/etc").iterdir()}
        suffixes = ("", ".pacnew", ".pacsave", ".pacsave.1", ".pacsave.2")
        for name, row in cases.items():
            observed = tuple(actual.pop(Path(name).name + suffix, "") for suffix in suffixes)
            if observed != row.expected():
                raise AssertionError((name, row, row.expected(), observed))
        if actual:
            raise AssertionError(actual)
        predictions(cases)
        print(mode, len(cases), "rows")


if __name__ == "__main__":
    for mode in ("fresh", "same", "give", "receive", "drop", "replace", "remove"):
        compare(mode)
