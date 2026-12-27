# Changelog

## 0.4.0 - Unreleased

- Check for equal-size edits within the package timestamp second.
- Report skipped directory entries and missing link targets as incomplete.
  Limit path expansion when reading package lists.

- An optional [pacman hook](docs/hook.md) checks the cached packages in
  the current transaction. It stops for lost or displaced edits and
  incomplete answers. Type `yes` to accept a reported risk once.
- The hook checks for changes to lists, configuration and cached archives.
  Script warnings show which script to read. A broken checker stops pacman.
- Use `sudo ./install-hook remove` to uninstall the optional hook.
- The hook uses the judge's per-file decision. The judge and its reader
  must be updated together. The standalone preview keeps its exit codes.

## 0.3.1 - 2026-12-26

- `--strict` could miss an edit outside `/etc` and return 0 when pacman
  would replace the file. It now reads the contents even when the size and
  date match. A default run warns once if it relies on these matches.
- `--root` now reads the host's `/etc/pacman.conf`, as pacman does. Use
  `--config` to choose another file for both commands.
- If writing help or the version fails, rarch now returns 2.
- An `off` line could point to a missing `.pacsave` when the edit survived
  in an existing `.pacnew`. It now names a file that keeps the edit.
  Run the preview again before looking for the copy.
- The crate at `@rarch//review` can now be used alongside the review crate from attested.
  Change direct source imports from `review::` to `rarch_review::`.
  The Bazel label stays the same.

## 0.3.0 - 2026-12-26

- Run `rarch --strict` to get status 2 for files behind folder permissions,
  denied reads, package install scripts, reported pacman plan warnings or a
  pacman version outside 7.1. The report still lists known losses.
  Without the option, statuses and standard output are unchanged.
- When a read is denied and rarch uses only size and date, it now reports
  the number of such files on standard error in both modes.

## 0.2.1 - 2026-12-26

0.2.0 was never published. Its tag exists, but it has no download.

- See why an edit would be replaced without a new `.pacnew`. A short note
  also distinguishes an existing matching default from a new merge and
  explains why to check a pending file before losing it.
- These notes go to standard error. Verdict lines and exit statuses
  stay the same.
- After Ctrl-C, `kill` or a closed terminal rarch cleans up and then ends by that signal, not with status 2. So a script or a loop
  that runs it stops as well.
- If the answer can't be written, for example on a full disk, the status is 2 and standard error says why.

## 0.1.1 - 2026-12-26

**If you use 0.1.0, update before you follow its `Keep a copy first` command.** After that command an upgrade could still delete an
edit, in two cases:

- You had put a link in place of a package's folder, and a file that you edited behind it was `lost` too. The command saved the
  link only and ended with an error for the file (`File exists` or `are the same file`). Now each gets its own folder.
- You ran it twice on one day and the same file was in both. The second copy replaced the first without a word. Now the folder's
  name has the time in it, and a command given again stops.

Nothing else in the answer changed.

## 0.1.0 - 2026-12-26

The first version. [docs/guarantees.md](docs/guarantees.md) lists what it promises, and what holds each promise.

- `rarch` names the edits that the next `pacman -Syu` would replace, delete or put out of use, in `/etc` and everywhere else, with `.pacnew`
  files that somebody has begun to merge, and links in place of a package's folder.
- `rarch FOLDER` asks the same about package files in a folder.
- The status is 0 if there is nothing to do first, 1 if there is, and 2 if the answer isn't complete.
- Measured with pacman 7.1.0.
