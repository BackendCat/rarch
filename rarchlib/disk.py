"""Look at the files that a plan touches. Opens for reading only, and never waits for a pipe."""
from pathlib import Path
import errno
import hashlib
import os
import stat

from .plan import Observation


SIDES = (".pacnew", ".pacsave", ".pacsave.1")


def family(path):
    base = path
    while base.endswith(SIDES):
        base = base.removesuffix(".pacsave.1") if base.endswith(".pacsave.1") else base.rpartition(".")[0]
    return base


class Disk:
    def __init__(self, root: Path, *, read_all=False):
        self.read_all = read_all
        self.trusted_dates = False
        self.root = str(root).rstrip("/") + "/"
        self.old_md5 = set()
        self.leaving = None
        self.touches = None
        self.closed = set()    # Folders that only root can enter
        self.denied = set()
        self.unreadable = 0    # Includes files whose size and date still match
        self.guessed = set()   # Files that only root can read, changed since they were installed
        self.links = {}        # Links in place of a package's folder, which pacman takes away
        self.folder_edits = set()  # Other local entries at retiring directory names

    def status(self, path):
        """lstat, or None if nothing is there. Links in the folders above are followed, as pacman does."""
        try:
            return os.lstat(self.root + path)
        except (FileNotFoundError, NotADirectoryError):
            return None
        except PermissionError:
            self.closed.add(path.rpartition('/')[0])
            raise

    def unused_side(self, path, change):
        """A synthetic side name can exceed NAME_MAX even when the file fits."""
        if not path.endswith((".pacnew", ".pacsave")):
            return False
        if path in change.coming or path in change.leaving or path in change.coming_folders or path in change.leaving_folders:
            return False
        base = path.rpartition(".")[0]
        if change.holds(base) or change.backup(base):
            return False
        parent, _, name = path.rpartition("/")
        return 0 < os.pathconf(self.root + parent, "PC_NAME_MAX") < len(os.fsencode(name))

    def look(self, path, change) -> Observation | None:
        """None if it can't be told. The judge then answers Unobserved."""
        skip = change.skips(path)
        try:
            info = self.status(path)
        except PermissionError:
            return None
        except OSError as error:
            if error.errno != errno.ENAMETOOLONG or not self.unused_side(path, change):
                raise
            info = None
        if info is None:
            return Observation("-", "", skip)
        leaf = path in change.leaves
        if path in change.leaving_folders and not stat.S_ISDIR(info.st_mode):
            if not leaf and stat.S_ISLNK(info.st_mode) and not change.holds(path + "/"):
                self.links[path] = os.readlink(self.root + path)
                return Observation("D", None, skip)
            # Removal of the old directory entry can unlink a local file before
            # the new package even checks whether to make a .pacnew.
            self.folder_edits.add(path)
            return Observation("f", None, skip)
        if not leaf and stat.S_ISLNK(info.st_mode):
            if path not in change.coming_folders and os.path.isdir(self.root + path):
                return Observation("D", None, skip)
            return Observation("f", None, skip)
        if stat.S_ISDIR(info.st_mode):
            if not leaf:
                return Observation("D", None, skip)
            try:
                empty = self.vacated(path, change)
            except PermissionError:
                self.closed.add(path)
                return None
            return Observation("d" if empty else "D", None, skip)
        return Observation("f", self.content(path, info, change) if leaf else None, skip)

    def vacated(self, path, change):
        """Whether the plan takes everything out of this folder."""
        with os.scandir(self.root + path) as entries:
            for entry in entries:
                child = f"{path}/{entry.name}"
                folder = entry.is_dir(follow_symlinks=False)
                goes = self.leaving(child, folder) if self.leaving else child in (
                    change.leaving_folders if folder else change.leaving)
                if not goes or (folder and not self.vacated(child, change)):
                    return False
            return True

    def content(self, path, info, change):
        """A word that is equal for equal contents, or None."""
        # NoUpgrade can suppress removal but still let a directory replace the file.
        # The file table has no extraction step for an incoming directory.
        if change.held_file_to_folder(path):
            return None
        old, record = change.installed_default(path)
        shipped = word(old, record)
        if stat.S_ISLNK(info.st_mode):
            return self.link(path, change, (shipped, "md5 " + record if record else None))
        if not stat.S_ISREG(info.st_mode):
            return None
        untouched = old is not None and (info.st_size, info.st_mtime_ns) == (old.size, old.time * 1_000_000_000)
        if not self.read_all and untouched and record is None and not path.startswith("etc/"):
            self.trusted_dates = True
            return shipped
        try:
            sha256, md5 = self.digests(path, record is not None or bool(self.old_md5))
        except PermissionError:
            self.unreadable += 1
            self.denied.add(path)
            if untouched:
                return None if self.read_all else shipped
            self.guessed.add(path)
            return "unreadable " + path
        found = "sha256 " + sha256
        # An unrelated file with the same bytes may have only an old MD5.
        if md5 and found != shipped and (family(path), "md5 " + md5) in self.old_md5:
            found = "md5 " + md5
        if record is not None and (md5 == record) != (found == shipped):
            return None  # pacman's record and the package's own list contradict each other.
        return found

    def link(self, path, change, defaults):
        """pacman compares what a backup's link points to. Different bytes there make the link an edit like any
        other. Bytes equal to a default aren't in the rule."""
        link = os.readlink(self.root + path)
        name = "link " + link
        if change.backup(path):
            # Pacman compares the target at extraction time, after earlier writes.
            target_path = os.path.join(os.path.dirname(self.root + path), link)
            resolved = os.path.realpath(target_path)
            if not resolved.startswith(self.root) or resolved != os.path.abspath(target_path):
                return None
            relative = resolved[len(self.root):]
            touched = self.touches(relative) if self.touches else relative in change.paths
            if touched:
                return None
            try:
                target = os.stat(self.root + path)
            except (FileNotFoundError, NotADirectoryError):
                # A dangling link may disappear instead of going to .pacsave.
                owner = change.coming.get(path)
                return name if owner and owner == change.leaving.get(path) and path in change.new[owner].backup else None
            except PermissionError:
                return None
            if not stat.S_ISREG(target.st_mode):
                return None
            try:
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
