# What happens to one file

Reference observations use pacman 7.1.0 and libalpm 16.0.1, ordinary
transactions with no overwrite options, scripts or hooks. The starting
points are [pacman(8)](https://man.archlinux.org/man/pacman.8.en#HANDLING_CONFIG_FILES)
and [pacman.conf(5)](https://man.archlinux.org/man/pacman.conf.5.en).
The manuals describe backup comparisons and policy. The extra writes,
order and removal rules below come from measuring final bytes. No source
from either program was used.

Use the first matching row in each table. O and N denote the old and new
package bytes for this path. D is the file on disk, P its .pacnew and S
its .pacsave. A dash means absent. A column left unchanged by a step
retains the preceding value. U and E mean an effective NoUpgrade or
NoExtract match. B and C are the old and new backup flags. The recorded
backup comparison uses MD5. An ordinary old file needs independent
evidence of its default to distinguish an edit from a vendor change.

## Before extraction

| Condition | Action |
| --- | --- |
| Evidence missing, non-regular object in a file operation or interacting writes outside this table | Unknown |
| No old owner, D present and C false | Conflict, even with U or E |
| U | Keep D |
| Old owner upgraded, another package takes this present file | Keep D for extraction, even with B |
| As above but D absent and recipient runs first | Apply removal **after** extraction |
| Same owner upgrades and C | Keep D |
| Old entry retired, including a separate replacement removal | Apply removal now |
| Otherwise | Keep D |

Removal of a present B file different from O moves it to S. Pacman
moves an existing S to .pacsave.1 and older numbered copies up one.
Removal otherwise leaves D absent. P is unchanged. Dropping a file in
an upgrade and removing its whole package both use this step. A package
that upgrades and hands off a file is different from an explicit removal.

## Extraction

| Condition, after the previous step | Active | .pacnew |
| --- | --- | --- |
| No incoming file or E | D | P |
| D absent | N | P |
| U | D | N |
| Ordinary incoming file | N | P |
| C and D = N | N | - |
| C, same owner, B and D = O | N | - |
| C, same owner, B and O = N, P absent | D | - |
| All other C cases | D | N |

Then apply late removal if required. This can even move N to S. Treat a
missing observation differently from an observed absence.

## Consequences

* A normal install leaves P alone. A backup comparison can silently
  delete P. Even when O = N and D is an edit, an existing P gets N.
  Without P that same edit needs no merge. The manual's active-file
  result alone does not predict the side effect.
* A plain recipient of a handoff overwrites D. A backup recipient has
  no old comparison of its own. With distinct D and N it writes P.
  Dropping B at the same owner can instead save D to S.
* E suppresses extraction only. In a plain upgrade removal can already
  have deleted D. U can keep D even on removal. With D missing, U alone
  installs N at the active name.
* Count local contents per file family. Bytes are private if they differ
  from O and N and from any recorded default supplied by a kept owner
  of P or S. A loss needs private bytes before the
  transaction that occur nowhere in the resulting family. A change of
  name with the bytes preserved is a notice. A held package's file at a
  side name can also disappear. File ownership is a separate check.
  Evidence of equality is trusted, including the installed backup record.

Run `PYTHONPATH=cli fakeroot python3 tests/outcomes.py` in disposable
storage. The test crosses both flags, four policies, equal and distinct
defaults, missing, old, new and edited bytes, pending and saved files,
and both handoff orders. For P and S it tries absence, each equal
value from earlier columns, and a distinct value. The 8,076 rows use
representatives of equality classes of contents. Each transaction has many independent names.
A failed comparison reports its inputs, expected bytes and actual bytes.
Conflicts need isolated transactions because they can abort the batch.

## Where a row stops

The input "not a file" does not determine a result. With B and C true,
distinct O and N, no policy match and no side files, these are separate
observations. The checker does not follow links to decide between them.

| Object at the active name | Observed active name | Observed P |
| --- | --- | --- |
| Symlink to O | N, a regular file | absent |
| Symlink to edited contents | original link | N |
| Dangling symlink | original link | N |
| Empty directory | transaction aborted, directory remained | absent |

A directory at P was itself replaced with N when D was edited. A
non-regular object, hard link, unavailable digest needed for comparison,
or overlapping direct writes gets no byte prediction. A known structural
conflict can separately stop review. An omitted observation at a touched
key gets Unobserved. Its family cannot be certified.

Run `PYTHONPATH=cli fakeroot python3 tests/objects.py` for the five
object examples and 108 isolated unowned plain refusals. See
`tests/upgrade.py` for ownership of a side path, ordered patterns,
removals, stale repositories, partial results and directory transfers.
The tables assume ordinary writable directories, no other transaction,
and successful renames. The counted contents are D, P and S, including
S moved to .pacsave.1. Older numbered saves are outside this count.
