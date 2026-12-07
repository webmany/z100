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
"""Make a TPDD story disk image for Z100.CO (the TPDD build of z100).

The disk holds one story in a raw layout that z100 reads by sector, without
the TPDD's own file system (a TPDD1 file can't be longer than 64K, and its
sector chaining isn't documented). Don't save other files on a story disk.

Slots of 256 bytes, 5 per 1280-byte physical sector:
  slot 0      header: "Z100TPDD", name (5 chars), format version 1,
              story pages (2 bytes, big-endian), story length (3 bytes)
  slot p+1    story bytes p*256 .. p*256+255
TPDD1: slot s is physical sector s // 5, logical sector s % 5 + 1, every
       sector formatted with 256-byte logical sectors (size code 3);
       80 sectors, so stories up to 399 pages (102,144 bytes).
TPDD2: slot s is record s // 5 (track r // 2, sector r % 2) at offset
       (s % 5) * 256; 160 records, so any version 3 story fits.

Images use the dl2 emulator's formats (github.com/bkw777/dl2):
  .pdd1: 80 records of [size code][12-byte ID][1280 data]
  .pdd2: 160 records of [12-byte ID][1 byte][1280 data]

    z100disk.py STORY.z3 [--name ZORK1] [--drive 1|2] [-o ZORK1.pdd1]

--split DIR instead writes the story as 512-byte files for z100's split
mode, for drives and emulators that serve files but can't seek or read
sectors (the Backpack Drive, for one): ZORK00.DO, ZORK01.DO, ... (the first
4 chars of the name, then the piece number in hex). Copy them all to the
drive.

    z100disk.py STORY.z3 [--name ZORK1] --split DIR
"""

from __future__ import annotations

import argparse
import os
import sys

SLOT = 256
PER_SECTOR = 5
DATA = 1280
RECORDS = {1: 80, 2: 160}
MAX_DYN = 20480
MAGIC = b"Z100TPDD"
LSC_256 = 3


class DiskError(Exception):
    pass


def check_story(story: bytes) -> bytes:
    if len(story) < 64:
        raise DiskError("story file too short")
    if story[0] != 3:
        raise DiskError(f"story is version {story[0]}; z100 runs version 3 only")
    length = (story[0x1A] << 8 | story[0x1B]) * 2 or len(story)
    if length > 128 * 1024:
        raise DiskError("story file too long")
    if length > len(story):
        raise DiskError("story file is shorter than its header says")
    dynsize = story[0x0E] << 8 | story[0x0F]
    if dynsize > MAX_DYN:
        raise DiskError(f"dynamic memory is {dynsize} bytes; z100 allows at most {MAX_DYN}")
    return story[:length]


def slots(story: bytes, name: str) -> list[bytes]:
    pages = (len(story) + SLOT - 1) // SLOT
    head = (MAGIC + name[:5].upper().ljust(5).encode("ascii") + bytes([1])
            + pages.to_bytes(2, "big") + len(story).to_bytes(3, "big"))
    out = [head.ljust(SLOT, b"\0")]
    for p in range(pages):
        out.append(story[p * SLOT:(p + 1) * SLOT].ljust(SLOT, b"\0"))
    return out


def image(story: bytes, name: str, drive: int) -> bytes:
    data = slots(check_story(story), name)
    records = RECORDS[drive]
    if len(data) > records * PER_SECTOR:
        cap = (records * PER_SECTOR - 1) * SLOT
        raise DiskError(f"story is {len(story)} bytes; a TPDD{drive} story disk holds at most {cap}")
    out = bytearray()
    for r in range(records):
        sector = b"".join(data[r * PER_SECTOR:(r + 1) * PER_SECTOR]).ljust(DATA, b"\0")
        if drive == 1:
            out += bytes([LSC_256]) + bytes(12) + sector
        else:
            out += bytes(12) + b"\0" + sector
    return bytes(out)


PIECE = 512


def split(story: bytes, name: str) -> dict[str, bytes]:
    """The story as 512-byte pieces: {"ZORK00.DO": bytes 0-511, ...}."""
    story = check_story(story)
    prefix = "".join(c for c in name.upper() if c.isalnum())[:4]
    if not prefix:
        raise DiskError("the name needs at least one letter or digit")
    return {f"{prefix}{i:02X}.DO": story[i * PIECE:(i + 1) * PIECE]
            for i in range((len(story) + PIECE - 1) // PIECE)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("story")
    ap.add_argument("--name", help="game name, up to 5 chars (default: story file name)")
    ap.add_argument("--drive", type=int, choices=(1, 2), default=1, help="TPDD1 (default) or TPDD2")
    ap.add_argument("-o", "--out", help="image file (default NAME.pdd1 / NAME.pdd2)")
    ap.add_argument("--split", metavar="DIR", help="write 512-byte files for split mode into DIR instead")
    args = ap.parse_args()
    name = (args.name or os.path.basename(args.story).split(".")[0])[:5].upper()
    if args.split:
        try:
            pieces = split(open(args.story, "rb").read(), name)
        except DiskError as e:
            print(f"z100disk: {e}", file=sys.stderr)
            return 1
        os.makedirs(args.split, exist_ok=True)
        for fn, data in pieces.items():
            open(os.path.join(args.split, fn), "wb").write(data)
        print(f"{args.split}: {len(pieces)} files, {min(pieces)} to {max(pieces)}")
        return 0
    out = args.out or f"{name}.pdd{args.drive}"
    try:
        img = image(open(args.story, "rb").read(), name, args.drive)
    except DiskError as e:
        print(f"z100disk: {e}", file=sys.stderr)
        return 1
    open(out, "wb").write(img)
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
