"""Exercise a real terminal and interrupt a blocked reader. No package transaction needed."""
from pathlib import Path
from unittest import main
from unittest.mock import patch
import os
import pty
import select
import signal
import socket
import subprocess
import time

from fixtures import RARCH, System
from rarchlib import heads
from rarchlib.pacman import Target
from rarchlib.progress import CLEAR, Progress


class Terminal(System):
    def setUp(self):
        super().setUp()
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        self.master, self.slave = master, slave
        self.env = dict(os.environ, TERM="xterm")
        self.env.pop("NO_COLOR", None)
        self.command = [RARCH, "--config", self.config, self.base / "repo"]
        self.new()

    def output(self):
        # A pseudo-terminal can return the first write on its own.
        data = bytearray()
        while select.select([self.master], [], [], 0.05)[0]:
            data.extend(os.read(self.master, 8192))
        return bytes(data)

    def test_line_goes_before_answer(self):
        reply = subprocess.run(self.command, stderr=self.slave, stdout=self.slave, timeout=10, env=self.env)
        text = self.output().decode()
        self.assertEqual(reply.returncode, 0, text)
        line, _, answer = text.rpartition(CLEAR)
        self.assertIn("Reading archives  1/1  0 B", line)
        self.assertNotIn("\n", line)
        self.assertTrue(answer.startswith("1 packages to upgrade"), text)

    def test_quiet(self):
        for setting in ({"NO_COLOR": ""}, {"TERM": "dumb"}, {}):
            terminal = self.slave if setting else subprocess.PIPE
            reply = subprocess.run(self.command, stderr=terminal, stdout=subprocess.PIPE, timeout=10, env=self.env | setting)
            err = self.output() if setting else reply.stderr
            self.assertEqual(reply.returncode, 0, err)
            self.assertNotIn(b"\033", err)
            self.assertNotIn(b"Reading", err)
            self.assertNotIn(b"Reading", reply.stdout)

    def test_wait_from_last_byte(self):
        with patch.dict(os.environ, self.env, clear=True), os.fdopen(os.dup(self.slave), "w") as stream:
            with patch("rarchlib.progress.time.monotonic", return_value=0) as clock:
                received = {}
                tick = Progress(stream).watch("Getting", {1: "https://user:pass@example.org/path"}, lambda: received, {1: 12})
                clock.return_value = 8
                received[1] = 7
                tick()
                clock.return_value = 17
                tick()
                self.assertNotIn(b"waiting", self.output())
                clock.return_value = 18
                tick()
                line = self.output()
                self.assertIn(b"waiting for example.org", line)
                self.assertNotIn(b"pass", line)

    def test_partial_transfer_is_still_waiting(self):
        urls = {1: "https://slow.test/a", 2: "https://finished.test/b", 3: "https://queued.test/c"}
        with patch.dict(os.environ, self.env, clear=True), os.fdopen(os.dup(self.slave), "w") as stream:
            with patch("rarchlib.progress.time.monotonic", return_value=0) as clock:
                tick = Progress(stream).watch("Getting", urls, lambda: {1: 7, 2: 10}, {1: 10, 2: 10, 3: 10})
                clock.return_value = 11
                tick()
                line = self.output().split(CLEAR.encode())[-1]
                self.assertIn(b"waiting for slow.test", line)
                self.assertNotIn(b"finished.test", line)
                self.assertIn(b"1/3  17 B", line)

    @patch.dict("rarchlib.children.ENV", no_proxy="127.0.0.1", NO_PROXY="127.0.0.1")
    def test_silent_probe(self):
        with socket.create_server(("127.0.0.1", 0)) as server:
            url = f"http://127.0.0.1:{server.getsockname()[1]}"
            target = Target("sample", "one", "1-1", "archive", 50, "any")
            with patch.dict(os.environ, self.env, clear=True), os.fdopen(os.dup(self.slave), "w") as stream:
                self.assertEqual(heads.silent({url: target}, Progress(stream), self.base), {url})
            self.assertIn(b"waiting for 127.0.0.1", self.output())

    def test_interrupt_reader(self):
        scratch = self.base / "scratch"
        scratch.mkdir()
        helper, ready = self.base / "bsdtar", self.base / "pid"
        helper.write_text(f"#!/bin/sh\nsleep 60 &\necho $$ $! > '{ready}'\nwait\n")
        helper.chmod(0o755)
        self.env.update(TMPDIR=str(scratch), PATH=f"{self.base}:{self.env['PATH']}")
        with subprocess.Popen(self.command, stderr=self.slave, stdout=subprocess.PIPE, env=self.env) as process:
            for _ in range(500):
                if ready.exists() and ready.read_text().strip():
                    break
                time.sleep(0.01)
            process.send_signal(signal.SIGINT)
            process.communicate(timeout=5)
            self.assertEqual(process.returncode, -signal.SIGINT)
        self.assertEqual(list(scratch.iterdir()), [])
        self.assertTrue(self.output().endswith(CLEAR.encode()))
        children = ready.read_text().split()
        self.assertEqual(len(children), 2)
        for pid in children:
            self.assertFalse(Path("/proc", pid).exists())


if __name__ == "__main__":
    main()
