# Stop an upgrade before it takes an edit

The optional hook checks the packages that pacman has already downloaded.
It runs before pacman removes or installs package files. The lists, cache
and log may already have changed. Nothing here makes a backup.

## Switch it on or off

Use pacman 7.1 on Arch Linux with the usual root, hook directory and
`/proc`. You need Python and libarchive (`bsdtar`). The hook also runs on
removals and unattended transactions. If these must run without review,
use the [manual preview](../README.md) instead.

Use a verified release in a directory you trust. Between transactions,
run this from the unpacked directory.

```sh
sudo ./install-hook enable
```

Use `sudo pacman -Syu` as usual. Pacman announces `00-rarch.hook`.
If the answer is complete and no edit goes away or out of use, rarch
prints nothing. Otherwise it lists the files at risk or says why the
answer is incomplete. For example, a local change to a service can give

```text
lost    /usr/lib/systemd/system/nginx.service  nginx 1.30.9-1 replaces it
rarch: Press Enter to stop. Type yes to accept the risk this time [no]
```

**Press Enter to stop.** Save the files you need, then try the upgrade
again. Type **yes** only to accept the risk for the transaction on the
screen. Pacman's earlier confirmation does not answer this question.
There is no permission file or second run. A background job, a run
without a controlling terminal or `--noconfirm` cannot give this consent.

From the same directory, choose one of these commands.

```sh
sudo ./install-hook disable  # Switch it off. Keep the private copy.
sudo ./install-hook remove   # Remove the hook and private copy.
```

Run `enable` again to restore missing files or update from a new release.
The installer leaves changed or extra files for you to inspect. Removal
also takes away empty directories the installer created. It cannot undo
directory timestamps, pacman's lists, cache, log or an upgrade.

## If pacman cannot proceed

**Even without Python or the release directory**, once pacman has stopped,
this one command switches off the check for all future transactions.
Run it on the affected system, inside the chroot if using one.

```sh
sudo rm -- /etc/pacman.d/hooks/00-rarch.hook
```

The private copy in `/usr/local/lib/rarch` stays inactive. Save edits
before retrying without protection. Complete a full `sudo pacman -Syu`
after a refresh. Do not install individual packages against newer lists.

| What happened | What to expect and how to proceed |
|---|---|
| Broken checker or missing Python | Pacman reports a failed hook. A missing program, crash or invalid reply gives no approval prompt. Restore it with `enable` or switch off as above. |
| Python in this upgrade | The current interpreter does the check before pacman replaces it. If the next run cannot start Python, switch off as above and repair Python. |
| Full disk | A failed check can say `database or disk is full`. Free space before retrying. Removing the hook cannot make room for an upgrade. |
| No terminal, a service or `--noconfirm` | A clean check can pass. A warning stops the transaction. Run `sudo pacman -Syu` in a terminal to review it. |
| Graphical updater | A different caller fails the check. Some updaters show only a hook failure. Use terminal pacman for the upgrade. |
| AUR helper | A local `-U` gives an incomplete answer. Preview archives with `./rarch --strict FOLDER` and review scripts before retrying in a terminal or switching off. |
| Chroot | Missing `/proc` or a different root can prevent identification. Use a normal Arch chroot with proc and terminal devices, or switch off inside it. |
| Terminal closed at the question | No approval. Check that pacman has exited before retrying. Never clear a database lock while a package manager is running. |

## When it stops

* `lost` means an edit disappears. `off` means the active edit goes out
  of use, even if a copy survives, for example in a `.pacsave`. The
  [file rules](files.md) also look for edited `.pacnew` and `.pacsave`
  files. A merge alone or the return of a deleted file can pass.
* An unknown outcome, a conflict, missing evidence or an install or
  removal script makes the answer incomplete. A private file can be
  different even if its size and date match.
* When only a script needs review, the message names its package and
  version. Stop and read it with the command or path shown. Look for
  changes to your files, including files outside the package. An empty
  list of losses only covers the package files. If in doubt, stop.
* The hook covers **all** package transactions that run it. Unsupported
  commands need review too. This matters for AUR helpers and unattended
  upgrades. Use the ordinary preview if that would stop other work.

