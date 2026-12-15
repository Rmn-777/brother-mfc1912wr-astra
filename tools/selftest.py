#!/usr/bin/env python3
"""Self-test of tools/verifypkg.py: does it really detect a broken package?

    python3 tools/selftest.py

Builds the package in memory, then builds it again with one deliberate defect
at a time and runs the verifier on each.  Every defect must be reported
([FAIL], exit code 1), and the package without a defect must pass.
Nothing is written except temporary files.
"""
import copy
import lzma
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import buildpkg  # noqa: E402
import debtool  # noqa: E402

P, S, E = buildpkg.P, buildpkg.S, buildpkg.E
LIB = "/usr/lib/x86_64-linux-gnu/sane"
FILTER = "/usr/lib/cups/filter/brother_lpdwrapper_" + buildpkg.MODEL
PPD = "/usr/share/ppd/brother/brother-MFC-1912WR-cups-en.ppd"
DLLD = "/etc/sane.d/dll.d/brother4"
SETUP = "/usr/bin/brother-mfc-setup"
SCRIPTS = {}        # maintainer scripts changed by a mutation, read from the repository otherwise


def m_vendor_byte(entries, control, conffiles):
    path = P + "/inf/paperinf"
    data = bytearray(entries[path]["data"])
    data[0] ^= 0x01
    entries[path]["data"] = bytes(data)
    return "byte-identical to the vendor files"


def m_filter_mode(entries, control, conffiles):
    entries[FILTER]["mode"] = 0o777
    return "files are 0644 or 0755"


def m_dir_mode(entries, control, conffiles):
    entries["/opt/brother"]["mode"] = 0o700
    return "directories are 0755"


def m_link_outside(entries, control, conffiles):
    entries["/usr/bin/brsaneconfig4"]["target"] = "/etc/passwd"
    return "points to an entry of the package"


def m_backend_disabled(entries, control, conffiles):
    entries[DLLD]["data"] = b"# disabled for the self-test\n"
    return "enables the backend brother4"


def m_filter_missing(entries, control, conffiles):
    del entries[FILTER]
    return "is in the package with mode 0755"


def m_udev_wrong_id(entries, control, conffiles):
    path = "/lib/udev/rules.d/59-brother-mfc1912wr.rules"
    entries[path]["data"] = entries[path]["data"].replace(b'ATTRS{idProduct}=="035d", ENV{libsane_matched}', b'ATTRS{idProduct}=="035e", ENV{libsane_matched}')
    return "udev rule matches the device 04f9:035d"


def m_udev_group(entries, control, conffiles):
    # the defect of version 1.0.0-1: the rule takes the group lp away from the device node
    path = "/lib/udev/rules.d/59-brother-mfc1912wr.rules"
    entries[path]["data"] = entries[path]["data"].replace(
        b'ATTRS{idProduct}=="035d", TAG+="uaccess"', b'ATTRS{idProduct}=="035d", MODE="0660", GROUP="scanner", TAG+="uaccess"', 1)
    return "udev rule does not set owner, group or mode"


def m_long_description(entries, control, conffiles):
    control[0] = control[0].replace(
        b"Description: CUPS and SANE driver for Brother MFC-1912WR / MFC-1910W\n",
        b"Description: CUPS and SANE driver for Brother MFC-1912WR / MFC-1910W with a far too long first line\n", 1)
    return "first line of the description"


def m_bad_dependency(entries, control, conffiles):
    control[0] = control[0].replace(b"Depends: cups,", b"Depends: cups, cups-no-such-package,", 1)
    return "dependency .* is in the Astra Linux lists"


def m_ppd_filter_name(entries, control, conffiles):
    entries[PPD]["data"] = entries[PPD]["data"].replace(b"0 brother_lpdwrapper_MFC1910W", b"0 brother_lpdwrapper_OTHER")
    return "PPD names the CUPS filter"


