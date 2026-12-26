"""Pacman's root entry point. No package or rarch imports here."""
import ctypes
import hashlib
import json
import stat
import os
from pathlib import Path
import subprocess
import sys
import termios

USER = 65534
PR_SET_NO_NEW_PRIVS = 38


def consent(report):
    # stdin belongs to NeedsTargets. No permission file, variable or second transaction.
    try:
        with open("/dev/tty", "rb", buffering=0) as reader, open("/dev/tty", "wb", buffering=0) as writer:
            if os.tcgetpgrp(reader.fileno()) != os.getpgrp():
                return None
            writer.write(report.encode())
            termios.tcflush(reader, termios.TCIFLUSH)
            writer.write(b"rarch: Type yes to proceed with this transaction anyway [no] ")
            return reader.readline(5) == b"yes\n"
    except (OSError, termios.error):
        return None


def unchanged(path, sha, record):
    # Check only regular files below trusted directories. Never follow
    # links, open a device, or report contents back to the worker.
    parts = path.split("/")
    if parts[0] not in ("etc", "usr") or any(p in ("", ".", "..") for p in parts):
        return False
    name = ""
    for part in parts:
        name += "/" + part
        info = os.lstat(name)
        if info.st_uid or info.st_mode & 0o022:
            return False
        if name != "/" + path and not stat.S_ISDIR(info.st_mode):
            return False
    if not stat.S_ISREG(info.st_mode):
        return False
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        if not os.path.samestat(info, os.fstat(fd)):
            return False
        if hashlib.file_digest(stream, "sha256").hexdigest() != sha:
            return False
        if record:
            stream.seek(0)
            return hashlib.file_digest(stream, "md5").hexdigest() == record
    return True


def check():
    parent = Path("/proc") / str(os.getppid())
    if not (parent / "exe").samefile("/usr/bin/pacman"):
        raise ValueError("the caller is not pacman")
    _, *args, end = (parent / "cmdline").read_bytes().split(b"\0")
    if end or not args:
        raise ValueError("cannot identify the transaction")
    if ctypes.CDLL(None).prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0):
        raise OSError("cannot restrict child privileges")
    child = subprocess.run(
        ["/usr/bin/python3", "-ISB", "/usr/local/lib/rarch/rarch", "--pacman-hook", *args],
        env={"PATH": "/usr/bin", "LC_ALL": "C.UTF-8", "HOME": "/"}, cwd="/",
        user=USER, group=USER, extra_groups=(), umask=0o077, start_new_session=True,
        capture_output=True, timeout=600)
    if child.returncode not in (0, 1, 2) or not child.stdout or child.stderr:
        raise ValueError("the checker failed or is missing")
    tag, verify, messages = json.loads(child.stdout)
    if (tag != "rarch" or not isinstance(verify, list) or not isinstance(messages, list)
            or bool(messages) != bool(child.returncode)):
        raise ValueError("invalid checker response")
    for path, sha, record in verify:
        try:
            if unchanged(path, sha, record):
                continue
        except OSError:
            pass
        messages.append(f"rarch: incomplete. Cannot confirm the installed contents of /{path}. Check it as root.")
    if not messages:
        return 0
    report = "".join((line if line.isprintable() else ascii(line)) + "\n" for line in messages)
    # Pacman relays stdout asynchronously. Keep the list ahead of the question.
    decision = None if b"--noconfirm" in args else consent(report)
    if decision is None:
        print(report, end="")
    return 0 if decision else 1


if __name__ == "__main__":
    try:
        sys.exit(check())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"rarch: incomplete. {error}")
