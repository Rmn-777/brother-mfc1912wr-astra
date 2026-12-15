#!/bin/bash
# docker-test.sh - acceptance test of the package in a Debian container.
#
#   tools/docker-test.sh [IMAGE]          default image: debian:bookworm-slim
#
# Needs Docker. Inside the container the package is installed with apt, a queue
# with a file device is made by brother-mfc-setup, jobs are printed into the
# file, a failing job and the removal of the package are checked, and the
# printer data of our CUPS filter is compared with the printer data of the
# original filter of Brother.  The container is removed at the end, the image
# stays.  Nothing on the host is changed.  Exit code 0: everything passed.
#
# This is the only test that runs the real Ghostscript, CUPS and the 32-bit
# programs of Brother.  The static checks (tools/verifypkg.py) did not find the
# defects of versions 1.0.0 to 1.0.1; this test did.
set -u
export MSYS_NO_PATHCONV=1

ROOT=$(cd "$(dirname "$0")/.." && pwd)
# Git Bash on Windows: docker.exe is a Windows program and needs a Windows path,
# and the conversion of paths is switched off in this script
case $(uname -s) in MINGW*|MSYS*) ROOT=$(cd "$(dirname "$0")/.." && pwd -W) ;; esac
IMAGE=${1:-debian:bookworm-slim}
NAME=brother-mfc1912wr-test-$$
# the newest package in dist/
DEB=$(ls "$ROOT"/dist/brother-mfc1912wr_*_amd64.deb 2>/dev/null | sort -V | tail -1)
[ -n "$DEB" ] || { echo "docker-test.sh: no package in dist/, run tools/buildpkg.py first"; exit 2; }
command -v docker >/dev/null 2>&1 || { echo "docker-test.sh: docker is not installed"; exit 2; }
docker info >/dev/null 2>&1 || { echo "docker-test.sh: the docker daemon does not answer"; exit 2; }

INSIDE=$(cat <<'END_OF_INSIDE'
export DEBIAN_FRONTEND=noninteractive
cd /dtest; mkdir -p /tmp/out /tmp/in /run/cups
DEB=/opt/brother/Printers/MFC1910W
F=/usr/lib/cups/filter/brother_lpdwrapper_MFC1910W
MINE=/usr/share/ppd/brother/brother-MFC-1912WR-cups-en.ppd
fail=0
ok() { echo "  ok    $*"; }
bad() { echo "  FAIL  $*"; fail=$((fail + 1)); }
size_in() {                  # min max label
    local n; n=$(wc -c </tmp/out/test.prn 2>/dev/null || echo 0)
    if [ "${n:-0}" -ge "$1" ] && [ "${n:-0}" -le "$2" ]; then ok "$3: $n bytes of printer data"; else bad "$3: ${n:-0} bytes of printer data (expected $1 to $2)"; fi
}
wait_job() {
    local i
    for i in $(seq 1 60); do
        [ -z "$(lpstat -o 2>/dev/null)" ] && break
        sleep 1
    done
}
job() { rm -f /tmp/out/test.prn; "$@" >/dev/null 2>&1; wait_job; }

echo "== install with apt (pulls the dependencies) =="
apt-get update >/dev/null 2>&1 || bad "apt-get update"
apt-get install -y --no-install-recommends ./$(basename /dtest/brother-mfc1912wr_*.deb) >/tmp/apt.log 2>&1 \
    && ok "apt-get install" || { bad "apt-get install"; grep -E '^E:' /tmp/apt.log | head -5; }
[ "$(dpkg --audit | wc -l)" = 0 ] && ok "dpkg --audit is clean" || bad "dpkg --audit reports problems"
for f in "$F" "$MINE" $DEB/lpd/rawtobr3 $DEB/lpd/brprintconflsr3 /etc/sane.d/dll.d/brother4 /lib/udev/rules.d/59-brother-mfc1912wr.rules; do
    [ -e "$f" ] && ok "installed: $f" || bad "missing after the install: $f"
done
# with empty input and no files rawtobr3 ends with its own error, the status is 1;
# 126 and 127 mean the program did not start at all
$DEB/lpd/rawtobr3 </dev/null >/dev/null 2>&1; s=$?
case $s in
    126|127) bad "the 32-bit program rawtobr3 does not start, exit status $s (is libc6-i386 installed, does the kernel run 32-bit programs?)" ;;
    *) ok "the 32-bit program rawtobr3 starts (exit status $s with empty input)" ;;
esac

echo "== print through CUPS into a file =="
grep -q '^FileDevice Yes' /etc/cups/cups-files.conf || echo 'FileDevice Yes' >> /etc/cups/cups-files.conf
cupsd >/dev/null 2>&1; sleep 5
lpstat -r 2>/dev/null | grep -q running && ok "cupsd is running" || bad "cupsd does not run"
brother-mfc-setup net --ip 192.0.2.10 --name t-test --uri file:///tmp/out/test.prn >/tmp/setup.log 2>&1 \
    && ok "brother-mfc-setup created the queue" || { bad "brother-mfc-setup cannot create the queue"; cat /tmp/setup.log; }
