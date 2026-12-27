"""The lists at the start of a package, without fetching the rest of it.

makepkg puts .BUILDINFO, .INSTALL, .MTREE and .PKGINFO before all other files. The .MTREE has the
SHA-256 of each file, so the first 64 KiB of an archive are mostly enough to know what it installs.
"""
from pathlib import Path
from subprocess import DEVNULL, PIPE, Popen
from urllib.parse import quote
import hashlib
import shutil
import zlib

from . import records
from .children import run
from .progress import quiet

# A smaller first range cost 56 more requests for the 64 archives in tests/packages.txt.
STEPS = (64 << 10, 128 << 10, 256 << 10, 1 << 20, 4 << 20, 8 << 20, 16 << 20, 64 << 20)
BSDTAR = shutil.which("bsdtar") or "bsdtar"
SERVERS = 3
SILENT = {5, 6, 7, 28, 35, 52, 56}  # curl: no such host, no connection, no answer in time
NEXT = "~next"  # No package name has a ~
ERRORS = (ValueError, OSError, zlib.error)
CUT = "its lists are longer than expected"


class Short(Exception):
    """The lists go on behind the end of what was read."""


def member(archive: Path, name: str, *more: str) -> bytes:
    command = [BSDTAR, "-xOqf", archive, name, *more]
    with Popen(command, stdin=DEVNULL, stdout=PIPE, stderr=DEVNULL) as process:
        try:
            raw = process.stdout.read(records.LIMIT + 1)
        except BaseException:
            process.kill()
            raise
        if len(raw) > records.LIMIT:
            process.kill()
            raise ValueError(f"the {name} is too large")
    if process.returncode or not raw:
        raise Short(name)
    return raw


def package(archive: Path) -> tuple[records.Package, str]:
    """The package and its architecture."""
    # bsdtar writes the two members in archive order. Use the gzip boundary only
    # when the tree gives the digest of the bytes after it. Older packages may lack SHA-256.
    try:
        raw = member(archive, ".MTREE", ".PKGINFO")
    except ValueError:  # Together they may exceed the limit for one member.
        raw = b""
    if raw.startswith(b"\x1f\x8b"):
        defaults, info = records.tree_and_tail(raw)
    else:
        defaults, info = records.mtree(member(archive, ".MTREE")), b""
    digest = defaults.get(".PKGINFO", records.Default()).sha256
    if not digest or not info or hashlib.sha256(info).hexdigest() != digest:
        info = member(archive, ".PKGINFO")
        if digest is not None and hashlib.sha256(info).hexdigest() != digest:
            raise ValueError("the .PKGINFO isn't the one that the .MTREE names")

    fields = {}
    for line in info.decode("utf-8").split("\n"):
        key, separator, value = line.partition(" = ")
        if separator and not key.startswith("#"):
            fields.setdefault(key, []).append(value)
    try:
        (name,), (version,), (arch,) = fields["pkgname"], fields["pkgver"], fields["arch"]
    except (KeyError, ValueError):
        raise ValueError("the .PKGINFO has no name, version or architecture") from None
    records.identity(name, version)
    script = ".INSTALL" in defaults
    defaults = {path: d for path, d in defaults.items() if records.payload(path)}
    files = tuple(path + "/" if d.folder else path for path, d in defaults.items())
    return records.Package(name, version, files, dict.fromkeys(fields.get("backup", ())), defaults, script), arch


def expected(target, found):
    package, arch = found
    if (package.name, package.version) != (target.name, target.version) or arch not in ("any", target.arch):
        raise ValueError(f"it holds {package.name} {package.version} {arch}")
    return package


