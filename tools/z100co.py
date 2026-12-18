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

Assembles src/z100.asm with -D tpdd=1: once to learn the code's size, then
at the address that ends it just below MAXRAM (F5F0h; PC-8201A F380h), and
writes a .CO file (load address, length, entry address, then the code).

SAVE and RESTORE aren't in the .CO: they're an overlay that z100 reads from
the drive into its page cache when one of them runs, written next to the
.CO as Z100SV.DO (and put on story disks by z100disk.py). It's assembled at
two page addresses (0 and 100h); the bytes that differ by 1 are the high
bytes of its own addresses, which z100 adds its load page to. The file is
the code (assembled at 0), then that list: each byte the distance to the
next byte to relocate (255: move on 255 without relocating), 0 at the end.
A build id, a checksum of the .CO and the overlay, is set in both so that
z100 doesn't run an overlay from another build.

    z100co.py [src/z100.asm] [-o build/Z100.CO] [--lst FILE] [-D NAME=VALUE ...]

Load it with
    CLEAR 0,<address>: LOADM "Z100": KILL "Z100.CO": CALL <address>
(BLOAD and EXEC instead of LOADM and CALL on the PC-8201A)
(the address is printed, and the README explains it), or pick Z100.BA in
the main menu: a short BASIC program, written next to the .CO, that
does the same.
"""

from __future__ import annotations

import argparse
import os
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from asm85 import AsmError, assemble, parse_number  # noqa: E402

MAXRAM = 0xF5F0
MAXRAM_PC8201 = 0xF380


def maxram(defines: dict[str, int]) -> int:
    return MAXRAM_PC8201 if defines.get("pc8201") else MAXRAM


OVNAME = "Z100SV.DO"
# the overlay is assembled at 0 and 100h, the .CO at 8000h and up
OVLIMIT = 0x8000


def _main(mem: dict[int, int]) -> tuple[int, int]:
    main = [a for a in mem if a >= OVLIMIT]
    return min(main), max(main)


def relocations(ov0: bytes, ov1: bytes) -> bytes:
    """The overlay's relocation list (see above) from its code assembled at
    0 and at 100h."""
    out, last = bytearray(), 0
    for i, (a, b) in enumerate(zip(ov0, ov1)):
        if a == b:
            continue
        if b != (a + 1) & 255:
            raise AsmError(f"overlay byte {i:04X} isn't relocatable ({a:02X} at 0, {b:02X} at 100h)")
        gap = i - last
        while gap >= 255:
            out.append(255)
            gap -= 255
        out.append(gap)
        last = i
    return bytes(out + b"\0")


def build(src: str, defines: dict[str, int]) -> tuple[int, bytes, list[str], bytes]:
    """(load address, code, listing, overlay file)."""
    top = maxram(defines)
    pages = 10
    for _ in range(5):
        d = dict(defines, tpdd=1, coorg=0x8000, ovorg=0, ovpages=pages)
        lo, hi = _main(assemble(src, d)[0])
        org = (top - (hi - lo + 1)) & ~0xF
        d["coorg"] = org
        mem, syms, listing = assemble(src, d)
        mem1 = assemble(src, dict(d, ovorg=0x100))[0]
        lo, hi = _main(mem)
        if lo != org or hi >= top:
            raise AsmError(f"code at {lo:04X}-{hi:04X} doesn't fit below {top:04X}")
        code = bytearray(mem.get(a, 0) for a in range(lo, hi + 1))
        if bytes(mem1.get(a, 0) for a in range(lo, hi + 1)) != code:
            raise AsmError("the .CO's code depends on where the overlay is (use ovbase+n)")
        n = syms["ovcend"]
        ov = bytearray(mem.get(a, 0) for a in range(n))
        ov += relocations(bytes(ov), bytes(mem1.get(a + 0x100, 0) for a in range(n)))
        need = (len(ov) + 255) // 256
        if need == pages:
            break
        pages = need
    else:
        raise AsmError("the overlay's size doesn't settle")
    ident = zlib.crc32(bytes(code) + bytes(ov)) & 0xFFFF or 1
    ov[6:8] = ident.to_bytes(2, "little")
    at = syms["ovidck"] + 1 - org
    code[at:at + 2] = ident.to_bytes(2, "little")
    listing += ["", "Symbols:"] + [f"  {k:<24} {syms[k]:04X}" for k in sorted(syms)]
    return org, bytes(code), listing, bytes(ov)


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


# Model 100 BASIC tokens used by Z100.BA (read from a program stored by
# VirtualT's Model 100 ROM); ELSE is stored with a ':' before it
M100_TOKENS = {"CLEAR": b"\xa7", "LOADM": b"\x9bM", "KILL": b"\xbd", "CALL": b"\xb9",
               "IF": b"\x8a", "THEN": b"\xcd", "ELSE": b":\x91", "GOTO": b"\x88",
               "PEEK": b"\xee", "POKE": b"\xa2", "AND": b"\xd5", "OR": b"\xd6",
               "INT": b"\xe0", "=": b"\xdd", "<": b"\xde", ">": b"\xdc",
               "+": b"\xd0", "-": b"\xd1", "*": b"\xd2", "/": b"\xd3"}


def _m100_line(text: str) -> bytes:
    """Tokenize a Model 100 BASIC statement list (keywords in capitals,
    numbers left as ASCII, strings as they are)."""
    out, i = b"", 0
    keys = sorted(M100_TOKENS, key=len, reverse=True)
    while i < len(text):
        if text[i] == '"':
            j = text.index('"', i + 1) + 1
            out += text[i:j].encode()
            i = j
            continue
        for k in keys:
            if text.startswith(k, i):
                out += M100_TOKENS[k]
                i += len(k)
                break
        else:
            out += text[i].encode()
            i += 1
    return out


def _program(lines: list[tuple[int, bytes]]) -> bytes:
    """Tokenized lines as a .BA file on a disk: each line is the address of
    the next (as loaded at 8001h; BASIC fixes these up), the line number,
    the tokens and a 0. In RAM a program ends with a 0 address, but the
    file leaves it out: TS-DOS adds one when it loads a .BA file, and two
    of them leave the Model 100's file addresses wrong."""
    out, addr = b"", 0x8001
    for num, body in lines:
        line = num.to_bytes(2, "little") + body + b"\0"
        addr += 2 + len(line)
        out += addr.to_bytes(2, "little") + line
    return out


