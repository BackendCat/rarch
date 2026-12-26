"""Bounded tar listing. Never extract members or follow archive links."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import tarfile

from .plan import validate

MAX_INPUT = 2 << 30
MAX_OUTPUT = 8 << 30
MAX_MEMBERS = 1_000_000
MAX_METADATA = 4 << 20
BLOCK = 512
ZERO = bytes(BLOCK)


@contextmanager
def regular(path: Path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        before = os.fstat(descriptor)
        if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_INPUT:
            raise ValueError(f"{path} is not a bounded regular file")
        yield stream
        after = os.fstat(descriptor)
        if (before.st_size, before.st_ctime_ns) != (after.st_size, after.st_ctime_ns):
            raise ValueError(f"{path} changed during reading")


@contextmanager
def decompress(stream):
    magic = os.pread(stream.fileno(), 6, 0)
    if magic.startswith(b"\x28\xb5\x2f\xfd"):
        command = ["zstd", "-dc", "-M128MB"]
    elif magic.startswith(b"\x1f\x8b"):
        command = ["gzip", "-dc"]
    elif magic == b"\xfd7zXZ\x00":
        command = ["xz", "-dc", "--memlimit=128MiB"]
    else:
        yield stream
        return

    with subprocess.Popen(command, stdin=stream, stdout=subprocess.PIPE) as process:
        try:
            yield process.stdout
            if process.wait(timeout=10):
                raise ValueError(f"{command[0]} rejected the archive")
        finally:
            if process.poll() is None:
                process.kill()


def listing(path: Path, database=False, hashes=None):
    with regular(path) as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        stream.seek(0)
        with decompress(stream) as source:
            files, metadata = members(source, database, hashes)
        return files, metadata, digest, os.fstat(stream.fileno()).st_size


def members(source, database, hashes):
    files = {}
    metadata = {}
    total = 0
    metadata_size = 0
    while True:
        header = source.read(BLOCK)
        total += BLOCK
        if header == ZERO:
            if source.read(BLOCK) != ZERO:
                raise ValueError("missing second tar end marker")
            total += BLOCK
            while tail := source.read(65536):
                total += len(tail)
                if total > MAX_OUTPUT or any(tail) or len(tail) % BLOCK:
                    raise ValueError("extra or excessive bytes after tar end")
            return tuple(path + "/" if folder else path for path, folder in files.items()), metadata
        if len(header) != BLOCK:
            raise ValueError("truncated tar header")
        if header[257:263] not in (b"ustar\0", b"ustar "):
            raise ValueError("unsupported tar format")
        for field in (header[:100], header[157:257], header[345:500]):
            if any(field.partition(b"\0")[2]):
                raise ValueError("hidden bytes in tar name or link")
        member = tarfile.TarInfo.frombuf(header, "utf-8", "strict")
        if member.type not in (b"0", b"\0", b"5", b"2"):
            raise ValueError(f"unsupported tar type {member.type!r} at {member.name!r}")
        if member.size < 0 or (not member.isfile() and member.size):
            raise ValueError(f"invalid size at {member.name!r}")
        if member.mode & 0o6000:
            raise ValueError(f"privilege bits at {member.name!r}")

        raw_name = header[:100].partition(b"\0")[0]
        if raw_name.endswith(b"//") or (not member.isdir() and raw_name.endswith(b"/")):
            raise ValueError(f"ambiguous trailing slash on {member.name!r}")
        name = member.name
        validate(name)
        if len(files) >= MAX_MEMBERS:
            raise ValueError(f"more than {MAX_MEMBERS} tar members including metadata")
        if name in files:
            raise ValueError(f"duplicate member {name!r}")
        if member.issym():
            validate_link(name, member.linkname)
        files[name] = member.isdir()

        keep = name == ".PKGINFO" or (database and member.isfile())
        if keep:
            metadata_size += member.size
            if member.size > MAX_METADATA or metadata_size > 256 << 20:
                raise ValueError(f"oversize metadata at {name!r}")
        if database and not (member.isdir() or member.isfile()):
            raise ValueError(f"unexpected database link {name!r}")
        if not database and name.startswith(".") and "/" not in name:
            if name not in (".PKGINFO", ".BUILDINFO", ".MTREE") or not member.isfile():
                raise ValueError(f"unsupported package member {name!r}")
        padding = -member.size % BLOCK
        total += member.size + padding
        if total > MAX_OUTPUT:
            raise ValueError("tar output limit exceeded")
        if keep:
            metadata[name] = read_exact(source, member.size)
        else:
            digest = hashlib.md5() if hashes is not None and member.isfile() else None
            remaining = member.size
            while remaining:
                chunk = read_exact(source, min(remaining, 65536))
                if digest is not None:
                    digest.update(chunk)
                remaining -= len(chunk)
            if digest is not None:
                hashes[name] = digest.hexdigest()
        if any(read_exact(source, padding)):
            raise ValueError(f"nonzero tar padding at {name!r}")


def read_exact(source, size):
    chunk = source.read(size)
    if len(chunk) != size:
        raise ValueError("truncated tar content")
    return chunk


def validate_link(name, target):
    if not target or target.startswith("/") or not target.isprintable():
        raise ValueError(f"unsafe link {name!r} to {target!r}")
    depth = name.count("/")
    for part in target.split("/"):
        if part == "..":
            depth -= 1
        elif part not in ("", "."):
            depth += 1
        if depth < 0:
            raise ValueError(f"link leads outside root at {name!r}")
