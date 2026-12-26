#!/bin/bash
# As root in a container of Arch Linux: makes an ordinary user, who unpacks the release and runs the tests on it.
set -euo pipefail
pacman -Syu --noconfirm --needed python fakeroot bubblewrap curl zstd diffutils
useradd -m tester
# The image of Arch has lost the rights of these two files, which tests/live.sh needs.
setcap cap_setuid=ep /usr/bin/newuidmap
setcap cap_setgid=ep /usr/bin/newgidmap
grep -q '^tester:' /etc/subuid || usermod --add-subuids 100000-165535 --add-subgids 100000-165535 tester
cp -r /rarch /home/tester/rarch
chown -R tester: /home/tester/rarch
runuser -u tester -- env HOME=/home/tester FOLDER="${FOLDER:-}" bash -euc '
  cd ~/rarch/.scratch/release
  sha256sum -c ./*.sha256
  tar -xf ./*.tar.gz -C ~
  cp ~/rarch-*-linux-x86_64/rarchlib/judge ~/rarch/rarchlib/judge
  export RARCH=$(echo ~/rarch-*-linux-x86_64/rarch)
  cd ~/rarch
  tests/run.sh ${FOLDER:+"$FOLDER"}
  python3 -B tests/planted.py tests'
