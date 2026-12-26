"""Run other programs so that none of them outlives rarch, and none writes when the temporary folder goes."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
import ctypes
import os
import signal
import subprocess
import time

ENV = dict(os.environ, LC_ALL="C.UTF-8")
PR_SET_CHILD_SUBREAPER = 36
SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


class Stopped(BaseException):
    """A signal asks us to end. Not an Exception, so nobody on the way takes it for a trouble of their own."""


def leave(number, _):
    for each in SIGNALS:
        signal.signal(each, signal.SIG_IGN)  # A second ^C must not stop the cleanup.
    raise Stopped(number)


@contextmanager
def temporary_folder():
    """Deleted at the end, also after ^C, a kill or a closed terminal. Not after kill -9 or a power cut."""
    # A process whose parent has ended comes to us, not to init. fakeroot starts one like that.
    ctypes.CDLL(None).prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)
    signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
    for number in SIGNALS:
        signal.signal(number, leave)
    try:
        with TemporaryDirectory(prefix="rarch-") as folder:
            try:
                signal.pthread_sigmask(signal.SIG_UNBLOCK, SIGNALS)
                yield Path(folder)
            finally:
                signal.pthread_sigmask(signal.SIG_BLOCK, SIGNALS)
                stop_all()
    except Stopped as stopped:
        # A shell ends its loop only if the program ends by the signal. After an exit status it goes on.
        number, = stopped.args
        signal.signal(number, signal.SIG_DFL)
        signal.pthread_sigmask(signal.SIG_UNBLOCK, SIGNALS)
        os.kill(os.getpid(), number)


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


def run(*command, answers="", timeout=600, tick=None):
    if not tick:
        return subprocess.run(command, input=answers, text=True, capture_output=True, env=ENV, timeout=timeout)
    end = time.monotonic() + timeout
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, env=ENV) as process:
        try:
            while True:
                try:
                    out, err = process.communicate(answers, timeout=0.25)
                    tick()
                    return subprocess.CompletedProcess(command, process.returncode, out, err)
                except subprocess.TimeoutExpired:
                    if time.monotonic() >= end:
                        raise
                    answers = None
                    tick()
        except BaseException:
            process.kill()
            raise
