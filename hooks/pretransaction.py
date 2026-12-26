"""Pacman's root entry point. No package or rarch imports here."""
import ctypes
import hashlib
import json
import os
import re
import stat
from pathlib import Path
import subprocess
import sys
import termios

USER = 65534
PR_SET_NO_NEW_PRIVS = 38


def consent(report):
    # stdin belongs to NeedsTargets. No permission file, variable or second transaction.
    try:
        trusted_directory(Path("/dev"))
        info = os.lstat("/dev/tty")
        if not stat.S_ISCHR(info.st_mode) or info.st_rdev != os.makedev(5, 0):
            return None
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOFOLLOW | os.O_NOCTTY)
        with os.fdopen(fd, "r+b", buffering=0) as tty:
            if not os.path.samestat(info, os.fstat(fd)) or os.tcgetpgrp(fd) != os.getpgrp():
                return None
            data = report.encode()
            if tty.write(data) != len(data):
                return None
            termios.tcflush(tty, termios.TCIFLUSH)
            question = b"rarch: Press Enter to stop. Type yes to accept the risk this time [no] "
            if tty.write(question) != len(question):
                return None
            return tty.readline(5) == b"yes\n"
    except (OSError, termios.error):
        return None


def trusted(info):
    return info.st_uid == 0 and not info.st_mode & 0o022


def trusted_directory(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or not trusted(info):
        raise ValueError(f"cannot trust {path}")


def unchanged(path, sha, record):
    # Pin each parent before taking another step. A worker supplies only
    # a relative name and the expected digests. It never receives a reply.
    parts = path.split("/")
    if len(parts) < 2 or parts[0] not in ("etc", "usr") or any(p in ("", ".", "..") for p in parts):
        return False
    flags = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open("/", flags)
    try:
        for part in parts[:-1]:
            if not trusted(os.fstat(parent)):
                return False
            child = os.open(part, flags, dir_fd=parent)
            os.close(parent)
            parent = child
        if not trusted(os.fstat(parent)):
            return False
        info = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
        if not trusted(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            return False
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    finally:
        os.close(parent)
    with os.fdopen(fd, "rb") as stream:
        if not os.path.samestat(info, os.fstat(fd)):
            return False
        if hashlib.file_digest(stream, "sha256").hexdigest() != sha:
            return False
        if record:
            stream.seek(0)
            if hashlib.file_digest(stream, "md5").hexdigest() != record:
                return False
        return info.st_ctime_ns == os.fstat(fd).st_ctime_ns


def check():
    parent = Path("/proc") / str(os.getppid())
    for directory in (Path("/"), parent.parent, parent):
        trusted_directory(directory)
    # Avoid following either a caller's executable or a link in a chroot.
    if os.readlink(parent / "exe") != "/usr/bin/pacman":
        raise ValueError("the caller is not pacman")
    fd = os.open(parent / "cmdline", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not trusted(info):
            raise ValueError("cannot trust the caller's arguments")
        _, *args, end = stream.read().split(b"\0")
    if end or not args:
        raise ValueError("cannot identify the transaction")
    if ctypes.CDLL(None).prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0):
        raise OSError("cannot restrict child privileges")
    child = subprocess.run(
        ["/usr/bin/python3", "-ISB", "/usr/local/lib/rarch/rarch", "--pacman-hook", *args],
        env={"PATH": "/usr/bin", "LC_ALL": "C.UTF-8", "HOME": "/"}, cwd="/",
        user=USER, group=USER, extra_groups=(), umask=0o077, start_new_session=True,
        capture_output=True, timeout=600)
    if child.returncode not in (0, 1, 2, 3) or not child.stdout or child.stderr:
        raise ValueError("the checker failed or is missing")
    tag, verify, messages = json.loads(child.stdout)
    if (tag != "rarch" or not isinstance(verify, list) or not isinstance(messages, list)
            or not all(isinstance(m, str) and m.strip() for m in messages)
            or bool(messages) != bool(child.returncode)):
        raise ValueError("invalid checker response")
    for item in verify:
        if (not isinstance(item, list) or len(item) != 3 or not isinstance(item[0], str)
                or not isinstance(item[1], str) or not re.fullmatch("[0-9a-f]{64}", item[1])
                or (item[2] is not None and not re.fullmatch("[0-9a-f]{32}", item[2]))):
            raise ValueError("invalid private file check")
        path, sha, record = item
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
    unattended = any(b"--noconfirm".startswith(arg) and arg.startswith(b"--n") for arg in args)
    decision = None if unattended or child.returncode == 3 else consent(report)
    if decision is None:
        print(report, end="")
        if child.returncode != 3:
            print("rarch: No approval received. Review this upgrade in a terminal.")
    return 0 if decision else 1


if __name__ == "__main__":
    try:
        sys.exit(check())
    except (OSError, TypeError, ValueError, subprocess.SubprocessError) as error:
        reason = str(error)
        sys.exit(f"rarch: incomplete. {reason if reason.isprintable() else ascii(reason)}")
