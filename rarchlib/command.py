"""Review staged archives or pacman's private, refreshed upgrade plan."""
from argparse import ArgumentParser
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import subprocess
import sys
import tarfile

from . import readers, snapshot
from .disk import observe
from .plan import Change, Outcome, Package, project, review, transitions

ARCHIVES = (".pkg.tar", ".pkg.tar.zst", ".pkg.tar.gz", ".pkg.tar.xz")
ERRORS = (ValueError, OSError, EOFError, subprocess.SubprocessError, tarfile.TarError, RecursionError)
INCOMPLETE = {"Unknown", "Overlap", "Unobserved"}
CONFLICTS = {"TwoOwners", "FileAndDirectory", "DirectoryTransfer", "Escape", "Unowned", "Configuration"}


def main():
    parser = ArgumentParser(prog="rarch", description="Preview edits and pending files at risk in an upgrade.")
    check = parser.add_subparsers(required=True).add_parser("check", help="check an upgrade")
    check.add_argument("folder", nargs="?", type=Path, help="staged archives in filename order")
    check.add_argument("--root", type=Path)
    check.add_argument("--dbpath", type=Path)
    check.add_argument("--cache", type=Path)
    check.add_argument("--config", type=Path, help="pacman.conf for file policy and paths")
    check.add_argument("--download", action="store_true", help="fetch missing sync targets in private storage")
    check.add_argument("--history", type=Path, help="trusted installed name, version and SHA-256 per line")
    args = parser.parse_args()
    try:
        return preflight(args)
    except ERRORS as error:
        print(f"incomplete check - {ascii(str(error))}", file=sys.stderr)
        return 2


def preflight(args):
    options = snapshot.settings(args)
    print("Preview only. Recheck if targets, removals, file policy or contents change.")
    print(f"root {str(options.root)!r}  db {str(options.db)!r}  config {str(options.config)!r}")
    print(f"cache {', '.join(repr(str(p)) for p in options.caches)}")
    if (options.db / "db.lck").exists():
        raise ValueError("installed database locked")
    installed = readers.local(options.db)
    stamp = snapshot.inventory(options.db)
    print(f"installed records sha256 {stamp}")
    config = "\n".join(options.effective).encode()
    print(f"effective configuration sha256 {hashlib.sha256(config).hexdigest()}")
    print(f"NoUpgrade {options.upgrade!r}  NoExtract {options.exclude!r}")

    errors = []
    if args.folder:
        if args.download:
            raise ValueError("--download requires a sync plan")
        print("staged subset only, in filename order, no dependency check or separate removals")
        added = staged(args.folder, errors)
        removed = frozenset()
    else:
        print("private refresh, default replacement answers, confirmation declined")
        added, removed = synced(options, installed, stamp, args.download, errors)

    if args.history:
        installed = history(installed, args.history)
    old = {p.name for p in installed}
    retired = removed | old.intersection(p.name for p in added)
    packages = []
    for package in installed:
        if package.name in retired or any(p.endswith((".pacnew", ".pacsave")) for p in package.files):
            try:
                package = replace(package, hashes=readers.defaults(options.db, package))
            except ERRORS as error:
                errors.append(f"{package.name} mtree - {error}")
        packages.append(package)
    change = Change(tuple(packages), retired, added)
    plan = project(change, lambda path: snapshot.matches(options.upgrade, path))
    disk, failures = observe(options.root, plan, lambda path: snapshot.matches(options.exclude, path))
    errors.extend(failures)
    answers = review(plan, disk)
    try:
        if snapshot.settings(args) != options or snapshot.inventory(options.db) != stamp:
            errors.append("configuration or installed database changed during check")
    except ERRORS as error:
        errors.append(f"cannot recheck snapshot - {error}")
    if (options.db / "db.lck").exists():
        errors.append("installed database locked during check")
    return display(change, plan, answers, disk, errors)


def staged(folder, errors):
    packages = []
    for path in sorted(folder.iterdir()):
        if path.name.endswith(".sig") and path.name[:-4].endswith(ARCHIVES):
            print(f"signature unchecked {path.name!r}")
        elif path.name.endswith(ARCHIVES):
            try:
                package = readers.package(path)
                print(f"target {package.name} {package.version} sha256 {package.digest}")
                packages.append(package)
            except ERRORS as error:
                errors.append(f"{path.name!r} - {error}")
        else:
            errors.append(f"unsupported staged entry {path.name!r}")
    if not packages:
        errors.append("no readable staged packages")
    return tuple(packages)


def synced(options, installed, stamp, download, errors):
    packages = []
    with TemporaryDirectory(prefix="rarch-") as folder:
        work = Path(folder)
        command, databases = snapshot.refresh(options, work, installed, stamp)
        selected = snapshot.targets(command, databases)
        if not selected:
            print("no targets printed for the refreshed snapshot")
        try:
            removed = snapshot.removals(command, installed, selected)
        except ERRORS as error:
            errors.append(str(error))
            removed = frozenset()
        for repo, record in selected:
            try:
                packages.append(snapshot.archive(options, command, work, repo, record, download))
            except ERRORS as error:
                errors.append(f"{record.name} - {error}")
    return tuple(packages), removed


