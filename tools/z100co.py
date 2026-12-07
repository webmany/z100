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
"""Build Z100.CO, the TPDD version of z100, for the Model 100 / Tandy 102
(or, with -D pc8201=1, the NEC PC-8201A).

Assembles src/z100.asm with -D tpdd=1 twice: once to learn the code's size,
then at the address that ends it just below MAXRAM (F5F0h; PC-8201A F380h),
and writes a .CO file (load address, length, entry address, then the code).

    z100co.py [src/z100.asm] [-o build/Z100.CO] [--lst FILE] [-D NAME=VALUE ...]

Load it with
    CLEAR 0,<address>: LOADM "Z100": KILL "Z100.CO": CALL <address>
(BLOAD and EXEC instead of LOADM and CALL on the PC-8201A)
(the address is printed, and the README explains it), or pick Z100.BA in
the main menu: a one-line BASIC program, written next to the .CO, that
does the same.
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from asm85 import AsmError, assemble, parse_number  # noqa: E402

MAXRAM = 0xF5F0
MAXRAM_PC8201 = 0xF380


def maxram(defines: dict[str, int]) -> int:
    return MAXRAM_PC8201 if defines.get("pc8201") else MAXRAM


def build(src: str, defines: dict[str, int]) -> tuple[int, bytes, list[str]]:
    d = dict(defines, tpdd=1, coorg=0x8000)
    mem, _, _ = assemble(src, d)
    size = max(mem) - min(mem) + 1
    top = maxram(defines)
    org = (top - size) & ~0xF
    d["coorg"] = org
    mem, syms, listing = assemble(src, d)
    lo, hi = min(mem), max(mem)
    if lo != org or hi >= top:
        raise AsmError(f"code at {lo:04X}-{hi:04X} doesn't fit below {top:04X}")
    code = bytes(mem.get(a, 0) for a in range(lo, hi + 1))
    listing += ["", "Symbols:"] + [f"  {k:<24} {syms[k]:04X}" for k in sorted(syms)]
    return org, code, listing


def co_file(org: int, code: bytes) -> bytes:
    """A .CO file: load address, length, entry address (little-endian), code."""
    return org.to_bytes(2, "little") + len(code).to_bytes(2, "little") + org.to_bytes(2, "little") + code


def start_line(org: int, pc8201: bool = False) -> str:
    """The BASIC line that loads and starts Z100.CO (the NEC's BASIC says
    BLOAD and EXEC for LOADM and CALL)."""
    load, call = ("BLOAD", "EXEC") if pc8201 else ("LOADM", "CALL")
    return f'CLEAR 0,{org}: {load} "Z100": KILL "Z100.CO": {call} {org}'


def _nec_number(n: int) -> bytes:
    """A whole number as the PC-8201A's BASIC stores it in a program line:
    11h-1Ah for 0-9, 1Ch and 2 bytes up to 32767, else 1Dh and a 4-byte
    Microsoft single (mantissa low to high, sign bit clear, then exponent)."""
    if n < 10:
        return bytes([0x11 + n])
    if n < 32768:
        return b"\x1c" + n.to_bytes(2, "little")
    e = n.bit_length()
    m = (n << (24 - e)) & 0x7FFFFF
    return b"\x1d" + m.to_bytes(3, "little") + bytes([0x80 + e])


def loader_ba(org: int, pc8201: bool = False) -> bytes:
    """Z100.BA: start_line as line 10 of a tokenized BASIC program, as the
    machine's BASIC keeps it in RAM (and TS-DOS and the like store it):
    each line is the address of the next (as loaded at 8001h; BASIC fixes
    these up), the line number, the tokens and a 0, and the program ends
    with a 0 address."""
    if pc8201:  # CLEAR 92h, BLOAD C0h, KILL CFh, EXEC BCh; numbers in binary
        body = (b"\x92 " + _nec_number(0) + b"," + _nec_number(org) + b':\xc0"Z100":\xcf"Z100.CO":\xbc '
                + _nec_number(org))
    else:  # CLEAR A7h, LOAD 9Bh (+M), KILL BDh, CALL B9h; numbers in ASCII
        body = (b"\xa7 0," + str(org).encode() + b':\x9bM"Z100":\xbd"Z100.CO":\xb9 '
                + str(org).encode())
    line = (10).to_bytes(2, "little") + body + b"\0"
    return (0x8001 + 2 + len(line)).to_bytes(2, "little") + line + b"\0\0"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", nargs="?", default="src/z100.asm")
    ap.add_argument("-o", "--out", default="build/Z100.CO")
    ap.add_argument("--lst")
    ap.add_argument("-D", action="append", default=[], metavar="NAME=VALUE")
    args = ap.parse_args()
    defines = {}
    for item in args.D:
        k, _, v = item.partition("=")
        defines[k] = parse_number(v) if v else 1
    try:
        org, code, listing = build(open(args.src, encoding="latin-1").read(), defines)
    except AsmError as e:
        print(f"{args.src}: {e}", file=sys.stderr)
        return 1
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    open(args.out, "wb").write(co_file(org, code))
    ba = os.path.join(os.path.dirname(args.out), "Z100.BA")
    open(ba, "wb").write(loader_ba(org, bool(defines.get("pc8201"))))
    if args.lst:
        open(args.lst, "w").write("\n".join(listing) + "\n")
    machine = "PC-8201A" if defines.get("pc8201") else "Model 100"
    print(f"{args.out}: {len(code)} bytes at {org:04X}h; on the {machine}:")
    print(f"  {start_line(org, bool(defines.get('pc8201')))}")
    print(f"  (or copy {ba} too and pick Z100.BA in the menu)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
