"""Plans that no pacman would make, damaged lists, and a judge that is asked badly: python3 tests/judge.py"""
from itertools import permutations
from pathlib import Path
from unittest.mock import patch
from unittest import TestCase, main
import gzip
import os
import random
import subprocess

from fixtures import B, RARCH, System, make_package
from rarchlib import heads, pacman, records
from rarchlib.disk import word
from rarchlib.plan import JUDGE, Change, Observation, judge
from rarchlib.records import Default, Package


def package(name, *files, backup=(), content="new"):
    return Package(name, "1-1", files, dict.fromkeys(backup), {f: Default(sha256=content) for f in files})


class Judge(TestCase):
    def ask(self, installed, incoming, disk, removed=frozenset(), leave_out=None):
        change = Change(installed, removed, incoming)
        seen = {path: Observation("-", "") for path in change.paths}
        seen.update({path: Observation(kind, text) for path, (kind, text) in disk.items()})
        seen.pop(leave_out, None)
        return judge(change, seen, word)

    def test_order_of_packages_and_files(self):
        a, b, c, d = package("a", "usr/", "usr/one"), package("b", "usr/two"), package("c", "usr/one"), package("d", "usr")
        cases = [((a,), (b,), "usr/two", "f", "Unowned"), ((a,), (c,), "usr/one", "f", "TwoOwners"),
                 ((), (a, b, d), "usr", "-", "FileAndDirectory")]
        for old, new, path, kind, expected in cases:
            for before in permutations(old):
                for after in permutations(new):
                    text = "x" if kind == "f" else ""
                    self.assertEqual(self.ask([*before], [*after], {path: (kind, text)})[path], expected)

    def test_retired_directory_owners(self):
        # Pacman refuses the existing directory. With a missing one, the last
        # departing owner can unlink a new file even after it was installed.
        for shared in (False, True):
            old = package("a", "x/") if shared else package("a")
            for before in permutations((old, package("b", "x/"))):
                for after in permutations((package("a", "x"), package("b"))):
                    for kind, expected in (("-", "Unknown"), ("d", "DirectoryTransfer")):
                        with self.subTest(shared=shared, kind=kind, first=before[0].name, incoming=after[0].name):
                            change = Change(list(before), set(), list(after))
                            seen = {path: Observation("-", "") for path in change.paths}
                            if kind == "d":
                                seen["x"] = Observation(kind)
                            self.assertEqual(judge(change, seen, word)["x"], expected)
                            self.assertIn("x", change.stops)

    def test_each_missing_look_is_told(self):
        """Theorem absent_observation, and that the program asks for every path that the judge wants."""
        old = package("a", "etc/d/x", backup=["etc/d/x"], content="old")
        old.backup["etc/d/x"] = "0" * 32
        plan = [old], [package("a", "etc/d/x")], {"etc/d/x": ("f", "edit")}
        whole = self.ask(*plan)
        self.assertEqual(set(whole), {"etc", "etc/d", *("etc/d/x" + end for end in ("", ".pacnew", ".pacsave", ".pacsave.1"))})
        self.assertNotIn("Unobserved", whole.values())
        for path in whole:
            answers = self.ask(*plan, leave_out=path)
            self.assertEqual(answers[path], "Unobserved")
            if path.startswith("etc/d/x."):
                self.assertEqual(answers["etc/d/x"], "Unknown")

    def test_two_old_owners(self):
        for pair in permutations((package("a", "etc/x"), package("b", "etc/x"))):
            answers = self.ask([*pair], [], {"etc/x": ("f", "edit")}, removed=frozenset("ab"))
            self.assertEqual(answers["etc/x"], "Overlap")

    def test_bad_questions(self):
        row = "+a 1 1 0 5 0 0\tetc/x"
        good = subprocess.run([JUDGE], input=f"{row}\n.\n", text=True, capture_output=True)
        self.assertEqual((good.returncode, good.stdout.splitlines()[-1]), (0, "."))
        for text in ("", row, f"{row}\n", ".", ".\n.\n", f".\n{row}\n", "+a 0 1 0 5 0 0\tx\n.\n", "+a 1 1 2 5 0 0\tx\n.\n",
                     "+a 1 1 0 5 0\tx\n.\n", "+a 1 1 0 5 0 0 0\tx\n.\n", "+b 1 1 0 5 0 0\tx\n.\n", ":x 1 0\tx\n.\n",
                     ":- 0 0\tx\n:- 0 0\tx\n.\n", "+a 1 1 0 -5 0 0\tx\n.\n", "+a 1 1 0 99999999999999999999 0 0\tx\n.\n"):
            reply = subprocess.run([JUDGE], input=text, text=True, capture_output=True)
            if text == ".":
                continue  # The last line may lack its end.
            self.assertNotEqual((reply.returncode, reply.stdout[-2:]), (0, ".\n"), text)


