"""Run other programs so that none of them outlives rarch, and none writes when the temporary folder goes."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import ctypes
import os
import signal
import subprocess
import sys
import time

ENV = dict(os.environ, LC_ALL="C.UTF-8")
PR_SET_CHILD_SUBREAPER = 36
SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


def leave(*_):
    for number in SIGNALS:
        signal.signal(number, signal.SIG_IGN)  # A second ^C must not stop the cleanup.
    sys.exit(2)


@contextmanager
def temporary_folder():
    """Deleted at the end, also after ^C, a kill or a closed terminal. Not after kill -9 or a power cut."""
    # A process whose parent has ended comes to us, not to init. fakeroot starts one like that.
    ctypes.CDLL(None).prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)
    signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
    for number in SIGNALS:
        signal.signal(number, leave)
    with TemporaryDirectory(prefix="rarch-") as folder:
        try:
            signal.pthread_sigmask(signal.SIG_UNBLOCK, SIGNALS)
            yield Path(folder)
        finally:
            stop_all()


def stop_all():
    """End all that we started, and what they started, so that nobody writes while the folder goes."""
    while True:
        # The list in /proc can miss a child while another one ends. waitpid knows when none is left.
        for path in Path("/proc/self/task").glob("*/children"):
            for child in path.read_text().split():
                os.kill(int(child), signal.SIGKILL)
        try:
            while os.waitpid(-1, os.WNOHANG)[0]:
                pass
        except ChildProcessError:
            return
        time.sleep(0.005)


def run(*command, answers="", timeout=600):
    return subprocess.run(command, input=answers, text=True, capture_output=True, env=ENV, timeout=timeout)
