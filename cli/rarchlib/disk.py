"""Read only affected names through directory descriptors under the root."""
import hashlib
import os
from pathlib import Path
import stat

from .plan import Change, affected, validate

DIRECTORY = os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY
LEAF = os.O_NOFOLLOW | os.O_RDONLY | os.O_NONBLOCK


def observe(root: Path, change: Change, rows: dict[str, str]) -> dict[str, str]:
    backups = {}
    for package in change.installed:
        for name, digest in package.backup.items():
            backups.setdefault(name, set()).add(digest)

    disk = {}
    base = os.open(root, DIRECTORY)
    try:
        for path, claims in rows.items():
            if affected(claims):
                disk[path] = inspect(base, path, rows, backups.get(path))
    finally:
        os.close(base)
    return disk


def inspect(base, path, rows, backups):
    validate(path)
    *parents, leaf = path.split("/")
    folder = os.dup(base)
    try:
        for part in parents:
            try:
                child = os.open(part, DIRECTORY, dir_fd=folder)
            except FileNotFoundError:
                return "-"
            except NotADirectoryError:
                mode = os.stat(part, dir_fd=folder, follow_symlinks=False).st_mode
                # A regular file blocks the prefix itself. No child is present.
                return "/" if stat.S_ISLNK(mode) else "-"
            os.close(folder)
            folder = child

        try:
            mode = os.stat(leaf, dir_fd=folder, follow_symlinks=False).st_mode
        except FileNotFoundError:
            return "-"
        if backups:
            if not stat.S_ISREG(mode) or "(null)" in backups or len(backups) != 1:
                return "!"
            descriptor = os.open(leaf, LEAF, dir_fd=folder)
            with os.fdopen(descriptor, "rb") as stream:
                if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                    raise ValueError(f"file type changed at {path}")
                digest = hashlib.file_digest(stream, "md5").hexdigest()
                if digest not in backups:
                    return "!"
        if stat.S_ISLNK(mode) and "A" in rows[path]:
            return "/"
        if not stat.S_ISDIR(mode):
            return "f"

        claims = rows[path]
        if "a" not in claims and "r" not in claims:
            return "D"
        child = os.open(leaf, DIRECTORY, dir_fd=folder)
        try:
            return "d" if vacated(child, path, rows) else "D"
        finally:
            os.close(child)
    finally:
        os.close(folder)


def vacated(folder, path, rows):
    # A type change must account for every child, including unlisted ones.
    with os.scandir(folder) as entries:
        for entry in entries:
            name = path + "/" + entry.name
            claims = rows.get(name, "")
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
