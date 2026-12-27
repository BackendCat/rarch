#!/bin/bash
# Makes the files of a release in `.scratch/release/`: an archive with the program and all licences, and its SHA-256. This
# publishes nothing.
# Usage: tools/release.sh VERSION JUDGE
# JUDGE is `cli/judge` as a build with all proofs made it. This script can't tell it from one without proofs.
set -euo pipefail
unset CDPATH

cd "$(dirname "$0")/.."
version=$1
judge=$2
status=$(git status --porcelain)
if [[ -n "$status" ]]; then
  echo "there are changes without a commit, so nobody could make the same release" >&2
  exit 1
fi
if [[ $(file -bL "$judge") != *static* ]]; then
  echo "$judge needs libraries of the system" >&2
  exit 1
fi

name=rarch-$version-linux-x86_64
upstream=.cache/upstream
out=.scratch/release
rm -rf "${out:?}/${name:?}"
mkdir -p "$out/$name/rarchlib"
install -m 755 rarch install-hook "$out/$name/"
mkdir "$out/$name/hooks"
install -m 644 hooks/*.hook hooks/*.py "$out/$name/hooks/"
install -m 644 rarchlib/*.py "$out/$name/rarchlib/"
install -m 755 "$judge" "$out/$name/rarchlib/judge"
install -m 644 LICENSE README.md CHANGELOG.md "$out/$name/"
mkdir "$out/$name/docs"
install -m 644 docs/*.md "$out/$name/docs/"
# Rattle's library is linked into the judge. Not every part of it is in there, but all its licenses are given, since that is
# simpler to keep true than a choice. Those of code that it follows closely are in rattle/third_party.
{
  echo "rarch is under the MIT license, in the file LICENSE beside this one."
  echo "Its judge contains parts of Rattle's library, https://github.com/anthropics/rattle, under the licenses below."
  find $upstream/LICENSE $upstream/NOTICE $upstream/rattle/NOTICE $upstream/rattle/library \
    $upstream/rattle/third_party/{bumpalo,crossbeam,fdlibm,flume,rustix} -type f ! -name '*.rt' ! -name '*.antt' \
    \( -iname '*license*' -o -iname 'copying*' -o -iname 'copyright*' -o -iname 'notice*' -o -iname 'authors*' \) -print0 | LC_ALL=C sort -z |
    while IFS= read -r -d '' file; do
      printf '\n%s\n%s\n\n' "$(printf '=%.0s' {1..80})" "${file#"$upstream/"}"
      cat "$file"
    done
} > "$out/$name/LICENSES-OF-OTHERS.txt"

committed=$(git log -1 --format=%ct)
cd $out
# Two runs give the same archive.
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$committed" -c "$name" | gzip -n9 > "$name.tar.gz"
rm -r "${name:?}"
sha256sum "$name.tar.gz" | tee "$name.tar.gz.sha256"
