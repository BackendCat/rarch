# rarch

Run it before `pacman -Syu` on Arch Linux. It names the edits you made to installed files that this upgrade would replace, delete or put out of use.<br>
It changes nothing, and runs as an ordinary user.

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

This is a system of June 2026 with a few edits, asked in December. [`tests/live.sh`](tests/live.sh) builds it, lets pacman do the upgrade, and checks each line. pacman names `groupmems` and `sshd_config` while it writes. The rest happens without a word.

It keeps an edit only in files that their package lists as a backup. Of the 6,955 files in `/etc` that Arch upgraded between 2026-06-01 and 2026-12-20, 4,668 aren't listed.

## Install

```sh
curl -fLO https://github.com/BackendCat/rarch/releases/download/v0.2.1/rarch-0.2.1-linux-x86_64.tar.gz &&
gh attestation verify rarch-0.2.1-linux-x86_64.tar.gz --repo BackendCat/rarch \
  --signer-workflow BackendCat/rarch/.github/workflows/release.yml --source-ref refs/tags/v0.2.1 &&
tar -xf rarch-0.2.1-linux-x86_64.tar.gz &&
rarch-0.2.1-linux-x86_64/rarch
```

The second command is optional, so leave out its two lines if you like: it asks GitHub whether [this workflow](.github/workflows/release.yml) made the archive, and needs [gh](https://cli.github.com). rarch needs `python` and `fakeroot`. There is no AUR package yet.

## Reading the answer

| Word | What pacman will do |
|---|---|
| `lost` | Your bytes are gone from this file and from the `.pacnew` and `.pacsave` beside it. The last line of the answer copies these files |
| `off` | Your bytes are kept under another name, and the program reads the package's file |
| `refuse` | Stop before it writes, for instance as a file is in the way |
| `unknown` | rarch can't tell. It says why |
| `back` | Bring back a file that you deleted |
| `merge` | Keep your file and put the new default beside it. `pacdiff` helps afterwards |
| `stays` | Leave your file as it is. Only shown with `--all` |

If a folder link and files behind it would both be lost, the command saves the link in the first folder and the files in a
second one that ends in `-behind-1`. Upgrade only after it ended without an error.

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

| Exit status | Meaning |
|---|---|
| 0 | Nothing is `lost`, `off` or in the way |
| 1 | Something is |
| 2 | No answer, or not a complete one. Standard error says what wasn't checked |

After Ctrl-C rarch ends by the signal, which a shell shows as 130.

So `rarch && sudo pacman -Syu` stops when there is something to read.

`rarch FOLDER` asks about the package files in a folder instead, such as those from the AUR. `--root`, `--dbpath`, `--cachedir` and `--config` are those of pacman.

For a local AUR build, give rarch a folder containing just the finished
archives you intend to install together. It does not run an AUR helper or
resolve dependencies in folder mode. A normal run follows pacman's
`IgnorePkg`. A folder asks about every supplied archive.
Check again if the package set, repository data or file rules change.

## What it reads, fetches and leaves

- It reads pacman's lists and the files that the upgrade touches. Nothing about them leaves the computer.
- From the servers in your `pacman.conf` it fetches newer package lists, and the start of each package that isn't in the cache, where its file list stands. 194 packages were 15 MB, and with a good line the whole answer took **12 to 38 s**. Meanwhile the terminal shows what it does and which server it waits for.
- Without the downloads, a check with 2,500 installed packages and 900 upgrades took 8 s and 56 MiB of memory ([`tests/scale.py`](tests/scale.py)).
- It works in a folder in `$TMPDIR`, usually `/tmp`, and deletes it, also after Ctrl-C, but not after `kill -9`.

## Guarantees

The decision for each file is made by a small program in [Rattle](https://github.com/anthropics/rattle), a language whose compiler checks proofs. In a build with proofs, for every plan and every state of the disk:

- `lost` is said exactly if [the table](docs/files.md) leaves your bytes nowhere among the file, its `.pacnew` and its `.pacsave`.
- Each file that the plan touches gets one answer. One that wasn't looked at is named as such.
- An edit in a file that the same package lists as a backup before and after stays in place.

**The proofs hold for the table, not for pacman.** Tests hold the table against pacman 7.1, with 8,076 combinations and with real packages. Reading lists and files is Python: tested, not proved.

## Limits

- Install scripts and hooks can change files too. rarch doesn't foresee that.
- In `/usr` a file with the size and date that the package gave it counts as unedited. `/etc` is read in full.
- Changed modes and owners aren't reported, only contents and links.
- A file that only root can read counts as edited if its size or date changed.
- It believes the servers about the file lists.
- It is measured with pacman 7.1, and says so if yours is another.

## Compared to

- [etckeeper](https://etckeeper.branchable.com) commits `/etc` before each upgrade, and so brings back what was lost there. If you want one tool only, take that. It doesn't warn, and doesn't cover `/usr`.
- `pacdiff` from pacman-contrib merges `.pacnew` files afterwards.
- [Pacsea](https://github.com/Firstp1ck/Pacsea), an interface for packages, marks files that may get a `.pacnew` before an install, edited or not.
- On Debian and Ubuntu you hardly need this: `dpkg` asks before it replaces a file in `/etc` that you changed, and [`debsums -c`](https://manpages.debian.org/stable/debsums/debsums.1.en.html) names edited files elsewhere.

## Documentation

- [docs/guarantees.md](docs/guarantees.md): each promise, and whether a proof or a test holds it
- [docs/files.md](docs/files.md): what pacman does to one file, as a table
- [docs/hook.md](docs/hook.md): why there is no pacman hook, and what one would have to do
- [CHANGELOG.md](CHANGELOG.md)

## License

[MIT](LICENSE)

AI agents (Claude and Codex) wrote the code, the proofs and the texts. [docs/guarantees.md](docs/guarantees.md) says what is proved, what is tested and what is trusted.
