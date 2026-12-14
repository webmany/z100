# This file is part of z100, which is based on z100 v0.1,
# Copyright (C) 2015 Clinton Reddekop.
#
# z100 is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License as published by the Free Software
# Foundation, either version 3 of the License, or (at your option) any later
# version. It is distributed in the hope that it will be useful, but WITHOUT
# ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or
# FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License for
# more details: COPYING, or <https://www.gnu.org/licenses/gpl-3.0.html>.
"""Build a REX# flash image for the REX# tests (make REX=sharp test).

Only VirtualT builds with REX# emulation (the webmany/VirtualT fork) run REX#,
and their "Create Default Flash" button writes the image from arrays in the
fork's source (src/rexsharpimages.c, src/tsdosimages.c, src/rex49images.c).
This builds the same image from those files, so the tests need no GUI step:
the REX# 2.2 manager in sector 0 with the directory at 6100h (82h 04h at
6000h), TS-DOS in sector 4, everything else erased.

The source folder is $VIRTUALT_SRC, else the src folder next to $VIRTUALT
(the fork's build leaves the binary in its top folder). REX_FLASH=<image>
uses a REX# image of your own instead.
"""

from __future__ import annotations

import os
import re

from rexflash import SHARP_NAMDIR
from vt import VIRTUALT_BIN, VTError

SECTOR = 32 * 1024
FLASH = 32 * SECTOR
DIR_INFO = bytes([0x1A, 0x81, 0x01, 0x01])

# model -> (REX# manager, TS-DOS image, TS-DOS 7000h tail, TS-DOS name)
IMAGES = {
    "m100": ("gRexSharp1Image", "gTsDos100Image", "gTsDos100Tail", "TSD101"),
    "m102": ("gRexSharp1Image", "gTsDos100Image", "gTsDos100Tail", "TSD101"),
    "t200": ("gRexSharp2Image", "gTsDos200Image", "gTsDos200Tail", "TSD201"),
    "pc8201": ("gRexSharpNImage", "gTsDosNecImage", "gTsDosNecTail", "TSDNE1"),
}
SOURCES = ("rexsharpimages.c", "tsdosimages.c", "rex49images.c")


def source_dir() -> str:
    src = os.environ.get("VIRTUALT_SRC") or os.path.join(
        os.path.dirname(os.path.realpath(VIRTUALT_BIN)), "src")
    if not os.path.exists(os.path.join(src, SOURCES[0])):
        raise VTError(f"REX# tests need VirtualT with REX# emulation: no {SOURCES[0]} in {src}. "
                      "Set VIRTUALT to the webmany/VirtualT build (or VIRTUALT_SRC to its src "
                      "folder), or REX_FLASH to a REX# flash image")
    return src


def c_arrays(src: str) -> dict[str, bytes]:
    """Every `const unsigned char NAME[N] = { ... };` in the image sources."""
    out = {}
    for name in SOURCES:
        text = open(os.path.join(src, name), encoding="latin-1").read()
        for m in re.finditer(r"const\s+unsigned\s+char\s+(\w+)\s*\[(\d+)\]\s*=\s*\{(.*?)\};",
                             text, re.S):
            data = bytes(int(v, 0) for v in re.findall(r"0[xX][0-9A-Fa-f]+|\d+", m.group(3)))
            if len(data) != int(m.group(2)):
                raise VTError(f"{name}: {m.group(1)} has {len(data)} bytes, expected {m.group(2)}")
            out[m.group(1)] = data
    return out


def build_image(model: str) -> bytes:
    """The fork's "Create Default Flash" REX# image for `model`."""
    arrays = c_arrays(source_dir())
    rex, tsdos, tail, ts_name = (arrays[n] if i < 3 else n for i, n in enumerate(IMAGES[model]))
    data = bytearray(b"\xff" * FLASH)
    data[:len(rex)] = rex
    data[0x6000:0x6002] = b"\x82\x04"

    def entry(off: int, kind: int, name: str, block: int, info: bytes = b"") -> None:
        e = bytes([kind]) + name.encode("ascii") + bytes([block]) + info
        data[SHARP_NAMDIR + off:SHARP_NAMDIR + off + len(e)] = e

    entry(0x00, 0xC0, "SYSTEM", 3)
    entry(0x10, 0xC1, "scrpad", 3)
    entry(0x20, 0xC2, "BLANK ", 0, DIR_INFO)
    entry(0x30, 0xC4, ts_name, 1, DIR_INFO)
    data[4 * SECTOR:4 * SECTOR + len(tsdos)] = tsdos
    data[4 * SECTOR + 0x7000:4 * SECTOR + 0x7000 + len(tail)] = tail
    return bytes(data)


def flash_image(model: str) -> bytes:
    """REX_FLASH if set, else a freshly built REX# image."""
    path = os.environ.get("REX_FLASH")
    if path:
        return open(path, "rb").read()
    return build_image(model)
