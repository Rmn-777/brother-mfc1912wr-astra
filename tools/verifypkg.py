#!/usr/bin/env python3
"""Static verification of the built brother-mfc1912wr package.

    python3 tools/verifypkg.py [--astra-lists FILE ...] [--shellcheck PATH] [deb]

Checks the archive, the control files, permissions, the ELF binaries, the SANE,
udev and CUPS wiring, the origin of every file (vendor or own), the build
manifest and, when package lists of Astra Linux are given, that every
dependency exists there.  Nothing from the package is executed.  Skipped
checks are reported as [SKIP] and never counted as passed.
Exit code 1 when a check failed.
"""
import argparse
import difflib
import fnmatch
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import debtool  # noqa: E402

PACKAGE = "brother-mfc1912wr"
MODEL = "MFC1910W"
P = "/opt/brother/Printers/" + MODEL
S = "/opt/brother/scanner/brscan4"
E = "/etc/opt/brother/scanner/brscan4"
LIB = "/usr/lib/x86_64-linux-gnu/sane"
FILTER = "/usr/lib/cups/filter/brother_lpdwrapper_" + MODEL
PPD = "/usr/share/ppd/brother/brother-MFC-1912WR-cups-en.ppd"
DLLD = "/etc/sane.d/dll.d/brother4"
UDEV = "/lib/udev/rules.d/59-brother-mfc1912wr.rules"
DOC = "/usr/share/doc/brother-mfc1912wr"

# which package of Astra Linux 1.8 provides the shared libraries the binaries need
LIB_PROVIDER = {
    "libc.so.6": "libc6", "libpthread.so.0": "libc6", "libm.so.6": "libc6", "libdl.so.2": "libc6",
    "libavahi-client.so.3": "libavahi-client3", "libavahi-common.so.3": "libavahi-common3",
}
ASTRA_GLIBC = (2, 36)

# literal system paths used by the own scripts that do not belong to the package
SYSTEM_PATHS = {
    "/lib/ld-linux.so.2", "/lib32/ld-linux.so.2", "/usr/lib/ld-linux.so.2", "/usr/lib32/ld-linux.so.2",
    "/tmp", "/etc/sane.d/dll.conf", "/etc/sane.d/dll.d", "/run/udev/control", "/lib64/ld-linux-x86-64.so.2",
    "/var/lib/brother-mfc1912wr", "/sys/bus/usb/devices", "/etc/cups/ppd",
    "/etc/astra_version", "/etc/astra/build_version", "/etc/lsb-release",
}
# directories of the system that the scripts look at but never install into
SYSTEM_PREFIXES = ("/boot", "/dev", "/sys", "/run", "/proc", "/tmp", "/bin")

VENDOR_MEMBER = {        # file in our package -> (vendor deb, path inside the vendor package)
    P + "/cupswrapper/brcupsconfig4": ("mfc1910wcupswrapper-3.0.1-1.i386.deb", P + "/cupswrapper/brcupsconfig4"),
    P + "/lpd/rawtobr3": ("mfc1910wlpr-3.0.1-1.i386.deb", P + "/lpd/rawtobr3"),
    P + "/lpd/brprintconflsr3": ("mfc1910wlpr-3.0.1-1.i386.deb", P + "/lpd/brprintconflsr3"),
    P + "/lpd/filter_" + MODEL: ("mfc1910wlpr-3.0.1-1.i386.deb", P + "/lpd/filter_" + MODEL),
    P + "/lpd/psconvert2": ("mfc1910wlpr-3.0.1-1.i386.deb", P + "/lpd/psconvert2"),
    P + "/inf/br" + MODEL + "func": ("mfc1910wlpr-3.0.1-1.i386.deb", P + "/inf/br" + MODEL + "func"),
    P + "/inf/br" + MODEL + "rc": ("mfc1910wlpr-3.0.1-1.i386.deb", P + "/inf/br" + MODEL + "rc"),
    P + "/inf/paperinf": ("mfc1910wlpr-3.0.1-1.i386.deb", P + "/inf/paperinf"),
    LIB + "/libsane-brother4.so.1.0.7": ("brscan4-0.4.11-1.amd64.deb", "/usr/lib64/sane/libsane-brother4.so.1.0.7"),
    S + "/brsaneconfig4": ("brscan4-0.4.11-1.amd64.deb", S + "/brsaneconfig4"),
    S + "/brscan_cnetconfig": ("brscan4-0.4.11-1.amd64.deb", S + "/brscan_cnetconfig"),
    E + "/Brsane4.ini": ("brscan4-0.4.11-1.amd64.deb", S + "/Brsane4.ini"),
    E + "/brsanenetdevice4.cfg": ("brscan4-0.4.11-1.amd64.deb", S + "/brsanenetdevice4.cfg"),
}
VENDOR_PPD = ("mfc1910wcupswrapper-3.0.1-1.i386.deb", P + "/cupswrapper/brother-MFC1910W-cups-en.ppd")
VENDOR_FILTER = ("mfc1910wcupswrapper-3.0.1-1.i386.deb", P + "/cupswrapper/brother_lpdwrapper_" + MODEL)

