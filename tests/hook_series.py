"""Replay consecutive Arch core snapshots in an empty test system. See hook-live.py."""
from datetime import date, timedelta
import hashlib
import os
import re
import statistics
import tarfile
import time

from fixtures import make_package

NAMES = """amd-ucode iana-etc man-pages tzdata linux-firmware-whence pacman-mirrorlist pambase
libevent-docs p11-kit-docs syslinux jansson json-c libaio libcap-ng findutils lemon pkgconf
b43-fwcutter libatomic libgomp nano sudo shadow openssh gzip less groff dbus man-db gpm patch
pam xfsprogs procps-ng kbd mkinitcpio""".split()
DAYS = [date(2026, 6, 1) + timedelta(days=i*14) for i in range(15)] + [date(2026, 12, 20)]


def packages(database):
    found = {}
    with tarfile.open(database) as archive:
        for item in archive:
            if item.name.endswith("/desc"):
                fields = {v.splitlines()[0]: v.splitlines()[1:]
                          for v in archive.extractfile(item).read().decode().strip().split("\n\n")}
                name, = fields["%NAME%"]
                if name in NAMES:
                    found[name] = fields
    assert set(found) == set(NAMES)
    return found


def replay(root, folder, switch, run, baseline):
    repo = root / "lab"
    (root / "etc/pacman.conf").write_text(
        "[options]\nArchitecture = x86_64\nSigLevel = Never\nDisableSandbox\n[batch]\nServer = file:///lab\n")
    databases = [folder / day.strftime("%Y%m%d") / "core.db" for day in DAYS]
    series = list(map(packages, databases))
    # Like real.py, satisfy dependencies outside this slice with one empty package.
    provided = set()
    for snapshot in series:
        for row in snapshot.values():
            for field in row.get("%DEPENDS%", []):
                name, op, v = re.fullmatch(r"([^<>=]+)([<>=]*)(.*)", field).groups()
                v = "0" if op == "<" else v + ".1" if op == ">" else v
                provided.add(f"provides = {name}" + ("=" + v if v else "") + "\n")
            filename, = row["%FILENAME%"]
            target = repo / filename
            if not target.exists():
                source = folder / "pool" / filename
                assert hashlib.sha256(source.read_bytes()).hexdigest() == row["%SHA256SUM%"][0]
                os.link(source, target)

    switch("disable")
    world = make_package(repo, "world", "1-1", {}, "".join(sorted(provided)))
    initial = run("-Udd", "--noscriptlet", "--noconfirm", "/lab/" + world.name,
                  *("/lab/" + series[0][name]["%FILENAME%"][0] for name in NAMES))
    assert not initial.returncode, initial
    if not baseline:
        switch("enable")
    durations = []
    stops = updates = 0
    for i, snapshot in enumerate(series[1:], 1):
        with tarfile.open(databases[i]) as db, tarfile.open(repo / "batch.db", "w:gz") as out:
            chosen = {n + "-" + row["%VERSION%"][0] for n, row in snapshot.items()}
            for item in db:
                if item.name.split("/")[0] in chosen:
                    out.addfile(item, db.extractfile(item) if item.isfile() else None)
        os.utime(repo / "batch.db", (time.time() + i * 10,) * 2)
        if not baseline and DAYS[i] == date(2026, 7, 13):
            # A separate attempt with an edit. Restore it before timing the clean replay.
            path = "usr/lib/systemd/system/sshd.service"
            unit = root / path
            original = unit.read_bytes()
            edited = original + b"\n# local change\n"
            unit.write_bytes(edited)
            attempt = run("-Syu", "--noconfirm")
            assert attempt.returncode and f"lost    /{path}" in attempt.stdout + attempt.stderr, attempt
            assert unit.read_bytes() == edited
            unit.write_bytes(original)
            print("Stopped before replacing a local sshd.service edit")
        start = time.monotonic()
        result = run("-Syu", "--noconfirm", *(["--noscriptlet"] if baseline else []))
        durations.append(time.monotonic() - start)
        output = result.stdout + result.stderr
        count = int(re.search(r"Packages \((\d+)\)", result.stdout)[1])
        updates += count
        print(DAYS[i], count, round(durations[-1], 3), "stop" if result.returncode else "go")
        if not baseline:
            assert "00-rarch.hook" in output, output
        if result.returncode:
            assert not baseline and "failed to run transaction hooks" in output, output
            stops += 1
            print(output.split("00-rarch.hook")[-1])
            switch("disable")
            retry = run("-Su", "--noconfirm", "--noscriptlet")
            assert not retry.returncode, retry
            switch("enable")
        elif not baseline:
            assert "rarch:" not in output, output
    print(updates, "packages,", stops, "stops in", len(durations), "upgrades. Median seconds", statistics.median(durations))
