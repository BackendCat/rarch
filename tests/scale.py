"""Make two systems and measure the process tree, without running pacman transactions.

    python3 tests/scale.py FOLDER typical|old

Use an empty folder for each size. Reuse it to time the same files again.
The staged tar files contain the metadata only. The installed files share inodes.
"""
from collections import defaultdict
from io import BytesIO
from pathlib import Path
import gzip
import hashlib
import os
import pty
import re
import subprocess
import sys
import tarfile
import time

from fixtures import RARCH, TIME, setup

SYSTEMS = {"typical": (1000, 194), "old": (2500, 900)}
LARGE = [("linux-headers", 40000), ("texlive", 110000), ("python-module", 20000), ("fonts", 6000)]


def generate(base, size):
    setup(base)
    installed, upgraded = SYSTEMS[size]
    for n in range(installed):
        name, count = f"pkg{n}", 120
        if size == "old" and n < len(LARGE):
            name, count = LARGE[n]
        directory = f"usr/share/{name}/files"
        files = [f"{directory}/item-{i:05d}.dat" for i in range(count)]
        folder = base / "db/local" / f"{name}-1-1"
        folder.mkdir()
        (folder / "desc").write_text(f"%NAME%\n{name}\n\n%VERSION%\n1-1\n\n")
        (folder / "files").write_text("%FILES%\nusr/\nusr/share/\nusr/share/" + name + "/\n" + directory + "/\n" +
                                      "\n".join(files) + "\n\n")
        if n >= upgraded:
            continue
        root = base / "root"
        (root / directory).mkdir(parents=True)
        for i, path in enumerate(files):
            if i % 20000 == 0:
                first = root / path
                first.write_bytes(b"same")
                os.utime(first, (TIME, TIME))
            else:
                os.link(first, root / path)
        if n in (0, upgraded - 1):
            (root / files[-1]).unlink()
            (root / files[-1]).write_bytes(b"edited")

        info = f"pkgname = {name}\npkgver = 2-1\narch = any\n".encode()

        def tree(new):
            text = f"#mtree\n/set type=file time={TIME}.0\n./usr type=dir\n./usr/share type=dir\n"
            text += f"./usr/share/{name} type=dir\n./{directory} type=dir\n"
            if new:
                text += f"./.PKGINFO size={len(info)} sha256digest={hashlib.sha256(info).hexdigest()}\n"
            return gzip.compress((text + "".join(
                f"./{path} size=4 sha256digest={hashlib.sha256(path.encode() if new else b'same').hexdigest()}\n"
                for path in files)).encode(), compresslevel=1, mtime=0)

        (folder / "mtree").write_bytes(tree(False))
        with tarfile.open(base / "repo" / f"{name}-2-1-any.pkg.tar", "w") as archive:
            for member, raw in ((".MTREE", tree(True)), (".PKGINFO", info)):
                header = tarfile.TarInfo(member)
                header.size = len(raw)
                archive.addfile(header, BytesIO(raw))
    (base / "size").write_text(size)


def usage(pid):
    """RSS and CPU ticks of this process and its children, including time in children already reaped."""
    proc = Path("/proc", str(pid))
    try:
        own = int((proc / "statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE")
        children = (proc / "task" / str(pid) / "children").read_text().split()
        fields = (proc / "stat").read_text().rpartition(")")[2].split()
        ticks = sum(map(int, fields[11:15]))  # utime, stime, cutime, cstime
        other = 0
        for child in children:
            resident, below, spent = usage(child)
            other += resident + below
            ticks += spent
        return own, other, ticks
    except (FileNotFoundError, ProcessLookupError):
        return 0, 0, 0


def measure(base):
    master, slave = pty.openpty()
    os.set_blocking(master, False)
    env = dict(os.environ, TERM="xterm")
    env.pop("NO_COLOR", None)
    elapsed = defaultdict(float)
    cpu = defaultdict(float)
    previous_ticks = 0
    hz = os.sysconf("SC_CLK_TCK")
    peaks = defaultdict(lambda: [0, 0, 0])
    phase = "starting"
    start = previous = time.monotonic()
    before = os.times()
    with subprocess.Popen([RARCH, "--config", base / "pacman.conf", base / "repo"],
                          env=env, stdout=subprocess.PIPE, stderr=slave) as process:
        while process.poll() is None:
            try:
                text = os.read(master, 65536).decode()
                steps = re.findall(r"\033\[2K([a-zA-Z ]+?)  \d+/", text)
                if steps:
                    phase = steps[-1]
            except BlockingIOError:
                pass
            own, children, ticks = usage(process.pid)
            cpu[phase] += max(0, ticks - previous_ticks) / hz
            previous_ticks = max(previous_ticks, ticks)
            peaks[phase] = list(map(max, peaks[phase], [own, children, own + children]))
            now = time.monotonic()
            elapsed[phase] += now - previous
            previous = now
            if own + children > 3200e6:
                process.terminate()
                break
            time.sleep(0.01)
        answer = process.communicate(timeout=10)[0].decode()
    end = os.times()
    print(f"wall {time.monotonic() - start:.2f}s, user {end.children_user - before.children_user:.2f}s, "
          f"system {end.children_system - before.children_system:.2f}s")
    print("Step                         wall s   CPU s   parent MB  child MB  together MB")
    for name, peak in peaks.items():
        print(f"{name:28} {elapsed[name]:6.2f} {cpu[name]:7.2f}", *(f"{n / 1e6:10.1f}" for n in peak))
    print(answer)
    assert process.returncode == 1 and "2 lost" in answer and answer.count("\nlost ") == 2
    os.close(master)
    os.close(slave)


if __name__ == "__main__":
    base, size = Path(sys.argv[1]).absolute(), sys.argv[2]
    if not (base / "size").exists():
        generate(base, size)
    assert (base / "size").read_text() == size
    measure(base)
