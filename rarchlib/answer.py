"""Say what the judge found, the worst first."""
from collections import defaultdict
import datetime
import os
import shlex
import sys

from .plan import Outcome

WORDS = ("lost", "off", "refuse", "unknown", "back", "merge", "stays")
REASONS = {
    "TwoOwners": "two packages have this file",
    "FileAndDirectory": "a file for one package, a folder for another",
    "Unowned": "it exists and belongs to no package",
    "DirectoryTransfer": "a folder of one package becomes a file of another",
    "Overlap": "more than one package writes here",
}
SHOWN = 10


class Report:
    """Keep the lines we have to print, even when the judge answers in several batches."""

    def __init__(self):
        self.lines = defaultdict(list)
        self.unseen = defaultdict(int)
        self.hidden = 0
        self.unlisted = 0
        self.pending = 0
        self.pending_loss = False

    def collect(self, change, answers, disk):
        lines = self.lines
        for path, found in answers.items():
            if path in disk.folder_edits:
                lines["unknown"].append((path, "pacman may delete this while removing a folder. Keep a copy first"))
            elif isinstance(found, Outcome):
                if found.pending_lost:
                    self.pending_loss = True
                for kind, name, text in judged(path, found, change):
                    behind = next((link for link in disk.links if path.startswith(link + "/")), None)
                    if behind and kind in ("merge", "stays"):
                        kind, text = "off", f"it stays behind the link {shown('/' + behind)}, which goes away"
                    # Explain actual outcomes. A deletion or NoExtract can lose an edit
                    # without the new package ever putting its file in place.
                    if kind == "lost" and name == path and found.new and found.active_after == found.new:
                        if path not in change.new[change.coming[path]].backup:
                            self.unlisted += 1
                    if kind == "stays" and found.new and found.pending == found.pending_after == found.new:
                        if path in change.new[change.coming[path]].backup:
                            self.pending += 1
                    if path in disk.guessed and kind != "back":
                        text += " (only root can read it, taken as edited since its size or date changed)"
                    lines[kind].append((name, text))
            elif found == "Unobserved":
                if path in disk.closed and path in change.leaves:
                    lines["unknown"].append((path, "cannot tell whether pacman will empty this folder"))
                elif path in change.leaves and not stays(path, change):
                    self.unseen[path.rpartition("/")[0]] += 1
                self.hidden += path in change.leaving and stays(path, change)
            elif found in ("Overlap", "Unknown"):
                if found == "Overlap" or path.rpartition("/")[0] not in disk.closed:
                    reason = REASONS.get(found) or doubt(path, change)
                    if found == "Unknown" and path in disk.denied:
                        reason = "cannot read the file. Matching size and date do not rule out an edit"
                    lines["unknown"].append((path, reason))
            elif found != "OwnershipOnly":
                lines["refuse"].append((path, f"{REASONS.get(found, found)}: {', '.join(owners(path, change))}"))

        for path in answers.keys() & disk.links.keys():
            target = disk.links[path]
            replaced = path in change.coming_folders and not change.skips(path + "/")
            then = "puts a folder in its place" if replaced else "deletes it"
            lines["lost"].append((path, f"your link to {shown(target)}, pacman {then}"))


def tell(root, change, report, disk, troubles, notes, everything, received, seconds, *, strict):
    lines, hidden = report.lines, report.hidden
    for folder, count in report.unseen.items():
        lines["unknown"].append((folder, f"only root can look into it, {count} names to check"))

    base = str(root).rstrip("/") + "/"
    edits = sum(len(lines[kind]) for kind in ("lost", "off", "merge", "stays"))
    warning = ""
    if troubles:
        warning = " NOT COMPLETE. See standard error."
    elif lines["unknown"]:
        warning = " NOT COMPLETE, see below."
    print(f"{len(change.new)} packages to upgrade. They touch {edits} of your edits: {len(lines['lost'])} lost, "
          f"{len(lines['off'])} put out of use, {len(lines['merge'])} to merge, {len(lines['stays'])} unchanged.{warning}")
    for kind in WORDS:
        if kind == "stays" and not everything:
            continue
        rows = sorted(lines[kind])
        limit = len(rows) if everything or kind in ("lost", "off") else SHOWN
        for path, text in rows[:limit]:
            print(f"{kind:<8}{shown(base + path)}  {escaped(text)}")
        if len(rows) > limit:
            print(f"{kind:<8}and {len(rows) - limit} more, see --all")
    if lines["lost"]:
        print("Keep a copy first: " + copy_command(base, lines["lost"], disk))

    # Counts only. Do not copy private paths into a separate stderr log.
    if report.unlisted:
        edits, them = ("edit", "the file") if report.unlisted == 1 else ("edits", "these files")
        print(f"No new .pacnew for {report.unlisted} lost {edits}: the new package doesn't list {them} as a backup.", file=sys.stderr)
    if report.pending_loss:
        print("Check a lost .pacnew before upgrading. Its contents differ from known defaults. "
              "It could hold an older default or an unfinished merge.",
              file=sys.stderr)
    if report.pending:
        edits = "edit" if report.pending == 1 else "edits"
        print(f"Existing .pacnew matches the incoming default for {report.pending} kept {edits}.", file=sys.stderr)
    if report.pending or lines["merge"]:
        print("Compare each .pacnew with the active file after upgrading. Merge only the changes you need.",
              file=sys.stderr)

    scripts = sum(p.script for p in change.new.values())
    if scripts:
        print(f"{scripts} of them run a script of their own, and rarch can't foresee what it changes.", file=sys.stderr)
    if hidden:
        if strict:
            print(f"Files in folders that only root can open: {hidden}. An edited .pacnew there could be lost.", file=sys.stderr)
        else:
            print(f"{hidden} files are in folders that only root can open. An edit there stays, but a .pacnew that you "
                  "changed would be replaced.", file=sys.stderr)
    if disk.closed and not hidden and not report.unseen:
        print("Some paths are in folders that only root can open. Check for links there before upgrading.", file=sys.stderr)
    if disk.unreadable:
        noun = "file" if disk.unreadable == 1 else "files"
        also = " (also for matching files outside /etc)" if disk.trusted_dates else ""
        advice = "--strict gives status 2." if strict else "Use --strict for status 2."
        print(f"rarch could not read {disk.unreadable} {noun}. Check the contents separately. "
              f"Matching size and date{also} cannot rule out edits. {advice}", file=sys.stderr)
    elif disk.trusted_dates:
        print("rarch trusted matching size and date for some files outside /etc. "
              "Use --strict to check their contents.", file=sys.stderr)
    for note in notes:
        print(f"pacman: {escaped(note)}", file=sys.stderr)
    for trouble in troubles:
        print(f"not checked: {escaped(trouble)}", file=sys.stderr)
    print(f"{seconds:.0f} s, {received / 1e6:.1f} MB of lists fetched to a temporary folder, which is deleted.", file=sys.stderr)
    if troubles or lines["unknown"] or (strict and (hidden or disk.closed or scripts or notes or disk.unreadable)):
        return 2
    return 1 if lines["lost"] or lines["off"] or lines["refuse"] else 0


