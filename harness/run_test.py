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
"""Drive VirtualT over its socket and check the LCD output against expected lines.

A test is a JSON file (paths are relative to it):

    {
      "name": "far side",
      "rex": {                                 # optional: run a REX image
        "install": ["../build/rex/FARSD?.bx"], #   blocks to add to the sandbox flash
        "start": "FARSD0",                     #   image to start
        "via": "direct"                        #   or "manager" (REX Manager menus)
      },
      "tpdd": {                                # optional: run Z100.CO with a story
        "co": "../build/Z100.CO",              #   disk in the TPDD emulator
        "disk": "../build/disks/FARSD.pdd2",   #   (tools/tpddemu.py), and/or a
        "files": "../build/disks/files",       #   folder of files it serves;
        "drive": 2                             #   started the way a user would
      },                                       #   (keep real speed: z100's drive
                                               #   timeouts are loop counts)
      "restart": false,                        # jump to the ROM reset vector first
      "load": [{"file": "ZM.DO", "until": "ZM.DO", "timeout": 10}],
      "type": [                                # typed via the ROM key buffer; \\n = Enter
        {"text": "BASIC\\n", "until": "Ok", "timeout": 15},
        "RUN \\"ZM\\"\\n"                      # a plain string just waits type_wait secs
      ],
      "type_wait": 2,                          # an entry {"text": ..., "after": "TEXT"}
                                               #   is typed once TEXT shows, not at
                                               #   the prompt
      "more": " ",                             # key to send whenever "[more]" shows
      "prompt": ">",                           # wait for this input prompt (last
                                               #   non-blank row) before each "type"
      "expect": "far_side.expected",
      "match": "transcript",                   # or "screen" (final 8x40 screen only)
      "wrap": 40,                              # word-wrap expected lines like z100
      "speed": "max",                          # emulation speed (default: real 2.4MHz)
      "status_line": true,                     # row 8 is z100's status line: prompts
                                               #   and [more] are looked for in rows 1-7
      "status": "West of House  Score:0  Moves:1",  # optional: expected final status
                                               #   row (runs of spaces count as one)
      "timeout": 60
    }

Each test runs in a fresh VirtualT with a sandboxed $HOME (copies of your
ROMs, RAM.bin, REX flash and prefs), so your real setup is never modified.
--no-launch attaches to a VirtualT you started with "virtualt -p PORT"
instead (no sandbox, no REX install).

Don't use VirtualT's cold_boot, reset, key or step socket commands on macOS:
they crash the app.

--no-status-line is for z100 built with STATUS=0: it ignores the specs'
"status_line" and "status" keys.

Usage:
    run_test.py TEST.json [...] [--port 7310] [--no-launch] [--keep] [--log FILE]
                [--no-status-line] [--model m100|m102|pc8201|t200] [--co Z100.CO]
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys
import tempfile
import textwrap
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "tools"))
from vt import (DEFAULT_PORT, MEM_MODE_REXSHARP, REAL_VT_DIR, RIGHT, VirtualT,  # noqa: E402
                VTError, make_sandbox)

RIGHT, ENTER, TAB = "\x1c", "\n", "\t"


def match_in_order(expected: list[str], seen: list[str]) -> tuple[bool, int]:
    """Return (all matched, number matched) for expected lines as a subsequence of seen."""
    i = 0
    for line in seen:
        if i < len(expected) and line.rstrip() == expected[i]:
            i += 1
    return i == len(expected), i


def load_expected(path: str, width: int) -> list[str]:
    out = []
    for line in open(path):
        line = line.rstrip()
        if line:
            out += textwrap.wrap(line, width, break_long_words=True,
                                 break_on_hyphens=False) or [line]
    return out


def rex_flash_path(m100_dir: str) -> str:
    """The sandbox's REX flash image, which must come from the real setup."""
    path = os.path.join(m100_dir, "rex_flash.bin")
    if not os.path.exists(path):
        raise VTError(f"no REX flash image: REX tests need VirtualT's rex_flash.bin "
                      f"(with REX's own software) in {os.path.join(REAL_VT_DIR, 'M100')}")
    return path


