#!/usr/bin/env python3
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
"""Inspect and edit a REX flash image (VirtualT's rex_flash.bin, 1MB = 32 x 32K).

REX keeps a directory of 16-byte entries in sector 0 (at 4400h for REX v4.8 and
below, 6400h for v4.9+, 6100h for REX#):
    byte 0     C0h | sector number   (FFh ends the directory)
    bytes 1-6  name, e.g. "TS-DOS"
    byte 7     type (01 = option ROM image)
    bytes 8-11 10 81 01 01 (REX# 1A 81 01 01; copied from existing ROM entries)
Images are stored raw, one per 32K sector. On REX 4.x sector 1 (SYSBAK) is a
byte-for-byte backup of sector 0; REX Manager complains "Directories are
different" unless both match, so every directory change is mirrored there.
REX# keeps no backup.

    rexflash.py FLASH ls
    rexflash.py FLASH install A0.bx A1.bx ...  [--namdir 0x4400]
    rexflash.py FLASH rm NAME [NAME ...]
    rexflash.py --namdir-for 48|49|sharp     (prints 04400h etc., for the Makefile)
"""

from __future__ import annotations

import argparse
import os
import sys

SECTOR = 32 * 1024
NSECTORS = 32
ENTRY = 16
FIRST_FREE = 6           # z100 only looks at sectors 6..31
ROM_ENTRY_TAIL = bytes([0x01, 0x10, 0x81, 0x01, 0x01]) + b"\xff" * 4
SHARP_ENTRY_TAIL = bytes([0x01, 0x1A, 0x81, 0x01, 0x01]) + b"\xff" * 4
# Where each REX version keeps its directory (z100 is built for one of these:
# make's REX=48|49|sharp, the "namdir" define). The one list of them: the
# Makefile, the packager window and the test harness all take it from here.
NAMDIR = {"48": 0x4400,      # REX v4.8 and older (VirtualT's REX image)
          "49": 0x6400,      # REX v4.9 and later
          "sharp": 0x6100}   # REX#
SHARP_NAMDIR = NAMDIR["sharp"]


class FlashError(Exception):
    pass


class RexFlash:
    def __init__(self, data: bytes, namdir: int | None = None):
        if len(data) != SECTOR * NSECTORS:
            raise FlashError(f"expected a 1MB REX image, got {len(data)} bytes")
        self.data = bytearray(data)
        self.namdir = namdir if namdir is not None else self.detect_namdir()

    def detect_namdir(self) -> int:
        for cand in NAMDIR.values():
            b = self.data[cand]
            if b != 0xFF and b & 0xC0 == 0xC0 and 32 <= self.data[cand + 1] < 127:
                return cand
        where = ", ".join(f"{a:04X}h" for a in NAMDIR.values())
        raise FlashError(f"no REX directory at {where}; pass --namdir")

    @property
    def sharp(self) -> bool:
        """A REX# image (directory at 6100h, no SYSBAK backup)."""
        return self.namdir == SHARP_NAMDIR

    def entries(self) -> list[tuple[int, int, str, int]]:
        """(directory offset, sector, name, type)"""
        out = []
        for off in range(self.namdir, self.namdir + 0x1000, ENTRY):
            b = self.data[off]
            if b == 0xFF:
                break
            name = self.data[off + 1:off + 7].decode("latin-1").rstrip(" \0")
            out.append((off, b & 0x3F, name, self.data[off + 7]))
        return out

    def _end(self) -> int:
        es = self.entries()
        return (es[-1][0] + ENTRY) if es else self.namdir

    def sector_empty(self, s: int) -> bool:
        return all(x == 0xFF for x in self.data[s * SECTOR:(s + 1) * SECTOR])

    def free_sectors(self) -> list[int]:
        used = {e[1] for e in self.entries()}
        return [s for s in range(FIRST_FREE, NSECTORS) if s not in used and self.sector_empty(s)]

    def _mirror_backup(self) -> None:
        if self.sharp:
            return
        start, end = self.namdir, self.namdir + 0x1000
        self.data[SECTOR + start:SECTOR + end] = self.data[start:end]

    def install(self, name: str, image: bytes) -> int:
        if len(image) != SECTOR:
            raise FlashError(f"{name}: image must be 32768 bytes, got {len(image)}")
        if len(name) > 6:
            raise FlashError(f"{name}: REX names are at most 6 characters")
        if any(e[2] == name for e in self.entries()):
            raise FlashError(f"{name} is already installed; remove it first")
        free = self.free_sectors()
        if not free:
            raise FlashError("no free sectors")
        s = free[0]
        self.data[s * SECTOR:(s + 1) * SECTOR] = image
        off = self._end()
        entry = bytes([0xC0 | s]) + name.ljust(6).encode("ascii") + (
            SHARP_ENTRY_TAIL if self.sharp else ROM_ENTRY_TAIL)
        self.data[off:off + ENTRY] = entry
        self._mirror_backup()
        return s

    def remove(self, name: str) -> int:
        es = self.entries()
        for i, (off, s, n, _) in enumerate(es):
            if n == name:
                self.data[s * SECTOR:(s + 1) * SECTOR] = b"\xff" * SECTOR
                # close the gap so the directory stays contiguous
                end = self._end()
                self.data[off:end - ENTRY] = self.data[off + ENTRY:end]
                self.data[end - ENTRY:end] = b"\xff" * ENTRY
                self._mirror_backup()
                return s
        raise FlashError(f"{name} not found")

    def sector_of(self, name: str) -> int:
        for _, s, n, _ in self.entries():
            if n == name:
                return s
        raise FlashError(f"{name} not found")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("flash", nargs="?")
    ap.add_argument("cmd", nargs="?", choices=["ls", "install", "rm"])
    ap.add_argument("items", nargs="*")
    ap.add_argument("--namdir", type=lambda s: int(s, 0))
    ap.add_argument("--namdir-for", choices=NAMDIR, metavar="48|49|sharp",
                    help="print where that REX version keeps its directory, as the assembler's "
                         "namdir define (04400h ...), and exit")
    args = ap.parse_args()
    if args.namdir_for:
        print(f"0{NAMDIR[args.namdir_for]:04X}h")
        return 0
    if not args.cmd:
        ap.error("give a flash image and ls, install or rm")
    try:
        fl = RexFlash(open(args.flash, "rb").read(), args.namdir)
        if args.cmd == "ls":
            print(f"directory at {fl.namdir:04X}h")
            for _, s, n, t in fl.entries():
                print(f"  sector {s:2d}  {n:<6}  type {t:02X}")
            print("  free sectors:", " ".join(map(str, fl.free_sectors())))
            return 0
        for item in args.items:
            if args.cmd == "install":
                name = os.path.splitext(os.path.basename(item))[0]
                s = fl.install(name, open(item, "rb").read())
                print(f"installed {name} in sector {s}")
            else:
                s = fl.remove(item)
                print(f"removed {item} from sector {s}")
        open(args.flash, "wb").write(fl.data)
    except (FlashError, OSError) as e:
        print(f"rexflash: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
