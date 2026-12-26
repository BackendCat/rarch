from unittest import TestCase, main
from rarchlib.plan import Change, Package, transitions


class History(TestCase):
    def test_no_silent_changes(self):
        for version, digest, files, warning in (
            ("1-1", "a", (), "Downgrade"),
            ("2-2", "b", (), "Rebuilt"),
            ("02-02", "b", (), "Rebuilt"),
            ("2-2", None, (), "Unverified"),
            ("2-2", None, ("usr/tool",), "Rebuilt"),
            ("2-2", "a", (), None),
            ("1:1-1", None, (), None),
        ):
            old = Package("demo", "2-2", (), digest="a")
            new = Package("demo", version, files, digest=digest)
            issues = transitions(Change((old,), frozenset(["demo"]), (new,)))
            expected = [] if warning is None else [(warning, ("demo",))]
            self.assertEqual([(issue.reason, issue.packages) for issue in issues], expected)


if __name__ == "__main__":
    main()