def prepare_rex(spec: dict, base: str, m100_dir: str) -> None:
    """Install the spec's REX blocks into the sandbox's flash copy."""
    from rexflash import RexFlash

    flash_path = rex_flash_path(m100_dir)
    fl = RexFlash(open(flash_path, "rb").read())
    for pattern in spec["rex"].get("install", []):
        files = sorted(glob.glob(os.path.join(base, pattern)))
        if not files:
            raise VTError(f"rex install: nothing matches {pattern}")
        for f in files:
            name = os.path.splitext(os.path.basename(f))[0]
            if any(e[2] == name for e in fl.entries()):
                fl.remove(name)
            fl.install(name, open(f, "rb").read())
    open(flash_path, "wb").write(fl.data)


class Runner:
    def __init__(self, vt: VirtualT, spec: dict, base: str):
        self.vt, self.spec, self.base = vt, spec, base

    def text_rows(self) -> list[str]:
        """Screen rows that hold scrolling text (all but a status line)."""
        rows = self.vt.screen_ram()
        return rows[:-1] if self.spec.get("status_line") else rows

    def until(self, text: str | None, secs: float, what: str) -> None:
        """Wait until `text` is on screen (substring of a row), or just wait `secs`."""
        if not text:
            self.vt.pump(secs)
            return
        if not self.vt.wait_for(lambda: any(text in r for r in self.vt.screen_ram()), secs):
            raise VTError(f"{what}: {text!r} never appeared; screen={self.vt.screen_ram()}")

    def wait_prompt(self, prompt: str, secs: float, anywhere: bool = False) -> None:
        """Wait until the game is waiting for input: the last non-blank row is
        exactly `prompt` (or, with anywhere, some row contains it). Presses
        the "more" key at any [more] on the way."""
        more = self.spec.get("more")

        def ready() -> bool:
            rows = [r for r in self.text_rows() if r.strip()]
            if rows and rows[-1].strip() == "[more]" and more is not None:
                self.vt.type_text(more)
                return False
            if anywhere:
                return any(prompt in r for r in rows)
            return bool(rows) and rows[-1].rstrip() == prompt

        if not self.vt.wait_for(ready, secs):
            raise VTError(f"no {prompt!r} prompt within {secs}s; screen={self.vt.screen_ram()}")

    def basic(self) -> None:
        if self.vt.model in ("pc8201", "t200"):
            # These menus have no Select: prompt; BASIC is highlighted first.
            self.until("TELCOM", 20, "menu")
            self.vt.pump(1.5)
            self.vt.type_text("\n")
        else:
            self.until("Select:", 20, "menu")
            self.vt.pump(1)
            self.vt.type_text("BASIC\n")
        self.until("Ok", 15, "BASIC")

    def start_rex(self, rex: dict, m100_dir: str) -> None:
        from rexflash import RexFlash

        vt = self.vt
        fl = RexFlash(open(rex_flash_path(m100_dir), "rb").read())
        target = rex["start"]
        if rex.get("via", "direct") == "direct":
            vt.rex_select(fl.sector_of(target))
            vt.cmd("run")
            self.basic()
            if vt.machine.start_rex:
                vt.type_text(vt.machine.start_rex + "\n")
            else:
                # A real OUT has to switch the bank (VirtualT's "out" command
                # leaves the CPU fetching FFh there), so put a stub in free
                # RAM and run it: in D8h / ani FCh / ori 2 / out D8h / jmp 0.
                vt.pump(0.5)
                vt.cmd("halt")
                vt.cmd("radix 10")
                free = int(vt.cmd("rm 63081")[0].split()[0]) | int(vt.cmd("rm 63082")[0].split()[0]) << 8
                stub = free + 64  # frespc (F669h) + 64: unused free space
                vt.write_mem(stub, [0xDB, 0xD8, 0xE6, 0xFC, 0xF6, 0x02, 0xD3, 0xD8, 0xC3, 0, 0])
                vt.cmd(f"wr pc={stub}")
                vt.cmd("run")
            return
        if vt.model in ("pc8201", "t200"):
            raise VTError(f"REX Manager isn't emulated for the {vt.model}; use \"via\": \"direct\"")
        # REX Manager: it is the option ROM in sector 0.
        vt.rex_select(0)
        vt.cmd("run")
        self.basic()
        vt.type_text("CALL 63012\n")
        self.until("Start REX Manager", 20, "REX Manager prompt")
        vt.type_text("Y")
        self.until("Group<TAB>", 20, "REX Manager")
        vt.type_text(TAB)
        self.until("Group<TAB>:ROM", 10, "ROM group")

        # The header shows before REX Manager has drawn the whole list, so
        # wait for the target rather than reading the list once
        def rom_names() -> list:
            names = [w for r in vt.screen_ram()[2:6] for w in r.split()]
            return [n.rstrip("*") for n in names if n != "------"]

        vt.wait_for(lambda: target in rom_names(), 10)
        names = rom_names()
        if target not in names:
            raise VTError(f"{target} is not in REX Manager's ROM group: {names}")
        vt.type_text(RIGHT * names.index(target) + ENTER)
        self.until("Install ROM", 10, "install prompt")
        vt.type_text("Y")

    def start_tpdd(self, tp: dict) -> None:
        """Load Z100.CO into a RAM file and start it as the README says."""
        vt = self.vt
        co = os.path.join(self.base, tp["co"])
        org = int.from_bytes(open(co, "rb").read()[:2], "little")
        vt.load(co)
        vt.pump(1.5)
        if tp.get("menu"):
            # the README's other way: pick Z100.BA (written next to the .CO)
            # in the main menu
            # Z100.BA is written as a disk file, without the 0 address that
            # ends a program in RAM (TS-DOS adds it when loading); VirtualT's
            # load copies the file as it is, so add it here
            ba = open(os.path.join(os.path.dirname(co), "Z100.BA"), "rb").read() + b"\0\0"
            with tempfile.TemporaryDirectory(prefix="z100ba-") as tmp:
                path = os.path.join(tmp, "Z100.BA")
                open(path, "wb").write(ba)
                vt.load(path)
                vt.pump(1.5)
            self.until("Z100.BA", 20, "menu after loading Z100.BA")
            vt.pump(1.5)
            self.menu_select("Z100.BA")
            return
        self.basic()
        nec = vt.model == "pc8201"  # its BASIC says BLOAD and EXEC
        for line in ("CLS", f"CLEAR 0,{org}", 'BLOAD "Z100"' if nec else 'LOADM "Z100"', 'KILL "Z100.CO"'):
            vt.type_text(line + "\n")
            # (the PC-8201A shows BASIC's function-key labels on row 8)
            if not vt.wait_for(lambda: [r for r in vt.screen_ram()
                                        if r.strip() and not r.startswith('Load "')][-1:] == ["Ok"], 20):
                raise VTError(f"{line}: no Ok; screen={vt.screen_ram()}")
            vt.type_text("CLS\n" if line != "CLS" else "")
            vt.pump(0.5)
        vt.type_text(f"{'EXEC' if nec else 'CALL'} {org}\n")

    def menu_select(self, name: str) -> None:
        """Move the main menu's cursor to file `name` and press Enter (the
        menu lists 4 entries of 10 columns per row, from the second row)."""
        rows = self.vt.screen_ram()
        for r, row in enumerate(rows[1:-1]):
            c = row.find(name)
            if c >= 0:
                self.vt.type_text(RIGHT * (r * 4 + c // 10) + "\n")
                return
        raise VTError(f"{name} isn't in the menu; screen={rows}")

    def run(self, m100_dir: str | None) -> bool:
        vt, spec, base = self.vt, self.spec, self.base
        name = spec.get("name", "test")
        expected = load_expected(os.path.join(base, spec["expect"]), spec.get("wrap", 40))
        mode = spec.get("match", "transcript")
        timeout = float(spec.get("timeout", 60))
        vt.pump(2)

        if spec.get("restart"):
            vt.cmd("halt")
            vt.cmd("wr pc=0")
            vt.cmd("run")
            self.until("Select:", 20, "restart")
        for item in spec.get("load", []):
            item = {"file": item} if isinstance(item, str) else item
            f = item["file"]
            vt.load(f if os.path.isabs(f) else os.path.join(base, f))
            self.until(item.get("until"), item.get("timeout", 4), f"load {f}")
        if spec.get("load"):
            # load resets the machine; keys typed before the menu is fully up are lost.
            self.until("Select:", 20, "menu after load")
            vt.pump(1.5)

        if spec.get("speed"):
            vt.cmd(f"speed {spec['speed']}")   # "max", "2.4" or "friendly"
        vt.screen.__init__()  # fresh screen model for this test
        vt.screen.fixed = 1 if spec.get("status_line") else 0
        # lcd_mon events don't model scrolling, so the transcript is built from
        # FE00 snapshots (wait_for) instead.
        if spec.get("rex"):
            if m100_dir is None:
                raise VTError("REX tests need a launched (sandboxed) VirtualT")
            self.start_rex(spec["rex"], m100_dir)
        if spec.get("tpdd"):
            self.start_tpdd(spec["tpdd"])
        t_go = time.monotonic()  # the start command has been typed
        t_first = None
        prompt = spec.get("prompt")
        for item in spec.get("type", []):
            item = {"text": item} if isinstance(item, str) else item
            if t_first is None and prompt is not None and not item.get("after"):
                self.wait_prompt(prompt, spec.get("prompt_timeout", 60))
                t_first = time.monotonic()
            if item.get("after"):
                # typed once this shows instead of the prompt (a game's
                # "press RETURN to begin", say)
                self.wait_prompt(item["after"], spec.get("prompt_timeout", 60), anywhere=True)
            elif prompt is not None:
                self.wait_prompt(prompt, spec.get("prompt_timeout", 60))
            before = vt.screen_ram()
            text = item["text"]
            if prompt is not None and not item.get("after") and text.endswith("\n") and text.strip():
                # type the command, wait for its echo, then press Enter, as a
                # person would: with the Enter already queued, a long reply can
                # scroll the command off between two snapshots
                echo = prompt + text[:-1]
                vt.type_text(text[:-1])
                vt.wait_for(lambda: any(r.rstrip() == echo for r in self.text_rows()), 10)
                text = "\n"
            vt.type_text(text)
            if prompt is not None:
                # don't mistake the old prompt for the next one
                vt.wait_for(lambda: vt.screen_ram() != before, 10)
            if spec.get("timing") and prompt is not None and not item.get("until"):
                # timing: the next prompt ends this command, not type_wait
                # secs (most REX moves finish well inside them)
                continue
            self.until(item.get("until"), item.get("timeout", spec.get("type_wait", 2)),
                       f"typing {item['text']!r}")
        if spec.get("timing") and t_first is not None:
            # wait for the last command's answer too, then report
            vt.wait_for(lambda: vt.screen_ram() != before, 10)
            self.wait_prompt(prompt, spec.get("prompt_timeout", 60))
            n = len(spec.get("type", []))
            print(f"  timing: {t_first - t_go:.1f}s from start to the first prompt, "
                  f"{time.monotonic() - t_first:.1f}s for {n} commands (typing included)")
        if spec.get("keys"):
            vt.keys(*spec["keys"])

        more = spec.get("more")

        def seen() -> list[str]:
            return vt.screen.lines() if mode == "screen" else vt.screen.history

        def done() -> bool:
            rows = [r for r in self.text_rows() if r.strip()]
            if more is not None and rows and rows[-1].strip() == "[more]":
                vt.type_text(more)
            return match_in_order(expected, seen())[0] and status_ok()

        want = " ".join(spec["status"].split()) if "status" in spec else None

        def status_ok() -> bool:
            return want is None or " ".join(vt.screen_ram()[-1].split()) == want

        t0 = time.monotonic()
        vt.wait_for(done, timeout)
        ok, n = match_in_order(expected, seen())
        status_good = status_ok()
        print(f"{'PASS' if ok and status_good else 'FAIL'}  {name}  ({time.monotonic() - t0:.1f}s)")
        if not status_good:
            print(f"  status line {' '.join(vt.screen_ram()[-1].split())!r}, expected {want!r}")
        if not ok:
            print(f"  matched {n}/{len(expected)}; next expected: {expected[n]!r}")
            if mode == "transcript":
                print("  transcript seen:")
                for line in vt.screen.history[-40:]:
                    print("    :" + line)
            print("  final screen:")
            for line in vt.screen_ram():
                print("    |" + line)
        return ok and status_good


class _Kept:
    def __init__(self, path: str):
        self.path = path

    def __enter__(self) -> str:
        return self.path

    def __exit__(self, *exc) -> None:
        pass


def run_test(path: str, args) -> bool:
    spec = json.load(open(path))
    if args.co and spec.get("tpdd"):
        spec["tpdd"]["co"] = os.path.abspath(args.co)
    if args.timing:
        spec["timing"] = True
    if args.real_speed:
        spec.pop("speed", None)
    if not args.status_line:
        spec.pop("status_line", None)
        spec.pop("status", None)
    base = os.path.dirname(os.path.abspath(path))
    vt = VirtualT(args.host, args.port, model=args.model)
    try:
        if not args.launch:
            vt.connect()
            return Runner(vt, spec, base).run(None)
        # --keep leaves VirtualT running, so its sandbox must outlive this run.
        ctx = (_Kept(tempfile.mkdtemp(prefix="vt-home-")) if args.keep
               else tempfile.TemporaryDirectory(prefix="vt-home-"))
        with ctx as home:
            if args.keep:
                print(f"  sandbox HOME: {home}")
            drive = None
            if spec.get("tpdd"):
                from tpddemu import TPDD
                tp = spec["tpdd"]
                disk = open(os.path.join(base, tp["disk"]), "rb").read() if tp.get("disk") else None
                files = os.path.join(base, tp["files"]) if tp.get("files") else None
                drive = TPDD(disk, tp.get("drive", 1), files).start()
            m100 = make_sandbox(home, model=args.model, com_other=drive and drive.path,
                                mem_mode=MEM_MODE_REXSHARP if args.rex_sharp else None)
            if args.rex_sharp:
                from rexsharp import flash_image
                open(os.path.join(m100, "rex_flash.bin"), "wb").write(flash_image(args.model))
            if spec.get("rex"):
                prepare_rex(spec, base, m100)
            try:
                vt.launch(home=home)
                return Runner(vt, spec, base).run(m100)
            finally:
                vt.close(terminate=not args.keep)
                if drive:
                    if args.log:
                        open(args.log, "a").write("\n".join(drive.log) + "\n")
                    drive.stop()
    except VTError as e:
        print(f"ERROR  {spec.get('name', path)}: {e}")
        history = getattr(getattr(vt, "screen", None), "history", None)
        if history:
            print("  transcript seen:")
            for line in history[-40:]:
                print("    :" + line)
        return False
    finally:
        if args.log:
            open(args.log, "a").write("\n".join(vt.log) + "\n")
        if vt.sock:
            vt.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tests", nargs="+")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--launch", action=argparse.BooleanOptionalAction, default=True,
                    help="start a sandboxed VirtualT per test (default) or attach to a running one")
    ap.add_argument("--timing", action="store_true",
                    help="print the time to the first prompt and for the typed commands")
    ap.add_argument("--real-speed", action="store_true",
                    help="run at the real machine's speed even if the test says max")
    ap.add_argument("--keep", action="store_true", help="leave each launched VirtualT running")
    ap.add_argument("--log", help="append the raw socket log here")
    ap.add_argument("--model", choices=["m100", "m102", "pc8201", "t200"], default="m100",
                    help="machine VirtualT emulates (default m100; m102 = Tandy 102, "
                         "pc8201 = NEC PC-8201A, t200 = Tandy 200)")
    ap.add_argument("--status-line", action=argparse.BooleanOptionalAction, default=True,
                    help="--no-status-line: z100 was built with STATUS=0 (8 text rows)")
    ap.add_argument("--rex-sharp", action="store_true",
                    help="emulate REX# (z100 built with REX=sharp); needs a VirtualT with REX# "
                         "emulation in $VIRTUALT (see harness/rexsharp.py)")
    ap.add_argument("--co", help="Z100.CO to use in TPDD tests instead of the spec's "
                                 "(e.g. build/pc8201/Z100.CO)")
    args = ap.parse_args()

    results = [run_test(t, args) for t in args.tests]
    print(f"{sum(results)}/{len(results)} passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
