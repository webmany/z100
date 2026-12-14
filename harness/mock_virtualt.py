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
"""Tiny stand-in for VirtualT's socket server, for testing the harness offline.

Implements status, radix, rm/wm, load, cold_boot, reset, halt, run, lcd_mon,
key and terminate. When "enter" is typed after a line starting with RUN, it
"prints" the lines of --script to the LCD as lcdwrite events, scrolling like
the real 8x40 screen.

It stands in for tests that load a file and run it from BASIC, such as the
BASIC smoke test; REX and TPDD tests need a real VirtualT. From the top
folder:

    python3 harness/mock_virtualt.py --port 7001 --script harness/tests/smoke.expected &
    python3 harness/run_test.py --no-launch --port 7001 harness/tests/smoke.json
"""

import argparse
import re
import socket
import threading
import time

ROWS, COLS = 8, 40


class Mock:
    def __init__(self, script):
        self.mem = bytearray(65536)
        self.radix = 10
        self.running = True
        self.lcd_mon = False
        self.script = script
        self.typed = ""
        self.screen = [""] * ROWS
        self.row = 0

    def fmt(self, v):
        return f"{v:02X}" if self.radix == 16 else str(v)

    def lcd_print(self, conn, text):
        for i in range(0, max(len(text), 1), COLS):
            piece = text[i:i + COLS]
            if self.row == ROWS:  # scroll: real ROM rewrites every row
                self.screen = self.screen[1:] + [""]
                self.row = ROWS - 1
                for r, line in enumerate(self.screen):
                    self.event(conn, r + 1, 1, line.ljust(COLS))
            self.screen[self.row] = piece
            for r, line in enumerate(self.screen):
                self.mem[0xFE00 + r * COLS: 0xFE00 + (r + 1) * COLS] = line.ljust(COLS).encode()
            self.event(conn, self.row + 1, 1, piece)
            self.row += 1

    def event(self, conn, r, c, data):
        if self.lcd_mon:
            conn.sendall(f"event, lcdwrite, ({r},{c}),{data}\n".encode())
            time.sleep(0.01)

    def handle(self, conn, cmd):
        words = cmd.split()
        op = words[0].lower() if words else ""
        if op == "status":
            return [f"Model=m100, CPU {'running' if self.running else 'halted'}"], "Ok"
        if op == "radix":
            if len(words) < 2 or words[1] not in ("10", "16"):
                return [], "Parameter error"
            self.radix = int(words[1])
            return [], "Ok"
        if op in ("rm", "read_mem"):
            addr = int(words[1], 0)
            n = int(words[2], 0) if len(words) > 2 else 1
            return [" ".join(self.fmt(self.mem[(addr + i) & 0xFFFF]) for i in range(n))], "Ok"
        if op in ("wm", "write_mem"):
            addr = int(words[1], 0)
            for i, v in enumerate(words[2:]):
                self.mem[(addr + i) & 0xFFFF] = int(v, 0) & 0xFF
            if addr == 0xFFAA and self.mem[0xFFAA]:  # keys put in the ROM typeahead buffer
                n, self.mem[0xFFAA] = self.mem[0xFFAA], 0
                for k in range(n):
                    ch, flag = self.mem[0xFFAB + 2 * k], self.mem[0xFFAC + 2 * k]
                    self.key(conn, "enter" if (ch, flag) == (13, 1) else chr(ch))
            return [], "Ok"
        if op == "load":
            if len(words) < 2:
                return [], "Load Error"
            import os
            self.lcd_print(conn, " " + os.path.basename(words[1]).upper())
            self.lcd_print(conn, "Select: _")
            return [], "Ok"
        if op in ("cold_boot", "reset", "run"):
            self.running = True
            return [], "Ok"
        if op == "halt":
            self.running = False
            return [], "Ok"
        if op in ("lcd_mon", "lm"):
            if len(words) > 1:
                self.lcd_mon = words[1] == "on"
            return ([] if len(words) > 1 else ["on" if self.lcd_mon else "off"]), "Ok"
        if op == "key":
            for tok in re.findall(r'"((?:\\.|[^"\\])*)"|(\S+)', cmd[3:]):
                quoted, special = tok
                if quoted or not special:
                    for ch in re.sub(r"\\(.)", r"\1", quoted):
                        self.key(conn, ch)
                else:
                    self.key(conn, special.lower())
            return [], "Ok"
        if op == "terminate":
            return [], "Ok"
        return [], "Parameter error"

    def key(self, conn, k):
        if k != "enter":
            self.typed += k
            return
        line, self.typed = self.typed, ""
        self.lcd_print(conn, line)
        if line.upper() == "BASIC":
            self.lcd_print(conn, "Ok")
        if line.upper().startswith("RUN"):
            threading.Thread(target=self.run_script, args=(conn,), daemon=True).start()

    def run_script(self, conn):
        time.sleep(0.3)
        for line in self.script:
            self.lcd_print(conn, line)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=7001)
    ap.add_argument("--script", help="lines the fake program prints after RUN")
    a = ap.parse_args()
    script = [l.rstrip("\n") for l in open(a.script)] if a.script else []
    srv = socket.create_server(("127.0.0.1", a.port))
    print(f"mock VirtualT on {a.port}", flush=True)
    conn, _ = srv.accept()
    m = Mock(script)
    while True:
        data = conn.recv(65536)
        if not data:
            break
        lines, term = m.handle(conn, data.decode("latin-1"))
        conn.sendall(("".join(l + "\n" for l in lines) + term).encode())
        if data.startswith(b"terminate"):
            break
    conn.close()


if __name__ == "__main__":
    main()
