#!/usr/bin/env python3
"""Build the brother-mfc1912wr package from vendor/ and src/.

    python3 tools/buildpkg.py             build dist/<package>_<version>_amd64.deb and dist/SHA256SUMS
    python3 tools/buildpkg.py --check     only check vendor/*.deb against vendor/manifest.json

Python 3.8 or newer, standard library only, runs on Linux and Windows.
The build is reproducible: the same sources give a byte-identical .deb.
Nothing from the vendor packages is executed; they are only read.
"""
import argparse
import calendar
import gzip
import hashlib
import io
import json
import lzma
import os
import re
import sys
import tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import debtool  # noqa: E402

PACKAGE = "brother-mfc1912wr"
VERSION = "1.0.2"
DEB_VERSION = "1.0.2-1"
ARCH = "amd64"
MAINTAINER = "Rmn-777 <romanml@yandex.ru>"
HOMEPAGE = "https://github.com/Rmn-777/brother-mfc1912wr-astra"
SOURCE_DATE_EPOCH = calendar.timegm((2026, 12, 12, 0, 0, 0))   # fixed on purpose
MODEL = "MFC1910W"

LPR = "mfc1910wlpr-3.0.1-1.i386.deb"
CUPS = "mfc1910wcupswrapper-3.0.1-1.i386.deb"
SCAN = "brscan4-0.4.11-1.amd64.deb"

P = "/opt/brother/Printers/" + MODEL
S = "/opt/brother/scanner/brscan4"
E = "/etc/opt/brother/scanner/brscan4"
DOC = "/usr/share/doc/" + PACKAGE

OWN_DIRS = [
    "/opt/brother",
    "/opt/brother/Printers",
    P,
    P + "/inf",
    P + "/lpd",
    P + "/cupswrapper",
    "/opt/brother/scanner",
    S,
    "/etc/opt/brother",
    "/etc/opt/brother/scanner",
    E,
    E + "/models4",
    # the snippet /etc/sane.d/dll.d/brother4 is a conffile: dpkg unpacks a conffile only
    # into an existing directory, so the package brings the directory itself
    "/etc/sane.d/dll.d",
    "/usr/share/ppd/brother",
    DOC,
    DOC + "/LICENSES",
]

DEPENDS = [
    "cups",
    "cups-filters",
    "ghostscript",
    "libc6-i386",
    "libavahi-client3",
    "libavahi-common3",
    "libsane1",
    "libusb-1.0-0",
    "sane-utils",
    "udev",
]

DESCRIPTION = """CUPS and SANE driver for Brother MFC-1912WR / MFC-1910W
 Repackages the official Brother Linux drivers (LPR/CUPSwrapper 3.0.1-1 and
 brscan4 0.4.11-1) for 64-bit Astra Linux SE 1.8 (Debian 12 package base):
 .
  * printing: CUPS filter and PPD; the Brother raster converter is a 32-bit
    Linux program and needs the libc6-i386 package;
  * scanning: 64-bit SANE backend "brother4" in the multiarch directory,
    enabled through /etc/sane.d/dll.d, udev rule for USB access;
  * tools: brother-mfc-diag (checks the installation and the device) and
    brother-mfc-setup (print queues, network scanners, test page).
 .
 The device is the composite USB device 04f9:035d and is known to the vendor
 drivers as "MFC-1910W". This is not an official Brother package."""


class BuildError(Exception):
    pass


def read_repo(rel):
    """Read a text file of this repository; CRLF line endings are not allowed on Linux."""
    data = open(os.path.join(ROOT, rel), "rb").read()
    if b"\r\n" in data:
        data = data.replace(b"\r\n", b"\n")
    if b"\r" in data:
        raise BuildError("%s contains a bare CR byte" % rel)
    return data


