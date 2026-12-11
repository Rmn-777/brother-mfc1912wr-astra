#!/usr/bin/env python3
"""debtool - static inspector / builder for Debian binary packages, pure stdlib.

Runs on Windows and Linux; no dpkg needed. Purpose: study and rebuild
Brother .deb packages (ar + tar) and inspect the ELF binaries inside them
without executing anything from those packages.

  info    <deb>...                 control, scripts, file list, ELF details
  extract <deb> <outdir>           unpack into <outdir>/data and <outdir>/control
  strings <file> [minlen]          printable strings of a file
"""
import argparse
import hashlib
import io
import json
import os
import re
import struct
import sys
import tarfile

AR_MAGIC = b"!<arch>\n"

EM_NAMES = {
    3: "x86", 8: "MIPS", 20: "PowerPC", 40: "ARM", 50: "IA-64", 62: "x86-64",
    183: "AArch64", 243: "RISC-V",
}
ET_NAMES = {1: "REL", 2: "EXEC", 3: "DYN", 4: "CORE"}

# ---------------------------------------------------------------------------
# ar
# ---------------------------------------------------------------------------

def ar_read(data):
    """Parse an ar archive -> list of (name, header-dict, body)."""
    if not data.startswith(AR_MAGIC):
        raise ValueError("not an ar archive")
    pos = len(AR_MAGIC)
    out = []
    longnames = b""
    while pos + 60 <= len(data):
        hdr = data[pos:pos + 60]
        if hdr[58:60] != b"`\n":
            raise ValueError("bad ar member header at offset %d" % pos)
        rawname = hdr[0:16].decode("ascii", "replace").rstrip()
        size = int(hdr[48:58].decode("ascii").strip())
        body = data[pos + 60:pos + 60 + size]
        if len(body) != size:
            raise ValueError("truncated ar member %r" % rawname)
        pos += 60 + size + (size & 1)
        meta = {
            "mtime": int(hdr[16:28].decode("ascii").strip() or 0),
            "uid": int(hdr[28:34].decode("ascii").strip() or 0),
            "gid": int(hdr[34:40].decode("ascii").strip() or 0),
            "mode": hdr[40:48].decode("ascii").strip(),
        }
        if rawname == "//":                      # long name table
            longnames = body
            continue
        if rawname.startswith("/") and rawname[1:].isdigit():   # BSD long name
            off = int(rawname[1:])
            end = longnames.find(b"\n", off)
            rawname = longnames[off:end].decode("ascii", "replace").rstrip("/")
        else:
            rawname = rawname.rstrip("/")
        out.append((rawname, meta, body))
    return out


def ar_build(members, mtime=0):
    """members: list of (name, mode, body) -> ar archive bytes."""
    def field(s, n):
        b = s.encode("ascii")
        if len(b) > n:
            raise ValueError("ar field too long: %r" % s)
        return b.ljust(n, b" ")
    out = [AR_MAGIC]
    for name, mode, body in members:
        if len(name) > 16:
            raise ValueError("ar member name too long (no long-name table): %r" % name)
        hdr = (field(name + "/", 16) + field(str(mtime), 12) + field("0", 6) +
               field("0", 6) + field(mode, 8) + field(str(len(body)), 10) + b"`\n")
        out.append(hdr)
        out.append(body)
        if len(body) & 1:
            out.append(b"\n")
    return b"".join(out)


# ---------------------------------------------------------------------------
# deb reading
# ---------------------------------------------------------------------------

def read_deb(path):
    with open(path, "rb") as f:
        data = f.read()
    members = ar_read(data)
    names = [m[0] for m in members]
    deb = {"path": path, "sha256": hashlib.sha256(data).hexdigest(),
           "size": len(data), "members": names}
    for name, meta, body in members:
        if name == "debian-binary":
            deb["format"] = body.decode("ascii", "replace").strip()
        elif name.startswith("control.tar"):
            deb["control"] = tar_read(body)
            deb["control_comp"] = name.split(".", 1)[1] if "." in name else "none"
        elif name.startswith("data.tar"):
            deb["data"] = tar_read(body)
            deb["data_comp"] = name.split(".", 1)[1] if "." in name else "none"
    return deb