def fetch(targets, servers, caches, work: Path, progress=quiet, keep=lambda p: p):
    """All packages of the plan, what went wrong by name, and the number of bytes that came over the network."""
    found, wrong, received = {}, {}, 0
    waiting = []
    for target in progress.items("Checking cache", targets):
        for cache in caches:
            cached = cache / target.file
            try:
                if not cached.is_file() or cached.stat().st_size != target.size:
                    continue
                cached_package = expected(target, package(cached))
            except (Short, *ERRORS):
                continue  # The next cache or the mirror may have a whole one.
            found[target.name] = keep(cached_package)
            break
        else:
            waiting.append(target)

    if not waiting:
        return found, wrong, received
    left = []
    folder = work / "heads"
    folder.mkdir()
    for turn in range(SERVERS):
        choices = {repo: mirrors[turn] for repo, mirrors in servers.items() if turn < len(mirrors)}
        first = {choices[t.repo]: t for t in reversed(waiting) if t.repo in choices}
        dead = silent(first, progress, folder)
        # A missing mirror must not replace an earlier archive error with "not fetched".
        active = []
        for target in waiting:
            wrong.setdefault(target.name, "not fetched")
            if target.repo in choices:
                if choices[target.repo] in dead:
                    left.append(target)
                else:
                    active.append(target)
        waiting = active
        for start, size in zip((0, *STEPS), STEPS):
            if not waiting:
                break
            jobs = []
            for target in waiting:
                url = f"{choices[target.repo]}/{quote(target.file, safe=':+~')}"
                jobs.append((url, folder / (target.name + NEXT), min(size, target.size) - start))
            amount = download(jobs, start, size, progress)
            received += amount
            if progress.stream:
                progress.received += amount
            again = []
            for target in progress.items("Reading package lists", waiting):
                head = folder / target.name
                result = read(target, head, size)
                if result != CUT:
                    head.unlink(missing_ok=True)
                if isinstance(result, records.Package):
                    found[target.name] = keep(result)
                    wrong.pop(target.name, None)
                else:
                    wrong[target.name] = result
                    again.append(target)
            # Another server gets the packages that this one couldn't give, and begins at their start.
            waiting = [target for target in again if wrong[target.name] == CUT]
            left += [target for target in again if wrong[target.name] != CUT]
        waiting, left = waiting + left, []
        for path in folder.iterdir():
            path.unlink()
    return found, wrong, received


def read(target, head: Path, size):
    piece = head.with_name(head.name + NEXT)
    if not piece.is_file():
        return "not fetched"
    if not head.exists():
        piece.rename(head)
    else:
        with head.open("ab") as whole, piece.open("rb") as stream:
            shutil.copyfileobj(stream, whole)
        piece.unlink()
    length = head.stat().st_size
    try:
        return expected(target, package(head))
    except (Short, *ERRORS) as error:
        # A cut can fall between the lists or inside one.
        if length == size < target.size:
            return CUT
        return "damaged, or not made by makepkg" if isinstance(error, Short) else str(error)


def silent(first, progress, folder):
    """The servers that don't give one byte in ten seconds. Else each package would wait for them."""
    if not first:
        return set()
    urls = {folder / f"~probe{i}": f"{server}/{quote(target.file, safe=':+~')}"
            for i, (server, target) in enumerate(first.items())}
    text = "".join(f'url = "{url}"\noutput = "{path}"\n' for path, url in urls.items())
    watch = progress.watch("Trying servers", urls, lambda: sizes(urls))
    reply = run("curl", "-q", "--config", "-", "--silent", "--location", "--proto", "=http,https,file",
                "--proto-redir", "=http,https", "--range", "0-0", "--max-filesize", "1", "--parallel",
                "--max-time", "10", "--write-out", "%{urlnum} %{exitcode}\n", answers=text, tick=watch)
    names = [*first]
    return {names[int(number)] for number, code in map(str.split, reply.stdout.splitlines()) if int(code) in SILENT}


def sizes(urls):
    found = {}
    for path in urls:
        try:
            found[path] = path.stat().st_size
        except FileNotFoundError:
            continue
    return found


def download(jobs, start, size, progress):
    """One curl for all, over few connections. A server that ignores the range is refused, not followed."""
    if not jobs:
        return 0
    text = "".join(f'url = "{url}"\noutput = "{path}"\n' for url, path, _ in jobs)
    # -q comes first: no ~/.curlrc.
    command = ["curl", "-q", "--config", "-", "--silent", "--no-buffer", "--fail", "--location", "--proto", "=http,https,file",
               "--proto-redir", "=http,https", "--range", f"{start}-{size - 1}", "--max-filesize", str(size - start),
               "--parallel", "--parallel-max", "8", "--connect-timeout", "10", "--max-time", "120",
               "--speed-limit", "1", "--speed-time", "10",
               "--write-out", "%{size_download}\n"]
    urls = {path: url for url, path, _ in jobs}
    expected = {path: length for _, path, length in jobs}
    watch = progress.watch("Fetching lists", urls, lambda: sizes(urls), expected)
    reply = run(*command, answers=text, tick=watch)
    return sum(int(line) for line in reply.stdout.split())
