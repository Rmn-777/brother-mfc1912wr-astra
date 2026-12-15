# Third-party files and licenses

This package contains files made by Brother Industries, Ltd. ("Brother").
They are taken from the official Brother Linux packages that Brother
publishes for the MFC-1912WR on its support site.

This project is not made, supported or endorsed by Brother. "Brother" and the
product names are trademarks of Brother Industries, Ltd.

## What Brother's licenses say

**Brother License Agreement.** It is shown by Brother before the download of
these packages and is printed in the vendor packages. It says, in short:

- Brother retains all copyrights.
- Brother grants a non-exclusive license to reproduce and distribute the
  software (via Internet or in any other manner), and to modify it and to
  reproduce and distribute the modifications for any purpose.
- The software is licensed "AS IS", without any warranty.
- Brother has no obligation to disclose or distribute the source code.

The complete text is in [LICENSES/Brother-License-Agreement.txt](LICENSES/Brother-License-Agreement.txt)
(an unmodified copy of the file `LICENSE_ENG.txt` from Brother's package
`brscan-skey-0.3.6-0.amd64.deb`).

**GNU General Public License, version 2.** It applies to the GPL module of
the printer driver: the files in its `cupswrapper` directory. The script
`brother_lpdwrapper_MFC1910W` is such a file (its header says "version 2 or
later"). It stays under this license. The complete text is in
[LICENSES/GPL-2.0.txt](LICENSES/GPL-2.0.txt).

**Independent JPEG Group.** Brother's scanner driver says about itself:
"This software is based in part on the work of the Independent JPEG Group."

## Grant to recipients

The agreement under which Brother gives the printer driver says in its
clause 3(3): who distributes the non-GPL modules or their modifications
"must expressly grant any and all recipient thereof the license equivalent
to this Agreement which applies to Non-GPL Modules". This is that grant.

To every recipient of this repository and of the package
`brother-mfc1912wr`, the author of the package grants a non-exclusive
license, equivalent to the Brother License Agreement, to reproduce and
distribute (via Internet or in any other manner) the files made by Brother
that are in this package, including the changed PPD, and to modify, alter,
translate or otherwise prepare derivative works of them and to reproduce
and distribute such modifications for any purpose.

Brother retains all copyrights to these files. They are licensed "AS IS",
without any warranty, and Brother has no liability for them; the complete
wording is in the license text named above.

The changed script `brother_lpdwrapper_MFC1910W` is a GPL module. It is
given under GPL version 2 or later, not under the Brother License Agreement.

## How these conditions are met here

- The Brother files are used unmodified. Two files are changed, both are
  marked in the table below, and the changes are listed in the files.
- The copyright notices and the license texts are shipped in the package
  (`/usr/share/doc/brother-mfc1912wr/`) and in this repository.
- The Brother files stay under Brother's license. No other license is
  applied to them, and nobody is forbidden to copy, distribute or modify
  them under that license.
- The source of the modified GPL script is the script itself; it is shipped
  as text, in the package and in this repository.
- Nothing suggests that the package is official.

## Files made by Brother

| File in the package | Taken from | Changed |
|---|---|---|
| `/opt/brother/Printers/MFC1910W/cupswrapper/brcupsconfig4` | mfc1910wcupswrapper | no |
| `/opt/brother/Printers/MFC1910W/lpd/rawtobr3` | mfc1910wlpr | no |
| `/opt/brother/Printers/MFC1910W/lpd/filter_MFC1910W` | mfc1910wlpr | no |
| `/opt/brother/Printers/MFC1910W/lpd/psconvert2` | mfc1910wlpr | no |
| `/opt/brother/Printers/MFC1910W/lpd/brprintconflsr3` | mfc1910wlpr | no |
| `/opt/brother/Printers/MFC1910W/inf/brMFC1910Wfunc` | mfc1910wlpr | no |
| `/opt/brother/Printers/MFC1910W/inf/brMFC1910Wrc` | mfc1910wlpr | no |
| `/opt/brother/Printers/MFC1910W/inf/paperinf` | mfc1910wlpr | no |
| `/usr/lib/x86_64-linux-gnu/sane/libsane-brother4.so.1.0.7` | brscan4 (was in `/usr/lib64/sane/`) | no |
| `/opt/brother/scanner/brscan4/brsaneconfig4` | brscan4 | no |
| `/opt/brother/scanner/brscan4/brscan_cnetconfig` | brscan4 | no |
| `/etc/opt/brother/scanner/brscan4/Brsane4.ini` | brscan4 | no |
| `/etc/opt/brother/scanner/brscan4/brsanenetdevice4.cfg` | brscan4 | no |
| `/etc/opt/brother/scanner/brscan4/models4/ext_*.ini` (27 files) | brscan4 | no |
| `/usr/share/ppd/brother/brother-MFC-1912WR-cups-en.ppd` | mfc1910wcupswrapper (`brother-MFC1910W-cups-en.ppd`) | **yes**: device names, removed the `cupsFilter` line for PDF |
| `/usr/lib/cups/filter/brother_lpdwrapper_MFC1910W` | mfc1910wcupswrapper (`brother_lpdwrapper_MFC1910W`) | **yes**: temporary files, checks before printing, input file name |

The source of every file and its SHA-256 are written by the build into
`dist/brother-mfc1912wr.manifest.json`.

## Vendor packages

Brother's model descriptor for the MFC-1912WR
(`infs/MFC1912WR` on the download server) says `[MFC-1910W]` / `LNK=MFC1910W`:
Brother uses the MFC-1910W drivers for the MFC-1912WR.

| Package | Version | SHA-256 |
|---|---|---|
| [mfc1910wlpr-3.0.1-1.i386.deb](https://download.brother.com/pub/com/linux/linux/packages/mfc1910wlpr-3.0.1-1.i386.deb) | 3.0.1-1 | `8d4bf426c2398226b83e925379210745f50597c967ddcf55cca7800b7e5d148a` |
| [mfc1910wcupswrapper-3.0.1-1.i386.deb](https://download.brother.com/pub/com/linux/linux/packages/mfc1910wcupswrapper-3.0.1-1.i386.deb) | 3.0.1-1 | `7334e5f7fc9906d9e54b6c2a85085d1c18b8c0d0c46e1227ef9b6175138c07b5` |
| [brscan4-0.4.11-1.amd64.deb](https://download.brother.com/pub/com/linux/linux/packages/brscan4-0.4.11-1.amd64.deb) | 0.4.11-1 | `027b73648722ac8c8eb1a9c419d284a6562cc763feac9740a2b75a683b092972` |

The three packages are in `vendor/`, their hashes are checked before every
build (`vendor/manifest.json`, `python3 tools/buildpkg.py --check`).

## What is left out

Not needed for CUPS and SANE, and not included:

- `brscan-skey` (scan started by the button on the device): its scripts and
  programs have mode 0777 in the vendor package.
- `brscan_gnetconfig` (a GTK2 graphical tool for network scanners).
- The PC-FAX driver.
- `braddprinter`, `setupPrintcap`: tools of the old lpr/lprng printing system.
  (`brprintconflsr3` from the same package is included: `brcupsconfig4` calls
  it for every job to apply the settings of the job.)
