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
"""Minimal builder for version 3 Z-machine story files, for interpreter tests.

Write a test as Python:

    s = Story()
    s.print_("hello"); s.new_line()
    s.add(5, 2, store=SP); s.print_num(SP)
    s.call("far", 3, store=G(5))          # routines by label
    s.quit()
    s.routine("far", nlocals=1, at=0x18000) # place code at a given address
    s.mul(L(1), 2, store=SP); s.ret(SP)
    open("t.z3", "wb").write(s.build())

Operands: int = constant, SP = stack, L(n) = local n (1-15), G(n) = global n,
Label("x") = address of a label (for jumps/branches use the label name).
Branches take `branch="label"` (or True/False to return true/false) and
`on=False` to branch when the condition is false.
"""

from __future__ import annotations

from dataclasses import dataclass

A0 = "abcdefghijklmnopqrstuvwxyz"
A1 = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
A2 = " \n0123456789.,!?_#'\"/\\-:()"  # index 0 = escape, 1 = newline


@dataclass(frozen=True)
class Var:
    n: int


SP = Var(0)


def L(n: int) -> Var:
    assert 1 <= n <= 15
    return Var(n)


def G(n: int) -> Var:
    assert 0 <= n <= 239
    return Var(16 + n)


@dataclass(frozen=True)
class Label:
    name: str


def zencode(text: str) -> bytes:
    zc: list[int] = []
    for ch in text:
        if ch == " ":
            zc.append(0)
        elif ch in A0:
            zc.append(6 + A0.index(ch))
        elif ch in A1:
            zc += [4, 6 + A1.index(ch)]
        elif ch in A2[1:]:
            zc += [5, 6 + A2.index(ch)]
        else:
            o = ord(ch)
            zc += [5, 6, o >> 5, o & 31]
    while len(zc) % 3 or not zc:
        zc.append(5)
    out = bytearray()
    for i in range(0, len(zc), 3):
        w = zc[i] << 10 | zc[i + 1] << 5 | zc[i + 2]
        if i + 3 == len(zc):
            w |= 0x8000
        out += bytes([w >> 8, w & 0xFF])
    return bytes(out)


