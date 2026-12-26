"""Read the fields that identify package bytes, ownership and backups."""
from dataclasses import dataclass
from pathlib import Path
import gzip
import re

from .archive import listing, regular
from .plan import Package, validate

COMMON = set("""NAME VERSION BASE DESC URL ARCH BUILDDATE PACKAGER LICENSE GROUPS DEPENDS
OPTDEPENDS PROVIDES CONFLICTS REPLACES XDATA""".split())
LOCAL = COMMON | {"INSTALLDATE", "REASON", "SIZE", "VALIDATION", "SHA256SUM"}
SYNC = COMMON | set("FILENAME CSIZE ISIZE MD5SUM SHA256SUM PGPSIG MAKEDEPENDS CHECKDEPENDS".split())
MULTIPLE = set("""LICENSE GROUPS DEPENDS OPTDEPENDS PROVIDES CONFLICTS REPLACES XDATA
VALIDATION MAKEDEPENDS CHECKDEPENDS FILES BACKUP""".split())
INFO = set("""pkgname pkgbase pkgver pkgdesc url builddate packager size arch license group
replaces conflict provides backup depend optdepend makedepend checkdepend xdata""".split())
SINGLE = set("pkgname pkgbase pkgver pkgdesc url builddate packager size arch".split())
NAME = re.compile(r"[a-zA-Z0-9@_+][a-zA-Z0-9@_.+-]*")
VERSION = re.compile(r"(?:[0-9]+:)?[^\s:/<>=-]+-[0-9]+(?:\.[0-9]+)?")
SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class Record:
    name: str
    version: str
    filename: str
    size: int
    digest: str
    arch: str
    replaces: tuple[str, ...]


def local(db: Path) -> tuple[Package, ...]:
    folder = db / "local"
    if folder.is_symlink() or read(folder / "ALPM_DB_VERSION") != b"9\n":
        raise ValueError("expected local database version 9")
    packages = {}
    for entry in sorted(folder.iterdir()):
        if entry.name == "ALPM_DB_VERSION":
            continue
        if entry.is_symlink() or not entry.is_dir():
            raise ValueError(f"unexpected local database entry {entry.name!r}")
        for child in entry.iterdir():
            if child.name not in ("desc", "files", "mtree", "install", "changelog") or child.is_symlink() or not child.is_file():
                raise ValueError(f"unsupported database member {child.name!r}")
        fields = sections(read(entry / "desc"), LOCAL)
        name, version = identity(fields, entry.name)
        if name in packages:
            raise ValueError(f"duplicate installed package {name}")
        entries = sections(read(entry / "files"), {"FILES", "BACKUP"})
        files = tuple(entries.get("FILES", ()))
        unique = set()
        for path in files:
            key = path.removesuffix("/")
            validate(key)
            if key in unique:
                raise ValueError(f"duplicate path {key!r} in {name}")
            unique.add(key)
        backup = {}
        for line in entries.get("BACKUP", ()):
            path, _, digest = line.partition("\t")
            validate(path)
            if not re.fullmatch(r"[0-9a-f]{32}|\(null\)", digest):
                raise ValueError(f"invalid backup digest at {path!r} in {name}")
            if path in backup:
                if "(null)" not in (backup[path], digest) or digest == backup[path]:
                    raise ValueError(f"duplicate backup entry {path!r} in {name}")
                # Conflicting evidence never authorizes a write.
                digest = "(null)"
            if path not in files and digest != "(null)":
                raise ValueError(f"invalid backup entry {path!r} in {name}")
            backup[path] = digest
        packages[name] = Package(name, version, files, backup, fields.get("SHA256SUM", [None])[0])
    return tuple(packages.values())


def defaults(db: Path, package: Package) -> dict[str, str]:
    """Use recorded mtree digests only for ordinary files of retiring owners."""
    path = db / "local" / f"{package.name}-{package.version}" / "mtree"
    if not path.exists():
        return {}
    with regular(path) as stream:
        with gzip.GzipFile(fileobj=stream) as compressed:
            raw = compressed.read((64 << 20) + 1)
    if len(raw) > 64 << 20:
        raise ValueError(f"oversize mtree for {package.name}")

    hashes = {}
    for line in decode(raw).split("\n"):
        if not line.startswith("./"):
            continue
        name, *attributes = line[2:].split()
        digests = [value[10:] for value in attributes if value.startswith("md5digest=")]
        if not digests:
            continue
        if len(digests) != 1 or not re.fullmatch("[0-9a-f]{32}", digests[0]):
            raise ValueError(f"bad mtree digest for {name!r}")
        if re.search(r"\\(?![0-3][0-7]{2})", name):
            continue
        decoded = re.sub(rb"\\([0-3][0-7]{2})", lambda m: bytes([int(m[1], 8)]), name.encode())
        key = decode(decoded)
        validate(key)
        if key in hashes:
            raise ValueError(f"duplicate mtree path {key!r}")
        hashes[key] = digests[0]
    return hashes