def tar_read(raw):
    """raw: (possibly compressed) tar bytes -> list of member dicts."""
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:*") as tf:
        out = []
        for m in tf.getmembers():
            ent = {
                "name": m.name, "type": m.type, "mode": m.mode, "uid": m.uid,
                "gid": m.gid, "uname": m.uname, "gname": m.gname,
                "size": m.size, "mtime": m.mtime, "linkname": m.linkname,
            }
            if m.isreg():
                fo = tf.extractfile(m)
                ent["data"] = fo.read() if fo else b""
            out.append(ent)
        return out


def control_files(deb):
    """-> {filename: bytes} for every file inside control.tar."""
    res = {}
    for e in deb.get("control", []):
        if e["type"] in (tarfile.REGTYPE, tarfile.AREGTYPE) and e["name"].startswith("./") is not None:
            res[e["name"].lstrip("./")] = e.get("data", b"")
    return res


def parse_control(text):
    """Debian control file -> list of (key, value) keeping order."""
    fields = []
    key = None
    for line in text.splitlines():
        if line.startswith("#"):
            continue
        if line[:1].isspace() and key is not None:
            fields[-1] = (key, fields[-1][1] + "\n" + line[1:])
        elif ":" in line:
            key, _, val = line.partition(":")
            key = key.strip()
            fields.append((key, val.strip()))
    return fields


# ---------------------------------------------------------------------------
# ELF (read-only analysis, no execution)
# ---------------------------------------------------------------------------

def _cstr(b, off):
    end = b.find(b"\x00", off)
    if end < 0:
        end = len(b)
    return b[off:end].decode("ascii", "replace")


def parse_elf(b):
    if len(b) < 64 or b[:4] != b"\x7fELF":
        return None
    ei_class, ei_data = b[4], b[5]
    is64 = ei_class == 2
    end = "<" if ei_data == 1 else ">"
    r = {"class": "ELF64" if is64 else "ELF32",
         "endian": "LE" if ei_data == 1 else "BE",
         "osabi": b[7]}
    # e_ident[16] e_type e_machine e_version e_entry e_phoff e_shoff e_flags
    # e_ehsize e_phentsize e_phnum e_shentsize e_shnum e_shstrndx
    fmt = end + ("HHIQQQIHHHHHH" if is64 else "HHIIIIIHHHHHH")
    (r["type"], r["machine"], _ver, r["entry"], r["phoff"], r["shoff"], r["flags"],
     _ehsize, r["phentsize"], r["phnum"], r["shentsize"], r["shnum"],
     r["shstrndx"]) = struct.unpack_from(fmt, b, 16)
    r["machine_name"] = EM_NAMES.get(r["machine"], str(r["machine"]))
    r["type_name"] = ET_NAMES.get(r["type"], str(r["type"]))

    # program headers: interpreter + optional PT_GNU_STACK / relro flags
    r["interp"] = None
    for i in range(r["phnum"]):
        off = r["phoff"] + i * r["phentsize"]
        if is64:
            p_type, p_flags, p_offset, p_vaddr, _pa, p_filesz, p_memsz, p_align = \
                struct.unpack_from(end + "IIQQQQQQ", b, off)
        else:
            p_type, p_offset, p_vaddr, _pa, p_filesz, p_memsz, p_flags, p_align = \
                struct.unpack_from(end + "IIIIIIII", b, off)
        if p_type == 3 and p_filesz < 4096:            # PT_INTERP
            r["interp"] = b[p_offset:p_offset + p_filesz].split(b"\x00")[0].decode("ascii", "replace")

    # section headers
    secs = []
    for i in range(r["shnum"]):
        off = r["shoff"] + i * r["shentsize"]
        if is64:
            vals = struct.unpack_from(end + "IIQQQQIIQQ", b, off)
        else:
            vals = struct.unpack_from(end + "IIIIIIIIII", b, off)
        secs.append({"name_off": vals[0], "type": vals[1], "flags": vals[2], "addr": vals[3],
                     "offset": vals[4], "size": vals[5], "link": vals[6], "info": vals[7],
                     "entsize": vals[9]})
    if 0 <= r["shstrndx"] < len(secs):
        shstr = secs[r["shstrndx"]]
        strtab = b[shstr["offset"]:shstr["offset"] + shstr["size"]]
        for s in secs:
            s["name"] = _cstr(strtab, s["name_off"]) if s["name_off"] <= len(strtab) else "?"
    else:
        for s in secs:
            s["name"] = "?"
    r["sections"] = secs

    # dynamic section
    r["needed"] = []
    r["rpath"] = []
    r["runpath"] = []
    r["soname"] = None
    dyn = None
    for s in secs:
        if s["type"] == 6:                               # SHT_DYNAMIC
            dyn = s
            break
    if dyn:
        dynbytes = b[dyn["offset"]:dyn["offset"] + dyn["size"]]
        strtab = b""
        if 0 <= dyn["link"] < len(secs):
            ls = secs[dyn["link"]]
            strtab = b[ls["offset"]:ls["offset"] + ls["size"]]
        entsz = 16 if is64 else 8
        fmt = end + ("qQ" if is64 else "iI")
        for off in range(0, len(dynbytes) - entsz + 1, entsz):
            tag, val = struct.unpack_from(fmt, dynbytes, off)
            if tag == 0:
                break
            if tag == 1:
                r["needed"].append(_cstr(strtab, val))
            elif tag == 14:
                r["soname"] = _cstr(strtab, val)
            elif tag == 15:
                r["rpath"].append(_cstr(strtab, val))
            elif tag == 29:
                r["runpath"].append(_cstr(strtab, val))

    # version requirements (GLIBC_x.y ...)
    r["verneed"] = []
    for s in secs:
        if s["type"] == 0x6ffffffe:                      # SHT_GNU_verneed
            strtab = b""
            if 0 <= s["link"] < len(secs):
                ls = secs[s["link"]]
                strtab = b[ls["offset"]:ls["offset"] + ls["size"]]
            p = s["offset"]
            while p + 16 <= s["offset"] + s["size"]:
                vn_version, vn_cnt, vn_file, vn_aux, vn_next = struct.unpack_from(end + "HHIII", b, p)
                if vn_version == 0 and vn_cnt == 0:
                    break
                lib = _cstr(strtab, vn_file)
                vers = []
                q = p + vn_aux
                for _ in range(vn_cnt):
                    if q + 16 > len(b):
                        break
                    _h, _fl, _o, vna_name, vna_next = struct.unpack_from(end + "IHHHH", b, q)
                    vers.append(_cstr(strtab, vna_name))
                    if vna_next == 0:
                        break
                    q += vna_next
                r["verneed"].append([lib, vers])
                if vn_next == 0:
                    break
                p += vn_next
    return r