class Story:
    """Memory map: header | abbrevs | objects | globals | (dynamic end) | dict | code."""

    def __init__(self, nobjects: int = 2, extra_dynamic: int = 256):
        self.code: dict[int, bytearray] = {}   # segments: start address -> bytes
        self.cur: int | None = None
        self.labels: dict[str, int] = {}
        self.fixups: list[tuple[int, str, str, int]] = []  # (addr, kind, label, base)
        self.objects = [{"name": f"obj{i}", "parent": 0, "sibling": 0, "child": 0, "attrs": 0}
                        for i in range(1, nobjects + 1)]
        self.extra_dynamic = extra_dynamic
        self.statics: list[tuple[str, bytes]] = []
        self._layout()
        self.segment(self.code_start)

    # ---- layout ------------------------------------------------------------

    def _layout(self) -> None:
        self.abbrevs = 0x40
        self.objtab = self.abbrevs + 96 * 2
        n = len(self.objects)
        self.proptabs = self.objtab + 31 * 2 + 9 * n
        self.prop_size = 1 + 2 * 8 + 1   # name length + up to 16 chars + terminator
        self.globals = self.proptabs + self.prop_size * n
        self.globals += self.globals & 1
        self.user_dyn = self.globals + 480
        self.static_base = self.user_dyn + self.extra_dynamic
        self.empty_str = self.static_base               # abbreviations all point here
        self.dictionary = self.static_base + 2
        self.static_data = self.dictionary + 4
        self.code_start = (self.static_data + 0x100) & ~1

    def object(self, n: int, name: str, parent=0, sibling=0, child=0, attrs=0) -> None:
        self.objects[n - 1] = dict(name=name, parent=parent, sibling=sibling, child=child, attrs=attrs)

    def static(self, name: str, data: bytes) -> None:
        """Bytes in static memory before the code; Label(name) gives the address."""
        self.statics.append((name, data))

    # ---- code emission -----------------------------------------------------

    def segment(self, addr: int) -> None:
        if addr not in self.code:
            self.code[addr] = bytearray()
        self.cur = addr

    @property
    def pc(self) -> int:
        return self.cur + len(self.code[self.cur])

    def emit(self, *bs: int) -> None:
        self.code[self.cur] += bytes(b & 0xFF for b in bs)

    def label(self, name: str) -> None:
        assert name not in self.labels, name
        self.labels[name] = self.pc

    def routine(self, name: str, nlocals: int = 0, init: list[int] | None = None,
                at: int | None = None) -> None:
        if at is not None:
            self.segment(at)
        if self.pc & 1:
            self.emit(0)  # routines must start on an even address in v3
        self.label(name)
        self.emit(nlocals)
        init = (init or []) + [0] * nlocals
        for v in init[:nlocals]:
            self.emit(v >> 8, v)

    def _optype(self, o) -> int:
        if isinstance(o, Var):
            return 2
        if isinstance(o, Label):
            return 0
        return 1 if 0 <= o <= 255 else 0

    def _operand(self, o) -> None:
        if isinstance(o, Var):
            self.emit(o.n)
        elif isinstance(o, Label):
            self.fixups.append((self.pc, "word", o.name, 0))
            self.emit(0, 0)
        elif 0 <= o <= 255 and self._optype(o) == 1:
            self.emit(o)
        else:
            o &= 0xFFFF
            self.emit(o >> 8, o)

    def _store(self, store) -> None:
        if store is not None:
            assert isinstance(store, Var)
            self.emit(store.n)

    def _branch(self, branch, on: bool) -> None:
        if branch is None:
            return
        bit = 0x80 if on else 0
        if branch is True or branch is False:
            self.emit(bit | 0x40 | (1 if branch else 0))
        else:
            self.fixups.append((self.pc, "branch", branch, bit))
            self.emit(0, 0)

    def op2(self, opc: int, a, b, store=None, branch=None, on=True) -> None:
        ta, tb = self._optype(a), self._optype(b)
        if ta != 0 and tb != 0:
            self.emit((0x40 if ta == 2 else 0) | (0x20 if tb == 2 else 0) | opc)
        else:
            self.emit(0xC0 | opc, ta << 6 | tb << 4 | 0x0F)
        self._operand(a)
        self._operand(b)
        self._store(store)
        self._branch(branch, on)

    def op1(self, opc: int, a, store=None, branch=None, on=True) -> None:
        self.emit(0x80 | self._optype(a) << 4 | opc)
        self._operand(a)
        self._store(store)
        self._branch(branch, on)

    def op0(self, opc: int, branch=None, on=True) -> None:
        self.emit(0xB0 | opc)
        self._branch(branch, on)

    def opv(self, opc: int, *ops, store=None, branch=None, on=True) -> None:
        types = 0
        for i in range(4):
            types |= (self._optype(ops[i]) if i < len(ops) else 3) << (6 - 2 * i)
        self.emit(0xE0 | opc, types)
        for o in ops:
            self._operand(o)
        self._store(store)
        self._branch(branch, on)

    # 2OP
    def je(self, a, b, branch, on=True): self.op2(1, a, b, branch=branch, on=on)
    def jl(self, a, b, branch, on=True): self.op2(2, a, b, branch=branch, on=on)
    def jg(self, a, b, branch, on=True): self.op2(3, a, b, branch=branch, on=on)
    def dec_chk(self, v: Var, b, branch, on=True): self.op2(4, v.n, b, branch=branch, on=on)
    def inc_chk(self, v: Var, b, branch, on=True): self.op2(5, v.n, b, branch=branch, on=on)
    def jin(self, a, b, branch, on=True): self.op2(6, a, b, branch=branch, on=on)
    def test(self, a, b, branch, on=True): self.op2(7, a, b, branch=branch, on=on)
    def or_(self, a, b, store): self.op2(8, a, b, store=store)
    def and_(self, a, b, store): self.op2(9, a, b, store=store)
    def test_attr(self, a, b, branch, on=True): self.op2(10, a, b, branch=branch, on=on)
    def set_attr(self, a, b): self.op2(11, a, b)
    def clear_attr(self, a, b): self.op2(12, a, b)
    def store(self, v: Var, b): self.op2(13, v.n, b)
    def insert_obj(self, a, b): self.op2(14, a, b)
    def loadw(self, a, b, store): self.op2(15, a, b, store=store)
    def loadb(self, a, b, store): self.op2(16, a, b, store=store)
    def get_prop(self, a, b, store): self.op2(17, a, b, store=store)
    def add(self, a, b, store): self.op2(20, a, b, store=store)
    def sub(self, a, b, store): self.op2(21, a, b, store=store)
    def mul(self, a, b, store): self.op2(22, a, b, store=store)
    def div(self, a, b, store): self.op2(23, a, b, store=store)
    def mod(self, a, b, store): self.op2(24, a, b, store=store)

    # 1OP
    def jz(self, a, branch, on=True): self.op1(0, a, branch=branch, on=on)
    def get_sibling(self, a, store, branch, on=True): self.op1(1, a, store=store, branch=branch, on=on)
    def get_child(self, a, store, branch, on=True): self.op1(2, a, store=store, branch=branch, on=on)
    def get_parent(self, a, store): self.op1(3, a, store=store)
    def inc(self, v: Var): self.op1(5, v.n)
    def dec(self, v: Var): self.op1(6, v.n)
    def remove_obj(self, a): self.op1(9, a)
    def print_obj(self, a): self.op1(10, a)
    def ret(self, a): self.op1(11, a)
    def print_paddr(self, a): self.op1(13, a)
    def load(self, v: Var, store): self.op1(14, v.n, store=store)

    def jump(self, label: str) -> None:
        self.emit(0x8C)  # 1OP jump, large constant operand
        self.fixups.append((self.pc, "jump", label, 0))
        self.emit(0, 0)

    # 0OP
    def rtrue(self): self.op0(0)
    def rfalse(self): self.op0(1)
    def print_(self, text: str) -> None:
        self.op0(2)
        self.code[self.cur] += zencode(text)
    def print_ret(self, text: str) -> None:
        self.op0(3)
        self.code[self.cur] += zencode(text)
    def ret_popped(self): self.op0(8)
    def quit(self): self.op0(10)
    def new_line(self): self.op0(11)
    def show_status(self): self.op0(12)

    # VAR
    def call(self, routine: str, *args, store=SP) -> None:
        self.emit(0xE0, 0)  # types patched below
        types_at = self.pc - 1
        ops = [Label(routine)] + list(args)
        types = 0
        for i in range(4):
            types |= (self._optype(ops[i]) if i < len(ops) else 3) << (6 - 2 * i)
        self.code[self.cur][types_at - self.cur] = types
        self.fixups.append((self.pc, "packed", routine, 0))
        self.emit(0, 0)
        for o in args:
            self._operand(o)
        self._store(store)

    def storew(self, a, b, c): self.opv(1, a, b, c)
    def storeb(self, a, b, c): self.opv(2, a, b, c)
    def put_prop(self, a, b, c): self.opv(3, a, b, c)
    def sread(self, text, parse): self.opv(4, text, parse)
    def print_char(self, a): self.opv(5, a)
    def print_num(self, a): self.opv(6, a)
    def random(self, a, store): self.opv(7, a, store=store)
    def push(self, a): self.opv(8, a)
    def pull(self, v: Var): self.opv(9, v.n)

    # ---- output ------------------------------------------------------------

    def build(self, release: int = 1, serial: str = "261205") -> bytes:
        static_addrs, pos = {}, self.static_data
        for name, data in self.statics:
            static_addrs[name] = pos
            pos += len(data)
        if pos > self.code_start:
            raise ValueError("too much static data; raise the code start")
        labels = {**static_addrs, **self.labels}

        end = max(a + len(b) for a, b in self.code.items())
        end = (end + 1) & ~1
        mem = bytearray(end)

        mem[0] = 3
        mem[2:4] = release.to_bytes(2, "big")
        mem[4:6] = self.static_base.to_bytes(2, "big")     # high memory base
        mem[6:8] = self.code_start.to_bytes(2, "big")      # initial PC
        mem[8:10] = self.dictionary.to_bytes(2, "big")
        mem[0x0A:0x0C] = self.objtab.to_bytes(2, "big")
        mem[0x0C:0x0E] = self.globals.to_bytes(2, "big")
        mem[0x0E:0x10] = self.static_base.to_bytes(2, "big")
        mem[0x12:0x18] = serial.encode()
        mem[0x18:0x1A] = self.abbrevs.to_bytes(2, "big")

        for i in range(96):  # every abbreviation is the empty string
            mem[self.abbrevs + 2 * i:self.abbrevs + 2 * i + 2] = (self.empty_str // 2).to_bytes(2, "big")
        mem[self.empty_str:self.empty_str + 2] = zencode("")

        for i, o in enumerate(self.objects):
            e = self.objtab + 62 + 9 * i
            mem[e:e + 4] = o["attrs"].to_bytes(4, "big")
            mem[e + 4], mem[e + 5], mem[e + 6] = o["parent"], o["sibling"], o["child"]
            pt = self.proptabs + self.prop_size * i
            mem[e + 7:e + 9] = pt.to_bytes(2, "big")
            name = zencode(o["name"])
            if len(name) > 2 * 8:
                raise ValueError(f"object name too long: {o['name']}")
            mem[pt] = len(name) // 2
            mem[pt + 1:pt + 1 + len(name)] = name
            mem[pt + 1 + len(name)] = 0  # no properties

        mem[self.dictionary:self.dictionary + 4] = bytes([0, 7, 0, 0])  # no separators, no words
        for name, data in self.statics:
            a = static_addrs[name]
            mem[a:a + len(data)] = data

        for a, b in self.code.items():
            if any(mem[a:a + len(b)]):
                raise ValueError(f"code segment at {a:05X} overlaps other data")
            mem[a:a + len(b)] = b

        for at, kind, name, base in self.fixups:
            if name not in labels:
                raise ValueError(f"undefined label {name}")
            target = labels[name]
            if kind == "word":
                v = target
            elif kind == "packed":
                assert target % 2 == 0
                v = target // 2
            elif kind == "jump":
                v = target - (at + 2) + 2
            elif kind == "branch":
                off = target - (at + 2) + 2
                if not -8192 <= off < 8192:
                    raise ValueError(f"branch to {name} out of range")
                v = (base << 8) | (off & 0x3FFF)
            mem[at:at + 2] = (v & 0xFFFF).to_bytes(2, "big")

        mem[0x1A:0x1C] = (len(mem) // 2).to_bytes(2, "big")
        mem[0x1C:0x1E] = (sum(mem[0x40:]) & 0xFFFF).to_bytes(2, "big")
        return bytes(mem)
