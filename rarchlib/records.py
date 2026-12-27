"""What pacman wrote down: the installed packages, and the lists inside a package."""
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
import re
import zlib

from .progress import quiet

LIMIT = 256 << 20
MAX_PATH = 4095
MAX_PARTS = 64
MAX_ENTRIES = 500_000
MAX_WORK = 256 << 20
NAME = re.compile(r"[a-zA-Z0-9@_+][a-zA-Z0-9@._+-]*")


def identity(name, version):
    """ALPM package name and full version: [epoch:]pkgver-pkgrel."""
    if not NAME.fullmatch(name):
        raise ValueError("invalid package name")
    # Upstream versions can include punctuation such as @, ! and ~.
    if (not version.isascii() or not version.isprintable() or " " in version
            or not re.fullmatch(r"(?:[0-9]+:)?[^:/<>=-]+-[0-9]+(?:\.[0-9]+)?", version)):
        raise ValueError("invalid package version")


@dataclass(frozen=True, slots=True)
class Default:
    """One line of an .MTREE: the file as the package ships it."""
    folder: bool = False
    link: str | None = None
    sha256: str | None = None
    md5: str | None = None
    size: int = -1
    time: int = -1


@dataclass
class Package:
    name: str
    version: str
    files: tuple[str, ...]
    backup: dict[str, str | None] = field(default_factory=dict)
    defaults: dict[str, Default] = field(default_factory=dict)
    script: bool = False


def check(path):
    """A path relative to the root, without tricks, that fits on one line."""
    if len(path) > MAX_PATH or len(path.encode()) > MAX_PATH:
        raise ValueError(f"a package path exceeds {MAX_PATH} bytes")
    if path.count("/") >= MAX_PARTS:
        raise ValueError(f"a package path exceeds {MAX_PARTS} components")
    # Nonbreaking space stays within one name. Escape it when displaying the path.
    if any(part in ("", ".", "..") for part in path.split("/")) or not path.replace("\u00a0", " ").isprintable():
        raise ValueError(f"unusual path {path!r}")
    return path


def claim_work(path):
    # Each component can make a separate claim with a copy of the prefix.
    return (len(path.encode()) + 64) * (path.count("/") + 1)


class PathBudget:
    def __init__(self):
        self.count = self.work = 0

    def take(self, path):
        self.count += 1
        if self.count > MAX_ENTRIES:
            raise ValueError(f"a package list exceeds {MAX_ENTRIES} entries")
        self.work += claim_work(check(path))
        if self.work > MAX_WORK:
            raise ValueError("a package list exceeds the 256 MiB limit for path expansion")
        return path


def sections(path):
    fields = {}
    for block in path.read_text(encoding="utf-8").split("\n\n"):
        header, *values = block.strip("\n").split("\n")
        if header:
            if not re.fullmatch("%[A-Z0-9_]+%", header) or header in fields:
                raise ValueError(f"{path} is damaged at {header[:60]!r}")
            fields[header] = values
    return fields


def payload(path):
    """Package metadata only occupies hidden names at the archive root."""
    return "/" in path or not path.startswith(".")


def local(db: Path, progress=quiet, keep=lambda p: p) -> list[Package]:
    """The installed packages. An unknown section is skipped, a missing one is an error."""
    folder = db / "local"
    if (folder / "ALPM_DB_VERSION").read_text().strip() != "9":
        raise ValueError(f"{folder} has a version other than 9")
    packages = {}
    for entry in progress.items("Reading installed lists", sorted(folder.iterdir())):
        if entry.name == "ALPM_DB_VERSION":
            continue
        about, lists = sections(entry / "desc"), sections(entry / "files")
        try:
            (name,), (version,) = about["%NAME%"], about["%VERSION%"]
        except (KeyError, ValueError):
            raise ValueError(f"{entry / 'desc'} has no name or version") from None
        identity(name, version)
        if entry.name != f"{name}-{version}" or name in packages:
            raise ValueError(f"{entry} doesn't fit its own name")
        files = tuple(lists.get("%FILES%", ()))
        budget = PathBudget()
        for path in files:
            budget.take(path.removesuffix("/"))
        backup = {}
        for line in lists.get("%BACKUP%", ()):
            path, _, digest = line.partition("\t")
            backup[path] = digest if re.fullmatch("[0-9a-f]{32}", digest) else None
        package = Package(name, version, files, backup)
        # pacman writes a zero-byte list even for a legitimate empty package.
        if not files and (backup or any(map(payload, installed_defaults(db, package)))):
            raise ValueError(f"{entry / 'files'} is empty but the package listed files")
        packages[name] = keep(package)
    return list(packages.values())


def installed_defaults(db: Path, package: Package) -> dict[str, Default]:
    path = db / "local" / f"{package.name}-{package.version}" / "mtree"
    return mtree(path.read_bytes()) if path.exists() else {}


def mtree(raw: bytes) -> dict[str, Default]:
    return tree_and_tail(raw)[0]


def tree_and_tail(raw: bytes):
    """The gzip stream ends at the checksum. Keep any following archive member separate."""
    engine = zlib.decompressobj(wbits=31)
    text = engine.decompress(raw, LIMIT)
    if not engine.eof:
        raise ValueError("the .MTREE is cut short or too large")

    common, found = {}, {}
    budget = PathBudget()
    for raw_line in BytesIO(text):
        line = raw_line.decode("utf-8").removesuffix("\n")
        name, *rest = re.split(r"[ \t]+", line.strip(" \t"))
        if name == "/set":
            common.update(word.partition("=")[::2] for word in rest)
        elif name == "/unset":
            for key in rest:
                if key == "all":
                    common.clear()
                else:
                    common.pop(key, None)
        elif name.startswith("./"):
            # Even an octal escape takes at most four characters per byte.
            if len(name) - 2 > 4 * MAX_PATH:
                raise ValueError(f"a package path exceeds {MAX_PATH} bytes")
            path = budget.take(plain(name[2:]))
            words = common | dict(word.partition("=")[::2] for word in rest)
            kind = words.get("type")
            if path in found:
                raise ValueError(f"the .MTREE names {path!r} twice")
            link = None
            if kind == "link":
                link = plain(words.get("link", ""))
                if not link:
                    raise ValueError(f"the .MTREE link {path!r} has no target")
                if "\0" in link:
                    raise ValueError(f"the .MTREE link {path!r} has an invalid target")
            found[path] = Default(
                folder=kind == "dir",
                link=link,
                sha256=words.get("sha256digest"),
                md5=words.get("md5digest"),
                size=int(words.get("size", -1)),
                time=int(words.get("time", "-1").partition(".")[0]),
            )
        elif name and not name.startswith("#"):
            raise ValueError(f"unknown line {line[:60]!r} in an .MTREE")
    return found, engine.unused_data


def plain(word):
    """bsdtar writes a space, a backslash and each byte outside ASCII as \\ooo."""
    if "\\" not in word:
        return word
    return re.sub(rb"\\([0-3][0-7]{2})", lambda m: bytes([int(m[1], 8)]), word.encode()).decode("utf-8")
