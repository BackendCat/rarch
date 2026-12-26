# Why there is no hook

A hook of pacman could stop an upgrade by itself. None is shipped, and `rarch` can't simply be written into one:

- Hooks run as root. rarch refuses that, so that it can't change anything.
- They run while pacman holds its lock. rarch refuses that too, since the list of installed packages could be changing.
- A hook gets the names of the packages or files, without versions, order or removals. rarch would ask for the plan again, and a server can have a newer one by then. The answer would be about another upgrade.

What a hook would have to do ([alpm-hooks(5)](https://man.archlinux.org/man/alpm-hooks.5) has the words in code style):

1. Run at `When = PreTransaction` with `AbortOnFail` and `NeedsTargets`. All packages are in the cache by then, and no file is written.
2. Take the packages from the cache by the names that it gets, and find removed ones by comparing with the installed list.
3. Drop its rights before it reads anything else.
4. Stop at `lost` and at an incomplete answer, and let everything else pass. A hook that stops each week is switched off.

Until then, put this into the configuration of your shell:

```sh
upgrade() { rarch && sudo pacman -Syu; }
```

Between the two commands a server can get a newer package, or you can edit a file. For a copy of `/etc` before each upgrade, whatever happens, use [etckeeper](https://etckeeper.branchable.com), which has a hook.
