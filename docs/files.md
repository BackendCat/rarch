# What happens to one file

This is the rule that rarch decides by. It is written down a second time, for the proofs, in
[files/specs/Lib.antt](../files/specs/Lib.antt). It comes from measuring what pacman 7.1.0 (libalpm 16.0.1) leaves on the
disk, without its scripts and hooks. [pacman(8)](https://man.archlinux.org/man/pacman.8.en#HANDLING_CONFIG_FILES) and
[pacman.conf(5)](https://man.archlinux.org/man/pacman.conf.5.en) describe a part of it. The other writes, their order and the
removals are not in the manuals. No source of pacman was used.

Use the first matching row in each table. O and N denote the old and new
package bytes for this path. D is the file on disk, P its .pacnew and S
its .pacsave. A dash means absent. A column left unchanged by a step
keeps the value before it. U and E mean that NoUpgrade or NoExtract matches. B and C say that the old
and the new package list the file as a backup. pacman compares backups by the MD5 in its list of installed packages. rarch compares
by the SHA-256 in the package's own list, and says `unknown` if the two disagree.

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

`python3 tests/outcomes.py` tries all of this: both flags, both policies, equal and different defaults, a missing, old, new and
edited file, what lies beside it, and both orders of a hand-over. These are 8,076 rows, one for each way in which the contents
can be equal or not. For each it compares its own reading of the table, the judge, and what pacman leaves. P and S are absent,
equal to one of the others, or different.

## A link instead of a file

| On the disk | After the upgrade | rarch says |
| --- | --- | --- |
| A link where the package has an ordinary file or a link | The package's file or link | `lost` |
| A backup is a link to other contents, or to nothing | The link stays, and N is at P | `merge` |
| A backup is a link to a file with the contents O or N | The link can become a plain file | `unknown` |
| A link in place of a folder of an installed package | An empty folder with the package's files in it. The link is gone, and what was behind it stays there, unused | `lost` for the link, `off` for edits behind it |
| A link in place of a folder that only a new package has | pacman refuses | `refuse` |

The last two rows are decided outside the judge, and tested (`Owners` in tests/upgrade.py).

## Where the table ends

- A folder, a socket or a device at the name of a file, at P or at S gives `unknown`.
- S.1 is the last name that the table follows. Older copies move up one number each.
- If a package owns a file named like P, S or S.1 and the upgrade would write there, only a loss of your own bytes is reported.
- Two packages that both have the file before the upgrade give `unknown`.
- Writes by install scripts and hooks, failed writes, a full disk and a second pacman are not in it.
