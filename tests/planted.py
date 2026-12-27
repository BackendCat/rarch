"""Plant faults. The proved build has to refuse those in the judge, and the named test has to fail for the others.

    python3 tests/planted.py [proofs|tests]

RATTLE_BUILD is the command that builds a label, MODULE goes before the label if another workspace builds it.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import shutil
import subprocess
import sys

TOP = Path(__file__).resolve().parent.parent
BUILD = os.environ.get("RATTLE_BUILD", "bazel build --noshow_progress").split()

# Which promise it breaks, the file, the text, what it becomes, and what has to be in the refusal.
PROOFS = [
    ("losing a pending edit stops the hook", "review", "!change.pending_lost && ", "", "permits"),
    ("a .pacnew that pacman deletes is named", "files", "active: b.digest, pending: 0, ..d", "active: b.digest, ..d", "backup"),
    ("a file that comes and goes in one upgrade", "files", "b.step < a.step", "b.step <= a.step", "late"),
    ("bytes that a package ships are no loss", "files", "x == 0 || x == a.digest || x == b.digest", "x == 0 || x == a.digest", "lost"),
    ("the names beside a file are looked at", "paths", "out.push((pending(&e.path), Mark { claim, kind: Kind::Pending }));", "",
     "contribute"),
    ("a file that nobody looked at is told", "review", "None => Answer::Unobserved", "None => Answer::Untouched", "decide"),
    ("two old owners are no certain answer", "review", "repeated: g.repeated || g.old.owner > 0", "repeated: g.repeated", "account"),
    ("a file of nobody stops pacman", "owners", "removed == 0 && (added > 0 ||", "removed == 0 && (added > 1 ||", "check"),
]

# The same for the parts in Python, and the test that has to notice.
TESTS = [
    ("the hook checks archive contents", "rarchlib/guard.py", 'hashlib.file_digest(stream, "sha256").hexdigest() != digest',
     "False", "hook.Plan.test_cache_identity"),
    ("an extra target needs evidence of removal", "rarchlib/guard.py", "old.keys() & replaces", "old.keys()",
     "hook.Plan.test_mismatch"),
    ("stop reaches the hook", "rarchlib/plan.py", "change.stops.add(path)", "pass", "batches.Table.test_all_combinations"),
    ("strict reads matching files", "rarchlib/command.py", "read_all=args.strict", "read_all=False",
     "upgrade.Edits.test_same_size_and_date"),
    ("root keeps the host configuration", "rarchlib/pacman.py", 'config or Path("/etc/pacman.conf")',
     'config or (root or Path("/")) / "etc/pacman.conf"', "judge.Lists.test_root_config"),
    ("help flushes before exit", "rarchlib/command.py", "parser = Parser(", "parser = ArgumentParser(",
     "judge.Lists.test_help_write_error"),
    ("strict counts hidden backups", "rarchlib/answer.py", "hidden or disk.closed or scripts", "scripts",
     "upgrade.Edits.test_folder_that_only_root_can_open"),
    ("strict reaches the report", "rarchlib/command.py", "strict=args.strict", "strict=False",
     "upgrade.Edits.test_script"),
    ("a denied read warns by default", "rarchlib/answer.py", "if disk.unreadable:", "if strict and disk.unreadable:",
     "upgrade.Edits.test_only_root_can_read"),
    ("matching metadata can hide a denied read", "rarchlib/disk.py", "self.unreadable += 1", "self.unreadable += int(not untouched)",
     "upgrade.Edits.test_strict_unreadable_file"),
    ("NO_COLOR also hides progress", "rarchlib/progress.py", '"NO_COLOR" not in os.environ', "True", "progress.Terminal.test_quiet"),
    ("another cache can save the download", "rarchlib/heads.py", "for cache in caches:", "for cache in caches[:1]:",
     "heads.Fetch.test_second_cache_before_network"),
    ("a kept owner of a side name counts", "rarchlib/batches.py", "where base=?)", "where base=? and 0)",
     "batches.Owners.test_competing_claims_and_side_names"),
    ("a file can pass to another package", "rarchlib/batches.py", "list(new.values())", "list(reversed(new.values()))",
     "batches.Table.test_all_combinations"),
    ("an edit of the same size in /usr", "rarchlib/disk.py",
     "(info.st_size, info.st_mtime_ns) == (old.size, old.time * 1_000_000_000)",
     "info.st_size == old.size", "upgrade.Edits.test_outside_etc"),
    ("an edit within the package timestamp second", "rarchlib/disk.py", "info.st_mtime_ns",
     "int(info.st_mtime) * 1_000_000_000", "upgrade.Edits.test_same_size_within_the_recorded_second"),
    ("the content of a real package, SHA-256", "rarchlib/records.py", 'words.get("sha256digest")', "None", "upgrade.Edits.test_backup"),
    ("a package that couldn't be read is named", "rarchlib/heads.py", 'return "not fetched"', "return expected(target, None)",
     "upgrade.Plan.test_damaged_and_missing_packages_hide_nothing"),
    ("today's list, not the one from last week", "rarchlib/pacman.py", '"-Sy", "--noconfirm"', '"-T"', "upgrade.Plan.test_newer_list_on_the_server"),
    ("a script sees that an edit goes out of use", "rarchlib/answer.py", 'lines["lost"] or lines["off"]', 'lines["lost"]',
     "upgrade.Edits.test_backup_that_becomes_ordinary"),
    ("nothing is left after a kill", "rarchlib/children.py", "            stop_all()\n", "            pass\n",
     "upgrade.Plan.test_nothing_is_left_behind_while_pacman_works"),
    ("a link in place of a folder", "rarchlib/disk.py", "self.links[path] = os.readlink(self.root + path)", "pass",
     "upgrade.Owners.test_folder_behind_a_link"),
    ("the last pattern of NoExtract decides", "rarchlib/pacman.py", "for p in reversed(patterns)", "for p in patterns",
     "upgrade.Policy.test_no_extract_still_deletes"),
    ("a server without the package isn't the end", "rarchlib/heads.py", "SERVERS = 3", "SERVERS = 1", "upgrade.Plan.test_second_server"),
    ("a damaged list isn't an empty upgrade", "rarchlib/pacman.py", 'line.startswith("error:")]', 'line.startswith("fatal:")]',
     "upgrade.Plan.test_damaged_lists_from_the_server"),
    ("a silent server costs seconds, not minutes", "rarchlib/heads.py", "dead = silent(first, progress, folder)", "dead = ()",
     "upgrade.Plan.test_server_that_never_answers"),
    ("a list cut short is an error", "rarchlib/records.py", "if not engine.eof:", "if False:", "judge.Lists.test_bad_mtree"),
    ("save a link and its child separately", "rarchlib/answer.py", "depth += parent in disk.links", "depth += 0",
     "upgrade.Plan.test_copy_through_folder_link"),
    ("no copy takes an earlier one of the same day", "rarchlib/answer.py", "%Y-%m-%d-%H%M%S", "%Y-%m-%d",
     "upgrade.Plan.test_second_copy_on_the_same_day"),
    ("a command given again takes no copy", "rarchlib/answer.py", 'f"mkdir {folder}', 'f"mkdir -p {folder}',
     "upgrade.Plan.test_second_copy_on_the_same_day"),
    ("staged files get the backup explanation", "rarchlib/answer.py", 'self.unlisted += 1', 'self.unlisted += 0',
     "upgrade.Beside.test_unlisted_in_staged_package"),
    ("a deletion is not a replacement", "rarchlib/answer.py", 'and found.active_after == found.new', '',
     "upgrade.Policy.test_no_extract_still_deletes"),
    ("recognize a pending default", "rarchlib/answer.py", 'self.pending += 1', 'self.pending += 0',
     "upgrade.Beside.test_pending_default_again"),
    ("leave an unrelated side file alone", "rarchlib/answer.py", 'found.pending == found.pending_after == found.new', 'found.pending == found.pending_after',
     "upgrade.Beside.test_unrelated_pending_file"),
    ("explain fresh merges too", "rarchlib/answer.py", 'if report.pending or lines["merge"]:', 'if report.pending:',
     "upgrade.Edits.test_backup"),
    ("end by the signal after the cleanup", "rarchlib/children.py", "os.kill(os.getpid(), number)", "raise SystemExit(2)",
     "upgrade.Plan.test_interrupt_ends_the_loop_of_a_script"),
]


def plant(folder, file, old, new):
    path = folder / file
    text = path.read_text()
    if text.count(old) != 1:
        sys.exit(f"{file} doesn't have this text once: {old}")
    path.write_text(text.replace(old, new))


def proofs():
    work = TOP / "tests/work"
    failed = 0

    def build(package):
        command = [*BUILD, f"{os.environ.get('MODULE', '')}//tests/work:{package}"]
        reply = subprocess.run(command, cwd=TOP, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return reply.returncode == 0, reply.stdout

    try:
        for package in dict.fromkeys(row[1] for row in PROOFS):
            shutil.rmtree(work, ignore_errors=True)
            shutil.copytree(TOP / package, work)
            good, text = build(package)
            if not good:
                sys.exit(f"{text}\n{package} doesn't build without a fault")
            for promise, there, old, new, name in PROOFS:
                if there == package:
                    shutil.rmtree(work)
                    shutil.copytree(TOP / package, work)
                    plant(work, "src/lib.rt", old, new)
                    good, text = build(package)
                    refused = not good and name in text
                    failed += not refused
                    print(f"{'refused' if refused else 'ACCEPTED' if good else 'OTHER ERROR'}: {promise} ({package}, {name})", flush=True)
                    if not good and not refused:
                        print(text[-3000:])
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return failed


def tests():
    failed = 0
    env = {name: value for name, value in os.environ.items() if name != "RARCH"}  # Else the tests ask a rarch without the fault.
    for promise, file, old, new, name in TESTS:
        with TemporaryDirectory() as folder:
            copy = Path(folder) / "rarch"
            shutil.copytree(TOP, copy, symlinks=True, ignore=shutil.ignore_patterns(".git", ".cache", ".scratch", "bazel-*"))
            outcomes = []
            for planted in (False, True):
                if planted:
                    plant(copy, file, old, new)
                reply = subprocess.run([sys.executable, "-B", "-m", "unittest", name], cwd=copy / "tests", env=env, text=True,
                                       capture_output=True, timeout=300)
                outcomes.append(reply)
            clean, changed = outcomes
            # A syntax error or missing fixture has not exercised the assertion.
            method = name.rpartition(".")[2]
            found = (clean.returncode == 0 and clean.stderr.rstrip().endswith("OK") and changed.returncode == 1
                     and f"FAIL: {method} ({name})" in changed.stderr and "AssertionError" in changed.stderr)
            if not found:
                print((clean.stderr if clean.returncode else changed.stderr)[-1500:])
            failed += not found
            print(f"{'found' if found else 'MISSED'}: {promise} ({name})", flush=True)
    return failed


if __name__ == "__main__":
    chosen = sys.argv[1:] or ["proofs", "tests"]
    sys.exit(sum({"proofs": proofs, "tests": tests}[each]() for each in chosen) > 0)
