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
"""Small two-pass Intel 8080/8085 assembler.

Accepts the syntax used by VirtualT's IDE assembler as far as z100.asm needs:
labels (with or without ':'), equ, org, db, dw, ds, .aseg/.list (ignored),
numbers in decimal, NNNd, NNNh, 0xNN, NNNb, NNNo/NNNq, 'c' character constants, and
expressions with + - * / % & | ^ << >> ~ and parentheses. "$" is the
current location.

    asm85.py SRC.asm -o OUT.hex [--bin OUT.bin] [--lst OUT.lst]
             [--fill 0x00] [--start 0] [--end 0x7fff] [-D NAME=VALUE]
"""

from __future__ import annotations

import argparse
import re
import sys

REG = {"b": 0, "c": 1, "d": 2, "e": 3, "h": 4, "l": 5, "m": 6, "a": 7}
RP = {"b": 0, "d": 1, "h": 2, "sp": 3}
RP_PUSH = {"b": 0, "d": 1, "h": 2, "psw": 3}

# mnemonic -> (opcode, operand kind)
#   none | r8dst | r8src | mov | rp | rp_push | rpbd | imm8 | imm16 | r8imm | rpimm | rst
OPS = {
    "nop": (0x00, "none"), "hlt": (0x76, "none"), "di": (0xF3, "none"), "ei": (0xFB, "none"),
    "rlc": (0x07, "none"), "rrc": (0x0F, "none"), "ral": (0x17, "none"), "rar": (0x1F, "none"),
    "daa": (0x27, "none"), "cma": (0x2F, "none"), "stc": (0x37, "none"), "cmc": (0x3F, "none"),
    "rim": (0x20, "none"), "sim": (0x30, "none"),
    "xchg": (0xEB, "none"), "xthl": (0xE3, "none"), "sphl": (0xF9, "none"), "pchl": (0xE9, "none"),
    "ret": (0xC9, "none"), "rnz": (0xC0, "none"), "rz": (0xC8, "none"), "rnc": (0xD0, "none"),
    "rc": (0xD8, "none"), "rpo": (0xE0, "none"), "rpe": (0xE8, "none"), "rp": (0xF0, "none"),
    "rm": (0xF8, "none"),
    "mov": (0x40, "mov"),
    "mvi": (0x06, "r8imm"),
    "inr": (0x04, "r8dst"), "dcr": (0x05, "r8dst"),
    "add": (0x80, "r8src"), "adc": (0x88, "r8src"), "sub": (0x90, "r8src"), "sbb": (0x98, "r8src"),
    "ana": (0xA0, "r8src"), "xra": (0xA8, "r8src"), "ora": (0xB0, "r8src"), "cmp": (0xB8, "r8src"),
    "adi": (0xC6, "imm8"), "aci": (0xCE, "imm8"), "sui": (0xD6, "imm8"), "sbi": (0xDE, "imm8"),
    "ani": (0xE6, "imm8"), "xri": (0xEE, "imm8"), "ori": (0xF6, "imm8"), "cpi": (0xFE, "imm8"),
    "in": (0xDB, "imm8"), "out": (0xD3, "imm8"),
    "lxi": (0x01, "rpimm"), "dad": (0x09, "rp"), "inx": (0x03, "rp"), "dcx": (0x0B, "rp"),
    "push": (0xC5, "rp_push"), "pop": (0xC1, "rp_push"),
    "ldax": (0x0A, "rpbd"), "stax": (0x02, "rpbd"),
    "lda": (0x3A, "imm16"), "sta": (0x32, "imm16"), "lhld": (0x2A, "imm16"), "shld": (0x22, "imm16"),
    "jmp": (0xC3, "imm16"), "jnz": (0xC2, "imm16"), "jz": (0xCA, "imm16"), "jnc": (0xD2, "imm16"),
    "jc": (0xDA, "imm16"), "jpo": (0xE2, "imm16"), "jpe": (0xEA, "imm16"), "jp": (0xF2, "imm16"),
    "jm": (0xFA, "imm16"),
    "call": (0xCD, "imm16"), "cnz": (0xC4, "imm16"), "cz": (0xCC, "imm16"), "cnc": (0xD4, "imm16"),
    "cc": (0xDC, "imm16"), "cpo": (0xE4, "imm16"), "cpe": (0xEC, "imm16"), "cp": (0xF4, "imm16"),
    "cm": (0xFC, "imm16"),
    "rst": (0xC7, "rst"),
}
SIZE = {"none": 1, "mov": 1, "r8dst": 1, "r8src": 1, "rp": 1, "rp_push": 1, "rpbd": 1, "rst": 1,
        "imm8": 2, "r8imm": 2, "imm16": 3, "rpimm": 3}