lpstat -v 2>/dev/null | grep -q 'device for t-test' && ok "the queue is known to CUPS" || bad "CUPS does not know the queue"
grep -q '0 brother_lpdwrapper_MFC1910W"' /etc/cups/ppd/t-test.ppd 2>/dev/null \
    && ok "the queue uses our filter" || bad "the queue does not use our filter"
brother-mfc-setup page > /tmp/in/page.ps
gs -q -dNOPAUSE -dBATCH -sDEVICE=pdfwrite -sOutputFile=/tmp/in/page.pdf /tmp/in/page.ps >/dev/null 2>&1
printf 'Hello from the text job\nLine two\n' > /tmp/in/hello.txt
job brother-mfc-setup test --name t-test;        size_in 60000 140000 "test page (PostScript)"
job lp -d t-test -o media=A4 /tmp/in/page.pdf;   size_in 60000 140000 "PDF"
job lp -d t-test /tmp/in/hello.txt;              size_in 2000 60000 "plain text"
job lp -d t-test -o media=Letter /tmp/in/page.ps; size_in 60000 140000 "PostScript with the paper size Letter"

echo "== a failing job =="
mv /usr/bin/gs /usr/bin/gs.off
rm -f /tmp/out/test.prn
lp -d t-test /tmp/in/page.ps >/dev/null 2>&1
for i in $(seq 1 40); do grep -a -q 'conversion gave no page data' /var/log/cups/error_log && break; sleep 1; done
mv /usr/bin/gs.off /usr/bin/gs
cancel -a t-test >/dev/null 2>&1
grep -a -q 'conversion gave no page data' /var/log/cups/error_log && ok "the filter reports a job without a page" || bad "the filter did not report the job without a page"
[ ! -s /tmp/out/test.prn ] && ok "nothing was sent to the printer" || bad "an empty job was sent to the printer"
job lp -d t-test /tmp/in/page.ps;                 size_in 60000 140000 "the next job after the failure"

echo "== our filter against the original filter of Brother =="
mkdir -p /tmp/vendor
dpkg-deb -x /dtest/mfc1910wcupswrapper-3.0.1-1.i386.deb /tmp/vendor
dpkg-deb -x /dtest/mfc1910wlpr-3.0.1-1.i386.deb /tmp/vendor
VPPD=$(find /tmp/vendor -name '*.ppd' | head -1)
VW=$(find /tmp/vendor -name 'brother_lpdwrapper_*' | head -1)
for opt in "media=A4" "media=Letter" "media=A4 Resolution=300dpi"; do
    PPD=$MINE $F 1 root title 1 "$opt" </tmp/in/page.ps >/tmp/out/mine.prn 2>/tmp/out/mine.err
    PPD=$VPPD $VW 1 root title 1 "$opt" </tmp/in/page.ps >/tmp/out/vendor.prn 2>/dev/null
    if [ -s /tmp/out/mine.prn ] && cmp -s /tmp/out/mine.prn /tmp/out/vendor.prn; then ok "same bytes as the original filter: $opt ($(wc -c </tmp/out/mine.prn) bytes)"
    else bad "different from the original filter: $opt ($(wc -c </tmp/out/mine.prn) against $(wc -c </tmp/out/vendor.prn) bytes)"; fi
done

echo "== SANE, removal =="
SANE_DEBUG_DLL=3 scanimage -L 2>&1 | grep -q "adding backend .brother" && ok "SANE loads the backend brother4" || bad "SANE does not load the backend brother4"
brother-mfc-diag >/tmp/diag.log 2>&1 && ok "brother-mfc-diag: no failed checks" || { bad "brother-mfc-diag reports failed checks"; grep -E 'FAIL' /tmp/diag.log; }
apt-get purge -y brother-mfc1912wr >/dev/null 2>&1 && ok "the package is purged" || bad "the package cannot be purged"
[ ! -e "$F" ] && [ ! -e /etc/sane.d/dll.d/brother4 ] && [ ! -e /opt/brother ] && ok "nothing of the package is left after the purge" || bad "files are left after the purge"

echo "result: $([ "$fail" -eq 0 ] && echo ALL PASSED || echo "$fail FAILED")"
exit "$fail"
END_OF_INSIDE
)

echo "image: $IMAGE, package: $(basename "$DEB")"
docker rm -f "$NAME" >/dev/null 2>&1
docker run -d --name "$NAME" "$IMAGE" sleep infinity >/dev/null || { echo "docker-test.sh: cannot start the container"; exit 2; }
docker exec "$NAME" mkdir -p /dtest
docker cp "$DEB" "$NAME:/dtest/$(basename "$DEB")"
for v in "$ROOT"/vendor/mfc1910wlpr-*.deb "$ROOT"/vendor/mfc1910wcupswrapper-*.deb; do
    docker cp "$v" "$NAME:/dtest/$(basename "$v")"
done
docker exec "$NAME" bash -c "$INSIDE"
code=$?
docker rm -f "$NAME" >/dev/null 2>&1
exit "$code"
