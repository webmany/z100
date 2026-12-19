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
"""Pick z100's build options in a text menu (make menuconfig).

    menuconfig.py [--config .config] [--show]

The choices are saved as make variables in .config, which the Makefile
reads; a variable given on make's command line still wins. Keys: up/down
pick an option, space/Enter/left/right change it, S saves, Q quits (asking
to save changes), D restores the defaults. --show prints the settings.
"""

from __future__ import annotations

import argparse
import os
import sys

try:
    import curses
except ImportError:  # Python on Windows: the menu can't run, but the packager
    curses = None    # window (z100pkg_gui.py) still reads the options from here

# (make variable, title, [(value, label)], default, help)
OPTIONS = [
    ("TARGET", "Build", [("rex", "REX (option ROM)"), ("tpdd", "Z100.CO for a TPDD drive")], "rex",
     "REX: z100 runs from REX flash and the story goes in REX blocks. "
     "TPDD: z100 is a .CO file in RAM and reads the story from a TPDD drive."),
    ("MODEL", "Machine", [("100", "TRS-80 Model 100 / Tandy 102"), ("8201", "NEC PC-8201A"),
                          ("200", "Tandy 200")], "100",
     "The computer z100 is built for. The Tandy 200 has no TPDD build."),
    ("REX", "REX directory", [("48", "REX v4.8 or older (and VirtualT)"), ("49", "REX v4.9 or newer"),
                              ("sharp", "REX# (any version)")],
     "48", "Where REX keeps its directory: 4400h up to v4.8, 6400h from v4.9, 6100h on REX#."),
    ("STATUS", "Status line", [("1", "on"), ("0", "off")], "1",
     "Location, score and moves on the bottom row. Off: v0.1's 8 rows of text."),
    ("FASTSCREEN", "Fast screen", [("1", "on"), ("0", "off")], "1",
     "Lay out game text in a RAM copy of the screen and draw only changed "
     "cells when output stops. Off: the ROM draws each character."),
    ("FASTLCD", "Direct LCD drawing", [("1", "on"), ("0", "off")], "1",
     "Model 100/102 only, with the fast screen: send characters straight to "
     "the LCD controllers. Off: one ROM plot call per character."),
    ("CMDKEYS", "Command keys", [("1", "on"), ("0", "off")], "1",
     "Up/down arrows recall earlier commands; F1-F8 type common words. "
     "Off: v0.1's input."),
    ("TRANSCRIPT", "Transcript (SCRIPT)", [("1", "on"), ("0", "off")], "1",
     "The game's SCRIPT command writes a .DO file in RAM. Off: left out."),
    ("REXCACHE", "REX page cache", [("1", "on"), ("0", "off")], "1",
     "REX build: keep story pages in free RAM, so most reads skip a REX block "
     "switch. Off: every read goes to the flash. Uses up to about 900 bytes "
     "of the RAM saved games and transcripts can grow into."),
    ("DEBUG", "Debug checks", [("0", "off"), ("1", "on")], "0",
     "v0.1's stack check before every instruction (slower). Shows ERROR #xxxx."),
]
DEFAULTS = {v: d for v, _, _, d, _ in OPTIONS}
HEADER = "# z100 build options, written by tools/menuconfig.py (make menuconfig)\n"


def load(path: str) -> dict[str, str]:
    cfg = dict(DEFAULTS)
    if os.path.exists(path):
        for line in open(path):
            line = line.split("#")[0].strip()
            if "=" in line:
                k, v = (x.strip() for x in line.replace("?=", "=").replace(":=", "=").split("=", 1))
                if k in cfg and v in [x for x, _ in next(o[2] for o in OPTIONS if o[0] == k)]:
                    cfg[k] = v
    return cfg


def save(path: str, cfg: dict[str, str]) -> None:
    with open(path, "w") as fh:
        fh.write(HEADER)
        for var, title, _, _, _ in OPTIONS:
            fh.write(f"{var} ?= {cfg[var]}\n")


def unused(var: str, cfg: dict[str, str]) -> str | None:
    """Why an option doesn't apply with these settings, or None."""
    if var == "REX" and cfg["TARGET"] == "tpdd":
        return "not used by the TPDD build"
    if var == "REXCACHE" and cfg["TARGET"] == "tpdd":
        return "always on in the TPDD build"
    if var == "FASTLCD":
        if cfg["MODEL"] != "100":
            return "Model 100/102 only"
        if cfg["FASTSCREEN"] == "0":
            return "needs the fast screen"
    return None


def problem(cfg: dict[str, str]) -> str | None:
    if cfg["TARGET"] == "tpdd" and cfg["MODEL"] == "200":
        return "The TPDD build is for the Model 100/102 and PC-8201A, not the Tandy 200."
    return None


def label(var: str, value: str) -> str:
    return dict(next(o[2] for o in OPTIONS if o[0] == var))[value]


def build_hint(cfg: dict[str, str]) -> str:
    if cfg["TARGET"] == "tpdd":
        return "make build  (then a .Z3 file, or make GAME=... NAME=... disk)"
    return "make build  (then make GAME=story.z3 NAME=ZORK1 game)"