DIRECTIVES = {"org", "db", "dw", "ds", "if", "else", "endif", "error"}
IGNORED = {".aseg", ".list", ".nolist", ".cseg", ".dseg", "end", "title", "page", "name"}


class AsmError(Exception):
    pass


def split_operands(s: str) -> list[str]:
    """Split on commas that are not inside quotes or parentheses."""
    out, cur, depth, q = [], "", 0, None
    for ch in s:
        if q:
            cur += ch
            if ch == q:
                q = None
        elif ch in "'\"":
            q = ch
            cur += ch
        elif ch == "(":
            depth += 1
            cur += ch
        elif ch == ")":
            depth -= 1
            cur += ch
        elif ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip() or out:
        out.append(cur.strip())
    return out


def strip_comment(line: str) -> str:
    q = None
    for i, ch in enumerate(line):
        if q:
            if ch == q:
                q = None
        elif ch in "'\"":
            q = ch
        elif ch == ";":
            return line[:i]
    return line


_TOKEN = re.compile(r"\s*(?:(?P<num>\$[0-9a-fA-F]+|0x[0-9a-fA-F]+|[0-9][0-9a-fA-F]*[hH]|[0-9]+[dD](?![0-9a-zA-Z_])|[0-7]+[oOqQ]|[01]+[bB](?![0-9a-fA-F])|[0-9]+)"
                    r"|(?P<chr>'(?:[^'\\]|\\.)')"
                    r"|(?P<name>[A-Za-z_.?@][\w.?@$]*)"
                    r"|(?P<dollar>\$)"
                    r"|(?P<op><<|>>|[-+*/%&|^~()]))")


def parse_number(t: str) -> int:
    tl = t.lower()
    if tl.startswith("0x"):
        return int(tl[2:], 16)
    if tl.startswith("$"):
        return int(tl[1:], 16)
    if tl.endswith("h"):
        return int(tl[:-1], 16)
    if tl.endswith("b") and re.fullmatch(r"[01]+b", tl):
        return int(tl[:-1], 2)
    if re.fullmatch(r"[0-9]+d", tl):
        return int(tl[:-1], 10)
    if re.fullmatch(r"[0-7]+[oq]", tl):
        return int(tl[:-1], 8)
    return int(tl, 10)


class Expr:
    """Recursive-descent evaluator; unknown names raise KeyError (pass 1 tolerates)."""

    def __init__(self, text: str, syms: dict[str, int], pc: int):
        self.toks = []
        pos = 0
        text = text.strip()
        while pos < len(text):
            m = _TOKEN.match(text, pos)
            if not m or m.end() == pos:
                raise AsmError(f"bad expression: {text!r}")
            pos = m.end()
            kind = m.lastgroup
            self.toks.append((kind, m.group(kind)))
            if pos < len(text) and not text[pos:].strip():
                break
        self.i = 0
        self.syms, self.pc = syms, pc

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else (None, None)

    def take(self):
        t = self.peek()
        self.i += 1
        return t

    def value(self) -> int:
        v = self.bor()
        if self.i != len(self.toks):
            raise AsmError("trailing junk in expression")
        return v

    def bor(self):
        v = self.bxor()
        while self.peek() == ("op", "|"):
            self.take()
            v |= self.bxor()
        return v

    def bxor(self):
        v = self.band()
        while self.peek() == ("op", "^"):
            self.take()
            v ^= self.band()
        return v

    def band(self):
        v = self.shift()
        while self.peek() == ("op", "&"):
            self.take()
            v &= self.shift()
        return v

    def shift(self):
        v = self.add()
        while self.peek() in (("op", "<<"), ("op", ">>")):
            op = self.take()[1]
            r = self.add()
            v = v << r if op == "<<" else v >> r
        return v

    def add(self):
        v = self.mul()
        while self.peek() in (("op", "+"), ("op", "-")):
            op = self.take()[1]
            r = self.mul()
            v = v + r if op == "+" else v - r
        return v

    def mul(self):
        v = self.unary()
        while self.peek() in (("op", "*"), ("op", "/"), ("op", "%")):
            op = self.take()[1]
            r = self.unary()
            if op == "*":
                v *= r
            elif op == "/":
                v = int(v / r) if r else 0
            else:
                v = v % r if r else 0
        return v

    def unary(self):
        k, t = self.peek()
        if (k, t) == ("op", "-"):
            self.take()
            return -self.unary()
        if (k, t) == ("op", "+"):
            self.take()
            return self.unary()
        if (k, t) == ("op", "~"):
            self.take()
            return ~self.unary()
        return self.atom()

    def atom(self):
        k, t = self.take()
        if k == "num":
            return parse_number(t)
        if k == "chr":
            body = t[1:-1]
            return ord(body[1]) if body.startswith("\\") else ord(body)
        if k == "dollar":
            return self.pc
        if k == "name":
            low = t.lower()
            if low in ("high", "low") and self.peek() == ("op", "("):
                v = self.atom()
                return (v >> 8) & 0xFF if low == "high" else v & 0xFF
            if low in self.syms:
                return self.syms[low]
            raise KeyError(t)
        if (k, t) == ("op", "("):
            v = self.bor()
            if self.take() != ("op", ")"):
                raise AsmError("missing )")
            return v
        raise AsmError(f"unexpected token {t!r}")


