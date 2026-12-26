# Security

rarch reads files and lists that others can write, and people trust its answer. A report is wanted for:

- an edit that is lost though the answer was complete and didn't name it, with the version of pacman and the two packages;
- anything that rarch changes outside its temporary folder, or leaves behind;
- a package, a list or a file name that makes it run something, open something else than it says, or print control characters;
- anything about your files that goes over the network;
- a definition in a `specs/` folder that isn't what docs/files.md says.

Not a vulnerability, since [the list of promises](docs/guarantees.md#what-we-do-not-promise) says it: a server that lies about the start of a
package, install scripts, and an answer that is older than the upgrade.

Use "Report a vulnerability" on the Security tab of the repository, which is private. Please leave out real contents of `/etc`: a made-up
file that shows the same is enough.

Only the latest version is maintained.
