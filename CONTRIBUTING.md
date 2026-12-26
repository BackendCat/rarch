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

## A new version of pacman

The workflow runs all tests each Monday on the newest Arch Linux. If they pass with a new version, set `MEASURED` in `rarchlib/pacman.py`. If not,
change the table, its definition in `files/specs`, and the code, in this order.

## Rules

- The judge is `#![total]`: no `partial`, no `unproved`, no hole (`?`) and no `axiom`. `cli/src/main.rt` alone is plain Rust, and only reads and prints.
- What can't be told is said. No error is swallowed on the way to status 0.
- No code from pacman, which is under the GPL. Measure what it does.
- Comments say why, not what. Plain ASCII, except for AnTT's own symbols and names in tests.

## A release

`tools/release.sh VERSION JUDGE` makes the archive. It publishes nothing.