def show(cfg: dict[str, str]) -> str:
    out = []
    for var, title, _, _, _ in OPTIONS:
        why = unused(var, cfg)
        out.append(f"  {title:<22} {label(var, cfg[var])}" + (f"  ({why})" if why else ""))
    return "\n".join(out)


def menu(stdscr, cfg: dict[str, str], path: str) -> str:
    curses.curs_set(0)
    curses.use_default_colors()
    has_color = curses.has_colors()
    if has_color:
        curses.init_pair(1, curses.COLOR_BLACK, curses.COLOR_CYAN)
    sel = 0
    saved = dict(cfg)
    note = ""
    asking = False

    def put(y: int, x: int, text: str, attr: int = 0) -> None:
        h, w = stdscr.getmaxyx()
        if 0 <= y < h and x < w:
            stdscr.addnstr(y, x, text, w - x - 1, attr)

    while True:
        stdscr.erase()
        h, w = stdscr.getmaxyx()
        put(0, 0, " z100 build options ".center(w - 1, "="), curses.A_BOLD)
        put(1, 2, f"Saved in {os.path.relpath(path)}; make's command line still overrides them.")
        for i, (var, title, _, _, _) in enumerate(OPTIONS):
            why = unused(var, cfg)
            text = f"{title:<22} < {label(var, cfg[var])} >"
            attr = curses.A_DIM if why else 0
            if i == sel:
                attr = curses.color_pair(1) if has_color else curses.A_REVERSE
            put(3 + i, 2, f" {text:<54} ", attr)
            if why:
                put(3 + i, max(60, len(text) + 6), f"({why})", curses.A_DIM)
        y = 4 + len(OPTIONS)
        var = OPTIONS[sel][0]
        words, line = OPTIONS[sel][4].split(), ""
        for word in words:  # wrap the help text
            if len(line) + len(word) + 1 > min(w - 5, 74):
                put(y, 2, line)
                y, line = y + 1, ""
            line = (line + " " + word).strip()
        put(y, 2, line)
        y += 2
        bad = problem(cfg)
        put(y, 2, bad or f"Build with: {build_hint(cfg)}", curses.A_BOLD if bad else 0)
        changed = cfg != saved
        keys = ("Save changes? Y/N/Esc" if asking else
                "Up/Down: pick  Space/Left/Right: change  S: save  D: defaults  Q: quit")
        put(h - 2, 2, note or ("(changed, not saved)" if changed else ""), curses.A_BOLD)
        put(h - 1, 2, keys, curses.A_REVERSE if asking else 0)
        stdscr.refresh()

        k = stdscr.getch()
        if k == 27:
            # arrow keys as ESC [ A or ESC O A, when curses doesn't translate
            # them; a lone Esc means quit
            stdscr.nodelay(True)
            a, b = stdscr.getch(), stdscr.getch()
            stdscr.nodelay(False)
            if a in (ord("["), ord("O")):
                k = {ord("A"): curses.KEY_UP, ord("B"): curses.KEY_DOWN,
                     ord("C"): curses.KEY_RIGHT, ord("D"): curses.KEY_LEFT}.get(b, -1)
        note = ""
        if asking:
            if k in (ord("y"), ord("Y")):
                save(path, cfg)
                return f"saved {os.path.relpath(path)}"
            if k in (ord("n"), ord("N")):
                return "not saved"
            asking = False
            continue
        values = [v for v, _ in OPTIONS[sel][2]]
        if k in (curses.KEY_UP, ord("k")):
            sel = (sel - 1) % len(OPTIONS)
        elif k in (curses.KEY_DOWN, ord("j"), 9):
            sel = (sel + 1) % len(OPTIONS)
        elif k in (curses.KEY_RIGHT, ord(" "), 10, 13, curses.KEY_ENTER, ord("l")):
            cfg[var] = values[(values.index(cfg[var]) + 1) % len(values)]
        elif k in (curses.KEY_LEFT, ord("h")):
            cfg[var] = values[(values.index(cfg[var]) - 1) % len(values)]
        elif k in (ord("d"), ord("D")):
            cfg.update(DEFAULTS)
            note = "defaults restored (not saved)"
        elif k in (ord("s"), ord("S")):
            save(path, cfg)
            saved = dict(cfg)
            note = f"saved {os.path.relpath(path)}"
        elif k in (ord("q"), ord("Q"), 27):
            if cfg == saved:
                return "no changes"
            asking = True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=".config", help="settings file (default .config)")
    ap.add_argument("--show", action="store_true", help="print the settings and exit")
    args = ap.parse_args()
    cfg = load(args.config)
    if args.show or curses is None or not (sys.stdin.isatty() and sys.stdout.isatty()):
        print(f"z100 build options ({args.config}{'' if os.path.exists(args.config) else ', not saved yet: defaults'}):")
        print(show(cfg))
        bad = problem(cfg)
        print(bad or f"Build with: {build_hint(cfg)}")
        if not args.show:
            print("(make menuconfig needs a terminal with curses to change them)")
        return 0
    os.environ.setdefault("ESCDELAY", "25")
    result = curses.wrapper(menu, cfg, args.config)
    print(f"{result}.")
    print(show(cfg))
    bad = problem(cfg)
    print(bad or f"Build with: {build_hint(cfg)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
