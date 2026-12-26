# rarch

Check an Arch Linux upgrade before installation. No OpenPGP signature checks.
This does not establish origin, solve dependencies or install packages.

## Check a plan

Run without root. To check the current sync plan or a directory of
already downloaded packages, run one of these commands.

```sh
./rarch check
./rarch check ./staged
./rarch check ./staged --remove old-package
./rarch check --root ./image --dbpath ./db --cache ./cache --config ./pacman.conf
```

With no folder, the command lists repositories with `pacman-conf` and
reads each configured sync database, even for an empty plan. It asks [pacman](https://man.archlinux.org/man/pacman.8.en)
for its `-Su --print` targets. It verifies each printed identity against
the relevant sync database and checks the local archive against its
length and SHA-256. It never refreshes a database or downloads a package.
Missing archives give an incomplete check. Use `--cache` for a different
cache. The default paths under the root are `var/lib/pacman`,
`var/cache/pacman/pkg` and `etc/pacman.conf`.

In folder mode put only package archives and optional detached .sig
files there. The command uses every archive as an addition. In both
modes a same-name addition retires the old package. Use `--remove NAME`
for each other removal. Pacman's printed list omits removals. A declared
sync replacement of an installed name requires an explicit decision.
This checks the supplied file plan only. It does not model the resolver,
NoExtract, hook effects, scriptlets, mount aliases or pacman write order.

Exit 0 means clear in this model. Exit 1 lists conflicts or transitions
that need review. Exit 2 means incomplete, including a malformed input
or unreadable file. For example, for an existing unowned destination
the command might print

```text
Unowned  demo  usr/bin/tool
```

Check the owner and save changes before deciding what to do. A modified
backup raises Configuration even when pacman would write a .pacnew.
Backup detection trusts the local MD5 record. A null digest cannot
authorize a write. To establish archive identity on a reinstall, use
`--history FILE` with trusted lines of the form
`name installed-version lowercase-sha256`. Keep this record independently.

## Build and test

Use x86-64 Linux, Rattle at 3237c14 and Bazel 9.3.1. On a build host,
point `.cache/rattle` at the upstream rattle subdirectory. Build
`//cli:judge` and place the resulting executable at `.cache/judge`
beside that link. The Python command calls this Rattle program for
version comparisons, transition classification and ownership decisions.
The command needs Python 3.11 or newer. Run tests in disposable storage.

```sh
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=cli
python3 tests/versions.py .cache/judge
python3 tests/owners.py
python3 tests/history.py
python3 tests/readers.py
fakeroot python3 tests/command.py
```

The integration tests use pacman to install invented archives into
temporary roots. The checker itself only reads. To use the library,
pass a `Change` and disk observations to `rarchlib.plan.review`.
It returns a sorted `Checked` plan or a tuple of conflicts. The Rattle
library `owners::check` is pure and takes the claims at one path.
The command relies on the Python index, disk reader and process boundary.

## Comparing versions

Use `versions::compare` on one pair at a time. It cannot implement Ord.
The strict cycle `1.-1 < 1.1-1 < 1..a-1 < 1.-1` occurs in vercmp too.

Split the epoch at the colon (default zero), and the release at the last
dash (default absent). Split each part into maximal ASCII letter and
digit runs. Keep the length of the gap before each run, the kind and the
case-sensitive bytes, stripping leading zeros in digit runs. Record only
the presence of a trailing gap. Thus `1.001` ties with `1_1`, and
`1..` ties with `1+`. The normalized epoch and upstream version must
match exactly for a tie. The normalized releases must also match if
both are present. So `1-1` ties with `1`, which ties with `1-2`.

The Rattle contracts cover the comparison of normalized inputs. The
tokenizer in cli is outside the equality theorem. The comparison follows
[vercmp(8)](https://man.archlinux.org/man/vercmp.8.en) and
[alpm-pkgver(7)](https://alpm.archlinux.page/specifications/alpm-pkgver.7.html).

## Ownership

For each path the caller supplies the claims of kept, removed and
incoming packages and a disk observation. Count a leaf once per entry
and a directory once per package, including parents of final entries.
Removing a package retires its explicit entries. Directory removal
means only removing an empty directory. Links are leaves. Never follow
one to reach a child.

The Rattle checker allows shared directories. It refuses two final
leaves or a leaf and a directory at one path. A file can be displaced
only by retiring its owner. An empty directory can give way to a file
only if retired. A directory counts as empty after accounting for
all children that will be removed. A remaining child blocks replacement. Modified
configuration and escaping paths are protected even from a sole owner.

The proof covers any permutation of packages or claims and both directions
of acceptance on this model. Building the index and observing the disk
are separate trust boundaries. A snapshot can become stale.

## History

A lower version always raises Downgrade. On a tie, a different file
list or archive SHA-256 raises Rebuilt. Without evidence of identical
archive bytes, a tie raises Unverified. An archive with the same name
in a cache cannot establish what was installed. A caller may supply
the original digest from a trusted record. History only covers the
current installed name. Renames and earlier uninstalls have no floor.

## Reader boundary

Python 3.11 or later reads local database version 9, sync .db archives
and package file lists. It relies on Python's tar header decoder and
hashes, plus external zstd, gzip or xz for decompression. It accepts
plain tar too. It reads the compressed file and its digest through one
open descriptor and checks for changes. It never extracts members.

The reader recognizes the fields described by the [ALPM project](https://alpm.archlinux.page/)
including [sync records](https://alpm.archlinux.page/specifications/alpm-repo-descv2.5.html).
It checks identity, membership, backup entries and relevant digest and
size fields. Other known fields, .BUILDINFO and .MTREE are opaque.
It does not interpret licenses, dependencies, hooks, local install
scripts or signatures. Unknown fields, duplicate singleton fields,
unknown database entries and unsupported archive records stop the check.

Supported tar members are plain files, directories and relative symlinks
that stay inside the tree lexically. Links are inert leaves. Hard links,
special files, extended headers including PAX, privilege bits and
.INSTALL are outside this profile. Limits per archive include 2 GiB
input, 8 GiB output, one million members and 4 MiB per metadata record.
Full version strings must be printable ASCII up to 1024 bytes. These
limits do not provide complete resource isolation. Use trusted tools,
configuration and root paths with a stable database, cache and disk.
A clean check makes no claim about what later runs or boots.
