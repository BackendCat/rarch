"""Look at the files that a plan touches. Opens for reading only, and never waits for a pipe."""
from pathlib import Path
import hashlib
import os
import stat

from .plan import Observation


class Disk:
    def __init__(self, root: Path):
        self.root = str(root).rstrip("/") + "/"
        self.folders = {}
        self.old_md5 = set()
        self.closed = set()    # Folders that only root can enter
        self.guessed = set()   # Files that only root can read, changed since they were installed
        self.links = {}        # Links in place of a package's folder, which pacman takes away

    def status(self, path):
        """lstat, or None if nothing is there. Links in the folders above are followed, as pacman does."""
        folder, _, name = path.rpartition("/")
        if folder not in self.folders:
            try:
                with os.scandir(self.root + folder) as entries:
                    self.folders[folder] = {e.name: e for e in entries}
            except (FileNotFoundError, NotADirectoryError):
                self.folders[folder] = {}
            except PermissionError:
                self.folders[folder] = None
        names = self.folders[folder]
        try:
            if names is None:
                return os.lstat(self.root + path)
            return names[name].stat(follow_symlinks=False) if name in names else None
        except (FileNotFoundError, NotADirectoryError):
            return None
        except PermissionError:
            self.closed.add(folder)
            raise

    def look(self, path, change) -> Observation | None:
        """None if it can't be told. The judge then answers Unobserved."""
        skip = change.skips(path)
        try:
            info = self.status(path)
        except PermissionError:
            return None
        if info is None:
            return Observation("-", "", skip)
        leaf = path in change.leaves
        if not leaf and stat.S_ISLNK(info.st_mode) and os.path.isdir(self.root + path):
            # Measured with pacman 7.1: an upgrade or removal unlinks it, a new package is refused.
            if path in change.leaving_folders:
                self.links[path] = os.readlink(self.root + path)
            elif path in change.coming_folders:
                return Observation("f", None, skip)
            return Observation("D", None, skip)
        if stat.S_ISDIR(info.st_mode):
            if not leaf:
                return Observation("D", None, skip)
            return Observation("d" if self.vacated(path, change) else "D", None, skip)
        return Observation("f", self.content(path, info, change) if leaf else None, skip)

    def vacated(self, path, change):
        """Whether the plan takes everything out of this folder."""
        try:
            with os.scandir(self.root + path) as entries:
                return all(
                    self.vacated(f"{path}/{e.name}", change) and f"{path}/{e.name}" in change.leaving_folders
                    if e.is_dir(follow_symlinks=False) else f"{path}/{e.name}" in change.leaving
                    for e in entries)
        except PermissionError:
            return False

    def content(self, path, info, change):
        """A word that is equal for equal contents, or None."""
        old, record = change.installed_default(path)
        shipped = word(old, record)
        if stat.S_ISLNK(info.st_mode):
            return self.link(path, change, (shipped, "md5 " + record if record else None))
        if not stat.S_ISREG(info.st_mode):
            return None
        untouched = old is not None and (info.st_size, int(info.st_mtime)) == (old.size, old.time)
        if untouched and record is None and not path.startswith("etc/"):
            return shipped
        try:
            sha256, md5 = self.digests(path, record is not None or bool(self.old_md5))
        except PermissionError:
            if untouched:
                return shipped
            self.guessed.add(path)
            return "unreadable " + path
        found = "sha256 " + sha256
        if md5 and "md5 " + md5 in self.old_md5:
            found = "md5 " + md5
        if record is not None and (md5 == record) != (found == shipped):
            return None  # pacman's record and the package's own list contradict each other.
        return found

    def link(self, path, change, defaults):
        """pacman compares what a backup's link points to. Different bytes there make the link an edit like any
        other. Bytes equal to a default aren't in the rule."""
        name = "link " + os.readlink(self.root + path)
        if change.backup(path):
            try:
                if not os.path.isfile(self.root + path):
                    return None if os.path.exists(self.root + path) else name
                sha256, md5 = self.digests(path, True, follow=True)
            except PermissionError:
                return None
            if {"sha256 " + sha256, "md5 " + md5}.intersection((*defaults, word(change.incoming_default(path)))):
                return None
        return name

    def digests(self, path, both, follow=False):
        descriptor = os.open(self.root + path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC | (0 if follow else os.O_NOFOLLOW))
        sums = [hashlib.sha256()] + ([hashlib.md5(usedforsecurity=False)] if both else [])
        with os.fdopen(descriptor, "rb", buffering=0) as stream:
            while piece := stream.read(1 << 20):
                for each in sums:
                    each.update(piece)
        return sums[0].hexdigest(), sums[1].hexdigest() if both else None


def word(default, record=None):
    """The same word for a file as its package ships it. Older packages have an MD5 only."""
    if default is not None and default.link is not None:
        return "link " + default.link
    if default is not None and default.sha256:
        return "sha256 " + default.sha256
    md5 = (default.md5 if default is not None else None) or record
    return "md5 " + md5 if md5 else None