class Lists(System):
    def test_root_config(self):
        other = self.root / "etc/pacman.conf"
        other.write_text("[options]\nNoUpgrade = usr/lib/unit\n")
        for option, expected in [(None, Path("/etc/pacman.conf")), (other, other)]:
            with patch.object(pacman, "configured", return_value=("[options]", f"RootDir = {self.root}")) as read:
                pacman.settings(self.root, self.db, self.base / "cache", option)
                read.assert_called_once_with(self.root, expected)

    def test_help_write_error(self):
        with open("/dev/full", "wb") as full:
            for flag in ("--help", "-h", "--version"):
                with self.subTest(flag=flag):
                    run = subprocess.run([RARCH, flag], stdout=full, stderr=subprocess.PIPE, text=True, timeout=10)
                    self.assertEqual(run.returncode, 2, run.stderr)
                    self.assertIn("cannot write", run.stderr)
                    self.assertNotIn("Exception ignored", run.stderr)
                    both = subprocess.run([RARCH, flag], stdout=full, stderr=full, timeout=10)
                    self.assertEqual(both.returncode, 2)
                    closed = subprocess.run(["sh", "-c", 'exec "$@" >&-', "sh", RARCH, flag],
                                            stderr=subprocess.PIPE, timeout=10)
                    self.assertEqual(closed.returncode, 2, closed.stderr)

    def test_names_in_an_mtree(self):
        raw = "#mtree\n/set type=file time=5.0\n./a\\040b size=1 sha256digest=aa\n./z\\305\\274 type=link link=q\\040r\n./d type=dir\n"
        found = records.mtree(gzip.compress(raw.encode()))
        self.assertEqual(records.mtree(gzip.compress(raw.replace("\n", "\r\n").encode())), found)
        self.assertEqual(found, {"a b": Default(sha256="aa", size=1, time=5), "zż": Default(link="q r", time=5),
                                 "d": Default(folder=True, time=5)})

    def test_incremental_mtree_defaults(self):
        for separator in (b" ", b"\n/set "):
            data = (b"#mtree\n/set type=dir" + separator + b"time=12.0\n./d\n"
                    b"/unset time\n./e\n/unset all\n./f\ttype=file size=7\n")
            with self.subTest(separator=separator):
                self.assertEqual(records.mtree(gzip.compress(data)),
                                 {"d": Default(folder=True, time=12), "e": Default(folder=True), "f": Default(size=7)})

    def test_bad_mtree(self):
        good = gzip.compress(b"#mtree\n./a type=file\n")
        for raw in (b"", good[:-1], good[:10], b"x" + good, gzip.compress(b"./a\n./a\n"), gzip.compress(b"./../a\n"),
                    gzip.compress(b"rm -rf\n"), gzip.compress(b"./a\\012b\n")):
            with self.assertRaises(Exception) as caught:
                records.mtree(raw)
            self.assertIsInstance(caught.exception, (ValueError, records.zlib.error))

    def test_every_cut_and_many_flips(self):
        """A damaged package gives an error that the program expects, or the same lists. Never other lists."""
        plain = make_package(self.base, "one", "1-1", {"etc/x": "old", "etc/y": "y"}, B)
        whole = heads.package(plain)[0]
        archive = self.base / "one.pkg.tar.zst"
        subprocess.run(["zstd", "-q", "--check", plain, "-o", archive], check=True)
        raw, damaged = archive.read_bytes(), self.base / "damaged"
        chance = random.Random(7)
        tries = [raw[:n] for n in range(0, len(raw), 7)]
        for _ in range(300):
            at = chance.randrange(len(raw))
            tries.append(raw[:at] + bytes([raw[at] ^ 1 << chance.randrange(8)]) + raw[at + 1:])
        refused = 0
        for text in tries:
            damaged.write_bytes(text)
            try:
                self.assertEqual(heads.package(damaged)[0], whole)
            except (heads.Short, *heads.ERRORS):
                refused += 1
        self.assertGreater(refused, 100)

    def test_truncated_list_and_empty_package(self):
        self.install("empty", files={})
        self.install()
        self.put("etc/x", "local")
        archive = self.new(files={})
        self.assertEqual([row[:2] for row in self.rarch(1, "--strict", archive.parent)], [("lost", "etc/x")])
        (self.db / "local/one-1-1/files").write_bytes(b"")
        self.rarch(2, "--strict", archive.parent)
        self.assertIn("one-1-1/files", self.errors)

    def test_damaged_database(self):
        self.install(extra=B)
        folder = self.db / "local/one-1-1"
        for name in ("desc", "files"):
            path = folder / name
            text = path.read_text()
            other = "%NAME%\nother\n\n%VERSION%\n1-1\n\n" if name == "desc" else "%FILES%\n../x\n\n"
            for bad in (other, "no list\n\n", text + text):
                path.write_text(bad)
                self.rarch(2)
                self.assertIn("no answer", self.errors)
            path.unlink()
            self.rarch(2)
            path.write_text(text)


if __name__ == "__main__":
    main()