def numbered_claims(change, plan):
    # The proof names the first rotation. An arbitrary number of older
    # copies can also move. Decline interaction with any declared owner.
    for package in (*change.installed, *change.add):
        for entry in package.files:
            if ".pacsave." not in entry:
                continue
            base, _, tail = entry.rpartition(".pacsave.")
            number = tail.split("/", 1)[0]
            if number.isdecimal() and any(m.role == "t" for m in plan.rows.get(base + ".pacsave.1", ())):
                yield f"numbered save {entry!r} claimed by {package.name} may move"


def display(change, plan, answers, disk, errors):
    losses, notices, conflicts = [], [], []
    errors.extend(sorted(set(numbered_claims(change, plan))))
    for path, answer in sorted(answers.items()):
        marks = plan.rows[path]
        if isinstance(answer, Outcome):
            describe(path, answer, plan, disk[path], losses, notices, conflicts)
        elif answer in INCOMPLETE:
            errors.append(f"{answer} {path!r} - check file type, defaults and overlapping writes")
            for suffix in (".pacnew", ".pacsave", ".pacsave.1"):
                side = path + suffix
                if side in disk and disk[side].kind != "-":
                    held = [m.owner for m in plan.rows[side] if m.role == "k"]
                    owner = f"  owned by {', '.join(held)}" if held else ""
                    notices.append(f"unknown  {side!r}{owner}  save a copy until checked")
        elif answer in CONFLICTS:
            names = sorted({m.owner for m in marks if answer != "TwoOwners" or m.role in "ka"})
            conflicts.append(f"{answer}  {', '.join(names)}  {path!r}")
        elif answer != "OwnershipOnly":
            errors.append(f"unexpected judge response {answer!r}")
    for issue in transitions(change):
        conflicts.append(f"{issue.reason}  {', '.join(issue.packages)}  {issue.path}")

    if errors:
        print("partial findings only - the plan is incomplete")
    for line in losses + notices + conflicts:
        print(line)
    for error in errors:
        print(f"incomplete - {ascii(error)}", file=sys.stderr)

    status = 2 if errors else 1 if losses or conflicts else 0
    label = ("clear", "review", "incomplete")[status]
    count = "1 loss" if len(losses) == 1 else f"{len(losses)} losses"
    print(f"{label} - {len(change.add)} incoming, {len(change.remove)} retired, "
          f"{len(disk)} paths observed, {count}")
    return status


def describe(path, file, plan, seen, losses, notices, conflicts):
    def owner(index, role):
        if not index:
            return "-"
        name = plan.names[index]
        backup = any(m.owner == name and m.role == role and m.backup for m in plan.rows[path])
        return f"{name} ({'backup' if backup else 'plain'})"

    owners = f"{owner(file.old, 'r')} -> {owner(file.new, 'a')}"
    pending, saved = path + ".pacnew", path + ".pacsave"
    for name, lost in ((path, file.active_lost), (pending, file.pending_lost), (saved, file.saved_lost)):
        if lost:
            losses.append(f"lost  {name!r}  {owners}  save a copy before upgrading")

    for name, before, after in ((pending, file.pending, file.pacnew), (saved, file.saved, file.pacsave)):
        if before != after:
            for mark in plan.rows[name]:
                if mark.role == "k":
                    conflicts.append(f"side file replaced  {name!r}  owned by {mark.owner}")
        elif before:
            notices.append(f"safe  {name!r}  same bytes")

    if file.pending != file.pacnew:
        if file.pacnew:
            notices.append(f"kept beside  {path!r}  incoming at {pending!r}  {owners}")
        if file.pending and not file.pending_lost:
            action = "replaced" if file.pacnew else "removed"
            notices.append(f"safe bytes  {pending!r}  {action}, contents retained or supplied by a package")
    if file.rotated:
        notices.append(f"kept beside  {saved!r}  moved to {saved + '.1'!r}")
    if file.pacsave and (file.saved != file.pacsave or file.rotated):
        notices.append(f"kept beside  {path!r}  saved at {saved!r}  {owners}")
    if file.active and file.active != file.original and not file.active_lost:
        if file.active == file.final:
            notices.append(f"safe  {path!r}  local bytes remain  {owners}")
        elif file.active != file.pacsave or (file.saved == file.pacsave and not file.rotated):
            other = next((name for name, digest in ((pending, file.pacnew), (saved, file.pacsave),
                          (saved + ".1", file.rotated)) if digest == file.active), None)
            where = f"bytes remain at {other!r}" if other else "bytes supplied by a package"
            notices.append(f"safe bytes  {path!r}  {where}  {owners}")
    if seen.skip and file.new:
        notices.append(f"NoExtract  {path!r}  {'retained' if file.final else 'absent after upgrade'}")
    elif file.new and not file.final:
        conflicts.append(f"missing after transfer  {path!r}  {owners}")


def history(installed: tuple[Package, ...], path):
    packages = {p.name: p for p in installed}
    seen = set()
    for line in readers.decode(readers.read(path)).splitlines():
        fields = line.split()
        if len(fields) != 3:
            raise ValueError("expected name, installed version and archive SHA-256")
        name, version, digest = fields
        previous = packages.get(name)
        if name in seen or not previous or previous.version != version or not readers.SHA256.fullmatch(digest):
            raise ValueError(f"invalid installed history for {name}")
        if previous.digest and previous.digest != digest:
            raise ValueError(f"digest disagreement for {name}")
        seen.add(name)
        packages[name] = replace(previous, digest=digest)
    return tuple(packages.values())
