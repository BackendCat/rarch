"""Run other programs so that none of them outlives rarch, and none writes when the temporary folder goes."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import signal
import subprocess
import sys

ENV = dict(os.environ, LC_ALL="C.UTF-8")
SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


def leave(*_):
    for number in SIGNALS:
        signal.signal(number, signal.SIG_IGN)  # A second ^C must not stop the cleanup.
    sys.exit(2)


@contextmanager
def temporary_folder():
    """Deleted at the end, also after ^C, a kill or a closed terminal. Not after kill -9 or a power cut."""
    signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
    for number in SIGNALS:
        signal.signal(number, leave)
    with TemporaryDirectory(prefix="rarch-") as folder:
        signal.pthread_sigmask(signal.SIG_UNBLOCK, SIGNALS)
        yield Path(folder)


def run(*command, answers="", timeout=600):
    # A group of its own: fakeroot is a script, and its pacman has to stop too.
    process = subprocess.Popen(command, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               env=ENV, process_group=0)
    try:
        out, errors = process.communicate(answers, timeout)
    except BaseException:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
        raise
    return subprocess.CompletedProcess(command, process.returncode, out, errors)
