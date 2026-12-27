#!/bin/bash
# A whole Arch system of 1 June 2026 with all its install scripts and hooks, edits by its root, and the upgrade to
# 20 December. First rarch has to say nothing, as nothing is edited. Then it has to say live.txt, which the README shows,
# and pacman does the upgrade, and each line has to be true.
# Usage: tests/live.sh FOLDER. It takes 2.5 GB there, 700 MB of packages from archive.archlinux.org, and about ten minutes.
# Needs a range of user ids in /etc/subuid, and no root.
set -euo pipefail
unset CDPATH
here=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$1/cache"
folder=$(cd "$1" && pwd)
root=$folder/root
rarch=${RARCH:-$here/../rarch}
export LC_ALL=C.UTF-8

as_root() { unshare --map-auto --map-root-user --mount --pid --fork bash -euc "$1" bash "$root" "$folder"; }

config() {
  printf '%s\n' '[options]' 'Architecture = x86_64' 'SigLevel = Never' 'DisableSandbox' 'ParallelDownloads = 3' \
    "RootDir = $root" "DBPath = $root/var/lib/pacman" "CacheDir = $2" > "$folder/$3.conf"
  for repo in core extra; do
    printf '[%s]\nServer = https://archive.archlinux.org/repos/%s/%s/os/x86_64\n' $repo "$1" $repo >> "$folder/$3.conf"
  done
}

pacman_as_root() {
  as_root 'mkdir -p "$1"/{var/lib/pacman,dev,proc,tmp,run}
    mount --bind "$1" "$1"; mount -t proc proc "$1/proc"; mount --rbind /dev "$1/dev"
    pacman --config "$2/'"$1"'.conf" --noconfirm --disable-download-timeout '"$2" > "$folder/$1.log" 2>&1 ||
    { tail -20 "$folder/$1.log" >&2; exit 1; }
}

fail() { echo "$1" >&2; exit 1; }

[ ! -e "$root" ] || as_root 'rm -rf "${1:?}"'
config 2026/06/01 "$folder/cache" june
config 2026/12/20 "$folder/cache" december
config 2026/12/20 "$folder/empty" ask
mkdir -p "$folder/empty"

pacman_as_root june "-Sy base openssh nginx cups sudo networkmanager fontconfig avahi postfix dnsmasq at-spi2-core man-db nano \
  vim gtk3 python texinfo docbook-xml mkinitcpio polkit bluez"
"$rarch" --all --config "$folder/ask.conf" > "$folder/quiet.txt" || fail "an alarm on a system without edits"
[ "$(wc -l < "$folder/quiet.txt")" = 1 ] || fail "$(cat "$folder/quiet.txt")"

as_root 'cd "$1"
  sed -i "s/^\[Service\]/[Service]\nLimitNOFILE=65536/" usr/lib/systemd/system/nginx.service
  sed -i "s/^#Port 22/Port 2222/" etc/ssh/sshd_config
  sed -i "s/^#MAKEFLAGS=.*/MAKEFLAGS=-j8/" etc/makepkg.conf
  { cat etc/makepkg.conf; echo "# half merged"; } > etc/makepkg.conf.pacnew
  echo "auth required pam_wheel.so" >> etc/pam.d/groupmems
  echo "Defaults timestamp_timeout=30" >> etc/sudoers
  rm etc/xdg/autostart/at-spi-dbus-bus.desktop
  mkdir -p srv/dotfiles
  mv etc/avahi srv/dotfiles/avahi
  ln -s ../srv/dotfiles/avahi etc/avahi
  echo "# own" >> srv/dotfiles/avahi/avahi-daemon.conf'
status=0
"$rarch" --config "$folder/ask.conf" > "$folder/said.txt" || status=$?
[ $status = 1 ] || fail "status $status instead of 1"
sed -i -e "s#$root/#/#g" -e "s/before-[0-9-]*/before-DATE/g" "$folder/said.txt"
diff "$here/live.txt" "$folder/said.txt" || fail "another answer than in live.txt"

pacman_as_root december -Syu
cd "$root"
# A read error or a missing replacement must fail the test too.
replaced() {
  local status=0
  grep -q -- "$1" "$2" || status=$?
  [ "$status" = 1 ]
}
[ -d etc/avahi ] && [ ! -L etc/avahi ] && replaced '# own' etc/avahi/avahi-daemon.conf || fail "etc/avahi"
grep -q '# own' srv/dotfiles/avahi/avahi-daemon.conf || fail "the edit behind the link"
replaced 'half merged' etc/makepkg.conf.pacnew || fail "makepkg.conf.pacnew"
replaced LimitNOFILE usr/lib/systemd/system/nginx.service || fail nginx.service
[ ! -e etc/pam.d/groupmems ] && grep -q pam_wheel etc/pam.d/groupmems.pacsave || fail groupmems
[ -e etc/xdg/autostart/at-spi-dbus-bus.desktop ] || fail at-spi-dbus-bus.desktop
grep -q '^MAKEFLAGS=-j8' etc/makepkg.conf && grep -q '^Port 2222' etc/ssh/sshd_config && [ -e etc/ssh/sshd_config.pacnew ] ||
  fail "a file to merge"
as_root 'rm -rf "${1:?}"'
echo "nothing to say without edits, and all lines of live.txt came true"