# the only differences between the vendor PPD and ours
PPD_REMOVED = [
    '*PCFileName: "MFC1910W.PPD"',
    '*cupsFilter:    "application/vnd.cups-pdf 0 brother_lpdwrapper_MFC1910W"',
    '*NickName: "Brother MFC-1910W for CUPS "',
    '*ShortNickName: "Brother MFC-1910W"',
]
PPD_ADDED = [
    '*PCFileName: "MFC1912W.PPD"',
    '*Product: "(Brother MFC-1912WR)"',
    '*NickName: "Brother MFC-1912WR / MFC-1910W series for CUPS"',
    '*ShortNickName: "Brother MFC-1912WR"',
    "*% Modified for the brother-mfc1912wr package (2026-12):",
    "*%   - the device is also named MFC-1912WR (it reports itself as MFC-1910W on USB);",
    "*%   - the cupsFilter line for application/vnd.cups-pdf is removed: CUPS converts",
    "*%     PDF with pdftops first, the filter takes PostScript only.",
    "*%   *ModelName, *cupsModelNumber and the options are left as the vendor made them",
    "*%     (they are read by the vendor program brcupsconfig4).",
]

counts = {"ok": 0, "fail": 0, "skip": 0}


def ok(msg):
    counts["ok"] += 1
    print("  [ OK ] %s" % msg)


def bad(msg):
    counts["fail"] += 1
    print("  [FAIL] %s" % msg)


def skip(msg):
    counts["skip"] += 1
    print("  [SKIP] %s" % msg)


def check(cond, msg):
    ok(msg) if cond else bad(msg)


def sect(title):
    print("\n== %s ==" % title)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def parse_control(text):
    fields, key = [], None
    for line in text.split("\n"):
        if line[:1] in (" ", "\t") and key:
            fields[-1][1].append(line[1:])
        elif ":" in line:
            key, _, val = line.partition(":")
            fields.append([key.strip(), [val.strip()]])
        elif line == "":
            break
    return dict((k, "\n".join(v)) for k, v in fields)


def read_packages(path):
    """Debian Packages format -> set of package names."""
    names = set()
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("Package:"):
                names.add(line.split(":", 1)[1].strip())
    return names


def shell_syntax(data, shell, label):
    exe = shutil.which(shell)
    if not exe:
        skip("%s: %s is not available for a syntax check" % (label, shell))
        return
    res = subprocess.run([exe, "-n"], input=data, capture_output=True)
    if res.returncode == 0:
        ok("syntax of %s (%s -n)" % (label, shell))
    else:
        bad("syntax of %s (%s -n): %s" % (label, shell, res.stderr.decode("utf-8", "replace").strip()))


