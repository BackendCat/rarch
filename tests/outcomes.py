"""Run with fakeroot. Each row has its own path in a disposable transaction."""
from dataclasses import dataclass
from itertools import product
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory

from root import make_package, pacman, setup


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


def rows(mode):
    old = "" if mode == "fresh" else "o"
    defaults = [""] if mode in ("drop", "remove") else (["n", "o"] if old else ["n"])
    flags = (False, True)
    for new in defaults:
        for before, after, upgrade, exclude in product(
                flags if old else [False], flags if new else [False], flags, flags):
            for disk in dict.fromkeys(["", old, new, "x"]):
                if not old and disk and not after:
                    # A single unowned plain file aborts the whole batch.
                    continue
                for pending, saved in product(("", "p", "n"), ("", "v")):
                    yield Row(mode, before, after, upgrade, exclude, old, new, disk, pending, saved)


def transaction(base, mode, cases):
    setup(base)
    (base / "db/local/ALPM_DB_VERSION").write_text("9\n")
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
        print(mode, len(cases), "rows")


if __name__ == "__main__":
    for mode in ("fresh", "same", "give", "receive", "drop", "replace", "remove"):
        compare(mode)
