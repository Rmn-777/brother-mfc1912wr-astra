#!/bin/sh
# offline-deps.sh - collect the package and the packages it needs for a
# machine without a repository.
#
#   tools/offline-deps.sh dist/brother-mfc1912wr_1.0.0-1_amd64.deb ~/mfc-deps
#
# Run it on Astra Linux 1.8 of the same update with the repository connected.
# Nothing is installed, root is not needed. Packages that are already
# installed on this machine are not downloaded: the other machine must have
# the same set of base packages.

set -eu

deb=${1:-}
out=${2:-}
[ -f "$deb" ] || { echo "offline-deps.sh: package file not found: $deb" >&2; exit 1; }
[ -n "$out" ] || { echo "usage: tools/offline-deps.sh PACKAGE.deb OUTDIR" >&2; exit 1; }
command -v apt-cache >/dev/null 2>&1 || { echo "offline-deps.sh: apt-cache is not found, this script is for Astra Linux or Debian" >&2; exit 1; }

# names from Depends, without versions and architectures
direct=$(dpkg-deb -f "$deb" Depends | tr ',' '\n' | sed 's/(.*//; s/:any//; s/[[:space:]]//g')
# every package they need, directly or through others; lines that start with a
# letter are package names, virtual packages are printed in angle brackets
closure=$(apt-cache depends --recurse --no-recommends --no-suggests --no-conflicts --no-breaks --no-replaces --no-enhances $direct \
    | grep '^[A-Za-z0-9]' | sort -u || true)
[ -n "$closure" ] || { echo "offline-deps.sh: nothing is known about these packages, is the repository connected? $direct" >&2; exit 1; }

missing=
for name in $closure; do
    [ "$(dpkg-query -W -f='${Status}' "$name" 2>/dev/null)" = "install ok installed" ] && continue
    missing="$missing $name"
done

mkdir -p "$out"
if [ -n "$missing" ]; then
    echo "downloading:$missing"
    # apt-get download writes to the current directory
    ( cd "$out" && apt-get download $missing )
else
    echo "everything the package needs is already installed here"
fi
cp "$deb" "$out/"

echo
echo "in $out: $(find "$out" -maxdepth 1 -name '*.deb' | wc -l) files"
echo "on the other machine: sudo dpkg -i $out/*.deb"
