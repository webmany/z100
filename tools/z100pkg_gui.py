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
"""Window for packaging a version 3 story (.DAT / .z3) into REX blocks for z100.

    python3 tools/z100pkg_gui.py        (Windows: py tools\\z100pkg_gui.py)

Pick the story file, the machine and REX version, and an output folder; the
window shows what the story needs (blocks, free RAM) and writes NAME0.bx ...
Next to src/z100.asm it assembles the matching interpreter itself (no make
needed); elsewhere, choose an assembled interpreter .bin.

Needs Python 3.7+ with Tk (python.org installers for Windows and macOS
include it; on Linux install python3-tk; Homebrew: brew install python-tk).
"""

from __future__ import annotations

import os
import re
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import z100pkg  # noqa: E402

SOURCE = os.path.join(os.path.dirname(HERE), "src", "z100.asm")
DEFAULT_OUT = os.path.join(os.path.dirname(HERE), "build", "rex")
# RAM z100 takes besides the game's dynamic memory: its stack, the Z-machine
# stack, RAM routines, the screen copy, command history and transcript buffer
# (3484 bytes with every option on)
RAM_OVERHEAD = 3500


def story_info(data: bytes) -> dict:
    """Header facts for display; 'error' is set if z100 can't run it."""
    info = {"size": len(data)}
    if len(data) < 64:
        info["error"] = "This is too short to be a story file."
        return info
    info["version"] = data[0]
    info["release"] = data[2] << 8 | data[3]
    serial = data[0x12:0x18]
    info["serial"] = serial.decode("ascii") if all(48 <= b < 58 for b in serial) else "?"
    info["dynamic"] = data[0x0E] << 8 | data[0x0F]
    if data[0] != 3:
        info["error"] = f"This is a version {data[0]} story; z100 runs version 3 only."
    elif info["dynamic"] > z100pkg.MAX_DYN:
        info["error"] = (f"Its dynamic memory is {info['dynamic']} bytes; "
                         f"z100 allows at most {z100pkg.MAX_DYN}.")
    else:
        length = min(len(data), 128 * 1024)
        info["blocks"] = z100pkg.block_count(length)
        last = (z100pkg.DATA_END - z100pkg.BLOCK0_START - z100pkg.OVERLAP
                + (z100pkg.DATA_END - z100pkg.BLOCKN_START - z100pkg.OVERLAP) * (z100pkg.MAX_BLOCKS - 1))
        if length > last:
            info["error"] = "It's too big for 5 REX blocks."
    return info


def default_name(path: str) -> str:
    stem = os.path.basename(path).split(".")[0]
    return re.sub(r"[^A-Z0-9]", "", stem.upper())[:5]


MACHINES = {"m100": "Model 100/102", "t200": "Tandy 200", "pc8201": "PC-8201A"}


