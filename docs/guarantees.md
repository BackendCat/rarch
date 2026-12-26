# What rarch promises

The rows are about version 0.4.0. *Proof*: AnTT, the prover of Rattle, checked the theorem or contract for every input, in a
build with proofs. *Tests* are named `file: function` or by their table in `tests/`, and include comparisons with pacman itself.
*Nothing*: it is meant, and no check holds it.

**The proofs are about the judge**, the program that gets the plan and the contents as numbers and decides. **The rule that
it follows is a [table](files.md), and that pacman does the same is tested, not proved.** Reading lists and files, and the text of the answer, are
Python: tested, not proved.

## The optional hook

| Promise | Held by | Where |
|---|---|---|
| For every supplied answer the judge permits an untouched path, ownership alone or a decision with no lost contents and no edited active file displaced. It stops on every other answer. | proof for that predicate | `permits` in `review/src` and `review/specs` |
| The decision reaches the reader, including a loss at a side name or an edit moved to a saved copy | tests over 8,076 cases | `outcomes.py`, `batches.py` |
| The hook checks names, versions and archive identity, stops for incomplete evidence and asks for consent only in this invocation | tests | `hook.py`, `hook-live.py` |
| A missing worker, judge or entry point prevents a write while the hook remains enabled | tests | `hook-live.py` |