def loader_ba(org: int, pc8201: bool = False, length: int | None = None) -> bytes:
    """Z100.BA: a tokenized BASIC program that runs start_line, as the
    machine's BASIC keeps it in RAM (and TS-DOS and the like store it).

    On the Model 100, given the code's length, it first checks that the
    directory entry of Z100.CO points at the file's header and, if not,
    moves it to the header found within the next 64 bytes. A .BA or .DO
    file loaded with an extra end (see _program) leaves later files'
    addresses a few bytes short; LOADM then reads a wrong header (?OM)
    and KILL would remove the wrong bytes. CLEAR comes after the check:
    run with a wrong address, it damaged the file in VirtualT."""
    if pc8201:  # CLEAR 92h, BLOAD C0h, KILL CFh, EXEC BCh; numbers in binary
        body = (b"\x92 " + _nec_number(0) + b"," + _nec_number(org) + b':\xc0"Z100":\xcf"Z100.CO":\xbc '
                + _nec_number(org))
        return _program([(10, body)])
    if length is None:
        return _program([(10, _m100_line(f'CLEAR 0,{org}:LOADM "Z100":KILL "Z100.CO":CALL {org}'))])
    h = [org & 255, org >> 8, length & 255, length >> 8]
    name = "".join(f" AND PEEK(A+{3 + i})={ord(c)}" for i, c in enumerate("Z100  CO"))
    lines = [
        (10, "A=63930"),  # first file entry (F9BAh), 11 bytes each
        (20, "IF PEEK(A)=255 THEN 60"),
        (30, f"IF PEEK(A)=160{name} THEN 40 ELSE A=A+11:GOTO 20"),
        (40, "P=PEEK(A+1)+256*PEEK(A+2):I=0"),
        (50, f"IF PEEK(P+I)<>{h[0]} OR PEEK(P+I+1)<>{h[1]} OR PEEK(P+I+2)<>{h[2]} OR PEEK(P+I+3)<>{h[3]}"
             " THEN I=I+1:IF I<64 THEN 50 ELSE 60"),
        (55, "P=P+I:POKE A+1,P-256*INT(P/256):POKE A+2,INT(P/256)"),
        (60, f'CLEAR 0,{org}:LOADM "Z100":KILL "Z100.CO":CALL {org}'),
    ]
    return _program([(n, _m100_line(t)) for n, t in lines])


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
        org, code, listing, ov = build(open(args.src, encoding="latin-1").read(), defines)
    except AsmError as e:
        print(f"{args.src}: {e}", file=sys.stderr)
        return 1
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    open(args.out, "wb").write(co_file(org, code))
    ba = os.path.join(os.path.dirname(args.out), "Z100.BA")
    open(ba, "wb").write(loader_ba(org, bool(defines.get("pc8201")), len(code)))
    ovpath = os.path.join(os.path.dirname(args.out), OVNAME)
    open(ovpath, "wb").write(ov)
    if args.lst:
        open(args.lst, "w").write("\n".join(listing) + "\n")
    machine = "PC-8201A" if defines.get("pc8201") else "Model 100"
    print(f"{args.out}: {len(code)} bytes at {org:04X}h; on the {machine}:")
    print(f"  {start_line(org, bool(defines.get('pc8201')))}")
    print(f"  (or copy {ba} too and pick Z100.BA in the menu)")
    print(f"{ovpath}: SAVE and RESTORE, {len(ov)} bytes ({(len(ov) + 255) // 256} pages):"
          " put it on the drive with the .Z3 (file mode)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
