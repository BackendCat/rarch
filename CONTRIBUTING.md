# Contributing

## Before a change

- Open an issue first for a change of a word in the answer or of a status: scripts read them.
- A new warning needs a case in which pacman does that harm, and a usual system on which it stays quiet. A tool that warns each week is switched off.
- A new promise gets a row in [docs/guarantees.md](docs/guarantees.md).

## Setting up

You need x86-64 Linux, and [Bazelisk](https://bazel.build/install/bazelisk) as `bazel`. Rattle has to be in `.cache/upstream`, at commit
`3237c1496bb7566637d2bacf51c67d8c984d4e56` and with its compiler in `rattle/build/rattle`.
[rattle-prebuilt](https://github.com/BackendCat/rattle-prebuilt#on-your-computer) says how to unpack one that is already built. Then

```sh
bazel build //...                             # with all proofs
install bazel-bin/cli/judge rarchlib/judge    # rarch looks for it there
./rarch
```

The tests need Arch Linux with `python`, `fakeroot`, `bubblewrap` and `base-devel`. They install made-up packages into temporary folders, never into your system:

```sh
tests/run.sh              # without network, about a minute
tests/run.sh FOLDER       # also with real packages, which stay in FOLDER: 3 GB, 15 minutes
python3 tests/planted.py  # plants faults that the proofs or the tests have to find
```

- `judge.py` asks for plans that pacman wouldn't make, and damages lists.
- `outcomes.py` goes through the table in docs/files.md, row by row, with pacman.
- `upgrade.py` tells one story of a computer per test: rarch says something, pacman does it.
- `real.py` does so with 32 real packages and twenty usual sets of edits.
- `live.sh` installs a whole system with scripts and hooks. Its answer is the example of the README.

## Testing the hook

`tests/hook.py` runs without privileges. For an actual transaction use
**only a new disposable Arch chroot inside an isolated test container**.
The test overwrites the configuration and installs and removes packages.
Use a bare runtime with pacman 7.1, Python, bash, libarchive, coreutils and
diffutils. Start with an empty local package database, a writable `/tmp`,
`/dev/null`, `/dev/tty` and proc. Copy the checkout with the built judge
into `/src` there. Place an empty `/.rarch-disposable` marker inside it.
Run as root in the outer test container. Use an absolute path for ROOT.

```sh
python3 -B tests/install.py OTHER_FRESH_ROOT
python3 -B tests/hook-live.py ROOT
```

If the container cannot mount proc, `--mirror-proc` supplies the exe link
and command line of the child pacman in the chroot. The terminal test
also checks those values against the running process from outside.

To repeat the small upgrade series, use a fresh marked root each time.
Stage the x86-64 core snapshots from the Arch Linux Archive for the dates
in `tests/hook_series.py`. Put each list in `FOLDER/YYYYMMDD/core.db` and
the corresponding archives for NAMES in `FOLDER/pool/` on the same file
system as the root. Use trusted test inputs. The test checks archive
hashes, skips signatures and supplies dependencies outside the sample
with an empty package. After a stop it advances without the hook or
install scripts. The baseline skips both throughout.

```sh
python3 -B tests/hook-live.py ROOT --series FOLDER
python3 -B tests/hook-live.py OTHER_ROOT --series FOLDER --baseline
```

## Measuring a change

Use separate empty directories. Reuse each for later runs on the same files.

```sh
python3 tests/scale.py FOLDER/typical typical
python3 tests/scale.py FOLDER/old old
python3 tests/ranges.py FOLDER/real
```

The first two commands stage metadata and hard-linked files. They sample CPU time and resident memory
of the process tree every 10 ms on Linux. A short peak can be missed and shared pages can count twice.
The last command uses the public archives of `real.py`. It checks the first readable power of two,
then compares the full archive, cache and range results. Range replay uses `file://`, so it measures
payload bytes and counts requests without timing a mirror.

`tests/batches.py` compares small batches with a single call to the judge on all 8,076 combinations.
`tests/progress.py` uses a pseudo-terminal and a loopback server. `tests/heads.py` exercises caches and range retries.

## A new version of pacman

The proved build is scheduled for Monday on the latest Arch Linux. GitHub disables scheduled runs after 60 days of repository inactivity. Check the date of the last run in Actions. If needed, enable the workflow and choose Run workflow on main.

If the tests pass with a new version, set `MEASURED` in `rarchlib/pacman.py`. If not,
change the table, its definition in `files/specs`, and the code, in this order.

## Rules

- The judge is `#![total]`: no `partial`, no `unproved`, no hole (`?`) and no `axiom`. `cli/src/main.rt` alone is plain Rust, and only reads and prints.
- What can't be told is said. No error is swallowed on the way to status 0.
- No code from pacman, which is under the GPL. Measure what it does.
- Comments say why, not what. Plain ASCII, except for AnTT's own symbols and names in tests.

## A release

`tools/release.sh VERSION JUDGE` makes the archive. It publishes nothing.
