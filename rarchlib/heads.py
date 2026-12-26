"""The lists at the start of a package, without fetching the rest of it.

makepkg puts .BUILDINFO, .INSTALL, .MTREE and .PKGINFO before all other files. The .MTREE has the
SHA-256 of each file, so the first 64 KiB of an archive are mostly enough to know what it installs.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from subprocess import DEVNULL, PIPE, Popen
from urllib.parse import quote
import hashlib
import zlib

from . import records
from .children import run

STEPS = (64 << 10, 256 << 10, 1 << 20, 4 << 20, 16 << 20, 64 << 20)
SERVERS = 3
SILENT = {5, 6, 7, 28, 35, 52, 56}  # curl: no such host, no connection, no answer in time
NEXT = "~next"  # No package name has a ~
ERRORS = (ValueError, OSError, zlib.error)
CUT = "its lists are longer than expected"


class Short(Exception):
    """The lists go on behind the end of what was read."""


def member(archive: Path, name: str) -> bytes:
    command = ["bsdtar", "-xOqf", archive, name]
    with Popen(command, stdin=DEVNULL, stdout=PIPE, stderr=DEVNULL) as process:
        raw = process.stdout.read(records.LIMIT + 1)
        if len(raw) > records.LIMIT:
            process.kill()
            raise ValueError(f"the {name} is too large")
    if process.returncode or not raw:
        raise Short(name)
    return raw


def package(archive: Path) -> tuple[records.Package, str]:
    """The package and its architecture."""
    tree, info = member(archive, ".MTREE"), member(archive, ".PKGINFO")
    defaults = records.mtree(tree)
    if defaults.get(".PKGINFO", records.Default()).sha256 not in (None, hashlib.sha256(info).hexdigest()):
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
    script = ".INSTALL" in defaults
    defaults = {path: d for path, d in defaults.items() if "/" in path or not path.startswith(".")}
    files = tuple(path + "/" if d.folder else path for path, d in defaults.items())
    return records.Package(name, version, files, dict.fromkeys(fields.get("backup", ())), defaults, script), arch


def expected(target, found):
    package, arch = found
    if (package.name, package.version) != (target.name, target.version) or arch not in ("any", target.arch):
        raise ValueError(f"it holds {package.name} {package.version} {arch}")
    return package


def fetch(targets, servers, caches, work: Path):
    """All packages of the plan, what went wrong by name, and the number of bytes that came over the network."""
    found, wrong, received = {}, {}, 0
    waiting = []
    for target in targets:
        cached = next((c / target.file for c in caches if (c / target.file).is_file()), None)
        if cached and cached.stat().st_size == target.size:
            try:
                found[target.name] = expected(target, package(cached))
                continue
            except (Short, *ERRORS):
                pass  # The mirror may have a whole one.
        waiting.append(target)

    left = []
    folder = work / "heads"
    folder.mkdir()
    for turn in range(SERVERS):
        first = {choice[turn]: target for target in reversed(waiting) if turn < len(choice := servers.get(target.repo, ()))}
        dead = silent(first)
        for start, size in zip((0, *STEPS), STEPS):
            if not waiting:
                break
            jobs = []
            for target in waiting:
                choice = servers.get(target.repo, ())
                if turn < len(choice) and choice[turn] not in dead:
                    jobs.append((f"{choice[turn]}/{quote(target.file, safe=':+~')}", folder / (target.name + NEXT)))
            received += download(jobs, start, size)
            again = []
            with ThreadPoolExecutor(8) as pool:
                for target, result in zip(waiting, pool.map(lambda t: read(t, folder / t.name, size), waiting)):
                    if isinstance(result, records.Package):
                        found[target.name] = result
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
    with head.open("ab") as whole:
        whole.write(piece.read_bytes())
    piece.unlink()
    length = head.stat().st_size
    try:
        return expected(target, package(head))
    except (Short, *ERRORS) as error:
        # A cut can fall between the lists or inside one.
        if length == size < target.size:
            return CUT
        return "damaged, or not made by makepkg" if isinstance(error, Short) else str(error)


def silent(first):
    """The servers that don't give one byte in ten seconds. Else each package would wait for them."""
    if not first:
        return set()
    text = "".join(f'url = "{server}/{quote(target.file, safe=":+~")}"\noutput = "/dev/null"\n' for server, target in first.items())
    reply = run("curl", "-q", "--config", "-", "--silent", "--location", "--proto", "=http,https,file", "--proto-redir", "=http,https",
                "--range", "0-0", "--parallel", "--max-time", "10", "--write-out", "%{urlnum} %{exitcode}\n", answers=text)
    names = [*first]
    return {names[int(number)] for number, code in map(str.split, reply.stdout.splitlines()) if int(code) in SILENT}


def download(jobs, start, size):
    """One curl for all, over few connections. A server that ignores the range is refused, not followed."""
    if not jobs:
        return 0
    text = "".join(f'url = "{url}"\noutput = "{path}"\n' for url, path in jobs)
    # -q comes first: no ~/.curlrc.
    command = ["curl", "-q", "--config", "-", "--silent", "--fail", "--location", "--proto", "=http,https,file",
               "--proto-redir", "=http,https", "--range", f"{start}-{size - 1}", "--max-filesize", str(size - start),
               "--parallel", "--parallel-max", "8", "--connect-timeout", "10", "--max-time", "120",
               "--speed-limit", "1", "--speed-time", "10",
               "--write-out", "%{size_download}\n"]
    reply = run(*command, answers=text)
    return sum(int(line) for line in reply.stdout.split())