def _vkey(prefix):
    """Sort key for version symbols like GLIBC_2.3.4; None for anything else."""
    def key(s):
        m = re.fullmatch(re.escape(prefix) + r"(\d+(?:\.\d+)+)", s)
        return tuple(int(x) for x in m.group(1).split(".")) if m else None
    return key


def _maxver(vers, prefix):
    vals = [(_vkey(prefix)(v), v) for v in vers if v.startswith(prefix)]
    vals = [kv for kv in vals if kv[0] is not None]
    return max(vals)[1] if vals else None


def elf_summary(elf):
    libs = elf["needed"]
    vers = sorted({v for _l, vs in elf["verneed"] for v in vs})
    hi = [v for v in vers if v.startswith("GLIBC_") or v.startswith("GLIBCXX_") or v.startswith("CXXABI_")]
    return {
        "class": elf["class"], "machine": elf["machine_name"], "type": elf["type_name"],
        "interp": elf["interp"], "needed": libs, "rpath": elf["rpath"], "runpath": elf["runpath"],
        "soname": elf["soname"], "max_glibc": _maxver(vers, "GLIBC_"),
        "max_glibcxx": _maxver(vers, "GLIBCXX_"),
        "max_cxxabi": _maxver(vers, "CXXABI_"),
        "versions": vers if not hi else None,
        "all_versions": vers,
    }


def classify(data):
    if data[:4] == b"\x7fELF":
        return "ELF"
    if data[:2] == b"#!":
        return "script"
    if not data:
        return "empty"
    if b"\x00" in data[:4096]:
        return "binary"
    return "text"