def assemble_interp(machine: str, rex49: bool, status: bool) -> bytes:
    import asm85
    defines = {"namdir": 0x6400 if rex49 else 0x4400,
               "pc8201": int(machine == "pc8201"), "t200": int(machine == "t200"),
               "statusline": int(status)}
    with open(SOURCE, encoding="latin-1") as f:
        mem, _syms, _lst = asm85.assemble(f.read(), defines)
    return bytes(mem.get(a, 0) for a in range(0x8000))


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("z100 story packager")
        self.story_path = tk.StringVar()
        self.name = tk.StringVar()
        self.name_edited = False
        self.machine = tk.StringVar(value="m100")
        self.rex = tk.StringVar(value="48")
        self.status = tk.BooleanVar(value=True)
        self.interp_path = tk.StringVar()
        self.outdir = tk.StringVar(value=DEFAULT_OUT if os.path.isdir(os.path.dirname(DEFAULT_OUT)) else "")
        self.story = None
        self.info = None
        self.have_source = os.path.isfile(SOURCE)

        f = ttk.Frame(root, padding=12)
        f.grid(sticky="nsew")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        f.columnconfigure(1, weight=1)
        r = 0

        ttk.Label(f, text="Story file").grid(row=r, column=0, sticky="w")
        ttk.Entry(f, textvariable=self.story_path, state="readonly").grid(row=r, column=1, sticky="ew", padx=6)
        ttk.Button(f, text="Choose…", command=self.choose_story).grid(row=r, column=2)
        r += 1
        self.info_label = ttk.Label(f, text="Choose an Infocom .DAT or a .z3 file.", justify="left")
        self.info_label.grid(row=r, column=1, columnspan=2, sticky="w", padx=6, pady=(4, 10))
        r += 1

        ttk.Label(f, text="Game name").grid(row=r, column=0, sticky="w")
        name_row = ttk.Frame(f)
        name_row.grid(row=r, column=1, columnspan=2, sticky="w", padx=6)
        vcmd = (root.register(self.check_name), "%P")
        self.name_entry = ttk.Entry(name_row, textvariable=self.name, width=8, validate="key", validatecommand=vcmd)
        self.name_entry.pack(side="left")
        ttk.Label(name_row, text="  up to 5 capitals or digits; blocks are NAME0, NAME1, …").pack(side="left")
        r += 1

        opts = ttk.LabelFrame(f, text="Interpreter", padding=8)
        opts.grid(row=r, column=0, columnspan=3, sticky="ew", pady=10)
        opts.columnconfigure(1, weight=1)
        self.opt_widgets = []
        ttk.Label(opts, text="Machine").grid(row=0, column=0, sticky="w")
        row = ttk.Frame(opts)
        row.grid(row=0, column=1, sticky="w", padx=6)
        for text, val in (("TRS-80 Model 100 / Tandy 102", "m100"), ("Tandy 200", "t200"),
                          ("NEC PC-8201A", "pc8201")):
            w = ttk.Radiobutton(row, text=text, value=val, variable=self.machine)
            w.pack(side="left", padx=(0, 12))
            self.opt_widgets.append(w)
        ttk.Label(opts, text="REX").grid(row=1, column=0, sticky="w")
        row = ttk.Frame(opts)
        row.grid(row=1, column=1, sticky="w", padx=6)
        for text, val in (("v4.8 or older (and VirtualT)", "48"), ("v4.9 or newer", "49")):
            w = ttk.Radiobutton(row, text=text, value=val, variable=self.rex)
            w.pack(side="left", padx=(0, 12))
            self.opt_widgets.append(w)
        w = ttk.Checkbutton(opts, text="Status line (location, score and moves on the bottom row)",
                            variable=self.status)
        w.grid(row=2, column=1, sticky="w", padx=6)
        self.opt_widgets.append(w)
        ttk.Label(opts, text="Or use file").grid(row=3, column=0, sticky="w", pady=(6, 0))
        row = ttk.Frame(opts)
        row.grid(row=3, column=1, sticky="ew", padx=6, pady=(6, 0))
        row.columnconfigure(0, weight=1)
        ttk.Entry(row, textvariable=self.interp_path, state="readonly").grid(row=0, column=0, sticky="ew")
        ttk.Button(row, text="Choose…", command=self.choose_interp).grid(row=0, column=1, padx=(6, 0))
        ttk.Button(row, text="Clear", command=lambda: self.set_interp("")).grid(row=0, column=2, padx=(6, 0))
        self.interp_note = ttk.Label(opts, foreground="gray")
        self.interp_note.grid(row=4, column=1, sticky="w", padx=6)
        r += 1

        ttk.Label(f, text="Output folder").grid(row=r, column=0, sticky="w")
        ttk.Entry(f, textvariable=self.outdir).grid(row=r, column=1, sticky="ew", padx=6)
        ttk.Button(f, text="Choose…", command=self.choose_out).grid(row=r, column=2)
        r += 1

        self.go = ttk.Button(f, text="Package", command=self.package, state="disabled")
        self.go.grid(row=r, column=2, sticky="e", pady=10)
        r += 1
        self.log = tk.Text(f, height=9, width=72, state="disabled", relief="flat", wrap="word",
                           background=root.cget("background"))
        self.log.grid(row=r, column=0, columnspan=3, sticky="nsew")
        f.rowconfigure(r, weight=1)

        self.name.trace_add("write", lambda *_: self.update_state())
        self.set_interp("")

    # --- inputs ---------------------------------------------------------
    def check_name(self, proposed: str) -> bool:
        ok = len(proposed) <= 5 and re.fullmatch(r"[A-Za-z0-9]*", proposed) is not None
        if ok and proposed != proposed.upper():
            # force capitals: REX matches block names exactly
            self.root.after_idle(lambda: (self.name.set(proposed.upper()),
                                          self.name_entry.icursor("end")))
        if ok:
            self.name_edited = True
        return ok

    def choose_story(self):
        path = filedialog.askopenfilename(
            title="Choose a story file",
            filetypes=[("Z-code stories", "*.dat *.DAT *.z3 *.Z3 *.zip *.ZIP"), ("All files", "*")])
        if not path:
            return
        try:
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError as e:
            messagebox.showerror("Can't read the file", str(e))
            return
        self.story_path.set(path)
        self.story = data
        self.info = story_info(data)
        if not self.name_edited or not self.name.get():
            self.name.set(default_name(path))
            self.name_edited = False
        if not self.outdir.get():
            self.outdir.set(os.path.dirname(path))
        self.show_info()
        self.update_state()

    def choose_interp(self):
        path = filedialog.askopenfilename(
            title="Choose an assembled z100 interpreter",
            filetypes=[("z100 interpreter", "*.bin"), ("All files", "*")])
        if path:
            self.set_interp(path)

    def set_interp(self, path: str):
        self.interp_path.set(path)
        state = "disabled" if path else "normal"
        for w in self.opt_widgets:
            w.configure(state=state)
        if path:
            self.interp_note.configure(text="The options above are ignored: this file is used as it is.")
        elif self.have_source:
            self.interp_note.configure(text="Assembled from src/z100.asm with the options above.")
        else:
            self.interp_note.configure(
                text="src/z100.asm isn't next to this tool: choose an interpreter .bin.")
        self.update_state()

    def choose_out(self):
        path = filedialog.askdirectory(title="Choose the output folder", initialdir=self.outdir.get() or None)
        if path:
            self.outdir.set(path)

    # --- display ----------------------------------------------------------
    def show_info(self):
        i = self.info
        if "version" not in i:
            self.info_label.configure(text=i["error"], foreground="red")
            return
        lines = [f"Version {i['version']}, release {i['release']}, serial {i['serial']}; "
                 f"{i['size'] / 1024:.0f}K, dynamic memory {i['dynamic']} bytes"]
        if "error" in i:
            lines.append(i["error"])
            self.info_label.configure(text="\n".join(lines), foreground="red")
            return
        ram = (i["dynamic"] + RAM_OVERHEAD + 1023) // 1024
        lines.append(f"Needs {i['blocks']} REX block{'s' if i['blocks'] > 1 else ''} "
                     f"and about {ram}K of free RAM to play.")
        self.info_label.configure(text="\n".join(lines), foreground="")

    def update_state(self):
        ready = (self.info is not None and "error" not in self.info and len(self.name.get()) > 0
                 and (bool(self.interp_path.get()) or self.have_source))
        self.go.configure(state="normal" if ready else "disabled")

    def say(self, text: str):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    # --- packaging --------------------------------------------------------
    def package(self):
        name = self.name.get().upper()
        out = self.outdir.get().strip()
        if not out:
            messagebox.showerror("No output folder", "Choose a folder for the .bx files.")
            return
        try:
            if self.interp_path.get():
                with open(self.interp_path.get(), "rb") as fh:
                    interp = fh.read()
                what = os.path.basename(self.interp_path.get())
            else:
                self.root.config(cursor="watch")
                self.root.update_idletasks()
                machine, rex49 = self.machine.get(), self.rex.get() == "49"
                interp = assemble_interp(machine, rex49, self.status.get())
                what = "{}, REX {}, {}".format(MACHINES[machine],
                                               "v4.9+" if rex49 else "v4.8", "status line" if
                                               self.status.get() else "no status line")
            blocks = z100pkg.package(self.story, interp, name)
        except Exception as e:  # PkgError, AsmError, OSError
            messagebox.showerror("Packaging failed", str(e))
            return
        finally:
            self.root.config(cursor="")

        existing = sorted(fn for fn in (os.listdir(out) if os.path.isdir(out) else [])
                          if re.fullmatch(re.escape(name) + r"\d\.bx", fn, re.IGNORECASE))
        if existing and not messagebox.askyesno(
                "Replace files?", f"{', '.join(existing)} already in {out}.\nReplace them?"):
            return
        try:
            os.makedirs(out, exist_ok=True)
            for fn in existing:  # also clears stale extra blocks from a longer story
                os.remove(os.path.join(out, fn))
            written = []
            for n, data in enumerate(blocks):
                path = os.path.join(out, f"{name}{n}.bx")
                with open(path, "wb") as fh:
                    fh.write(data)
                written.append(os.path.basename(path))
        except OSError as e:
            messagebox.showerror("Can't write the blocks", str(e))
            return
        self.say(f"{os.path.basename(self.story_path.get())} -> {', '.join(written)}  ({what})")
        self.say(f"  in {out}")
        self.say(f"  Load all {len(written)} into REX (REX Manager, ROM group), "
                 f"then select {name}0 and press Enter.")


def main() -> int:
    root = tk.Tk()
    App(root)
    root.minsize(640, 420)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
