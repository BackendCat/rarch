"""Run release checks in disposable source trees, stopping before any packaging."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
import os
import shutil
import subprocess

TOP = Path(__file__).resolve().parent.parent


class Release(TestCase):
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
