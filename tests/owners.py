from itertools import permutations, product
from unittest import TestCase, main
from rarchlib.plan import Change, Checked, Conflict, Package, conflicts, judge, project, review


def package(name, *files):
    return Package(name, "1-1", files)


class Owners(TestCase):
    def test_manifest_order(self):
        a = package("a", "usr/", "usr/one")
        b = package("b", "usr/two")
        c = package("c", "usr/one")
        d = package("d", "usr")
        cases = [
            ((a,), (), (b,), {"usr": "D"}, []),
            ((a,), ("a",), (c,), {"usr/one": "f"}, []),
            ((a,), (), (c,), {}, [Conflict("usr/one", "TwoOwners", ("a", "c"))]),
            ((), (), (a, b, d), {}, [Conflict("usr", "FileAndDirectory", ("a", "b", "d"))]),
            ((), (), (b,), {"usr/two": "f"}, [Conflict("usr/two", "Unowned", ("b",))]),
            ((a,), ("a",), (c,), {"usr/one": "!"}, [Conflict("usr/one", "Configuration", ("a", "c"))]),
            ((), (), (b,), {"usr": "/"}, [Conflict("usr", "Escape", ("b",))]),
        ]
        for old, removed, added, disk, expected in cases:
            for before, after in product(permutations(old), permutations(added)):
                change = Change(before, frozenset(removed), after)
                self.assertEqual(conflicts(change, project(change), disk), expected)

    def test_escaping_names(self):
        for path in ("../x", "/x", "a/./x", "a//x", "a/../x", "a\0x", "x\n"):
            with self.assertRaisesRegex(ValueError, "path escapes"):
                project(Change((), frozenset(), (package("bad", path),)))

    def test_final_plan(self):
        old = package("before", "bin/tool")
        replacement = package("after", "bin/tool")
        other = package("kept", "bin/other")
        expected = Checked((replacement, other), ("before",))
        for installed in permutations((old, other)):
            change = Change(installed, frozenset(["before"]), (replacement,))
            self.assertEqual(review(change, {"bin": "D", "bin/tool": "f"}), expected)
            with self.assertRaisesRegex(ValueError, "missing disk observation"):
                review(change, {"bin": "D"})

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
