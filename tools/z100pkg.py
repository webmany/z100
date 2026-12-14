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
"""Package a version 3 Z-code story into REX blocks for z100.

Python port of z100pkg.c (Clinton Reddekop, 2015, GPL v3). Output is identical
to the C program's: NAME0.BX .. NAMEn.BX, each one 32K REX block.

Block layout:
  block 0:   interpreter bytes 0..12031, then story bytes, to offset 32639
  block 1-4: interpreter bytes 0..255 (interrupt stubs, name), then story
             bytes to offset 32639
  Consecutive blocks repeat the last 128 story bytes of the previous block.
  Interpreter byte 42h-46h = game name (5 chars, space padded),
  47h = block digit, 49h = number of blocks.

    z100pkg.py STORY.z3 --interp build/z100.bin [--name ZORK1] [-o OUTDIR]
"""

from __future__ import annotations

import argparse
import os
import sys

BLOCK = 32 * 1024
DATA_END = 32640          # story data stops here in every block
BLOCK0_START = 12032      # story data starts here in block 0
BLOCKN_START = 256        # ... and here in blocks 1-4
OVERLAP = 128
MAX_BLOCKS = 5
# What z100 can run, for every way of packaging a story (z100disk.py and
# z100pkg_gui.py check stories with story_problem() too)
MAX_DYN = 20480           # dynamic memory
MAX_STORY = 128 * 1024    # version 3's limit
# the most story bytes MAX_BLOCKS blocks hold (more than MAX_STORY)
REX_MAX = (DATA_END - BLOCK0_START - OVERLAP) + (DATA_END - BLOCKN_START - OVERLAP) * (MAX_BLOCKS - 1)


class PkgError(Exception):
    pass


def header_length(story: bytes) -> int:
    """The story's length from its header; 0 if the header doesn't say (old files)."""
    return (story[0x1A] << 8 | story[0x1B]) * 2


def story_problem(story: bytes) -> str | None:
    """Why z100 can't run this story file, or None."""
    if len(story) < 64:
        return "story file too short"
    if story[0] != 3:
        return f"story is version {story[0]}; z100 runs version 3 only"
    if header_length(story) > len(story):
        return "story file is shorter than its header says"
    dynsize = story[0x0E] << 8 | story[0x0F]
    if dynsize > MAX_DYN:
        return f"dynamic memory is {dynsize} bytes; z100 allows at most {MAX_DYN}"
    return None


def rex_length(story: bytes) -> int:
    """How many bytes of the file go into the REX blocks: the whole file, as
    z100pkg.c did, unless it's longer than 128K (padding past the real image)."""
    if len(story) <= MAX_STORY:
        return len(story)
    if header_length(story):
        return MAX_STORY
    raise PkgError("story file too long")


def block_count(gamelength: int) -> int:
    first = DATA_END - BLOCK0_START - OVERLAP                      # 20480
    rest = DATA_END - BLOCKN_START - OVERLAP                       # 32256
    for n in range(1, MAX_BLOCKS):
        if gamelength <= first + rest * (n - 1):
            return n
    return MAX_BLOCKS


def package(story: bytes, interp: bytes, name: str) -> list[bytes]:
    problem = story_problem(story)
    if problem:
        raise PkgError(problem)
    gamelength = rex_length(story)
    if len(interp) < BLOCK0_START:
        raise PkgError("interpreter image is shorter than 12032 bytes")

    interp = bytearray(interp[:BLOCK0_START])
    name = name[:5]
    interp[0x42:0x47] = name.ljust(5).encode("ascii")
    interp[0x49] = block_count(gamelength)

    game = story[:gamelength]
    blocks, pos = [], 0
    for block in range(MAX_BLOCKS):
        interp[0x47] = ord("0") + block
        head = BLOCK0_START if block == 0 else BLOCKN_START
        out = bytearray(BLOCK)
        out[:head] = interp[:head]
        chunk = game[pos:pos + DATA_END - head]
        out[head:head + len(chunk)] = chunk
        blocks.append(bytes(out))
        pos += DATA_END - head - OVERLAP
        if pos >= gamelength:
            return blocks
    raise PkgError("story too big for 5 blocks")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("story")
    ap.add_argument("--interp", required=True, help="assembled z100 image (asm85.py --bin)")
    ap.add_argument("--name", help="game name, up to 5 chars (default: story file name)")
    ap.add_argument("-o", "--outdir", default=".")
    args = ap.parse_args()

    name = args.name or os.path.basename(args.story).split(".")[0]
    try:
        blocks = package(open(args.story, "rb").read(), open(args.interp, "rb").read(), name)
    except PkgError as e:
        print(f"z100pkg: {e}", file=sys.stderr)
        return 1
    os.makedirs(args.outdir, exist_ok=True)
    stem = name[:5]
    for i, b in enumerate(blocks):
        path = os.path.join(args.outdir, f"{stem}{i}.bx")
        open(path, "wb").write(b)
        print(path)
    print(f"wrote {len(blocks)} files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