def shell_path(path):
    if path.isprintable():
        return shlex.quote(path)
    # Bash decodes these bytes literally, even quotes and embedded newlines.
    return "$'" + "".join(f"\\{byte:03o}" for byte in os.fsencode(path)) + "'"


def copy_command(base, lost, disk):
    # cp --parents can't go through a link that it has just copied. So each level behind a lost link gets its own folder.
    # The time in the name and mkdir without -p keep a second copy of the same day from overwriting the first.
    groups = defaultdict(list)
    for path, _ in sorted(lost):
        depth = 0
        parent = path.rpartition("/")[0]
        while parent:
            depth += parent in disk.links
            parent = parent.rpartition("/")[0]
        groups[depth].append(path)
    now = f"{datetime.datetime.now():%Y-%m-%d-%H%M%S}"
    steps = []
    for depth, paths in sorted(groups.items()):
        folder = f"~/before-{now}" + (f"-behind-{depth}" if depth else "")
        files = " ".join(shell_path(base + path) for path in paths)
        sudo = "sudo " if any(path in disk.guessed for path in paths) else ""
        steps.append(f"mkdir {folder} && {sudo}cp -a --parents -t {folder} {files}")
    return " && ".join(steps)


def judged(path, o, change):
    old, new = change.leaving.get(path), change.coming.get(path)
    incoming = f"{new} {change.new[new].version}" if new else ""
    package = incoming or (f"{old} {change.new[old].version}" if old in change.new else f"{old} (removed)")
    without = f"{package} has its own" if new else f"{package} has no such file"
    leaf = path.rpartition("/")[2]
    edited = o.active and o.active not in (o.old, o.new)

    if o.active_lost:
        if new and not o.active_after:
            yield "lost", path, f"pacman deletes it without installing a replacement from {incoming}"
        else:
            yield "lost", path, f"{incoming} replaces it" if new else f"{without}, and pacman deletes it"
    elif edited and o.active_after == o.active:
        if o.pending_after and o.pending_after != o.pending:
            yield "merge", path, f"{package} puts its default in {leaf}.pacnew"
        else:
            yield "stays", path, package
    elif edited:
        side = o.side_copy()
        if side is None:
            yield "unknown", path, "cannot locate a copy of the active file"
        else:
            action = "goes to" if side == ".pacsave" and o.saved != o.active else "survives in"
            if new and not o.active_after:
                without = f"pacman installs no replacement from {incoming}"
            yield "off", path, f"{without}, yours {action} {leaf}{side}"
    elif not o.active and o.old and o.active_after:
        yield "back", path, f"you deleted it, {incoming} brings it back"
    if o.pending_lost:
        yield "lost", path + ".pacnew", f"{package} {'replaces' if o.pending_after else 'deletes'} it, with your changes in it"
    if o.saved_lost:
        yield "lost", path + ".pacsave", f"{package} replaces it"


def doubt(path, change):
    if path in change.leaving_folders and path in change.coming and any(
            path + "/" in change.old[name].files for name in change.retired if name != change.coming[path]):
        return "pacman may remove the new file when another package gives up this folder"
    if change.held_file_to_folder(path):
        return "a folder may replace this file despite NoUpgrade. Keep a copy first"
    default, record = change.installed_default(path)
    if path in change.leaving and not default and not record:
        return "the installed package has no record of what was in it"
    return "a link, a folder or an odd file where the package has a plain one, or records that don't agree"


def stays(path, change):
    """Theorem backup_stays: the same package marks it as a backup before and after, so an edit stays in place."""
    for end in (".pacnew", ".pacsave", ".pacsave.1", ""):
        base = path.removesuffix(end)
        old, new = change.leaving.get(base), change.coming.get(base)
        if old and old == new:
            return base in change.old[old].backup and base in change.new[new].backup
    return False


def owners(path, change):
    found = []
    for name in change.owner:
        versions = [p for p in (change.old.get(name), change.new.get(name)) if p]
        if any(f.rstrip("/") == path or f.startswith(path + "/") for p in versions for f in p.files):
            found.append(name)
    return found[:4]


def escaped(text):
    """Keep each message on one line, including text from tools and the file system."""
    return text if text.isprintable() else repr(text)


def shown(path):
    return shlex.quote(path) if " " in path and path.isprintable() else escaped(path)
