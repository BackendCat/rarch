before you upgrade, it lists which of your own edits in /etc and which unmerged .pacnew or .pacsave files this upgrade would replace, and which are safe.

# rarch

In a two-package upgrade we saw pacman silently replace an edited
backup when the next owner supplied an ordinary file. The preview said

```text
lost  'etc/x'  zzone (backup) -> zztwo (plain)  save a copy before upgrading
```

If the second owner also marks the file as a backup, the edit stays
and the incoming file goes to `etc/x.pacnew`. That can erase a pending
merge. An unedited backup upgrade can even **delete** that side file.

Run as an ordinary user. Use a [built copy](#build) with the matching
judge. The launcher alone is insufficient. This is a preview. It
cannot bind a later transaction. Treat **incomplete** as a stop.

## Try it offline

On x86-64 Arch Linux, from a built tree or bundle, run

```sh
work=$(mktemp -d)
base="$work/demo"
fakeroot python3 tests/example.py "$base"
./rarch check "$base/incoming" --root "$base/root" \
    --dbpath "$base/db" --config "$base/pacman.conf"
```

The fixture installs invented packages inside the new directory and
edits one file. Expect the loss above. The preview leaves the edit
intact. Paths in the output are quoted and relative to the chosen root.

## Check an upgrade

```sh
./rarch check
./rarch check --download
./rarch check ./staged
```

Without a folder, rarch refreshes sync databases in temporary storage
and uses a private copy of the installed database, as in a checkupdates
workflow. It compares pacman's ordered `-Su --print` list with the
package list at confirmation, including actual removals. It accepts
default replacement answers and declines installation. Unsupported
questions or inconsistent plans make the check incomplete.

The default reads target archives from the configured caches. Use
`--cache DIR` to select one cache, or `--download` to fetch missing
targets into the temporary cache. A private refresh can contact the
configured servers even without `--download`. Private downloads run
as the calling user. The private configuration omits a configured
DownloadUser for an unprivileged caller. Pacman retains the configured
signature policy. rarch checks archive identities, lengths and SHA-256
against sync records. It does no independent signature verification.

A folder selects every staged archive in filename order. It bypasses
sync, download and dependency resolution. Same-name entries retire
their old versions. No other removal is assumed. Detached signatures
are ignored. A staged plan can omit upgrades or include a package that
pacman would refuse. Its result applies only to the listed subset.

Both modes need readable installed records, file policy and affected
files. Use `--config FILE`, `--root DIR` and `--dbpath DIR` to select
another installation. The default config is `etc/pacman.conf` under
the requested root, or `/etc/pacman.conf`. Other defaults come from
pacman-conf. Check the printed roots, policies, snapshot hashes, targets
and removals. Run the check again after any refresh or change to the
plan or disk. Avoid concurrent package operations.

## Reading a result

* **lost** means private bytes would disappear from the file and its
  side files. Copy them somewhere outside that family before approving.
* **kept beside** gives the destination of an incoming default, a saved
  edit or a rotated save. Use pacdiff after installation to review merges.
* **safe** means the bytes remain or a package supplies them. The notice
  distinguishes a removed name from unchanged contents. An ordinary
  unchanged default usually gets no line.
* **unknown** means evidence is missing or the operation is outside the
  [observed file rules](docs/files.md). Other results on an incomplete
  plan describe the readable subset only.

### Exit status

| Code | Meaning | Caller action |
| --- | --- | --- |
| 0 | Clear in this model, possibly with preservation or policy notices | Check the snapshot still applies |
| 1 | Review a loss, conflict or version transition | Stop and inspect the named findings |
| 2 | Incomplete, even if other findings are shown | Stop and obtain the missing evidence |

Clear does not guarantee that pacman will accept the transaction.
No hook ships. A possible pre-transaction hook would compare the
actual ordered archives, removals and policy with a reviewed snapshot,
check the files again and abort on mismatch or either stop status.
A list of target names alone cannot establish this. Running a fresh
resolver under the transaction lock would check a different plan.

## Scope and proof

The byte check covers affected regular files under `etc/`, marked
backups, held files and the side names in the rule. It trusts recorded
backup MD5 and uses local gzip mtree MD5 for ordinary defaults. An
unavailable comparison, a link in a byte operation or an unsupported
archive can make the result incomplete. A missing observation and a
file observed to be absent are different inputs. Earlier numbered saves
are outside the byte count. A package claim on a numbered rotation
is grounds for an incomplete check.

Given typed per-owner entries and observations, the Rattle code derives
paths, parents and side claims. The AnTT proofs cover unique decisions
with all claims, the link between a decided path and its observed file
family, and both directions of the loss test. See
`paths/specs/Lib.antt`, `review/proofs/Lib.antt` and
`files/proofs/Lib.antt` in the source tree. The table is a model
tested against pacman 7.1.0 and libalpm 16.0.1. The proofs assume that
model. Selection, decoding, hash equality, policy matching, OS reads,
the wire protocol and printed messages remain outside the proofs.

Ownership checks cover collisions, incompatible path types, directory
transfers and paths through links. Results also flag downgrades and
same-version changes of file lists or trusted archive hashes. Supply
`--history FILE` with independent lines of the form
`name installed-version lowercase-sha256`. Without equality evidence
a reinstall can give Unverified even for a replay. The version proof
starts with normalized runs. Use pairwise comparisons only. The strict
cycle `1.-1 < 1.1-1 < 1..a-1 < 1.-1` occurs in vercmp too.

Use trusted configuration and stable paths. The reader accepts local
database version 9 and a subset of tar with regular files, directories
and relative link entries. It rejects absolute links, hard links,
special members, PAX extensions, privilege bits and .INSTALL. Per archive
limits include 2 GiB input, 8 GiB expanded data, one million members
including metadata and 4 MiB per metadata record. Installed line lists
cannot disambiguate a filename containing a newline. Hook and script
effects, mount aliases, failed writes and changes after observation
are outside the model.

## Build

Use x86-64 Linux, Rattle at 3237c14 and Bazel 9.3.1. Point
`.cache/rattle` at the upstream rattle subdirectory. Build
`//cli:judge` with proofs and put the executable at `.cache/judge`.
The binary is a build product, absent from Git. For a separate copy,
run `make bundle DIR=./rarch-local` in the source tree. The destination
must be new. Keep the whole directory together, including `.cache`.

Runtime needs Python 3.11 or newer, pacman, pacman-conf, fakeroot for
private refreshes, and zstd, gzip or xz for the corresponding compressed
inputs. For the source tests also have repo-add and vercmp available.
Run them in disposable storage.

```sh
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=cli
python3 tests/versions.py .cache/judge
python3 tests/owners.py
python3 tests/history.py
python3 tests/readers.py
fakeroot python3 tests/outcomes.py
fakeroot python3 tests/objects.py
fakeroot python3 tests/command.py
fakeroot python3 tests/upgrade.py
```

The files in this repository are under the [MIT license](LICENSE).