def m_ppd_pdf_line(entries, control, conffiles):
    # the directive the vendor PPD has; the hyphens are built one by one so that a typo cannot weaken the test
    directive = b"*cupsFilter:    \"application/vnd" + b"-" + b"cups" + b"-" + b"pdf 0 brother_lpdwrapper_MFC1910W\"\n"
    entries[PPD]["data"] = entries[PPD]["data"].replace(b"*NickName:", directive + b"*NickName:", 1)
    return "no cupsFilter directive for PDF"


def m_cr_in_script(entries, control, conffiles):
    entries[SETUP]["data"] = entries[SETUP]["data"].replace(b"\n", b"\r\n", 20)
    return "no CR bytes"


def m_elf_64bit(entries, control, conffiles):
    entries[P + "/lpd/rawtobr3"]["data"] = entries[S + "/brsaneconfig4"]["data"]
    return "rawtobr3 is a ELF"


def m_shebang(entries, control, conffiles):
    entries[SETUP]["data"] = entries[SETUP]["data"].replace(b"#!/bin/bash", b"#!/usr/bin/python3", 1)
    return "interpreter of " + re.escape(SETUP)


def m_syntax_error(entries, control, conffiles):
    entries[SETUP]["data"] = entries[SETUP]["data"] + b"\nif [ x ; then fi\n"
    return "syntax of " + re.escape(SETUP)


def m_conffile_dropped(entries, control, conffiles):
    conffiles.remove(DLLD)
    return "conffiles are exactly the scanner configuration"


def m_missing_license(entries, control, conffiles):
    del entries["/usr/share/doc/brother-mfc1912wr/LICENSES/Brother-License-Agreement.txt"]
    return "Brother license text is shipped unchanged"


def m_script_not_executable(entries, control, conffiles):
    entries[SETUP]["mode"] = 0o644
    return "script .* is executable"


def m_settings_helper_missing(entries, control, conffiles):
    # the defect of version 1.0.1-1: without this file every job prints with default settings
    del entries[P + "/lpd/brprintconflsr3"]
    return "brprintconflsr3"


def m_setup_m_flag(entries, control, conffiles):
    # the defect of version 1.0.1-1: with -m and a path CUPS 2.4 does not create the queue
    entries[SETUP]["data"] = entries[SETUP]["data"].replace(b'-P "$PPD"', b'-m "$PPD"', 1)
    return "gives the PPD file to lpadmin with -P"


def m_no_dll_dir(entries, control, conffiles):
    # the defect of versions 1.0.0 to 1.0.2-1 built on 2026-12-15: without the directory
    # dpkg cannot unpack the conffile on a system where libsane1 did not create it
    del entries["/etc/sane.d/dll.d"]
    return "ships the directory of the SANE snippet"


def m_udev_test_d(entries, control, conffiles):
    # the same defect: /run/udev/control is a socket, "-d" is never true
    SCRIPTS["postinst"] = buildpkg.read_repo("debian/postinst").replace(b"[ -e /run/udev/control", b"[ -d /run/udev/control", 1)
    return "tests the udev socket with -e"


def m_path_with_variable(entries, control, conffiles):
    diag = entries["/usr/bin/brother-mfc-diag"]
    diag["data"] = diag["data"].replace(b"/usr/lib/cups/filter/brother_lpdwrapper_$MODEL", b"/usr/lib/cups/filter/brother_nosuchwrapper_$MODEL", 1)
    return "uses /usr/lib/cups/filter/brother_nosuchwrapper"


def m_path_unknown(entries, control, conffiles):
    entries[SETUP]["data"] += b"\nls /etc/nonexistent-dir/x 2>/dev/null\n"
    return "uses /etc/nonexistent-dir"


