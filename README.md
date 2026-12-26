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
