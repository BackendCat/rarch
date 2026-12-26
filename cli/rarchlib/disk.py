"""Read only requested names through directory descriptors under the root."""
import hashlib
import os
from pathlib import Path
import stat

from .plan import Observation, Projection, validate

DIRECTORY = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
LEAF = os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK


def observe(root: Path, plan: Projection, skip=lambda path: False):
    disk, errors = {}, []
    base = os.open(root, DIRECTORY)
    try:
        for path, marks in plan.rows.items():
            scope = (path.startswith("etc/") or path.endswith((".pacnew", ".pacsave"))
                     or any(m.backup for m in marks))
            try:
                kind, digest = inspect(base, path, plan.rows, scope)
                disk[path] = Observation(kind, digest, scope, skip(path))
            except (OSError, ValueError, RecursionError) as error:
                errors.append(f"cannot observe {path!r} - {error}")
    finally:
        os.close(base)
    return disk, errors


def inspect(base, path, rows, scope):
    validate(path)
    *parents, leaf = path.split("/")
    folder = os.dup(base)
    try:
        for part in parents:
            try:
                child = os.open(part, DIRECTORY, dir_fd=folder)
            except FileNotFoundError:
                return "-", ""
            except NotADirectoryError:
                mode = os.stat(part, dir_fd=folder, follow_symlinks=False).st_mode
                return ("/", None) if stat.S_ISLNK(mode) else ("-", "")
            os.close(folder)
            folder = child

        try:
            info = os.stat(leaf, dir_fd=folder, follow_symlinks=False)
        except FileNotFoundError:
            return "-", ""
        claims = {m.role for m in rows[path]}
        if stat.S_ISLNK(info.st_mode) and "A" in claims:
            return "/", None
        if stat.S_ISREG(info.st_mode):
            if not scope or info.st_nlink != 1:
                return "f", None
            return "f", contents(folder, leaf, info)
        if not stat.S_ISDIR(info.st_mode):
            return "f", None
        if not claims.intersection("ar"):
            return "D", None

        child = os.open(leaf, DIRECTORY, dir_fd=folder)
        try:
            return ("d" if vacated(child, path, rows) else "D"), None
        finally:
            os.close(child)
    finally:
        os.close(folder)


def contents(folder, leaf, info):
    descriptor = os.open(leaf, LEAF, dir_fd=folder)
    with os.fdopen(descriptor, "rb") as stream:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or not os.path.samestat(info, before):
            raise ValueError("file changed before reading")
        digest = hashlib.file_digest(stream, "md5").hexdigest()
        if os.fstat(descriptor).st_ctime_ns != before.st_ctime_ns:
            raise ValueError("file changed during reading")
        return digest


def vacated(folder, path, rows):
    with os.scandir(folder) as entries:
        for entry in entries:
            name = path + "/" + entry.name
            claims = {mark.role for mark in rows.get(name, ())}
            if not entry.is_dir(follow_symlinks=False):
                if "r" not in claims:
                    return False
                continue
            if "R" not in claims:
                return False
            child = os.open(entry.name, DIRECTORY, dir_fd=folder)
            try:
                if not vacated(child, name, rows):
                    return False
            finally:
                os.close(child)
    return True