class Vendor:
    """The official Brother packages, read but never executed."""

    def __init__(self, check_only=False):
        self.dir = os.path.join(ROOT, "vendor")
        self.manifest = json.loads(read_repo("vendor/manifest.json").decode("utf-8"))
        self.debs = {}
        for pkg in self.manifest["packages"]:
            path = os.path.join(self.dir, pkg["file"])
            if not os.path.isfile(path):
                raise BuildError("vendor file is missing: %s (the files are in the repository; the source is written in THIRD-PARTY.md)" % path)
            data = open(path, "rb").read()
            digest = hashlib.sha256(data).hexdigest()
            if digest != pkg["sha256"] or len(data) != pkg["size"]:
                raise BuildError("%s does not match vendor/manifest.json: sha256 %s, size %d" % (
                    pkg["file"], digest, len(data)))
            if not check_only:
                self.debs[pkg["file"]] = debtool.read_deb(path)

    def member(self, debfile, path):
        """Content of a regular file inside a vendor package, by its absolute path."""
        name = "./" + path.lstrip("/")
        for entry in self.debs[debfile]["data"]:
            if entry["name"] == name:
                if entry["type"] not in (tarfile.REGTYPE, tarfile.AREGTYPE):
                    raise BuildError("%s in %s is not a regular file" % (name, debfile))
                return entry["data"]
        raise BuildError("%s is not found in %s" % (name, debfile))


class Tree:
    """Files of the package: path -> entry."""

    def __init__(self):
        self.entries = {}

    def _add(self, path, entry):
        if not path.startswith("/") or "//" in path or path.endswith("/") or "/../" in path:
            raise BuildError("bad path %r" % path)
        if path in self.entries:
            raise BuildError("duplicate path %s" % path)
        entry["path"] = path
        self.entries[path] = entry

    def file(self, path, data, mode, origin, modified=False):
        self._add(path, {"kind": "file", "data": data, "mode": mode,
                         "origin": origin, "modified": bool(modified)})

    def link(self, path, target):
        self._add(path, {"kind": "link", "target": target})

    def finish(self):
        for d in OWN_DIRS:
            self._add(d, {"kind": "dir", "mode": 0o755})
        # every link must point to a file of this package (relative or absolute)
        for e in self.entries.values():
            if e["kind"] != "link":
                continue
            t = e["target"]
            if t.startswith("/"):
                resolved = t
            else:
                resolved = os.path.normpath(os.path.join(os.path.dirname(e["path"]), t)).replace(os.sep, "/")
            if resolved not in self.entries:
                raise BuildError("link %s points outside the package (%s)" % (e["path"], t))
        return self.entries


def make_ppd(vendor_ppd):
    """The vendor PPD with the names of the device and one cupsFilter line."""
    text = vendor_ppd.decode("ascii")
    crlf = "\r\n" in text
    text = text.replace("\r\n", "\n")

    def replace_line(prefix, new_lines):
        nonlocal text
        lines = text.split("\n")
        hits = [i for i, line in enumerate(lines) if line.startswith(prefix)]
        if len(hits) != 1:
            raise BuildError("PPD: expected exactly one line starting with %r, found %d" % (prefix, len(hits)))
        lines[hits[0]:hits[0] + 1] = new_lines
        text = "\n".join(lines)

    replace_line('*PCFileName:', ['*PCFileName: "MFC1912W.PPD"'])
    replace_line('*Product:', ['*Product: "(Brother MFC-1910W series)"',
                               '*Product: "(Brother MFC-1912WR)"'])
    replace_line('*cupsFilter:    "application/vnd.cups-pdf', [])
    replace_line('*NickName:', ['*NickName: "Brother MFC-1912WR / MFC-1910W series for CUPS"'])
    replace_line('*ShortNickName:', ['*ShortNickName: "Brother MFC-1912WR"'])

    note = [
        "*% Modified for the brother-mfc1912wr package (2026-12):",
        "*%   - the device is also named MFC-1912WR (it reports itself as MFC-1910W on USB);",
        "*%   - the cupsFilter line for application/vnd.cups-pdf is removed: CUPS converts",
        "*%     PDF with pdftops first, the filter takes PostScript only.",
        "*%   *ModelName, *cupsModelNumber and the options are left as the vendor made them",
        "*%     (they are read by the vendor program brcupsconfig4).",
    ]
    lines = text.split("\n")
    if not lines[0].startswith("*PPD-Adobe:"):
        raise BuildError("PPD: unexpected first line %r" % lines[0])
    lines[1:1] = note
    out = "\n".join(lines)
    if crlf:
        out = out.replace("\n", "\r\n")
    return out.encode("ascii")