def cmd_info(args):
    for path in args.deb:
        deb = read_deb(path)
        print("=" * 100)
        print("PACKAGE:", os.path.basename(path))
        print("  sha256:", deb["sha256"])
        print("  size:", deb["size"], " format:", deb.get("format"), " members:", deb["members"])
        ctl = control_files(deb)
        if "control" in ctl:
            print("  --- control ---")
            for k, v in parse_control(ctl["control"].decode("utf-8", "replace")):
                print("  %s: %s" % (k, v if len(v) < 200 else v[:200] + "..."))
            for line in ctl["control"].decode("utf-8", "replace").splitlines():
                if line.startswith(("Package:", "Version:", "Architecture:", "Depends:", "Section:", "Priority:", "Provides:")) and args.verbose:
                    pass
        for name in sorted(n for n in ctl if n != "control"):
            if name in ("md5sums",) and not args.verbose:
                continue
            txt = ctl[name].decode("utf-8", "replace")
            print("  --- %s (%d bytes) ---" % (name, len(ctl[name])))
            if not txt.strip():
                print("    <empty>")
            for line in txt.splitlines():
                print("    | " + line)
        print("  --- data (%d entries, %s) ---" % (len(deb["data"]), deb.get("data_comp")))
        for e in sorted(deb["data"], key=lambda x: x["name"]):
            kind = classify(e.get("data", b""))
            extra = ""
            if e["type"] in (tarfile.SYMTYPE, tarfile.LNKTYPE):
                kind = "symlink" if e["type"] == tarfile.SYMTYPE else "hardlink"
                extra = " -> " + e["linkname"]
            elif e["type"] == tarfile.DIRTYPE:
                kind = "dir"
            elif kind == "ELF":
                elf = elf_summary(parse_elf(e["data"]))
                extra = " [%s %s %s interp=%s needed=%s]" % (
                    elf["class"], elf["machine"], elf["type"], elf["interp"], ",".join(elf["needed"]))
            elif kind == "script":
                extra = " [%s]" % e["data"].split(b"\n", 1)[0].decode("ascii", "replace").strip()
            print("    %s %-8s %8d  %s%s" % (
                oct(e["mode"])[2:].rjust(4, "0"), kind, e["size"], e["name"], extra))


def cmd_extract(args):
    deb = read_deb(args.deb)
    for sub, entries in (("control", deb.get("control", [])), ("data", deb.get("data", []))):
        base = os.path.join(args.outdir, sub)
        os.makedirs(base, exist_ok=True)
        manifest = []
        for e in entries:
            name = e["name"].lstrip("./")
            if not name or name in (".", ".."):
                continue
            rel = os.path.normpath(os.path.join(*name.split("/")))
            if rel.startswith("..") or os.path.isabs(rel):
                raise SystemExit("unsafe path in archive: %r" % e["name"])
            dst = os.path.join(base, rel)
            m = {k: e.get(k) for k in ("name", "mode", "uid", "gid", "uname", "gname", "size", "mtime", "linkname")}
            m["type"] = (e["type"] or b"").decode("ascii", "replace")   # tarfile keeps it as bytes
            if e["type"] == tarfile.DIRTYPE:
                os.makedirs(dst, exist_ok=True)
            elif e["type"] in (tarfile.SYMTYPE, tarfile.LNKTYPE):
                pass                                  # recorded, not created (NTFS)
            else:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst, "wb") as f:
                    f.write(e.get("data", b""))
            manifest.append(m)
        with open(os.path.join(args.outdir, "manifest-%s.json" % sub), "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=1)
    print("extracted %s -> %s" % (os.path.basename(args.deb), args.outdir))


def cmd_elf(args):
    with open(args.file, "rb") as f:
        b = f.read()
    elf = parse_elf(b)
    if not elf:
        raise SystemExit("not ELF: " + args.file)
    s = elf_summary(elf)
    for k in ("class", "machine", "type", "interp", "soname", "needed", "rpath", "runpath"):
        print("%-10s %s" % (k + ":", s[k]))
    for lib, vers in elf["verneed"]:
        print("  %-28s %s" % (lib, " ".join(vers)))


def cmd_strings(args):
    with open(args.file, "rb") as f:
        b = f.read()
    for m in re.finditer(rb"[\x20-\x7e]{%d,}" % args.minlen, b):
        print(m.group().decode("ascii", "replace"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("info"); p.add_argument("deb", nargs="+"); p.add_argument("-v", "--verbose", action="store_true")
    p.set_defaults(fn=cmd_info)
    p = sp.add_parser("extract"); p.add_argument("deb"); p.add_argument("outdir"); p.set_defaults(fn=cmd_extract)
    p = sp.add_parser("elf"); p.add_argument("file"); p.set_defaults(fn=cmd_elf)
    p = sp.add_parser("strings"); p.add_argument("file"); p.add_argument("minlen", nargs="?", type=int, default=4)
    p.set_defaults(fn=cmd_strings)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
