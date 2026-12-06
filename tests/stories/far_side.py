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
"""Self-test story: arithmetic, loops, calls into routines in every REX block.

The story is ~126K, so z100 packages it into 5 REX blocks. Story address ->
block (from z100pkg's layout):
    0x00000-0x0507F  block 0      0x0507F-0x0D07F  block 1
    0x0D07F-0x1507F  block 2      (64K boundary inside block 2)
    0x1507F-0x1D07F  block 3      0x1D07F-        block 4

Expected output is tests/far_side.expected.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "tools"))
from zstory import G, L, SP, Story  # noqa: E402

s = Story()

# ---- main (block 0) ----------------------------------------------------------
s.print_("z100 self test")
s.new_line()

# n(n+3) for n = 1..6, then the far routine continues n = 6..11 (+1002)
s.store(G(10), 0)
s.label("loop")
s.inc_chk(G(10), 6, branch="loop_done")
s.add(G(10), 3, store=SP)
s.mul(G(10), SP, store=SP)
s.print_num(SP)
s.print_(" ")
s.jump("loop")
s.label("loop_done")
s.call("far_a", 6)                 # block 1: prints the rest of the line
s.new_line()

s.call("far_b", 6000, store=G(1))  # block 2 (below 64K): returns arg + 770
s.print_num(G(1))
s.new_line()

s.call("far_c", store=SP)          # block 3 (above 64K): prints 821 822 823
s.new_line()

s.call("far_d", store=SP)          # block 4: prints the last line
s.new_line()

s.print_("arith ")                 # signed arithmetic
for op, a, b in (("add", 5, 2), ("sub", 2, 5), ("mul", -6, 7), ("div", -15, 2),
                 ("mod", -17, 5), ("div", 30000, -7)):
    getattr(s, op)(a, b, store=SP)
    s.print_num(SP)
    s.print_(" ")
s.new_line()
s.print_("done")
s.new_line()
s.quit()

# ---- far routines ------------------------------------------------------------
s.routine("far_a", nlocals=2, at=0x0A000)     # block 1
s.label("a_loop")
s.add(L(1), 3, store=SP)
s.mul(L(1), SP, store=SP)
s.add(SP, 1002, store=SP)
s.print_num(SP)
s.je(L(1), 11, branch="a_done")
s.print_(" ")
s.inc(L(1))
s.jump("a_loop")
s.label("a_done")
s.rtrue()

s.routine("far_b", nlocals=1, at=0x0F000)     # block 2, below 64K
s.add(L(1), 770, store=SP)
s.ret(SP)

s.routine("far_c", nlocals=1, init=[820], at=0x18000)   # block 3, above 64K
s.label("c_loop")
s.inc(L(1))
s.print_num(L(1))
s.je(L(1), 823, branch=True)
s.print_(" ")
s.jump("c_loop")

s.routine("far_d", at=0x1F000)                # block 4
s.print_("hello from the far side")
s.rtrue()

if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "far_side.z3"
    open(out, "wb").write(s.build())
    print(out)