def tar_bytes(entries):
    """Deterministic tar archive (GNU format, root:root, fixed mtime) in dpkg order."""
    buf = io.BytesIO()
    order = sorted(entries.values(), key=lambda e: e["path"].rstrip("/") + "/")
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.GNU_FORMAT) as tf:
        for e in order:
            path = e["path"]
            if not re.fullmatch(r"[A-Za-z0-9_./+-]+", path):
                raise BuildError("unexpected characters in path %r" % path)
            ti = tarfile.TarInfo("./" + path.lstrip("/"))
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = "root"
            ti.mtime = SOURCE_DATE_EPOCH
            if e["kind"] == "dir":
                ti.type = tarfile.DIRTYPE
                ti.mode = e["mode"]
                tf.addfile(ti)
            elif e["kind"] == "link":
                ti.type = tarfile.SYMTYPE
                ti.mode = 0o777
                ti.linkname = e["target"]
                tf.addfile(ti)
            else:
                ti.type = tarfile.REGTYPE
                ti.mode = e["mode"]
                ti.size = len(e["data"])
                tf.addfile(ti, io.BytesIO(e["data"]))
    return buf.getvalue()


def control_bytes(tree, conffiles):
    """Deterministic control.tar.gz."""
    files = {
        "control": tree["control"],
        "conffiles": ("" + "".join(p + "\n" for p in conffiles)).encode("utf-8"),
        "postinst": tree["postinst"],
        "postrm": tree["postrm"],
    }
    entries = {}
    for name, data in files.items():
        entries["./" + name] = {"kind": "file", "data": data, "mode": 0o755 if name in ("postinst", "postrm") else 0o644}
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.GNU_FORMAT) as tf:
        for name in sorted(entries):
            e = entries[name]
            ti = tarfile.TarInfo(name)
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = "root"
            ti.mtime = SOURCE_DATE_EPOCH
            ti.mode = e["mode"]
            ti.size = len(e["data"])
            tf.addfile(ti, io.BytesIO(e["data"]))
    return gzip.compress(buf.getvalue(), compresslevel=9, mtime=0)