def parse_line(line: str):
    """Return (label, op, operands-text)."""
    text = strip_comment(line).rstrip()
    if not text.strip():
        return None, None, ""
    label = None
    if not text[0].isspace():
        m = re.match(r"([A-Za-z_.?@][\w.?@$]*):?", text)
        if not m:
            raise AsmError(f"bad label in {line!r}")
        label = m.group(1)
        rest = text[m.end():]
        # "name equ x" / "name: op"
        if label.lower() in OPS or label.lower() in IGNORED or label.lower() in DIRECTIVES:
            if not m.group(0).endswith(":"):  # "error:" is a label
                label, rest = None, text
    else:
        rest = text
    parts = rest.strip().split(None, 1)
    op = parts[0].lower() if parts else None
    args = parts[1].strip() if len(parts) > 1 else ""
    return label, op, args


def assemble(src: str, defines: dict[str, int] | None = None):
    lines = src.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    syms: dict[str, int] = {k.lower(): v for k, v in (defines or {}).items()}
    locked = set(syms)  # -D values win over the source's own equ

    def ev(text, pc, final):
        try:
            return Expr(text, syms, pc).value()
        except KeyError as e:
            if final:
                raise AsmError(f"undefined symbol {e}")
            return 0

    mem: dict[int, int] = {}
    listing: list[str] = []
    for final in (False, True):
        pc = 0
        conds: list[tuple[bool, bool]] = []  # (this branch on, enclosing on)
        for n, line in enumerate(lines, 1):
            try:
                label, op, args = parse_line(line)
                start = pc
                # if expr / else / endif; the expression must be known on pass 1
                active = all(c[0] for c in conds)
                if op == "if":
                    conds.append((active and ev(args, pc, True) != 0, active))
                elif op == "else":
                    if not conds:
                        raise AsmError("else without if")
                    on, outer = conds[-1]
                    conds[-1] = (outer and not on, outer)
                elif op == "endif":
                    if not conds:
                        raise AsmError("endif without if")
                    conds.pop()
                if op in ("if", "else", "endif") or not active:
                    if final:
                        listing.append(f"                {line}" if active or op else f"              - {line}")
                    continue
                if op == "error":
                    # "error MESSAGE" in an active branch stops the build
                    if final:
                        raise AsmError(f"error: {args}")
                    continue
                emitted: list[int] = []
                if op == "equ" or op == "=" or op == "set":
                    if not label:
                        raise AsmError("equ without a name")
                    if label.lower() not in locked:
                        syms[label.lower()] = ev(args, pc, final)
                    if final:
                        listing.append(f"{syms[label.lower()]:04X}           {line}")
                    continue
                if label:
                    if not final and label.lower() in syms and op not in ("equ",):
                        raise AsmError(f"duplicate label {label}")
                    syms[label.lower()] = pc
                if op is None or op in IGNORED:
                    if final:
                        listing.append(f"{pc:04X}           {line}" if label else f"                {line}")
                    continue
                if op == "org":
                    pc = ev(args, pc, True)
                    if label:
                        syms[label.lower()] = pc
                elif op == "ds":
                    ops_ = split_operands(args)
                    count = ev(ops_[0], pc, True)
                    fill = ev(ops_[1], pc, final) if len(ops_) > 1 else None
                    if fill is not None:
                        emitted = [fill & 0xFF] * count
                    else:
                        pc += count
                elif op == "db":
                    for a in split_operands(args):
                        if len(a) >= 2 and a[0] == a[-1] and a[0] in "'\"" and len(a) != 3:
                            emitted += [ord(c) for c in a[1:-1]]
                        elif len(a) == 3 and a[0] == a[-1] and a[0] in "'\"":
                            emitted.append(ord(a[1]))
                        else:
                            emitted.append(ev(a, pc, final) & 0xFF)
                elif op == "dw":
                    for a in split_operands(args):
                        v = ev(a, pc, final) & 0xFFFF
                        emitted += [v & 0xFF, v >> 8]
                elif op in OPS:
                    emitted = encode(op, split_operands(args) if args else [],
                                     lambda t: ev(t, pc, final))
                else:
                    raise AsmError(f"unknown mnemonic {op!r}")
                if final:
                    for i, b in enumerate(emitted):
                        a = (pc + i) & 0xFFFF
                        if a in mem and mem[a] != b:
                            raise AsmError(f"overlapping output at {a:04X}")
                        mem[a] = b
                    hexs = " ".join(f"{b:02X}" for b in emitted[:4])
                    listing.append(f"{start:04X} {hexs:<11} {line}")
                pc += len(emitted)
            except AsmError as e:
                raise AsmError(f"line {n}: {e}\n  {line.strip()}") from None
        if conds:
            raise AsmError("if without endif")
    return mem, syms, listing


