"""Run release checks in disposable source trees, stopping before any packaging."""
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch
import io
import planted
import os
import shutil
import subprocess

TOP = Path(__file__).resolve().parent.parent


class Faults(TestCase):
    def test_only_the_expected_assertion_finds_a_fault(self):
        row = next(test for test in planted.CASES if test[-1] == "judge.Lists.test_bad_mtree")
        wrong = 'if not engine.eof:\n        raise TypeError("unrelated")'
        for new, missed in ((row[3], 0), ("if broken syntax:", 1), (wrong, 1), ("if engine.eof is False:", 1)):
            with self.subTest(new=new), patch.object(planted, "CASES", [(*row[:3], new, *row[4:])]), \
                 redirect_stdout(io.StringIO()):
                self.assertEqual(planted.tests(), missed)


class Release(TestCase):
    def test_hook_files(self):
        # tests/container.sh sets RARCH to the unpacked release.
        release = Path(os.environ.get("RARCH", TOP / "rarch")).resolve().parent
        for name in ("install-hook", "hooks/00-rarch.hook", "hooks/pretransaction.py"):
            with self.subTest(name=name):
                self.assertTrue((release / name).is_file())
                self.assertEqual((release / name).read_bytes(), (TOP / name).read_bytes())
        self.assertTrue(os.access(release / "install-hook", os.X_OK))

    def test_notices(self):
        # Exercise only the notice collector. No compilation or packaging.
        text = (TOP / "tools/release.sh").read_text()
        collect = text.split("\n{\n", 1)[1].split('\n} > "$out/$name/LICENSES-OF-OTHERS.txt"', 1)[0]
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("bumpalo", "crossbeam", "fdlibm", "flume", "rustix"):
                (root / "rattle/third_party" / name).mkdir(parents=True)
            library = root / "rattle/library/sub"
            library.mkdir(parents=True)
            for path in (root / "LICENSE", root / "NOTICE", root / "rattle/NOTICE", library / "LICENSE",
                         library / "AUTHORS"):
                path.write_text(f"text of {path.name}")
            result = subprocess.run(["bash", "-euo", "pipefail", "-c", "upstream=.\n" + collect], cwd=root,
                                    capture_output=True, text=True, check=True, timeout=10)
            self.assertIn("text of AUTHORS", result.stdout)
            self.assertIn("rattle/library/sub/LICENSE", result.stdout)

    def test_git_status_failure(self):
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / "tools").mkdir()
            (root / "other/tools").mkdir(parents=True)
            shutil.copy(TOP / "tools/release.sh", root / "tools")
            git = root / "git"
            git.write_text('#!/bin/sh\npwd > "$WHERE"\nexit 78\n')
            git.chmod(0o755)
            for cdpath in ("", str(root / "other")):
                with self.subTest(cdpath=cdpath):
                    where = root / "where"
                    env = dict(os.environ, CDPATH=cdpath, WHERE=str(where), PATH=f"{root}:/usr/bin:/bin")
                    reply = subprocess.run(["bash", "tools/release.sh", "test", "missing-judge"], cwd=root, env=env,
                                           capture_output=True, timeout=10)
                    self.assertEqual(where.read_text().strip(), str(root))
                    self.assertEqual(reply.returncode, 78, reply.stderr)


if __name__ == "__main__":
    main()
