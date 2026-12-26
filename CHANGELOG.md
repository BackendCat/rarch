# Changelog

## 0.1.0 - unreleased

The first version. [docs/guarantees.md](docs/guarantees.md) lists what it promises, and what holds each promise.

- `rarch` names the edits that the next `pacman -Syu` would replace, delete or put out of use, in `/etc` and everywhere else, with `.pacnew`
  files that somebody has begun to merge, and links in place of a package's folder.
- `rarch FOLDER` asks the same about package files in a folder.
- The status is 0 if there is nothing to do first, 1 if there is, and 2 if the answer isn't complete.
- Measured with pacman 7.1.0.