The proof begins with a judge answer. The caller supplies observations and
claims, combines batches, handles directory links, checks protected files
and can stop on missing evidence. The lock, process credentials, target
reconstruction, terminal and pacman's response are outside the proof.
See [the hook's assumptions](hook.md). The remaining rows describe the
ordinary preview and the judge it shares with the hook.

## Promises

**See each edit that is about to go**

| Promise | Held by | Where |
|---|---|---|
| If the table leaves your bytes in none of the file, its `.pacnew`, its `.pacsave` and `.pacsave.1`, the judge flags them as lost, and only then | proof | `judged`, `accurate` in `files/proofs` |
| Your bytes are all that differ from the old default, the new one, and what another installed package has under that name | proof, as the definition `Private` | `files/specs` |
| pacman 7.1 does what the table says | tests: 8,076 combinations, 32 real packages with 20 sets of edits, one whole system | `outcomes.py`, `real.py`, `live.sh` |
| A file gets one answer, from all packages that have to do with it, in whatever order they come | proof for one answer and all packages; tests for the order | `exactly_once`; `judge.py: test_order_of_packages_and_files` |
| Dividing a plan into groups keeps the answers for all 8,076 combinations, competing claims and links | tests | `batches.py` |
| The answer for a file is about what was seen at that file, and not at another | proof for the judge | `reported` in `review/proofs` |
| An edit in a file that the same package lists as a backup before and after stays under its name | proof for the table | `backup_stays` |
| An edit outside `/etc` is found if it changed the size or the date. With `--strict`, readable files are checked by content even if both match. Otherwise rarch warns once when it relies on a match | tests | `upgrade.py: test_outside_etc`, `test_same_size_and_date`, `test_strict_mixed_digests` |
| `--root` uses the host's `/etc/pacman.conf` unless `--config` names another file | tests | `judge.py: test_root_config` |
| Writing help or version to a full device gives status 2 | tests | `judge.py: test_help_write_error` |
| When an edit survives only in an existing `.pacnew`, the `off` line names that file | tests | `upgrade.py: test_copy_survives` |
| A half-merged `.pacnew` that goes is named | tests, proof for the table | `upgrade.py: Beside` |
| A link in place of a package's folder is named, and the edits behind it | tests | `upgrade.py: test_folder_behind_a_link` |

**Not be bothered**

| Promise | Held by | Where |
|---|---|---|
| Standard error explains replacements outside the incoming backup list, existing matching defaults and merges. These notes leave status and standard output alone | tests | `upgrade.py: Beside, Edits, Policy` |
| Progress appears only on a terminal on standard error, disappears before the answer and respects NO_COLOR and TERM=dumb | tests | `progress.py` |
| Nothing edited, nothing said. Install scripts and hooks of common packages aren't taken for edits | tests, on a system of 280 packages | `live.sh` |
| Usual edits of listed files (sshd_config, sudoers, pacman.conf, locale.gen, fstab) give status 0 | tests | `real.py` |
| A pending default from the installed version is never `lost` | tests over five upgrades | `upgrade.py: test_pacnew_that_nobody_touched_is_quiet` |

**Not be told that all is well when it isn't known**

| Promise | Held by | Where |
|---|---|---|
| A file that the plan touches and that wasn't looked at is no silent file | proof for the judge, tests for the whole | `absent_observation`; `judge.py: test_each_missing_look_is_told` |
| A package that can't be read or fetched is named, and the status is 2. What was found stays in the answer | tests | `upgrade.py: test_damaged_and_missing_packages_hide_nothing` |
| Invalid ALPM package names and full versions stop the check for that package. Messages escape control characters, including in the hook's JSON reply | tests | `heads.py: PackageText` |
| A missing or empty link target gives status 2 without hiding losses in other archives. An unexpected exception during the preview also gives 2 | tests | `heads.py: test_link_without_target, test_unexpected_failure` |
| Package paths longer than 4,095 bytes or deeper than 64 components give status 2 before parent expansion. The count and work limits in the README apply per list | tests | `heads.py: test_deep_path, test_installed_path, test_list_limits` |
| Without package lists, with damaged ones, or while pacman works, there is no answer and status 2 | tests | `upgrade.py: test_no_list`, `test_damaged_lists_from_the_server`, `test_locked`; `judge.py: test_damaged_database` |
| The tested cuts and bit changes give the same lists or an error | tests: each seventh cut, 300 changed bits | `judge.py: test_every_cut_and_many_flips` |
| By default status 0 can include warnings about unreadable folders, scripts and pacman versions. No loss, disuse or refusal was reported | tests | `upgrade.py: test_folder_that_only_root_can_open`, `test_script`, `test_other_version_of_pacman` |
| `--strict` gives 2 for those warnings, reported pacman plan warnings and denied file reads. Known losses stay visible. Merge advice alone still permits 0 | tests | `upgrade.py: Edits`, `test_ignored_package`, `test_other_version_of_pacman`, `test_pending_default_again` |

**Have nothing changed**

| Promise | Held by | Where |
|---|---|---|
| No file of the system changes. Not its content, date or mode | tests, before and after each call | `fixtures.py: rarch` |
| It works where only its temporary folder can be written, and refuses root | tests | `upgrade.py: test_everything_is_read_only`, `test_root_is_refused` |
| After the end, Ctrl-C, `kill` or a closed terminal no file and no process of it is left. `kill -9` does leave them | tests, three signals at five moments each, and while pacman runs | `upgrade.py: test_nothing_is_left_behind`, `test_nothing_is_left_behind_while_pacman_works` |
| Ctrl-C in a script's loop ends the loop too | tests | `upgrade.py: test_interrupt_ends_the_loop_of_a_script` |
| No contents of your files go over the network | **nothing**, read in the code: the servers see the requests of `pacman -Sy` and the names of the packages | `heads.py`, `pacman.py` |

## Together

| Promise | Held by | Where |
|---|---|---|
| NoUpgrade, NoExtract and IgnorePkg count as in pacman | tests | `upgrade.py: Policy` |
| A package that replaces another, and a file that goes from one to another, are followed | tests | `upgrade.py: Owners` |
| The copy that the last line proposes has the files, also with spaces and links | tests | `upgrade.py: test_the_copy_that_it_proposes`, `test_copy_through_folder_link` |
| A second copy on the same day leaves the first as it is | tests | `upgrade.py: test_second_copy_on_the_same_day` |
| The order in which pacman installs is the one that it prints | tests, 32 packages | `real.py` |

An older pending file can survive several upgrades with `NoExtract`.
Its contents can then differ from every known default. Treat it as
potentially edited. Losing those bytes still gives `lost`, even when
pacman alone wrote them. See `upgrade.py: test_untouched_default_outlives_two_packages`.

## What we rely on

- **AnTT, Rattle's compiler and library**, and that `files/specs/Lib.antt` says what [the table](files.md) says. The same table is written a third time in `outcomes.py`.
- **pacman's text.** The plan comes from `pacman -Su --print` and the question before the start. A plan it cannot parse stops the check. A change of meaning with the same text can go unnoticed. Versions outside 7.1 get a warning.
- **makepkg.** The lists stand at the start of a package, and `.MTREE` has the SHA-256 of each file. A package made in another way isn't checked, and is named.
- **The servers.** The start of a package isn't signed by itself. A server that lies in it can hide a loss or invent one, and can't change the computer.
- **SHA-256**, and MD5 for packages installed long ago.

## What we do not promise

- **That the upgrade is the one that was asked about.** Between the answer and `pacman -Syu` a server can get newer packages. Ask right before.
- **What install scripts and hooks do.** Read `/usr/share/libalpm/hooks` and the package's `.INSTALL` if it matters.
- **Modes, owners, access lists.** pacman sets them as the package has them. Not reported.
- **Without `--strict`, an edit in `/usr` with the old size and date**, as after `touch -r`.
- **The contents of an unreadable file.** Even in `/etc`, rarch can miss an edit with the old size and date. It counts denied reads on standard error even without `--strict`.
- **A `.pacnew` in a folder that only root can open.** rarch says how many files are in such folders.
- **What the merge should be.** Use `pacdiff`.
- **Edits of files that no package owns.** pacman leaves them alone, or refuses.
- **That the package's new default suits your edit in another file.** An edit that stays can still stop working with a new version.