MUTATIONS = [
    ("a byte of a vendor file is changed", m_vendor_byte),
    ("the CUPS filter is world-writable", m_filter_mode),
    ("a directory has mode 0700", m_dir_mode),
    ("a symlink points outside the package", m_link_outside),
    ("the SANE backend is not enabled", m_backend_disabled),
    ("the CUPS filter is missing", m_filter_missing),
    ("the udev rule names another device", m_udev_wrong_id),
    ("the udev rule changes the group of the device node", m_udev_group),
    ("the settings helper brprintconflsr3 is missing", m_settings_helper_missing),
    ("the setup script gives the PPD path to -m", m_setup_m_flag),
    ("the directory of the SANE snippet is not in the package", m_no_dll_dir),
    ("postinst tests the udev socket as if it were a directory", m_udev_test_d),
    ("the first line of the description is too long", m_long_description),
    ("a dependency that does not exist", m_bad_dependency),
    ("the PPD names another filter", m_ppd_filter_name),
    ("the PPD has the PDF cupsFilter line again", m_ppd_pdf_line),
    ("CR line endings in a script", m_cr_in_script),
    ("a 64-bit binary sits in the place of the 32-bit converter", m_elf_64bit),
    ("a script has another interpreter", m_shebang),
    ("a script has a syntax error", m_syntax_error),
    ("a conffile is not registered", m_conffile_dropped),
    ("the license text is missing", m_missing_license),
    ("a script is not executable", m_script_not_executable),
    ("a script names a path with a variable that does not exist", m_path_with_variable),
    ("a script names a directory that does not exist", m_path_unknown),
]


def build(entries, control, conffiles):
    data_tar = lzma.compress(buildpkg.tar_bytes(entries), format=lzma.FORMAT_XZ, check=lzma.CHECK_CRC64, preset=6)
    ctl_tar = buildpkg.control_bytes({
        "control": control,
        "postinst": SCRIPTS.get("postinst") or buildpkg.read_repo("debian/postinst"),
        "postrm": SCRIPTS.get("postrm") or buildpkg.read_repo("debian/postrm"),
    }, conffiles)
    return debtool.ar_build([("debian-binary", "100644", b"2.0\n"), ("control.tar.gz", "100644", ctl_tar), ("data.tar.xz", "100644", data_tar)])


def run_verifier(deb_path, lists):
    cmd = [sys.executable, "-I", os.path.join(HERE, "verifypkg.py"), "--no-manifest", deb_path]
    if lists:
        cmd += ["--astra-lists"] + list(lists)
    res = subprocess.run(cmd, capture_output=True)
    return res.returncode, res.stdout.decode("utf-8", "replace")


def main():
    lists = [a for a in sys.argv[1:]]
    vendor = buildpkg.Vendor()
    entries, control, conffiles, _size = buildpkg.collect(vendor)
    base_ok, base_bad = 0, 0
    with tempfile.TemporaryDirectory() as tmp:
        good = os.path.join(tmp, "good.deb")
        good_bytes = build(entries, control, conffiles)
        with open(good, "wb") as f:
            f.write(good_bytes)
        code, out = run_verifier(good, lists)
        base_ok, base_bad = out.count("[ OK ]"), out.count("[FAIL]")
        print("package without a defect: exit code %d, %d checks passed, %d failed" % (code, base_ok, base_bad))
        if code != 0 or base_bad:
            print(out)
            print("SELF-TEST FAILED: the intact package does not pass")
            return 1
        undetected = 0
        for title, mutate in MUTATIONS:
            SCRIPTS.clear()
            e, c, k = copy.deepcopy(entries), [control], list(conffiles)      # the control file is bytes: pass it in a list
            expect = mutate(e, c, k)
            path = os.path.join(tmp, "mutant.deb")
            mutant = build(e, c[0], k)
            with open(path, "wb") as f:
                f.write(mutant)
            if mutant == good_bytes:
                undetected += 1
                print("  SELF-TEST BUG: the mutation is not applied: %s" % title)
                continue
            code, out = run_verifier(path, lists)
            fails = [l.strip() for l in out.split("\n") if "[FAIL]" in l]
            if code == 1 and any(re.search(expect, l) for l in fails):
                print("  detected   %-62s (%d failed checks)" % (title, len(fails)))
            else:
                undetected += 1
                print("  NOT DETECTED: %s" % title)
                for l in fails:
                    print("      " + l)
    print("self-test: %d of %d deliberate defects are detected by the verifier" % (len(MUTATIONS) - undetected, len(MUTATIONS)))
    return 1 if undetected else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
