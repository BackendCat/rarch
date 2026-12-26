# rarch

Run it before `pacman -Syu` on Arch Linux. It names the edits you made to installed files that this upgrade would replace, delete or put out of use.<br>
It only reads, runs as an ordinary user, and needs seconds.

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
Keep a copy first: mkdir -p ~/before-2026-12-26 && cp -a --parents -t ~/before-2026-12-26 /etc/avahi /etc/makepkg.conf.pacnew /usr/lib/systemd/system/nginx.service
```

This is a system of June 2026 with a few edits, asked in December. [`tests/live.sh`](tests/live.sh) builds it, asks, lets pacman do the upgrade, and checks each line.

pacman itself warns about two of these, `groupmems` and `sshd_config`, and only while it writes. The rest happens without a word.

pacman keeps an edit only in files that their package lists as a backup. Of the 6,955 files in `/etc` that Arch upgraded between 2026-06-01 and 2026-12-20, 4,668 aren't listed, and nothing in `/usr` is. Where a program allows it, put your settings into a file of your own: `systemctl edit nginx` leaves the package's unit alone.

## Install

```sh
curl -fLO https://github.com/BackendCat/rarch/releases/download/v0.1.0/rarch-0.1.0-linux-x86_64.tar.gz
gh attestation verify rarch-0.1.0-linux-x86_64.tar.gz --repo BackendCat/rarch \
  --signer-workflow BackendCat/rarch/.github/workflows/release.yml --source-ref refs/tags/v0.1.0
tar -xf rarch-0.1.0-linux-x86_64.tar.gz
rarch-0.1.0-linux-x86_64/rarch
```

The second command is optional: it asks GitHub whether [this workflow](.github/workflows/release.yml) made the archive, and needs [gh](https://cli.github.com). Keep the folder together. A link from `~/.local/bin` to `rarch` works.

It needs `python` and `fakeroot`. There is no AUR package yet. [CONTRIBUTING.md](CONTRIBUTING.md) says how to build it.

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

| Exit status | Meaning |
|---|---|
| 0 | Nothing is `lost`, `off` or in the way |
| 1 | Something is |
| 2 | No answer, or not a complete one. Standard error says what wasn't checked |

So `rarch && sudo pacman -Syu` stops when there is something to read. Ask right before the upgrade, since newer lists can bring other packages.

`rarch FOLDER` asks about the package files in a folder instead, such as those that an AUR helper built. `--root`, `--dbpath`, `--cachedir` and `--config` are those of pacman.

## What it reads, fetches and leaves

- It reads pacman's lists and the files that the upgrade touches. Nothing about them leaves the computer.
- From the servers in your `pacman.conf` it fetches newer package lists, and the start of each package, where its file list stands. 194 packages took **12 s and 15 MB**.
- It works in a folder in `/tmp` and deletes it, also after Ctrl-C. After `kill -9`, delete `/tmp/rarch-*` yourself.
- It refuses to run as root, and a test runs it where only its own folder can be written.

## Guarantees

The decision for each file is made by a small program in [Rattle](https://github.com/anthropics/rattle), a language whose compiler checks proofs. In a build with proofs, for every plan and every state of the disk:

- `lost` is said exactly if [the table](docs/files.md) leaves your bytes nowhere among the file, its `.pacnew` and its `.pacsave`.
- Each file that the plan touches gets one answer. One that wasn't looked at is named as such.
- An edit in a file that the same package lists as a backup before and after stays in place.

**The proofs hold for the table, not for pacman.** Tests hold the table against pacman 7.1: 8,076 combinations, 31 real packages with 20 sets of edits, and a whole system. The part that reads lists and files is in Python, and tested, not proved. [Every promise](docs/guarantees.md) has its row.

## Limits

- Install scripts and hooks can change files too. rarch says how many packages have a script, not what it does.
- In `/usr` a file with the size and date that the package gave it counts as unedited. `/etc` is read in full.
- Changed modes and owners aren't reported, only contents and links.
- A file that only root can read counts as edited if its size or date changed.
- It believes the servers about the lists. Packages in pacman's cache are read from there.
- AUR packages aren't part of `pacman -Syu`, and so not of the answer.
- With another pacman than 7.1 it says that it wasn't tested with it.

## Compared to

- [etckeeper](https://etckeeper.branchable.com) commits `/etc` before each upgrade, and so brings back what was lost there. If you want one tool only, take that. It doesn't warn, and doesn't cover `/usr`.
- `pacdiff` from pacman-contrib merges `.pacnew` files afterwards. rarch doesn't merge.
- [Pacsea](https://github.com/Firstp1ck/Pacsea), an interface for packages, marks files that may get a `.pacnew` before an install, edited or not.
- [aconfmgr](https://github.com/CyberShadow/aconfmgr) writes down all changes to a system, so that you can make it again.

## Documentation

- [docs/guarantees.md](docs/guarantees.md): each promise, and whether a proof or a test holds it
- [docs/files.md](docs/files.md): what pacman does to one file, as a table
- [docs/hook.md](docs/hook.md): why there is no pacman hook, and what one would have to do
- [CHANGELOG.md](CHANGELOG.md)

## License

[MIT](LICENSE)