## Which upgrade?

[alpm-hooks(5)](https://man.archlinux.org/man/alpm-hooks.5) calls
reinstalls and downgrades upgrades too. With a package trigger,
`NeedsTargets` supplies names, including removals. It does not identify
the version, action for each name or installation order. Choosing the
newest file in the cache could check the wrong upgrade.

The hook checks the calling executable and arguments in `/proc`.
While pacman holds `db.lck`, a second, unprivileged pacman prints the
selection from the same local lists, **without refreshing them**.
For example, for `-Syu` it uses `-Su --print-format`. The hook checks the
names against standard input and keeps the printed order. It compares
each selected version with its own installed version using `vercmp`.
The checker compares the lock, package lists, selected archives and
configuration before and after reading. It also checks whether lists or
configuration changed after pacman locked the database. This relies on
filesystem timestamps. Changes in the same clock tick can escape it.
A link in the path to a list or configuration file needs review.
The separate preview still refuses the lock.

| Case | Result |
|---|---|
| Two cached versions | Use the selected filename, verify the whole archive against the sync SHA-256, then check its name, version and architecture. Missing or contradictory evidence stops the upgrade. |
| Another cache | Read the configured `CacheDir` entries in order. An unreadable cache, a mismatch or a command-line override such as `--cachedir` means incomplete. |
| A local package | `-U` is incomplete even with a same-name archive in the cache. A package installed earlier with `-U` has a local record like any other when a repository later upgrades it. |
| Downgrade | `-Syuu` keeps both u's. An equal or older incoming version on plain `-Syu` means incomplete. |
| Removal or replacement | Check plain `-R name ...` against installed targets. A target absent from the printed sync plan must be installed and named by an incoming package's `Replaces`. Other unexplained removals are incomplete. |
| `IgnorePkg` | Use pacman's configured selection. A skipped package has no target. A difference in the names stops the check. |
| `NoUpgrade` and `NoExtract` | Apply the configured patterns in order, including negation. Skipping extraction can still delete the old file. Bracket expressions and a question mark against a non-ASCII path give an incomplete answer because locale can affect the match. |

Recognized forms are `-Su`, `-Syu`, `-Syyu`, each also with two u's,
and plain `-S` or `-R` with package names. Only `--noconfirm` is accepted
in addition. Other forms, other front ends, other pacman versions and
other roots cannot get a quiet pass.

## Who can read the files?

The root entry point starts isolated Python with a clean environment,
no supplementary groups, uid and gid 65534, no new privileges and no
controlling terminal. This worker and its children read the configuration,
package lists, archives and readable files. They need read access to the
same configuration and lists as pacman. They work in a temporary
directory. They need no download or new database lock.

For an unreadable installed regular file with a recorded SHA-256, the
worker can give an answer conditional on the original contents. **After
the worker exits**, the root entry point checks that condition, including
pacman's backup digest if present. It only checks root-owned regular
files below `/etc` or `/usr`, with no links or group or other write access
along the path. No private bytes or computed digests go to the worker.
A difference, a hidden directory, an unreadable side file or a missing
comparison gives an incomplete answer. Backup paths that are now links
also need review.

## Limits and cost

The check trusts pacman's printed order, local records, the package's
own file list and the agreement of the caller and the local resolver
for the supported commands. A hook has no handle on pacman's in-memory
transaction. Keep configuration, lists, caches and files stable during
the check and until the write. Another hook or a concurrent edit can
invalidate the result. Modes, owners, the effects of other hooks and
failed writes are outside the file rules. A missing or masked hook
cannot protect an upgrade.

In a [replay](https://github.com/BackendCat/rarch/blob/v0.4.0/tests/hook_series.py) of **15 upgrades** of 36 Arch core
packages, with no local edits, 13 passed quietly. Two stopped for install
scripts (`sudo` and `syslinux`). These were small transactions of 2 to 11
packages. On a larger upgrade without edits, 12 install scripts and
two unreadable CUPS directories needed review. The hook
reads the selected archives and file contents even when dates match.
For a history of `/etc`, [etckeeper](https://etckeeper.branchable.com)
can save a copy before an upgrade.
