#!/bin/sh
# offline-deps.sh - collect the package and every package apt has to fetch for it,
# for a machine without a repository.
#
#   tools/offline-deps.sh dist/brother-mfc1912wr_1.0.2-1_amd64.deb ~/mfc-deps [STATUS]
#
# Run it on Astra Linux 1.8 of the same update with the repository connected
# (apt-get update done).  Nothing is installed.  Root is not needed.
# apt itself says what the folder needs: everything that is not installed in
# exactly the version the package needs, upgrades included (libc6-i386 for
# example needs the libc6 of its own version).
#
# The set is computed for the machine this script runs on.  For another machine
# give its /var/lib/dpkg/status as STATUS: on that machine run
#   cp /var/lib/dpkg/status mfc-status
# and bring the file here.  Without it the folder has no packages that are
# installed here, and on a machine without them the install will fail.
#
# On the other machine:  sudo apt install --no-install-recommends ./*.deb

set -eu

deb=${1:-}
out=${2:-}
status=${3:-}
[ -f "$deb" ] || { echo "offline-deps.sh: package file not found: $deb" >&2; exit 1; }
[ -n "$out" ] || { echo "usage: tools/offline-deps.sh PACKAGE.deb OUTDIR [STATUS]" >&2; exit 1; }
if [ -n "$status" ]; then
    [ -f "$status" ] || { echo "offline-deps.sh: status file not found: $status" >&2; exit 1; }
    grep -q '^Status: ' "$status" || { echo "offline-deps.sh: $status is not a dpkg status file (/var/lib/dpkg/status)" >&2; exit 1; }
    case $status in /*) ;; *) status=${status#./}; status=$PWD/$status ;; esac    # apt needs the full path
fi
command -v apt-get >/dev/null 2>&1 || { echo "offline-deps.sh: apt-get is not found, this script is for Astra Linux or Debian" >&2; exit 1; }

work=$(mktemp -d "${TMPDIR:-/tmp}/offline-deps.XXXXXX")
trap 'rm -rf "$work"' EXIT

# what apt would fetch for this package here (or on the machine with the given
# status file); the lines look like
#   'http://.../pool/.../libc6_2.36-9+deb12u15_amd64.deb' libc6_2.36-9+deb12u15_amd64.deb 2496100
# --print-uris alone does not install anything and needs no root; together with
# -s it prints nothing at all
if [ -n "$status" ]; then set -- -o "Dir::State::status=$status"; else set --; fi
if ! (cd "$(dirname "$deb")" && apt-get "$@" install --print-uris --yes --no-install-recommends "./$(basename "$deb")" >"$work/uris" 2>"$work/err"); then
    cat "$work/err" >&2
    echo "offline-deps.sh: apt cannot resolve the dependencies. Is the repository connected (apt-get update), and is the status file from a machine of the same update?" >&2
    exit 1
fi
names=$(awk -v me="$(basename "$deb")" '$2 != me && $2 ~ /\.deb$/ { print $2 }' "$work/uris")

mkdir -p "$out"
if [ -n "$names" ]; then
    # file names are name_version_arch.deb; apt-get download takes name=version
    list=
    for file in $names; do
        nv=${file%.deb}
        nv=${nv%_*}
        # %3a in a file name is the colon of an epoch in the version
        list="$list $(printf '%s=%s' "${nv%%_*}" "${nv#*_}" | sed 's/%3a/:/g')"
    done
    echo "downloading $(echo $names | wc -w) packages"
    # apt-get download writes to the current directory
    ( cd "$out" && apt-get download $list )
else
    echo "nothing has to be downloaded: everything the package needs is installed there in the right version"
fi
cp "$deb" "$out/"

echo
echo "in $out: $(find "$out" -maxdepth 1 -name '*.deb' | wc -l) files, $(du -sh "$out" | cut -f1)"
if [ -n "$status" ]; then who="the machine with the status file $status"; else who="this machine"; fi
echo "the set is made for $who: on another machine packages may be missing"
echo "on the other machine, in this folder: sudo apt install --no-install-recommends ./*.deb"