def sync(path: Path) -> dict[str, Record]:
    files, metadata, _, _ = listing(path, database=True)
    records = {}
    directories = set()
    for member in files:
        directory, slash, tail = member.partition("/")
        if not slash or tail not in ("", "desc"):
            raise ValueError(f"unexpected sync member {member!r}")
        if not tail:
            directories.add(directory)
            continue
        fields = sections(metadata[member], SYNC)
        name, version = identity(fields, directory)
        filename = one(fields, "FILENAME")
        validate(filename)
        if "/" in filename or name in records:
            raise ValueError(f"unsafe filename or duplicate record for {name}")
        records[name] = Record(name, version, filename, int(one(fields, "CSIZE")),
                               one(fields, "SHA256SUM"), one(fields, "ARCH"),
                               tuple(fields.get("REPLACES", ())))
    for directory in directories:
        if directory + "/desc" not in metadata:
            raise ValueError(f"missing desc in {directory!r}")
    return records


def package(path: Path, expected: Record | None = None) -> Package:
    hashes = {}
    members, metadata, digest, size = listing(path, hashes=hashes)
    if ".PKGINFO" not in metadata:
        raise ValueError(f"{path} has no .PKGINFO")
    info = {}
    for line in decode(metadata[".PKGINFO"]).split("\n"):
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition(" = ")
        if key not in INFO or not sep or not value or (key in SINGLE and key in info):
            raise ValueError(f"unknown, malformed or repeated .PKGINFO field {key!r}")
        if key == "xdata" and not value.startswith("pkgtype="):
            raise ValueError(f"unknown .PKGINFO xdata {value!r}")
        info.setdefault(key, []).append(value)
    name, version = one(info, "pkgname"), one(info, "pkgver")
    validate_identity(name, version)
    arch = one(info, "arch")
    if expected and (name, version, arch, size, digest) != (
            expected.name, expected.version, expected.arch, expected.size, expected.digest):
        raise ValueError(f"archive differs from sync record for {expected.name}")
    files = tuple(item for item in members if item not in (".PKGINFO", ".MTREE", ".BUILDINFO"))
    if len(set(info.get("backup", ()))) != len(info.get("backup", ())):
        raise ValueError(f"duplicate backup in {name}")
    for backup in info.get("backup", ()):
        validate(backup)
        if backup not in files or backup not in hashes:
            raise ValueError(f"missing backup file {backup!r}")
    replaces = tuple(info.get("replaces", ()))
    if expected and sorted(replaces) != sorted(expected.replaces):
        raise ValueError(f"replacement list differs from sync record for {name}")
    backup = {name: hashes[name] for name in info.get("backup", ())}
    return Package(name, version, files, backup, digest, replaces, hashes)


def sections(raw, allowed):
    if not raw:
        return {}
    text = decode(raw).replace("\n\n%URL%\n\n\n", "\n\n%URL%\n\n")
    if not text.endswith("\n\n"):
        raise ValueError("unterminated database section")
    fields = {}
    for block in text[:-2].split("\n\n"):
        header, *values = block.split("\n")
        key = header[1:-1]
        if header != f"%{key}%" or key not in allowed or key in fields:
            raise ValueError(f"unknown or repeated section {header!r}")
        if key == "URL" and not values:
            values = [None]
        if not values or (len(values) != 1 and key not in MULTIPLE):
            raise ValueError(f"invalid value count in {header}")
        if any(value == "" or (value and re.fullmatch("%[A-Z0-9_]+%", value)) for value in values):
            raise ValueError(f"empty value or missing separator in {header}")
        if key in ("CSIZE", "ISIZE", "SIZE", "BUILDDATE", "INSTALLDATE", "REASON"):
            if not re.fullmatch("[0-9]+", values[0]):
                raise ValueError(f"invalid number in {header}")
        if key == "SHA256SUM" and not SHA256.fullmatch(values[0]):
            raise ValueError("invalid SHA256SUM")
        if key == "XDATA":
            for value in values:
                if not value.startswith("pkgtype="):
                    raise ValueError(f"unknown XDATA {value!r}")
        fields[key] = values
    return fields


def identity(fields, directory):
    name, version = one(fields, "NAME"), one(fields, "VERSION")
    validate_identity(name, version)
    if directory != f"{name}-{version}":
        raise ValueError(f"mismatched directory for {name}")
    return name, version


def validate_identity(name, version):
    if (not NAME.fullmatch(name) or not VERSION.fullmatch(version)
            or not version.isascii() or not version.isprintable() or len(version) > 1024):
        raise ValueError(f"invalid package identity {name!r} {version!r}")


def one(fields, key):
    if key not in fields:
        raise ValueError(f"missing {key}")
    return fields[key][0]


def decode(raw):
    if b"\0" in raw or b"\r" in raw:
        raise ValueError("embedded NUL or CR in metadata")
    return raw.decode("utf-8")


def read(path):
    with regular(path) as stream:
        raw = stream.read((64 << 20) + 1)
        if len(raw) > 64 << 20:
            raise ValueError(f"metadata too large at {path}")
        return raw