def copyright_files_patterns(text):
    """Patterns of all 'Files:' fields of a DEP-5 copyright file."""
    stanzas, cur, in_files = [], None, False
    for line in text.split("\n"):
        if line.startswith("Files:"):
            if cur is not None:
                stanzas.append(cur)
            cur, in_files = line[6:].split(), True
        elif in_files and line.startswith(" ") and line.strip():
            cur += line.split()
        elif not line.startswith(" ") and line.strip():
            in_files = False
    if cur is not None:
        stanzas.append(cur)
    return stanzas


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("deb", nargs="?")
    # may be given once with several files or several times; the package path goes first or after a lone "--"
    ap.add_argument("--astra-lists", nargs="+", action="extend", default=[], help="files in Debian Packages format (Astra Linux 1.8)")
    ap.add_argument("--shellcheck", help="path of the shellcheck program (optional)")
    ap.add_argument("--no-manifest", action="store_true", help="do not check the build manifest (used by tools/selftest.py)")
    args = ap.parse_args()

    dist = os.path.join(ROOT, "dist")
    deb_path = args.deb or os.path.join(dist, "brother-mfc1912wr_1.0.2-1_amd64.deb")
    raw = open(deb_path, "rb").read()
    print("verifying %s (%d bytes)" % (os.path.basename(deb_path), len(raw)))

    # ---------------------------------------------------------------- archive
    sect("archive")
    members = debtool.ar_read(raw)
    bodies = dict((m[0], m[2]) for m in members)
    check([m[0] for m in members] == ["debian-binary", "control.tar.gz", "data.tar.xz"],
          "ar members in the dpkg order: %s" % [m[0] for m in members])
    check(bodies.get("debian-binary") == b"2.0\n", "debian-binary is 2.0")
    deb = debtool.read_deb(deb_path)
    check(deb.get("control_comp") == "tar.gz" and deb.get("data_comp") == "tar.xz", "control.tar.gz and data.tar.xz are read back")
    ctl_entries = deb["control"]
    ctl_files = dict((e["name"][2:], e.get("data", b"")) for e in ctl_entries
                     if e["type"] in (tarfile.REGTYPE, tarfile.AREGTYPE))
    ctl_mode = dict((e["name"][2:], e["mode"]) for e in ctl_entries)
    data = dict(("/" + e["name"][2:], e) for e in deb["data"] if e["name"].startswith("./"))
    files = dict((p, e["data"]) for p, e in data.items() if e["type"] in (tarfile.REGTYPE, tarfile.AREGTYPE))
    links = dict((p, e["linkname"]) for p, e in data.items() if e["type"] == tarfile.SYMTYPE)
    check(len(ctl_files) == len(ctl_entries) and len(data) == len(deb["data"]),
          "every entry has the form ./path (%d control entries, %d data entries)" % (len(ctl_entries), len(data)))
    mtimes = set(e["mtime"] for e in ctl_entries + deb["data"])
    check(len(mtimes) == 1 and all(e["uid"] == 0 and e["gid"] == 0 and e["uname"] == "root" and e["gname"] == "root"
                                   for e in ctl_entries + deb["data"]),
          "all entries are root:root with one fixed timestamp (reproducible build)")
    check(all(e["type"] in (tarfile.REGTYPE, tarfile.AREGTYPE, tarfile.DIRTYPE, tarfile.SYMTYPE) for e in deb["data"]),
          "data.tar.xz holds only regular files, directories and symlinks")

    # ---------------------------------------------------------------- control
    sect("control")
    ctl = parse_control(ctl_files["control"].decode("utf-8"))
    for key in ("Package", "Version", "Architecture", "Maintainer", "Installed-Size", "Depends",
                "Section", "Priority", "Homepage", "Description"):
        check(key in ctl, "control has the field %s" % key)
    check(re.fullmatch(r"[a-z0-9][a-z0-9+.-]+", ctl.get("Package", "x")) is not None, "package name %r" % ctl.get("Package"))
    check(re.fullmatch(r"\d+(\.\d+)*(-[A-Za-z0-9+.~]+)?", ctl.get("Version", "x")) is not None, "version %r" % ctl.get("Version"))
    check(ctl.get("Architecture") == "amd64", "architecture %s" % ctl.get("Architecture"))
    check(re.fullmatch(r"[^<>]+ <[^<>@]+@[^<>]+>", ctl.get("Maintainer", "x")) is not None, "maintainer %r" % ctl.get("Maintainer"))
    raw_lines = ctl_files["control"].decode("utf-8").split("\n")
    start = [i for i, l in enumerate(raw_lines) if l.startswith("Description:")]
    check(len(start) == 1, "the Description field is given once")
    if start:
        i = start[0] + 1
        first = raw_lines[start[0]][len("Description: "):]
        while i < len(raw_lines) and raw_lines[i].startswith(" "):
            i += 1
        check(all(not l for l in raw_lines[i:]), "Description is the last field of the control file, every continuation line starts with a space (%d lines)" % (i - start[0]))
        check(bool(first.strip()), "the first line of the description is not empty")
        check(len(first) <= 70, "first line of the description is %d characters long (limit 70)" % len(first))
    check("\t" not in ctl_files["control"].decode("utf-8"), "no tab characters in control")
    total = sum(len(v) for v in files.values())
    check(int(ctl.get("Installed-Size", "0")) * 1024 >= total, "Installed-Size %s KiB covers the file data (%d bytes)" % (ctl.get("Installed-Size"), total))
    depends = [d.strip() for d in ctl.get("Depends", "").split(",") if d.strip()]
    for d in depends:
        check(re.fullmatch(r"[a-z0-9][a-z0-9+.-]*", d) is not None, "Depends names the package %s without a version clause" % d)
    print("  Depends: %s" % ", ".join(depends))

    conffiles = [l for l in ctl_files.get("conffiles", b"").decode("utf-8").split("\n") if l]
    check(conffiles == sorted(conffiles) and len(conffiles) == len(set(conffiles)), "conffiles are sorted and unique (%d)" % len(conffiles))
    check(all(re.fullmatch(r"/etc/[A-Za-z0-9_./-]+", c) for c in conffiles), "conffiles are clean paths under /etc")
    check(all(c in files for c in conffiles), "every conffile is a regular file of the package")
    check(all(data[c]["mode"] == 0o644 for c in conffiles if c in files), "every conffile has mode 0644")
    check(sorted(set(conffiles)) == sorted([E + "/Brsane4.ini", E + "/brsanenetdevice4.cfg", DLLD] + [p for p in files if p.startswith(E + "/models4/")]),
          "the conffiles are exactly the scanner configuration and the SANE snippet")

    # ------------------------------------------------------ maintainer scripts
    sect("maintainer scripts")
    check(set(ctl_files) == {"control", "conffiles", "postinst", "postrm"}, "control.tar.gz holds: %s" % sorted(ctl_files))
    for name in ("postinst", "postrm"):
        body = ctl_files.get(name, b"")
        check(ctl_mode.get(name) == 0o755, "%s has mode 0755" % name)
        check(body.startswith(b"#!/bin/sh\n"), "%s starts with #!/bin/sh" % name)
        check(b"\r" not in body, "%s has no CR bytes" % name)
        shell_syntax(body, "sh", name)

    # ------------------------------------------------------------------ data
    sect("files and permissions")
    problems = []
    for path, e in sorted(data.items()):
        if "//" in path or "/../" in path or path.endswith("/..") or not re.fullmatch(r"/[A-Za-z0-9_./+-]+", path):
            problems.append("bad path %s" % path)
        if e["type"] == tarfile.DIRTYPE:
            if e["mode"] != 0o755:
                problems.append("directory %s has mode %04o" % (path, e["mode"]))
        elif e["type"] in (tarfile.REGTYPE, tarfile.AREGTYPE):
            if e["mode"] not in (0o644, 0o755):
                problems.append("file %s has mode %04o" % (path, e["mode"]))
        if not path.endswith(("/", " brother4")) and path in files and data[path]["mode"] & 0o022:
            problems.append("file %s is writable by group or others" % path)
    check(not problems, "paths are clean, directories are 0755, files are 0644 or 0755, nothing is writable by group or others%s" %
          ("" if not problems else ": " + "; ".join(problems)))
    for path in FILTER, "/usr/bin/brother-mfc-setup", "/usr/bin/brother-mfc-diag":
        check(path in files and data[path]["mode"] == 0o755, "%s is in the package with mode 0755" % path)
    scripts = dict((p, d) for p, d in files.items() if d.startswith(b"#!"))
    check(sorted(scripts) == sorted([FILTER, "/usr/bin/brother-mfc-setup", "/usr/bin/brother-mfc-diag",
                                      P + "/lpd/filter_" + MODEL, P + "/lpd/psconvert2"]),
          "the package holds exactly 5 scripts: the 3 own ones and the 2 vendor scripts")
    for path, body in sorted(scripts.items()):
        first = body.split(b"\n", 1)[0]
        check(first in (b"#!/bin/sh", b"#! /bin/sh", b"#!/bin/bash"), "interpreter of %s is %s" % (path, first.decode()))
        check(data[path]["mode"] == 0o755, "script %s is executable" % path)
        check(b"\r" not in body, "script %s has no CR bytes" % path)
        shell_syntax(body, "bash" if first == b"#!/bin/bash" else "sh", path)
    for path, target in sorted(links.items()):
        resolved = target if target.startswith("/") else os.path.normpath(os.path.join(os.path.dirname(path), target)).replace(os.sep, "/")
        check(resolved in data, "symlink %s -> %s points to an entry of the package" % (path, target))
    expected_links = {
        LIB + "/libsane-brother4.so.1": "libsane-brother4.so.1.0.7",
        LIB + "/libsane-brother4.so": "libsane-brother4.so.1",
        "/usr/bin/brsaneconfig4": S + "/brsaneconfig4",
        S + "/Brsane4.ini": E + "/Brsane4.ini",
        S + "/brsanenetdevice4.cfg": E + "/brsanenetdevice4.cfg",
        S + "/models4": E + "/models4",
    }
    check(links == expected_links, "the package holds exactly the %d expected symlinks" % len(expected_links))

    # ---------------------------------------------------------------- vendor
    sect("vendor files")
    vendor_dir = os.path.join(ROOT, "vendor")
    manifest = json.load(open(os.path.join(vendor_dir, "manifest.json"), encoding="utf-8"))
    vdebs = {}
    for pkg in manifest["packages"]:
        body = open(os.path.join(vendor_dir, pkg["file"]), "rb").read()
        check(sha256(body) == pkg["sha256"] and len(body) == pkg["size"], "vendor %s matches the sha256 in vendor/manifest.json" % pkg["file"])
        vdebs[pkg["file"]] = dict(("/" + e["name"][2:], e.get("data", b""))
                                  for e in debtool.read_deb(os.path.join(vendor_dir, pkg["file"]))["data"]
                                  if e["type"] in (tarfile.REGTYPE, tarfile.AREGTYPE))
    n_same, diffs = 0, []
    same = dict(VENDOR_MEMBER)
    for name in files:
        if name.startswith(E + "/models4/"):
            same[name] = ("brscan4-0.4.11-1.amd64.deb", S + "/models4/" + name.rsplit("/", 1)[1])
    for path, (vdeb, vpath) in sorted(same.items()):
        if vpath in vdebs[vdeb] and files.get(path) == vdebs[vdeb][vpath]:
            n_same += 1
        else:
            diffs.append(path)
    check(not diffs and n_same == len(same), "%d files are byte-identical to the vendor files%s" % (n_same, "" if not diffs else ", differ: " + ", ".join(diffs)))
    vendor_elf = dict((p, d) for p, d in vdebs[VENDOR_PPD[0]].items() if d[:4] == b"\x7fELF")
    vendor_elf.update((p, d) for p, d in vdebs["mfc1910wlpr-3.0.1-1.i386.deb"].items() if d[:4] == b"\x7fELF")
    for vpath, vdata in sorted(vendor_elf.items()):
        if vpath in (P + "/inf/braddprinter", P + "/inf/setupPrintcap"):
            check(vpath not in files, "not included (lpd printing system only): %s" % vpath)
    for label, ours, vendor in (("PPD", PPD, VENDOR_PPD), ("CUPS filter", FILTER, VENDOR_FILTER)):
        vdata = vdebs[vendor[0]][vendor[1]]
        check(files[ours] != vdata, "the %s differs from the vendor file" % label)
        check(b"Copyright Brother Industries" in files[ours], "the %s keeps the copyright notice of Brother" % label)
    for vpath in ("/opt/brother/scanner/brscan4/brscan_gnetconfig", "/opt/brother/scanner/brscan4/setupSaneScan4", "/opt/brother/scanner/brscan4/udev_config.sh"):
        check(vpath not in files, "not included: %s" % vpath)

    sect("PPD")
    ppd = files[PPD].decode("ascii")
    vendor_ppd = vdebs[VENDOR_PPD[0]][VENDOR_PPD[1]].decode("ascii")
    diff = [l for l in difflib.unified_diff(vendor_ppd.split("\n"), ppd.split("\n"), lineterm="", n=0)
            if l[:1] in "+-" and not l.startswith(("+++", "---"))]
    removed = sorted(l[1:] for l in diff if l.startswith("-"))
    added = sorted(l[1:] for l in diff if l.startswith("+"))
    check(removed == sorted(PPD_REMOVED), "PPD: exactly the %d expected lines are removed" % len(PPD_REMOVED))
    check(added == sorted(PPD_ADDED), "PPD: exactly the %d expected lines are added, nothing else is changed" % len(PPD_ADDED))
    check(ppd.startswith("*PPD-Adobe: \"4.3\"\n"), "PPD starts with *PPD-Adobe: 4.3")
    check('*cupsFilter:    "application/vnd.cups-postscript 0 brother_lpdwrapper_%s"' % MODEL in ppd, "PPD names the CUPS filter for PostScript")
    check(re.search(r"^\*cupsFilter:.*vnd-cups-pdf", ppd, re.M) is None, "PPD has no cupsFilter directive for PDF")
    pc = re.search(r'^\*PCFileName: "([^"]+)"$', ppd, re.M)
    check(pc is not None and re.fullmatch(r"[A-Z0-9_]{1,8}\.PPD", pc.group(1)) is not None, "PCFileName is %s" % (pc.group(1) if pc else None))
    check('*DefaultPageSize: A4' in ppd and '*DefaultResolution: 600dpi' in ppd, "default page size A4, default resolution 600 dpi")
    check('*ModelName: "MFC-1910W"' in ppd and '*cupsModelNumber:       72' in ppd, "ModelName and cupsModelNumber are left as the vendor made them")
    check(ppd.count("\n*OpenUI") == vendor_ppd.count("\n*OpenUI") and "*CloseUI" in ppd, "all %d options of the vendor PPD are present" % (ppd.count("\n*OpenUI")))

    # ------------------------------------------------------------------- ELF
    sect("ELF binaries")
    expect = {
        P + "/cupswrapper/brcupsconfig4": ("ELF32", "x86"),
        P + "/lpd/rawtobr3": ("ELF32", "x86"),
        P + "/lpd/brprintconflsr3": ("ELF32", "x86"),
        LIB + "/libsane-brother4.so.1.0.7": ("ELF64", "x86-64"),
        S + "/brsaneconfig4": ("ELF64", "x86-64"),
        S + "/brscan_cnetconfig": ("ELF64", "x86-64"),
    }
    found, needed = set(), set()
    for path, body in sorted(files.items()):
        if body[:4] != b"\x7fELF":
            continue
        found.add(path)
        if path not in expect:
            bad("unexpected ELF file %s" % path)
            continue
        name = path.rsplit("/", 1)[1]
        summ = debtool.elf_summary(debtool.parse_elf(body))
        cls, machine = expect[path]
        check((summ["class"], summ["machine"]) == (cls, machine), "%s is a %s %s binary" % (name, summ["class"], summ["machine"]))
        if summ["max_glibc"]:
            check(tuple(int(x) for x in summ["max_glibc"][6:].split(".")) <= ASTRA_GLIBC, "%s needs glibc %s at most (Astra 1.8 has 2.36)" % (name, summ["max_glibc"]))
        loader = "/lib/ld-linux.so.2" if cls == "ELF32" else "/lib64/ld-linux-x86-64.so.2"
        check(summ["interp"] in (loader, None), "%s loads with %s" % (name, summ["interp"]))
        needed |= set(summ["needed"])
    check(found == set(expect), "the package holds exactly the %d expected ELF files" % len(expect))
    for lib in sorted(needed):
        check(lib in LIB_PROVIDER, "library %-20s is provided by the Astra package %s" % (lib, LIB_PROVIDER.get(lib, "?")))
    backend = files[LIB + "/libsane-brother4.so.1.0.7"]
    check(b"sane_init" in backend and b"brother4" in backend and b"libusb-1.0.so.0" in backend, "the backend exports sane_init, is called brother4 and loads libusb-1.0 at run time")

    # ------------------------------------------------------- SANE, udev, CUPS
    sect("SANE, udev and CUPS wiring")
    check(b"\nbrother4\n" in b"\n" + files.get(DLLD, b""), "%s enables the backend brother4" % DLLD)
    dll_dir = DLLD.rsplit("/", 1)[0]
    check(dll_dir in data and data[dll_dir]["type"] == tarfile.DIRTYPE,
          "the package ships the directory of the SANE snippet (dpkg unpacks a conffile only into an existing directory)")
    for script in ("postinst", "postrm"):
        if script in ctl_files:
            body = ctl_files[script].decode("utf-8")
            check("[ -d /run/udev/control" not in body and "[ -e /run/udev/control" in body,
                  "%s tests the udev socket with -e, it is not a directory" % script)
    rule = files.get(UDEV, b"").decode("utf-8")
    active = [l for l in rule.split("\n") if l.strip() and not l.startswith("#")]
    check(len(active) == 5 and active[-1] == "LABEL=\"brother_mfc1912wr_end\"" and all('GOTO="brother_mfc1912wr_end"' in l for l in active[:2]),
          "udev rule: 2 guard lines, 2 rules, one label (%d active lines)" % len(active))
    check('ATTRS{idVendor}=="04f9", ATTRS{idProduct}=="035d", ENV{libsane_matched}="yes"' in rule, "udev rule matches the device 04f9:035d and sets libsane_matched")
    check('ENV{DEVTYPE}=="usb_device", ATTRS{idVendor}=="04f9", ATTRS{idProduct}=="035d", TAG+="uaccess"' in rule,
          "udev rule: access for the active local session")
    # the CUPS backend "usb" runs as the user lp and needs the group lp that the system gives to
    # printer devices; a GROUP or MODE here takes it away (the defect of version 1.0.0-1)
    check(not [l for l in active if re.search(r"\b(OWNER|GROUP|MODE)=", l)],
          "udev rule does not set owner, group or mode of the device node")
    # CUPS 2.4 refuses a file path given to -m ("cups-driverd failed to get PPD file");
    # -P makes lpadmin send the file itself, which is what the original installer of Brother uses
    setup = files.get("/usr/bin/brother-mfc-setup", b"").decode("utf-8")
    check('-P "$PPD"' in setup and '-m "$PPD"' not in setup,
          "brother-mfc-setup gives the PPD file to lpadmin with -P, not with -m")
    models = b"".join(files[p] for p in sorted(files) if p.startswith(E + "/models4/"))
    check(len([p for p in files if p.startswith(E + "/models4/")]) == 27, "27 model tables of brscan4 are in the package")
    check(b'0x035d,213,1,"MFC-1910W",133,4\n' in models, 'the model table of brscan4 has the line 0x035d,213,1,"MFC-1910W"')
    check(files[E + "/models4/ext_12.ini"].count(b"0x035d") == 1, "the id 0x035d is listed exactly once")
    check(not [p for p in files if p.startswith("/usr/lib64/")], "nothing is installed into /usr/lib64 (SANE 1.2.1 does not look there)")

    sect("paths used by the own scripts")
    own = [FILTER, "/usr/bin/brother-mfc-setup", "/usr/bin/brother-mfc-diag"] + [n for n in ("postinst", "postrm") if n in ctl_files]
    unknown = set()
    for path in own:
        body = (files.get(path) or ctl_files.get(path)).decode("utf-8")
        for line in body.split("\n"):
            code = line.split("#", 1)[0] if not path.endswith("postinst") and not path.endswith("postrm") else line
            for m in re.finditer(r"(?<![\w$.{])/((?:lib32|lib64|opt|usr|etc|lib|var|boot|dev|run|sys|bin|tmp)(?:/[A-Za-z0-9_.-]+)*)", code):
                found_path = ("/" + m.group(1)).rstrip("/_.")
                if found_path in data or found_path in SYSTEM_PATHS or found_path.startswith(SYSTEM_PREFIXES + tuple(p + "/" for p in SYSTEM_PREFIXES)):
                    continue
                # a shell variable is appended: the literal part may also be the start of a file of the package
                if code[m.end():m.end() + 1] == "$" and any(p.startswith(found_path) for p in data):
                    continue
                unknown.add("%s uses %s" % (path, found_path))
    check(not unknown, "every literal absolute path in the own scripts is a file of the package (or the start of one, if a variable follows), a system path listed in the verifier, or a path the package creates%s" %
          ("" if not unknown else ": " + "; ".join(sorted(unknown))))

    sect("documentation and licenses")
    for path in sorted(files):
        body = files[path]
        if path.endswith(".gz"):
            try:
                inner = gzip.decompress(body)
            except Exception as exc:  # noqa: BLE001
                bad("cannot decompress %s: %s" % (path, exc))
                continue
            if "/man/" in path:
                check(inner.startswith(b".TH "), "%s is a manual page" % path)
            else:
                check(inner.startswith(PACKAGE.encode("ascii") + b" ("), "%s is the Debian changelog of %s" % (path, PACKAGE))
        elif not body.startswith(b"\x7fELF") and b"\x00" not in body:
            try:
                body.decode("utf-8")
            except UnicodeDecodeError:
                bad("%s is not valid UTF-8" % path)
    repo_file = lambda rel: open(os.path.join(ROOT, rel), "rb").read().replace(b"\r\n", b"\n")  # noqa: E731
    check(files.get(DOC + "/LICENSES/Brother-License-Agreement.txt") == repo_file("LICENSES/Brother-License-Agreement.txt"),
          "the Brother license text is shipped unchanged")
    check(files.get(DOC + "/LICENSES/GPL-2.0.txt") == repo_file("LICENSES/GPL-2.0.txt"), "the text of the GPL version 2 is shipped unchanged")
    check(b"Independent JPEG Group" in files.get(DOC + "/copyright", b"") and b"Independent JPEG Group" in files.get(DOC + "/THIRD-PARTY.md", b""),
          "the notice of the Independent JPEG Group is kept in the package")
    for rel, dst in (("README.md", DOC + "/README.md"), ("THIRD-PARTY.md", DOC + "/THIRD-PARTY.md"), ("debian/copyright", DOC + "/copyright")):
        check(files.get(dst) == repo_file(rel), "%s is in the package, same as in the repository" % rel)
    patterns = copyright_files_patterns(files[DOC + "/copyright"].decode("utf-8"))
    uncovered = [p.lstrip("/") for p, e in sorted(data.items())
                 if e["type"] in (tarfile.REGTYPE, tarfile.AREGTYPE)
                 and not any(fnmatch.fnmatchcase(p.lstrip("/"), pat) for st in patterns for pat in st)]
    check(len(patterns) == 6 and not uncovered, "every one of the %d files belongs to a stanza of the copyright file%s" %
          (len(files), "" if not uncovered else "; uncovered: " + ", ".join(uncovered)))
    copy = files[DOC + "/copyright"].decode("utf-8")
    check(copy.startswith("Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/\n")
          and "License: Brother-License-Agreement" in copy and "License: GPL-2.0-or-later" in copy
          and "Independent JPEG Group" in copy and "Rmn-777" in copy,
          "the copyright file is in the DEP-5 format and names both licenses, the IJG notice and the maintainer")

    # --------------------------------------------------------------- manifest
    sect("build manifest")
    man_path = os.path.join(dist, "brother-mfc1912wr.manifest.json")
    if args.no_manifest:
        skip("--no-manifest is given: the build manifest and dist/SHA256SUMS are not checked")
        man = None
    elif not os.path.isfile(man_path):
        bad("the build manifest is missing next to the .deb")
        man = None
    else:
        man = json.load(open(man_path, encoding="utf-8"))
    if man:
        check(man["sha256"] == sha256(raw) and man["deb"] == os.path.basename(deb_path) and man["size"] == len(raw), "manifest: sha256, name and size of the .deb match")
        mfiles = {f["path"]: f for f in man["files"]}
        check(set(mfiles) == set(data), "manifest lists the same %d entries as the archive" % len(data))
        wrong = [p for p, f in mfiles.items() if f["kind"] == "file" and (p not in files or f["sha256"] != sha256(files[p]))]
        check(not wrong, "manifest: sha256 of every file matches the archive%s" % ("" if not wrong else "; wrong: " + ", ".join(wrong)))
        unmod = [f["path"] for f in man["files"] if f.get("vendor_modified")]
        check(sorted(unmod) == sorted([PPD, FILTER]), "exactly two vendor files are marked as modified: the PPD and the CUPS filter")
        sums = open(os.path.join(dist, "SHA256SUMS"), encoding="utf-8").read().split()
        check(len(sums) == 2 and sums[0] == sha256(raw) and sums[1] == os.path.basename(deb_path), "dist/SHA256SUMS holds the sha256 of this .deb")

    # ------------------------------------------------------------ Astra lists
    sect("dependencies against the Astra Linux package lists")
    astra = set()
    for path in args.astra_lists:
        names = read_packages(path)
        astra |= names
        print("  read %s: %d package names" % (os.path.basename(path), len(names)))
    if not astra:
        skip("no package lists given (--astra-lists): dependencies are not checked against Astra Linux")
    else:
        for d in depends:
            check(d in astra, "dependency %-18s is in the Astra Linux lists" % d)
        for p in sorted(set(LIB_PROVIDER.values())):
            check(p in astra, "package %-18s of %s is in the Astra Linux lists" % (p, " ".join(sorted(l for l, q in LIB_PROVIDER.items() if q == p))))
        for s in ctl.get("Suggests", "").split(","):
            for alt in s.split("|"):
                alt = alt.strip()
                if alt:
                    check(alt in astra, "suggested package %-12s is in the Astra Linux lists" % alt)

    # ------------------------------------------------------------- shellcheck
    if args.shellcheck:
        sect("shellcheck %s" % args.shellcheck)
        with tempfile.TemporaryDirectory() as tmp:
            targets = list(scripts.items()) + [(n, ctl_files[n]) for n in ("postinst", "postrm") if n in ctl_files]
            for path, body in sorted(targets):
                tmp_path = os.path.join(tmp, path.strip("/").replace("/", "__") + ".sh")
                with open(tmp_path, "wb") as f:
                    f.write(body)
                shell = "bash" if body.startswith(b"#!/bin/bash") else "sh"
                res = subprocess.run([args.shellcheck, "--shell=" + shell, "-S", "style", "-f", "gcc", tmp_path], capture_output=True)
                out = res.stdout.decode("utf-8", "replace").strip()
                if res.returncode == 0:
                    ok("shellcheck (-S style): %s" % path)
                else:
                    bad("shellcheck (%s): %s\n%s" % (shell, path, out))

    print("\nresult: %d passed, %d failed, %d skipped" % (counts["ok"], counts["fail"], counts["skip"]))
    return 1 if counts["fail"] else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