def collect(vendor):
    tree = Tree()
    v = vendor.member

    # ---- printing: vendor files, unmodified ---------------------------------
    tree.file(P + "/cupswrapper/brcupsconfig4", v(CUPS, P + "/cupswrapper/brcupsconfig4"), 0o755, "vendor:" + CUPS)
    tree.file(P + "/lpd/rawtobr3", v(LPR, P + "/lpd/rawtobr3"), 0o755, "vendor:" + LPR)
    # brcupsconfig4 calls brprintconflsr3 for every job to write the settings of the job
    # (paper size, resolution, ...) into the rc file; without it every job prints with defaults
    tree.file(P + "/lpd/brprintconflsr3", v(LPR, P + "/lpd/brprintconflsr3"), 0o755, "vendor:" + LPR)
    tree.file(P + "/lpd/filter_" + MODEL, v(LPR, P + "/lpd/filter_" + MODEL), 0o755, "vendor:" + LPR)
    tree.file(P + "/lpd/psconvert2", v(LPR, P + "/lpd/psconvert2"), 0o755, "vendor:" + LPR)
    for name in ("br" + MODEL + "func", "br" + MODEL + "rc", "paperinf"):
        tree.file(P + "/inf/" + name, v(LPR, P + "/inf/" + name), 0o644, "vendor:" + LPR)

    # ---- printing: our files -------------------------------------------------
    tree.file("/usr/lib/cups/filter/brother_lpdwrapper_" + MODEL,
              read_repo("src/cups/filter/brother_lpdwrapper_" + MODEL), 0o755, "src", modified=True)
    tree.file("/usr/share/ppd/brother/brother-MFC-1912WR-cups-en.ppd",
              make_ppd(v(CUPS, P + "/cupswrapper/brother-MFC1910W-cups-en.ppd")), 0o644, "vendor:" + CUPS, modified=True)

    # ---- scanning: vendor files, unmodified ---------------------------------
    libdir = "/usr/lib/x86_64-linux-gnu/sane"
    tree.file(libdir + "/libsane-brother4.so.1.0.7", v(SCAN, "/usr/lib64/sane/libsane-brother4.so.1.0.7"), 0o644, "vendor:" + SCAN)
    tree.link(libdir + "/libsane-brother4.so.1", "libsane-brother4.so.1.0.7")
    tree.link(libdir + "/libsane-brother4.so", "libsane-brother4.so.1")
    tree.file(S + "/brsaneconfig4", v(SCAN, S + "/brsaneconfig4"), 0o755, "vendor:" + SCAN)
    tree.file(S + "/brscan_cnetconfig", v(SCAN, S + "/brscan_cnetconfig"), 0o755, "vendor:" + SCAN)
    tree.link("/usr/bin/brsaneconfig4", S + "/brsaneconfig4")

    # configuration: real files under /etc (dpkg conffiles), linked from /opt
    conffiles = []
    for name in ("Brsane4.ini", "brsanenetdevice4.cfg"):
        tree.file(E + "/" + name, v(SCAN, S + "/" + name), 0o644, "vendor:" + SCAN)
        conffiles.append(E + "/" + name)
        tree.link(S + "/" + name, E + "/" + name)
    for entry in sorted(vendor.debs[SCAN]["data"], key=lambda x: x["name"]):
        m = re.fullmatch(r"\./" + re.escape(S.lstrip("/")) + r"/models4/(ext_\d+\.ini)", entry["name"])
        if m:
            tree.file(E + "/models4/" + m.group(1), entry["data"], 0o644, "vendor:" + SCAN)
            conffiles.append(E + "/models4/" + m.group(1))
    tree.link(S + "/models4", E + "/models4")

    # ---- scanning: our files -------------------------------------------------
    tree.file("/etc/sane.d/dll.d/brother4", read_repo("src/sane/dll.d/brother4"), 0o644, "src")
    conffiles.append("/etc/sane.d/dll.d/brother4")
    tree.file("/lib/udev/rules.d/59-brother-mfc1912wr.rules", read_repo("src/udev/59-brother-mfc1912wr.rules"), 0o644, "src")

    # ---- tools, manual pages, documentation ----------------------------------
    tree.file("/usr/bin/brother-mfc-setup", read_repo("src/bin/brother-mfc-setup"), 0o755, "src")
    tree.file("/usr/bin/brother-mfc-diag", read_repo("src/bin/brother-mfc-diag"), 0o755, "src")
    for src, dst in (("src/man/brother-mfc-setup.1", "man1/brother-mfc-setup.1"),
                     ("src/man/brother-mfc-diag.1", "man1/brother-mfc-diag.1"),
                     ("src/man/brother_lpdwrapper_MFC1910W.8", "man8/brother_lpdwrapper_MFC1910W.8")):
        tree.file("/usr/share/man/" + dst + ".gz", gzip.compress(read_repo(src), compresslevel=9, mtime=0), 0o644, src)
    tree.file(DOC + "/README.md", read_repo("README.md"), 0o644, "README.md")
    tree.file(DOC + "/THIRD-PARTY.md", read_repo("THIRD-PARTY.md"), 0o644, "THIRD-PARTY.md")
    tree.file(DOC + "/copyright", read_repo("debian/copyright"), 0o644, "debian/copyright")
    tree.file(DOC + "/changelog.Debian.gz", gzip.compress(read_repo("debian/changelog"), compresslevel=9, mtime=0), 0o644, "debian/changelog")
    for name in ("Brother-License-Agreement.txt", "GPL-2.0.txt"):
        tree.file(DOC + "/LICENSES/" + name, read_repo("LICENSES/" + name), 0o644, "LICENSES/" + name)

    entries = tree.finish()

    installed = sum(len(e["data"]) for e in entries.values() if e["kind"] == "file")
    control = "\n".join([
        "Package: " + PACKAGE,
        "Version: " + DEB_VERSION,
        "Architecture: " + ARCH,
        "Maintainer: " + MAINTAINER,
        "Installed-Size: " + str((installed + 1023 + 4096 * len(OWN_DIRS)) // 1024),
        "Depends: " + ", ".join(DEPENDS),
        "Suggests: fly-scan | sane, a2ps",
        "Section: utils",
        "Priority: optional",
        "Homepage: " + HOMEPAGE,
        "Description: " + DESCRIPTION,
        "",
    ]).encode("utf-8")
    return entries, control, conffiles, installed


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="only verify the vendor packages")
    args = ap.parse_args()

    vendor = Vendor(check_only=args.check)
    print("vendor packages: %d, sha256 and size match vendor/manifest.json" % len(vendor.manifest["packages"]))
    if args.check:
        return 0

    entries, control, conffiles, installed = collect(vendor)
    data_tar = lzma.compress(tar_bytes(entries), format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC64, preset=6)
    ctl_tar = control_bytes({
        "control": control,
        "postinst": read_repo("debian/postinst"),
        "postrm": read_repo("debian/postrm"),
    }, conffiles)
    deb = debtool.ar_build([
        ("debian-binary", "100644", b"2.0\n"),
        ("control.tar.gz", "100644", ctl_tar),
        ("data.tar.xz", "100644", data_tar),
    ])

    dist = os.path.join(ROOT, "dist")
    os.makedirs(dist, exist_ok=True)
    name = "%s_%s_%s.deb" % (PACKAGE, DEB_VERSION, ARCH)
    out = os.path.join(dist, name)
    with open(out, "wb") as f:
        f.write(deb)
    digest = hashlib.sha256(deb).hexdigest()
    with open(os.path.join(dist, "SHA256SUMS"), "w", encoding="utf-8", newline="\n") as f:
        f.write("%s  %s\n" % (digest, name))

    manifest = {
        "package": PACKAGE, "version": DEB_VERSION, "architecture": ARCH,
        "deb": name, "sha256": digest, "size": len(deb),
        "source_date_epoch": SOURCE_DATE_EPOCH,
        "vendor": [{"file": p["file"], "version": p["version"], "sha256": p["sha256"]} for p in vendor.manifest["packages"]],
        "conffiles": sorted(conffiles),
        "files": [
            {"path": e["path"], "kind": e["kind"], "mode": "%04o" % e.get("mode", 0) if e["kind"] != "link" else None,
             "target": e.get("target"), "sha256": hashlib.sha256(e["data"]).hexdigest() if e["kind"] == "file" else None,
             "size": len(e["data"]) if e["kind"] == "file" else None,
             "origin": e.get("origin"), "vendor_modified": e.get("modified")}
            for e in sorted(entries.values(), key=lambda x: x["path"])
        ],
    }
    with open(os.path.join(dist, PACKAGE + ".manifest.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=1, ensure_ascii=False)
        f.write("\n")

    n_vendor = sum(1 for e in entries.values() if e.get("origin", "").startswith("vendor:") and not e.get("modified"))
    n_modified = sum(1 for e in entries.values() if e.get("modified"))
    n_own = sum(1 for e in entries.values() if e["kind"] == "file" and not e.get("origin", "").startswith("vendor:"))
    print("built %s" % os.path.relpath(out, ROOT).replace(os.sep, "/"))
    print("  size %d bytes, sha256 %s" % (len(deb), digest))
    print("  files: %d vendor files unmodified, %d vendor files modified, %d own files, %d links, %d directories" % (
        n_vendor, n_modified, n_own,
        sum(1 for e in entries.values() if e["kind"] == "link"),
        sum(1 for e in entries.values() if e["kind"] == "dir")))
    print("  conffiles: %d, installed data: %d bytes" % (len(conffiles), installed))
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        sys.exit(main())
    except BuildError as exc:
        print("build error: %s" % exc, file=sys.stderr)
        sys.exit(1)
