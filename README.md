# rarch

Run it before `pacman -Syu` on Arch Linux. It names the edits you made to installed files that this upgrade would replace, delete or put out of use.<br>
It runs as an ordinary user and leaves the installed files and pacman's lists alone.

**Read the warnings on standard error even with exit status 0.** rarch can miss an edited `.pacnew` in a folder only root can open. Install scripts and hooks can change more files. rarch was tested with pacman 7.1. Check the plan again before you upgrade. A later `pacman -Syu` can fetch different packages.

For scripts, [`rarch --strict`](#stopping-an-upgrade) also returns 2 when a warning needs review.

An optional [pacman hook](docs/hook.md) can stop the current upgrade before
files are replaced. It needs review for install scripts, local `-U` packages
and other incomplete answers. The manual preview remains the first choice
for general use. The hook can also stop unattended upgrades.

[![proved build](https://github.com/BackendCat/rarch/actions/workflows/proved.yml/badge.svg)](https://github.com/BackendCat/rarch/actions/workflows/proved.yml)
[![platform: x86-64 Arch Linux](https://img.shields.io/badge/platform-x86--64%20Arch%20Linux-e9a93c)](#limits)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

## Example

```console
$ rarch
194 packages to upgrade. They touch 8 of your edits: 3 lost, 2 put out of use, 2 to merge, 1 unchanged.
lost    /etc/avahi  your link to ../srv/dotfiles/avahi, pacman puts a folder in its place
lost    /etc/makepkg.conf.pacnew  pacman 7.1.0.r9.g54d9411-4 replaces it, with your changes in it
lost    /usr/lib/systemd/system/nginx.service  nginx 1.30.9-1 replaces it
off     /etc/avahi/avahi-daemon.conf  it stays behind the link /etc/avahi, which goes away
off     /etc/pam.d/groupmems  shadow 4.20.5.arch1-1 has no such file, yours goes to groupmems.pacsave
back    /etc/xdg/autostart/at-spi-dbus-bus.desktop  you deleted it, at-spi2-core 2.62.2-1 brings it back
merge   /etc/makepkg.conf  pacman 7.1.0.r9.g54d9411-4 puts its default in makepkg.conf.pacnew
merge   /etc/ssh/sshd_config  openssh 10.6p2-1 puts its default in sshd_config.pacnew
Keep a copy first: mkdir ~/before-2026-12-26-101530 && cp -a --parents -t ~/before-2026-12-26-101530 /etc/avahi /etc/makepkg.conf.pacnew /usr/lib/systemd/system/nginx.service
```

[`tests/live.sh`](tests/live.sh) upgrades a June 2026 system to December 2026 and checks each line. The eight edits include one unchanged file, shown with `--all`. The deletion marked `back` is outside that count.

When a package lists a file as a backup, pacman can keep your edit and put the new default beside it as `.pacnew`. Of the 6,955 files in `/etc` that Arch upgraded between 2026-06-01 and 2026-12-20, 4,668 aren't on that list.

## Install

On x86-64 Arch Linux you need `python`, `fakeroot`, `curl` and `tar`. If you don't use [gh](https://cli.github.com), omit the two lines starting with `gh` and `--signer-workflow`. They ask GitHub whether [this workflow](.github/workflows/release.yml) built the archive.

```sh
curl -fLO https://github.com/BackendCat/rarch/releases/download/v0.4.0/rarch-0.4.0-linux-x86_64.tar.gz &&
gh attestation verify rarch-0.4.0-linux-x86_64.tar.gz --repo BackendCat/rarch \
  --signer-workflow BackendCat/rarch/.github/workflows/release.yml --source-ref refs/tags/v0.4.0 &&
tar -xf rarch-0.4.0-linux-x86_64.tar.gz &&
rarch-0.4.0-linux-x86_64/rarch
```

To run it again, `cd rarch-0.4.0-linux-x86_64` and use `./rarch`. There is no AUR package yet.

### Optional hook for pacman 7.1

From the verified release directory run `sudo ./install-hook enable`.
Then use `sudo pacman -Syu` as usual. If rarch finds an edit at risk or
cannot give a complete answer, press Enter to stop. Type `yes` at its
prompt to accept the risk **for that transaction only**. Without a valid
reply from the checker, pacman stops. Run `sudo ./install-hook disable`
to switch it off or `sudo ./install-hook remove` to uninstall it.
[Recovery without Python](docs/hook.md#if-pacman-cannot-proceed) also
works if you no longer have the release directory.

## Reading the answer

| Word | What pacman will do |
|---|---|
| `lost` | Your changes disappear from the file, its `.pacnew`, its `.pacsave` and `.pacsave.1` |
| `off` | Your edit survives in the named `.pacsave`, `.pacnew` or `.pacsave.1`, or stays behind a link that goes away |
| `refuse` | Stop before writing, for instance because a file is in the way |
| `unknown` | rarch can't tell. It says why |
| `back` | Bring back a file that you deleted |
| `merge` | Keep your file and put the new default beside it. `pacdiff` helps afterwards |
| `stays` | Leave your file as it is. Only shown with `--all` |

For `lost`, rarch prints a Bash command to make a copy. It saves nothing by itself.
Check the command, run it and check the copies before upgrading.
It copies links as links. Save link targets and files marked `off` separately if you need them.
Check every copy folder. Files behind one lost link go in `-behind-1`, behind two in `-behind-2`, and so on.

### Why no .pacnew?

A file in `/etc` can be outside the incoming package's backup list. When
pacman replaces your edit outright, rarch explains that on standard error.
Keep a copy before upgrading. For a systemd unit, use an override where possible.

Check the file rules in `pacman.conf` too. With `NoUpgrade`, an existing
file can stay and get a new default beside it even outside the backup list.
`NoExtract` skips extraction. The old package can still remove a plain file.

A pending `.pacnew` may already match the incoming default. In that case
rarch can say `stays` for the active edit and still mention the pending
file. A `lost` side file could be an older default or a merge you started.
For a side file, "with your changes in it" means its contents differ from
the known defaults. Even a file written by pacman can meet that test if
`NoExtract` kept it through later upgrades. Check it before proceeding.

After upgrading, compare the new default with your active settings. Bring
over only the changes you need. [pacdiff](https://man.archlinux.org/man/pacdiff.8.en)
can help. Its `-o` option lists candidates on the installed system. The
preview covers only files touched by the selected packages.

### Stopping an upgrade

Run `rarch --strict` to check the next upgrade or `rarch --strict FOLDER` to
check local packages. Add `--all` to show more lines with either command.

If you edit a file outside `/etc` and restore its date, a change that keeps
the same size can go unnoticed. By default rarch warns once on standard
error when it relies on matching size and date. Use `--strict` to compare
the contents of readable files even when both match.

| Exit status | Meaning |
|---|---|
| 0 | rarch reports no `lost`, `off` or `refuse`. There may be `merge` or `back`. Without `--strict`, the warnings below can also give 0 |
| 1 | At least one `lost`, `off` or `refuse` and no reason for status 2 |
| 2 | No answer, an incomplete one or, with `--strict`, a warning listed below. Check standard error and the report, including any known losses |

`--strict` returns 2 for files hidden by folder permissions, denied file
reads, install scripts in incoming packages, plan warnings reported from
pacman (including ignored upgrades) and pacman versions outside 7.1.
An unreadable file can have the expected size and date even after an edit.
With and without `--strict`, standard error says how many files rarch could
not read. Check their contents separately.
These warnings mean that more review is needed. They do not establish a loss.
Merge advice, a matching `.pacnew` and download statistics leave the status alone.

Even at 0, review hooks and any edits rarch could have missed. Check the
plan again before upgrading. A later transaction may differ.

A failed write of the report, help or version gives status 2.
An invalid package name or full version also gives status 2. Messages
escape control characters in file names, link targets and other input.
If a package lists a link without its target, rarch names the damaged
entry and returns status 2. Other readable archives in the folder still
appear in the report. An unexpected failure during the check also gives 2.
After Ctrl-C the shell usually reports 130. Run the upgrade separately after reading the answer.

`./rarch FOLDER` previews the package files in a folder instead. The options `--root`, `--dbpath`, `--cachedir` and `--config` have the same meaning as in pacman.
Like pacman, `rarch --root "$root"` reads the host's `/etc/pacman.conf`.
To use the other system's rules, pass `--config "$root/etc/pacman.conf"` to both programs.

Stage only packages to install together. Names must contain `.pkg.tar`
and must not end in `.sig`. Unchecked entries give status 2.
Folder mode assumes filename order. Another order can change which files return after a handover.
It skips dependencies, removals and AUR helpers.
A normal run follows pacman's `IgnorePkg`.
Check again if the package set, repository data or file rules change.

## What it reads, fetches and leaves

- It reads pacman's lists and the files that the upgrade touches. The servers see the requests for lists and package names. rarch does not send them your file contents.
- It fetches fresh lists from the servers in `pacman.conf`. For each package missing from the cache it reads the start of the archive to get the list of files. In the example, 194 packages took 15 MB and **12 to 38 s**. The terminal shows progress and which server it waits for.
- Without the downloads, a check with 2,500 installed packages and 900 upgrades took 8 s and 56 MiB of memory ([`tests/scale.py`](tests/scale.py)).
- On a synthetic system with 1,000 installed packages and 194 local upgrades, `--strict` added 0.56 s (3.05 s versus 2.49 s). It read 23,278 more files of 16 KiB each, about 364 MiB. These are medians of seven runs with warm caches. Larger files or a cold disk can take longer.
- It works in a folder in `$TMPDIR`, usually `/tmp`, and deletes it, also after Ctrl-C, but not after `kill -9`.

## Guarantees

A small program decides the outcome for each file. It is written in [Rattle](https://github.com/anthropics/rattle), a language whose compiler checks proofs. The following holds for every plan and disk state supplied to that program in a build with proofs.

- It reports `lost` exactly when [the table](docs/files.md) leaves no copy of your changes in the file or its `.pacnew`, `.pacsave` or `.pacsave.1`. The table counts contents that differ from known defaults as changes.
- Each file in the plan gets one answer. The program flags any file for which it received no information from the disk.
- An edit in a file that the same package lists as a backup before and after stays in place.

**The proofs hold for the table, not for pacman.** Tests compare the table with pacman 7.1, with 8,076 combinations and with real packages. Tests also cover the Python code that reads lists and files.

## Limits

- Install scripts and hooks can change files too. rarch doesn't foresee that.
- Without `--strict`, rarch can skip reading a file outside `/etc` with the package's size and modification time. In `/etc` it checks readable regular files by content.
- Changed modes and owners aren't reported, only contents and links.
- A file that only root can read counts as edited if its size or date changed. Otherwise rarch can miss the edit. In a folder only root can open, pacman may overwrite a pending `.pacnew` without rarch listing it.
- rarch trusts the package lists. It does not check package signatures or read through each archive to check for damage.
- Each relative path may have at most 4,095 UTF-8 bytes and 64 components. Each `.MTREE` or installed file list may have up to 500,000 entries. To bound the work for parent folders, rarch counts the byte length plus 64 for each component of a path, summed over the list. Above 256 MiB it stops checking that package. Exceeding any limit gives status 2.
- rarch was tested with pacman 7.1. It warns about other major or minor versions and can still return 0 without `--strict`.

## Compared to

- [etckeeper](https://etckeeper.branchable.com) can commit `/etc` before each upgrade so you can restore files from that commit. It doesn't warn, and doesn't cover `/usr`.
- `pacdiff` from pacman-contrib merges `.pacnew` files afterwards.
- [Pacsea](https://github.com/Firstp1ck/Pacsea), an interface for packages, marks files that may get a `.pacnew` before an install, edited or not.
- On Debian and Ubuntu, `dpkg` normally asks about locally changed conffiles when a new version changes them too. [`debsums -c`](https://manpages.debian.org/stable/debsums/debsums.1.en.html) lists changed files with recorded checksums.

## Documentation

- [docs/guarantees.md](docs/guarantees.md): each promise, and whether a proof or a test holds it
- [docs/files.md](docs/files.md): what pacman does to one file, as a table
- [docs/hook.md](docs/hook.md): how to stop a running upgrade before pacman replaces files
- [CHANGELOG.md](CHANGELOG.md)

## License

[MIT](LICENSE)

AI agents (Claude and Codex) wrote the code, the proofs and the texts. [docs/guarantees.md](docs/guarantees.md) says what is proved, what is tested and what is trusted.
