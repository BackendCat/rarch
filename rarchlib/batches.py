"""Keep one package at a time while reading and one group of paths at a time while judging.

A decision reads the claims at its path and those at its side names. Group those
names together, even when a package itself ships x.pacnew. Every descendant also
claims each parent as a directory. Keep one such claim per package and parent.
"""
from dataclasses import replace
from itertools import groupby
import sqlite3
import zlib

from . import records
from .disk import SIDES, family, word
from .plan import Change, JudgeFailure, judge

ROWS = 6000
BATCH_WORK = 32 << 20


class Lists:
    def __init__(self, work, holds):
        self.holds = holds
        self.packages = []
        self.names = {}
        self.old_md5 = set()
        self.db = sqlite3.connect(work / "lists")
        # A private scratch file. On failure the entire check is discarded.
        self.db.execute("pragma journal_mode=off")
        self.db.execute("""create table claims (
            base text, id integer, row integer, suffix text, folder integer, held integer,
            link text, sha text, md5 text, size integer, time integer,
            primary key (base, id, row)) without rowid""")

    def close(self):
        self.db.close()

    def defer(self, package):
        # The plan needs names and versions. Avoid retaining a string per installed file while it runs.
        self.names[package.name] = zlib.compress("\n".join(package.files).encode(), level=1)
        package.files = ()
        return package

    def incoming(self, package):
        self.add(package, "a")
        return package

    def installed(self, db, change, progress):
        packages = sorted(change.old.values(), key=lambda p: p.name not in change.retired)
        for package in progress.items("Reading installed defaults", packages):
            package.files = zlib.decompress(self.names.pop(package.name)).decode().splitlines()
            retiring = package.name in change.retired
            if retiring or any(path.endswith(SIDES) for path in package.files):
                package.defaults = records.installed_defaults(db, package)
                self.old_md5.update((family(path), w) for path, d in package.defaults.items()
                                    if (w := word(d, package.backup.get(path))) and w.startswith("md5 "))
            self.add(package, "r" if retiring else "k")

    def add(self, package, role):
        number = len(self.packages)
        self.packages.append((package, role))
        query = "insert into claims select ?,?,?,?,?,?,?,?,?,?,?"
        rows = self.rows(package, number, role)
        if role == "k":
            # Kept packages matter only where another package touches the family.
            query += " where exists (select 1 from claims where base=?)"
            rows = ((*row, row[0]) for row in rows)
        self.db.executemany(query, rows)
        package.files = ()
        package.defaults = {}

    def rows(self, package, number, role):
        parents = {}
        for row, name in enumerate(package.files):
            path = name.removesuffix("/")
            folder = path != name
            held = role != "k" and not folder and self.holds(path)
            parent = path.rpartition("/")[0]
            while parent and (parent not in parents or (held and not parents[parent])):
                parents[parent] = held
                parent = parent.rpartition("/")[0]

            base = family(path)
            d = package.defaults.get(path)
            yield (base, number, row, path[len(base):], int(folder), held,
                   d.link if d else None, d.sha256 if d else None, d.md5 if d else None,
                   d.size if d else None, d.time if d else None)

        # An implied directory counts for ownership. Only an explicit one gets unlinked.
        for row, (path, held) in enumerate(parents.items(), len(package.files)):
            base = family(path)
            yield base, number, row, path[len(base):], 2, held, None, None, None, None, None

    def leaving(self, path, folder):
        base = family(path)
        ids = self.db.execute("select id from claims where base=? and suffix=? and folder=?",
                              (base, path[len(base):], int(folder)))
        return any(self.packages[number][1] == "r" for number, in ids)

    def batches(self, change, limit=ROWS):
        rows = self.db.execute("select * from claims order by base, id, row")
        batch = []
        work = 0
        for _, group in groupby(rows, lambda row: row[0]):
            # The judge expands even the implied directories. Keep a family together.
            for row in group:
                work += records.claim_work(row[0] + row[3])
                batch.append(row)
            if len(batch) >= limit or work >= BATCH_WORK:
                yield self.part(change, batch), len(batch)
                batch = []
                work = 0
        if batch:
            yield self.part(change, batch), len(batch)

    def part(self, change, rows):
        old, new = change.old.copy(), change.new.copy()
        folders, leaving, coming, held = set(), set(), set(), set()
        for base, number, _, tail, folder, hold, link, sha, md5, size, date in rows:
            source, role = self.packages[number]
            versions = new if role == "a" else old
            if versions[source.name] is source:
                versions[source.name] = replace(source, files=[], defaults={})
            package = versions[source.name]
            path = base + tail
            package.files.append(path + "/" if folder else path)
            if folder and role != "k":
                folders.add(path)
                if folder == 1:
                    (coming if role == "a" else leaving).add(path)
                if hold:
                    held.add(path)
            elif size is not None:
                package.defaults[path] = records.Default(bool(folder), link, sha, md5, size, date)

        part = Change(list(old.values()), change.retired, list(new.values()), change.holds, change.skips)
        part.owner = change.owner
        part.leaving_folders, part.coming_folders = leaving, coming
        part.held_folders = held
        part.paths = dict.fromkeys([*part.leaves, *folders])
        return part

    def check(self, change, disk, progress, limit=ROWS):
        disk.old_md5 = self.old_md5
        disk.leaving = self.leaving
        count, = self.db.execute("select count(*) from claims").fetchone()
        done = 0
        progress.show("Checking file claims", done, count)
        for part, size in self.batches(change, limit):
            seen = {p: found for p in part.paths if (found := disk.look(p, part)) is not None}
            replies = judge(part, seen, word)
            # The judge expands parents too. Only their own batch has all their owners.
            missing = part.paths.keys() - replies.keys()
            if missing:
                raise JudgeFailure(f"the judge missed {min(missing)!r}")
            yield part, {p: replies[p] for p in part.paths}
            done += size
            progress.show("Checking file claims", done, count)
