from itertools import permutations, product
from unittest import TestCase, main
from rarchlib.plan import Change, Observation, Package, judge, project, review


def package(name, *files):
    return Package(name, "1-1", files)


class Owners(TestCase):
    def test_manifest_order(self):
        a = package("a", "usr/", "usr/one")
        b = package("b", "usr/two")
        c = package("c", "usr/one")
        d = package("d", "usr")
        cases = [
            ((a,), (), (b,), "usr", "D", "OwnershipOnly"),
            ((a,), ("a",), (c,), "usr/one", "f", "OwnershipOnly"),
            ((a,), (), (c,), "usr/one", "f", "TwoOwners"),
            ((), (), (a, b, d), "usr", "-", "FileAndDirectory"),
            ((), (), (b,), "usr/two", "f", "Unowned"),
            ((), (), (b,), "usr", "/", "Escape"),
        ]
        for old, removed, added, path, kind, expected in cases:
            for before, after in product(permutations(old), permutations(added)):
                change = Change(before, frozenset(removed), after)
                plan = project(change)
                disk = {key: Observation("-", "") for key in plan.rows}
                disk[path] = Observation(kind)
                self.assertEqual(review(plan, disk)[path], expected)

    def test_escaping_names(self):
        for path in ("../x", "/x", "a/./b", "a//x", "a/../x", "a\0x", "x\n"):
            with self.assertRaisesRegex(ValueError, "path escapes"):
                project(Change((), frozenset(), (package("bad", path),)))

    def test_all_observations_required(self):
        before = Package("first", "1-1", ("etc/d/file",), {"etc/d/file": "old"})
        after = Package("second", "2-1", ("etc/d/file",), hashes={"etc/d/file": "new"})
        kept = Package("other", "1-1", ("etc/d/file.pacnew",), hashes={"etc/d/file.pacnew": "theirs"})
        for installed in permutations((before, kept)):
            plan = project(Change(installed, frozenset(["first"]), (package("first"), after)))
            keys = {"etc", "etc/d", "etc/d/file", "etc/d/file.pacnew", "etc/d/file.pacsave",
                    "etc/d/file.pacsave.1"}
            self.assertEqual(set(plan.rows), keys)
            self.assertEqual({m.owner for m in plan.rows["etc/d/file.pacnew"]}, {"first", "second", "other"})
            disk = {key: Observation("-", "") for key in keys}
            disk["etc/d/file"] = Observation("f", "edit")
            judged = review(plan, disk)
            self.assertEqual(set(judged), keys)
            self.assertEqual(judged["etc/d/file"].active_lost, 1)
            for key in keys:
                missing = review(plan, {k: v for k, v in disk.items() if k != key})
                self.assertEqual(missing[key], "Unobserved")
                if key.endswith((".pacsave", ".pacnew", ".pacsave.1")):
                    self.assertEqual(missing["etc/d/file"], "Unknown")

    def test_ambiguous_retirement(self):
        for installed in permutations((package("a", "etc/x"), package("b", "etc/x"))):
            for removed in ({"a"}, {"a", "b"}):
                plan = project(Change(installed, frozenset(removed), ()))
                disk = {key: Observation("-", "") for key in plan.rows}
                self.assertEqual(review(plan, disk)["etc/x"], "Overlap")

    def test_no_unchecked_etc_or_held_file(self):
        for path in ("etc/x", "opt/a.pacsave", "opt/a.pacnew", "opt/held"):
            p = Package("zz", "1-1", (path,), hashes={path: "default"})
            plan = project(Change((p,), frozenset(["zz"]), (p,)), lambda x: x == "opt/held")
            self.assertIn(path, plan.content)
            disk = {key: Observation("-", "") for key in plan.rows}
            for observation in (Observation("f"), Observation("f", ""), Observation("-", "edit")):
                disk[path] = observation
                self.assertEqual(review(plan, disk)[path], "Unknown")

    def test_transfer_to_a_different_directory_owner(self):
        for owner, expected in (("a", "OwnershipOnly"), ("b", "DirectoryTransfer")):
            old = package("a", "opt/dir/", "opt/dir/file")
            incoming = package(owner, "opt/dir")
            plan = project(Change((old,), frozenset(["a"]), (incoming,)))
            self.assertEqual(review(plan, {"opt/dir": Observation("d")})["opt/dir"], expected)

    def test_all_short_rows(self):
        rows = ["".join(row) for n in range(5) for row in product("kKrRaA", repeat=n)]
        for disk in "-fdD!/":
            answers = judge("@" + disk + row for row in rows)
            for row, answer in zip(rows, answers, strict=True):
                files = row.count("k") + row.count("a")
                shared = "K" in row or "A" in row
                protected = {
                    "-": True,
                    "f": "r" in row or not set(row).intersection("aAR"),
                    "d": "R" in row or not set(row).intersection("ar"),
                    "D": not set(row).intersection("ar"),
                    "!": not set(row).intersection("arAR"),
                    "/": False,
                }
                safe = files <= 1 and not (files and shared) and protected[disk]
                self.assertEqual(answer == "Clear", safe, (disk, row))


if __name__ == "__main__":
    main()