def encode(op: str, a: list[str], ev) -> list[int]:
    base, kind = OPS[op]

    def need(n):
        if len(a) != n:
            raise AsmError(f"{op} takes {n} operand(s)")

    def reg(t):
        r = t.strip().lower()
        if r not in REG:
            raise AsmError(f"bad register {t!r}")
        return REG[r]

    def pair(t, table):
        r = t.strip().lower()
        if r not in table:
            raise AsmError(f"bad register pair {t!r}")
        return table[r]

    if kind == "none":
        need(0)
        return [base]
    if kind == "mov":
        need(2)
        d, s = reg(a[0]), reg(a[1])
        if d == 6 and s == 6:
            raise AsmError("mov m,m is hlt")
        return [base | d << 3 | s]
    if kind == "r8dst":
        need(1)
        return [base | reg(a[0]) << 3]
    if kind == "r8src":
        need(1)
        return [base | reg(a[0])]
    if kind == "r8imm":
        need(2)
        return [base | reg(a[0]) << 3, ev(a[1]) & 0xFF]
    if kind == "rp":
        need(1)
        return [base | pair(a[0], RP) << 4]
    if kind == "rp_push":
        need(1)
        return [base | pair(a[0], RP_PUSH) << 4]
    if kind == "rpbd":
        need(1)
        p = pair(a[0], RP)
        if p > 1:
            raise AsmError(f"{op} needs b or d")
        return [base | p << 4]
    if kind == "rpimm":
        need(2)
        v = ev(a[1]) & 0xFFFF
        return [base | pair(a[0], RP) << 4, v & 0xFF, v >> 8]
    if kind == "imm8":
        need(1)
        return [base, ev(a[0]) & 0xFF]
    if kind == "imm16":
        need(1)
        v = ev(a[0]) & 0xFFFF
        return [base, v & 0xFF, v >> 8]
    if kind == "rst":
        need(1)
        n = ev(a[0])
        if not 0 <= n <= 7:
            raise AsmError("rst 0..7")
        return [base | n << 3]
    raise AssertionError(kind)


def to_intel_hex(data: bytes, start: int, rec: int = 32) -> str:
    out = []
    for i in range(0, len(data), rec):
        chunk = data[i:i + rec]
        addr = start + i
        body = [len(chunk), addr >> 8, addr & 0xFF, 0, *chunk]
        out.append(":" + "".join(f"{b:02X}" for b in body) + f"{(-sum(body)) & 0xFF:02X}")
    out.append(":00000001FF")
    return "\n".join(out) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src")
    ap.add_argument("-o", "--hex")
    ap.add_argument("--bin")
    ap.add_argument("--lst")
    ap.add_argument("--start", type=lambda s: int(s, 0), default=None)
    ap.add_argument("--end", type=lambda s: int(s, 0), default=None, help="last address (inclusive)")
    ap.add_argument("--fill", type=lambda s: int(s, 0), default=0)
    ap.add_argument("-D", action="append", default=[], metavar="NAME=VALUE",
                    help="define a symbol; overrides an equ of the same name in the source")
    args = ap.parse_args()

    defines = {}
    for d in args.D:
        k, _, v = d.partition("=")
        defines[k] = parse_number(v) if v else 1
    try:
        mem, syms, listing = assemble(open(args.src, encoding="latin-1").read(), defines)
    except AsmError as e:
        print(f"{args.src}: {e}", file=sys.stderr)
        return 1
    if not mem:
        print("no output", file=sys.stderr)
        return 1
    lo = args.start if args.start is not None else min(mem)
    hi = args.end if args.end is not None else max(mem)
    data = bytes(mem.get(a, args.fill) for a in range(lo, hi + 1))
    if args.hex:
        open(args.hex, "w").write(to_intel_hex(data, lo))
    if args.bin:
        open(args.bin, "wb").write(data)
    if args.lst:
        with open(args.lst, "w") as f:
            f.write("\n".join(listing) + "\n\nSymbols:\n")
            for k in sorted(syms):
                f.write(f"  {k:<24} {syms[k]:04X}\n")
    print(f"{args.src}: {len(mem)} bytes, {lo:04X}-{hi:04X}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
