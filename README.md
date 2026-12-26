# rarch

Check an Arch Linux upgrade before installation. No OpenPGP signature checks.
This does not establish origin, solve dependencies or install packages.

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
only if retired. A nonempty directory protects its children. Modified
configuration and escaping paths are protected even from a sole owner.

The proof covers any permutation of claims per path and both directions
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
These limits do not provide complete resource isolation.
