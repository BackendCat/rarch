"""The hook's plan and failure paths. No lock, privileges or running pacman needed."""
from pathlib import Path
from subprocess import CompletedProcess
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import patch
import hashlib
import os
import subprocess

from fixtures import RARCH, System, make_package
from rarchlib import guard
from rarchlib.plan import Change, JudgeFailure, judge
from rarchlib.records import Package


def reply(text, error="", status=0):
    return CompletedProcess([], status, text, error)


class Plan(System):
    def setUp(self):
        super().setUp()
        path = make_package(self.base / "cache", "one", "2-1", {"etc/one": "fresh"})
        self.digest = hashlib.sha256(path.read_bytes()).hexdigest()
        self.row = f"one\t2-1\tany\t{path.name}\t{self.digest}\tformer>=1\n"
        self.old = [Package(name, "1-1", ()) for name in ("one", "former", "another")]
        self.options = SimpleNamespace(caches=(self.base / "old", self.base / "cache"))

    def plan(self, targets, row=None, order="1", args=("-Syu",)):
        with patch.object(guard, "run", side_effect=[reply(self.row if row is None else row), reply(order)]) as run:
            result = guard.plan(guard.operation(args), set(targets), self.options, self.old, lambda x: x, {})
            if args[0] != "-R":
                self.assertEqual(run.call_args_list[0].args[:2], ("pacman", "-Suu" if "uu" in args[0] else "-Su"))
                run.assert_called_with("vercmp", "2-1", "1-1")
            return result

    def test_same_name(self):
        make_package(self.base / "old", "one", "7-1", {"etc/one": "unrelated"})
        incoming, retired = self.plan(["one", "former"])
        self.assertEqual((incoming[0].version, retired), ("2-1", {"former"}))
        self.assertEqual(self.plan(["former"], args=("-R", "former")), ([], {"former"}))
        self.assertEqual(self.plan(["one"], order="-1", args=("-Syuu",))[0][0].version, "2-1")
        for order in ("0", "-1", ""):
            with self.assertRaises(ValueError):
                self.plan(["one"], order=order)

    def test_cache_identity(self):
        for row in (self.row.replace(self.digest, "a" * 64), self.row.replace("any", "i686", 1),
                    self.row.replace("2-1", "2-2", 1), self.row.replace(".tar", ".tar.gz")):
            with self.assertRaises(ValueError):
                self.plan(["one"], row)
        make_package(self.base / "old", "one", "2-1", {"etc/one": "wrong"})
        with self.assertRaisesRegex(ValueError, "differs"):
            self.plan(["one"])

    def test_cache_change_during_read(self):
        read = guard.heads.package

        def replace(path):
            answer = read(path)
            path.write_bytes(b"changed")
            return answer

        with patch.object(guard.heads, "package", replace), self.assertRaisesRegex(ValueError, "changed"):
            self.plan(["one"])

    def test_mismatch(self):
        for names in ([], ["another"], ["one", "missing"], ["one", "another"]):
            with self.assertRaises(ValueError):
                self.plan(names)
        for row in ("", self.row * 2, self.row.rstrip().split("\t")[0]):
            with self.assertRaises(ValueError):
                self.plan(["one"], row)
        with self.assertRaises(ValueError):
            self.plan(["one"], args=("-R", "former"))
        for targets in ([], ["one", "one"], ["../name"]):
            with self.assertRaisesRegex(ValueError, "targets"):
                guard.check(["-Su"], targets, self.base)

    def test_caller(self):
        for args in ([], ["-U", "one"], ["-Syu", "--ignore", "one"], ["-Rns", "one"],
                     ["-S", "repo/name"], ["-Su", "--config", "/another"], ["-Syu", "--overwrite", "*"]):
            with self.assertRaises(ValueError):
                guard.operation(args)
        self.assertEqual(guard.operation(["--noconfirm", "-Syyu"]), ["-Su"])
        self.assertEqual(guard.operation(["-S", "one"]), ["-S", "one"])

    def test_missing_lock(self):
        with patch.object(guard.pacman, "version", return_value="7.1"), \
             patch.object(guard.pacman, "settings", return_value=SimpleNamespace(root=Path("/"), db=self.db)):
            with self.assertRaises(FileNotFoundError):
                guard.check(["-Su"], ["one"], self.base)


class Handoff(TestCase):
    def test_broken_reply(self):
        for data in (b"", b"Unknown\tpath\n.\n", b"go OwnershipOnly\tpath\n", b"pass Unknown\tpath\n.\n",
                     b"go OwnershipOnly\tpath", b"go OwnershipOnly\tpath\n.\npartial", b"\xff\n.\n",
                     b"go Files wrong\tpath\n.\n", b"go Files 0\tpath\n.\n", b"go Other\tpath\n.\n",
                     b"go Unknown\tpath\n.\n", b"stop OwnershipOnly\tpath\n.\n",
                     b"go Files 1 1 0 0 2 0 0 0 0 0 0 1 0 0\tpath\n.\n",
                     b"go Files 1 1 1 3 2 0 0 3 0 2 0 0 0 0\tpath\n.\n",
                     b"go Files " + b"0 " * 13 + b"2\tpath\n.\n"):
            with self.subTest(data=data), patch("rarchlib.plan.run", return_value=reply(data)):
                with self.assertRaises(JudgeFailure):
                    judge(Change([], set(), []), {}, None)

    def test_requires_drop(self):
        if os.getuid() == 65534:
            self.skipTest("already nobody")
        proc = subprocess.run([RARCH, "--pacman-hook", "-Syu"], input=b"", capture_output=True, timeout=10)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn(b"drop privileges", proc.stderr)


if __name__ == "__main__":
    main()
