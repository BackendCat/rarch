"""Compare the same proved judge with one whole plan and with small batches."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch
import io

from fixtures import System
from outcomes import rows
from rarchlib import answer, records
from rarchlib.batches import Lists
from rarchlib.disk import Disk, word
from rarchlib.plan import Change, Observation, Outcome, judge
from rarchlib.progress import quiet
from rarchlib.records import Default, Package


def batched(work, change, disk, limit):
    with closing(Lists(work)) as lists:
        for p in reversed(change.new.values()):
            lists.incoming(p)
        for role in ("r", "k"):
            for p in change.old.values():
                if (p.name in change.retired) == (role == "r"):
                    lists.add(p, role)
        yield from lists.check(change, disk, quiet, limit)


def comparable(outcome):
    if not isinstance(outcome, Outcome):
        return outcome
    # IDs can change between invocations. Only equality within the family matters.
    ids = {0: 0}
    values = (outcome.old, outcome.new, outcome.active, outcome.pending, outcome.saved, outcome.active_after,
              outcome.pending_after, outcome.saved_after, outcome.rotated_after)
    return (outcome.old_owner, outcome.new_owner, [ids.setdefault(i, len(ids)) for i in values],
            outcome.active_lost, outcome.pending_lost, outcome.saved_lost)


class Contents:
    def __init__(self, cases):
        self.observations = {"etc": Observation("D")}
        for path, row in cases.items():
            for end, content in (("", row.disk), (".pacnew", row.pending), (".pacsave", row.saved),
                                 (".pacsave.1", "w" if row.saved else "")):
                self.observations[path + end] = Observation("f" if content else "-", "sha256 " + content if content else "",
                                                            row.exclude)

    def look(self, path, change):
        return self.observations[path]


class Table(TestCase):
    def test_all_combinations(self):
        count = 0
        for mode in ("fresh", "same", "give", "receive", "drop", "replace", "remove"):
            cases = {f"etc/t{i}": row for i, row in enumerate(rows(mode))}
            before = Package("one", "1", [], {})
            after = Package("one" if mode in ("same", "drop") else "two", "2", [], {})
            for path, row in cases.items():
                for package, value, backup in ((before, row.old, row.old_backup), (after, row.new, row.new_backup)):
                    if value:
                        package.files.append(path)
                        package.defaults[path] = Default(sha256=value)
                        if backup:
                            package.backup[path] = None
            incoming = [after]
            if mode in ("give", "receive"):
                incoming.insert(0 if mode == "give" else 1, Package("one", "2", ()))
            removed = {"one"} if mode in ("replace", "remove") else set()
            change = Change([before], removed, incoming, lambda p: cases[p].upgrade)
            disk = Contents(cases)
            whole = judge(change, {p: disk.look(p, change) for p in change.paths}, word)

            with TemporaryDirectory() as work:
                seen = set()
                for part, replies in batched(Path(work), change, disk, 300):
                    for path, reply in replies.items():
                        self.assertNotIn(path, seen)
                        seen.add(path)
                        if isinstance(reply, Outcome):
                            kinds = {kind for kind, _, _ in answer.judged(path, reply, part)}
                            stop = bool(kinds & {"lost", "off", "unknown"})
                        else:
                            stop = reply != "OwnershipOnly"
                        self.assertEqual(path in part.stops, stop, (mode, path, reply))
                        self.assertEqual(comparable(reply), comparable(whole[path]), (mode, path))
                self.assertEqual(seen, whole.keys())
            count += len(cases)
        self.assertEqual(count, 8076)


class Owners(System):
    def test_hidden_backup_without_folder_information(self):
        old = Package("one", "1", ("memo",), {"memo": None})
        new = Package("one", "2", ("memo",), {"memo": None})
        change = Change([old], set(), [new])
        disk = Disk(self.root)
        report = answer.Report()
        report.collect(change, judge(change, {}, word), disk)
        self.assertEqual(report.hidden, 1)
        self.assertTrue(change.stops)
        with patch("sys.stdout", io.StringIO()), patch("sys.stderr", io.StringIO()):
            for strict, expected in ((False, 0), (True, 2)):
                status = answer.tell(self.root, change, report, disk, [], [], False, 0, 0, strict=strict)
                self.assertEqual(status, expected)

    def test_backup_link_to_another_batch(self):
        self.put("etc/a", "local")
        (self.root / "etc/x").symlink_to("a")
        for limit in (1, 6000):
            with self.subTest(limit=limit), TemporaryDirectory() as work:
                files = ["etc/a", "etc/x"]
                old = Package("one", "1", files, {"etc/x": None}, {p: Default(sha256="old") for p in files})
                new = Package("one", "2", files, {"etc/x": None}, {p: Default(sha256="new") for p in files})
                change = Change([old], set(), [new])
                (part, answer), = [(part, replies["etc/x"]) for part, replies in
                                   batched(Path(work), change, Disk(self.root), limit) if "etc/x" in replies]
                self.assertEqual(answer, "Unknown")
                self.assertIn("etc/x", part.stops)

    def test_only_the_child_is_held(self):
        self.put("etc/x", "edit")
        for limit in (1, 6000):
            with self.subTest(limit=limit), TemporaryDirectory() as work:
                old = Package("one", "1", ["etc/x"], {}, {"etc/x": Default(sha256="old")})
                new = Package("one", "2", ["etc/x/", "etc/x/child"], {}, {"etc/x/child": Default(sha256="new")})
                change = Change([old], set(), [new], lambda p: p == "etc/x/child")
                reports = [(part, answers["etc/x"]) for part, answers in
                           batched(Path(work), change, Disk(self.root), limit) if "etc/x" in answers]
                (part, outcome), = reports
                self.assertIn("etc/x", part.stops)
                self.assertEqual(outcome.active_lost, 1)

    def test_installed_names(self):
        for name, files in (("empty", ()), ("one", ("etc/", "etc/one two", "etc/ż"))):
            entry = self.db / "local" / f"{name}-1-1"
            entry.mkdir()
            (entry / "desc").write_text(f"%NAME%\n{name}\n\n%VERSION%\n1-1\n\n")
            (entry / "files").write_text("%FILES%\n" + "\n".join(files) + "\n\n")
        with closing(Lists(self.base)) as lists:
            installed = records.local(self.db, keep=lists.defer)
            self.assertFalse(any(p.files for p in installed))
            change = Change(installed, {"one", "empty"}, [])
            lists.installed(self.db, change, quiet)
            paths = {p for part, _ in lists.batches(change) for p in part.leaving}
            self.assertEqual(paths, {"etc/one two", "etc/ż"})

    def test_competing_claims_and_side_names(self):
        self.put("etc/folder/child", "x")
        self.put("etc/plain", "edit")
        self.put("etc/plain.pacnew", "kept")
        self.put("etc/link-target/cfg", "edit")
        (self.root / "etc/link").symlink_to("link-target")

        def package(name, *files):
            return Package(name, "2", files, {"etc/link/cfg": None},
                           {path: Default(sha256="old") for path in files})

        old = [package("a", "etc/plain", "etc/link/", "etc/link/cfg", "etc/folder/", "etc/folder/child"),
               package("b", "etc/plain.pacnew", "etc/other/sub", "etc/conflict"),
               package("c", "etc/side", "etc/side.pacnew", "etc/side.pacsave.1")]
        new = [package("a", "etc/plain", "etc/link/", "etc/link/cfg", "etc/other", "etc/conflict"),
               package("c", "etc/side.pacnew.pacsave", "etc/side.pacsave.1/sub", "etc/folder")]
        change = Change(old, set(), new, lambda p: p == "etc/folder/child")
        disk = Disk(self.root)
        seen = {path: disk.look(path, change) for path in change.paths}
        whole = judge(change, seen, word)
        expected = answer.Report()
        expected.collect(change, whole, disk)

        actual = answer.Report()
        other = Disk(self.root)
        replies = {}
        for part, answers in batched(self.base, change, other, 1):
            self.assertFalse(replies.keys() & answers.keys())
            replies.update(answers)
            actual.collect(part, answers, other)
        self.assertEqual({p: comparable(v) for p, v in whole.items()}, {p: comparable(v) for p, v in replies.items()})
        self.assertEqual({k: sorted(v) for k, v in expected.lines.items()}, {k: sorted(v) for k, v in actual.lines.items()})


if __name__ == "__main__":
    main()
