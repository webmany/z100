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
"""Window for packaging a version 3 story (.DAT / .z3) for z100: into REX
blocks, or onto a TPDD story disk with Z100.CO (the no-REX version).

    python3 tools/z100pkg_gui.py        (Windows: py tools\\z100pkg_gui.py)

Pick the story file, REX or TPDD, the machine, the REX version or TPDD
drive, and an output folder; the window shows what the story needs (blocks
or disk, free RAM) and writes NAME0.bx ... for REX, or Z100.CO and
NAME.pdd1 / NAME.pdd2 / NAME.Z3 or 512-byte NAMEnn.DO files for a TPDD
(Model 100 / 102 or PC-8201A). Next to src/z100.asm it assembles the
matching interpreter itself (no make needed), with the build options of
make menuconfig (the fast screen and the other features, the debug checks),
starting from the choices saved in .config; elsewhere, choose an assembled
interpreter (.bin for REX, .CO for TPDD).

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
import menuconfig  # noqa: E402
import z100disk  # noqa: E402
import z100pkg  # noqa: E402

SOURCE = os.path.join(os.path.dirname(HERE), "src", "z100.asm")
CONFIG = os.path.join(os.path.dirname(HERE), ".config")  # make menuconfig's choices
DEFAULT_OUT = os.path.join(os.path.dirname(HERE), "build", "rex")
# RAM z100 takes besides the game's dynamic memory (src/z100.asm, every
# option on). REX: RAM routines 528, screen copy 280, command history 200,
# transcript buffer 250, Z-machine stack 1024 (+9), 8085 stack 200 = 2491.
RAM_OVERHEAD = 2500
# Z100.CO: the code it keeps once started (its size, 10285, less the 713
# bytes of startup code the buffers reuse when started from Z100.BA), then
# screen copy 280, history 100, transcript buffer 64, Z-machine stack 1024
# (+9), 8085 stack 200, cache tags and the gap above the RAM files (about
# 400); and the fewest story pages it will cache. SAVE and RESTORE borrow
# 10 cache pages while they run (Z100SV.DO), so they need 10 more.
CO_SIZE = 9600
CO_OVERHEAD = 2100
MIN_CACHE = 4 * 256
SAVE_CACHE = 10 * 256


def sentence(message: str) -> str:
    """A tool's error message ("story file too short") as a sentence."""
    return message[0].upper() + message[1:] + "."


def story_info(data: bytes) -> dict:
    """Header facts for display, measured the way z100pkg and z100disk will
    package the story. 'error' is set if z100 can't run it at all,
    'rex_error' / 'tpdd_error' / 'tpdd1_error' if it can't go that way."""
    info = {"size": len(data)}
    problem = z100pkg.story_problem(data)
    if len(data) < 64:
        info["error"] = sentence(problem)
        return info
    info["version"] = data[0]
    info["release"] = data[2] << 8 | data[3]
    serial = data[0x12:0x18]
    info["serial"] = serial.decode("ascii") if all(48 <= b < 58 for b in serial) else "?"
    info["dynamic"] = data[0x0E] << 8 | data[0x0F]
    if problem:
        info["error"] = sentence(problem)
        return info
    try:
        length = z100pkg.rex_length(data)
        info["blocks"] = z100pkg.block_count(length)
        if length > z100pkg.REX_MAX:
            info["rex_error"] = f"It's too big for {z100pkg.MAX_BLOCKS} REX blocks."
    except z100pkg.PkgError as e:
        info["rex_error"] = sentence(str(e))
    try:
        info["tpdd_length"] = length = len(z100disk.check_story(data))
        if length > z100disk.capacity(1):
            info["tpdd1_error"] = (f"It's too big for a TPDD1 story disk (at most {z100disk.capacity(1):,} "
                                   "bytes): use a TPDD2 disk or a .Z3 file.")
    except z100disk.DiskError as e:
        info["tpdd_error"] = sentence(str(e))
    return info


def default_name(path: str) -> str:
    stem = os.path.basename(path).split(".")[0]
    return re.sub(r"[^A-Z0-9]", "", stem.upper())[:5]


MACHINES = {"m100": "Model 100/102", "t200": "Tandy 200", "pc8201": "PC-8201A"}
DRIVES = {"1": "TPDD1 story disk", "2": "TPDD2 story disk", "file": ".Z3 file",
          "split": "512-byte files"}


from rexflash import NAMDIR  # noqa: E402  where each REX version keeps its directory
REX_LABEL = {"48": "REX v4.8", "49": "REX v4.9+", "sharp": "REX#"}
# make's MODEL values for the window's machines
MODEL = {"m100": "100", "t200": "200", "pc8201": "8201"}
# The feature and debug options, as make menuconfig has them (make variable;
# the assembler's define is its lower-case name)
FEATURES = ("FASTSCREEN", "FASTLCD", "CMDKEYS", "TRANSCRIPT", "DEBUG")
TITLE = {var: title for var, title, *_ in menuconfig.OPTIONS}


def feature_defines(options: dict[str, bool]) -> dict[str, int]:
    """{"FASTSCREEN": True, ...} as assembler defines {"fastscreen": 1, ...}."""
    return {var.lower(): int(on) for var, on in options.items()}


def assemble_interp(machine: str, rex: str, status: bool, options: dict[str, bool]) -> bytes:
    import asm85
    defines = {"namdir": NAMDIR[rex],
               "pc8201": int(machine == "pc8201"), "t200": int(machine == "t200"),
               "statusline": int(status), **feature_defines(options)}
    with open(SOURCE, encoding="latin-1") as f:
        mem, _syms, _lst = asm85.assemble(f.read(), defines)
    return bytes(mem.get(a, 0) for a in range(0x8000))


def assemble_co(machine: str, status: bool, options: dict[str, bool]) -> tuple[int, bytes, bytes]:
    """Z100.CO for the Model 100 / Tandy 102 or PC-8201A: (load address, file
    bytes, Z100SV.DO)."""
    import z100co
    defines = {"statusline": int(status), "pc8201": int(machine == "pc8201"),
               **feature_defines(options)}
    with open(SOURCE, encoding="latin-1") as f:
        org, code, _lst, ov = z100co.build(f.read(), defines)
    return org, z100co.co_file(org, code), ov


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("z100 story packager")
        self.story_path = tk.StringVar()
        self.name = tk.StringVar()
        self.name_edited = False
        # start from make menuconfig's saved choices (its defaults if none)
        cfg = menuconfig.load(CONFIG)
        self.machine = tk.StringVar(value={v: k for k, v in MODEL.items()}[cfg["MODEL"]])
        self.rex = tk.StringVar(value=cfg["REX"])
        self.target = tk.StringVar(value=cfg["TARGET"])
        self.drive = tk.StringVar(value="1")
        self.status = tk.BooleanVar(value=cfg["STATUS"] == "1")
        self.features = {var: tk.BooleanVar(value=cfg[var] == "1") for var in FEATURES}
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
        self.name_note = ttk.Label(name_row)
        self.name_note.pack(side="left")
        r += 1

        ttk.Label(f, text="Story goes on").grid(row=r, column=0, sticky="w", pady=(10, 0))
        row = ttk.Frame(f)
        row.grid(row=r, column=1, columnspan=2, sticky="w", padx=6, pady=(10, 0))
        for text, val in (("REX (ROM blocks)", "rex"), ("TPDD disk drive (no REX; Model 100 / 102 or PC-8201A)", "tpdd")):
            ttk.Radiobutton(row, text=text, value=val, variable=self.target,
                            command=self.target_changed).pack(side="left", padx=(0, 12))
        r += 1

        opts = ttk.LabelFrame(f, text="Interpreter", padding=8)
        opts.grid(row=r, column=0, columnspan=3, sticky="ew", pady=10)
        opts.columnconfigure(1, weight=1)
        self.opt_widgets = []
        self.rex_widgets = []  # REX-only choices
        self.tpdd_widgets = []  # TPDD-only choices
        ttk.Label(opts, text="Machine").grid(row=0, column=0, sticky="w")
        row = ttk.Frame(opts)
        row.grid(row=0, column=1, sticky="w", padx=6)
        for text, val in (("TRS-80 Model 100 / Tandy 102", "m100"), ("Tandy 200", "t200"),
                          ("NEC PC-8201A", "pc8201")):
            w = ttk.Radiobutton(row, text=text, value=val, variable=self.machine,
                                command=self.enable_options)
            w.pack(side="left", padx=(0, 12))
            self.opt_widgets.append(w)
            if val == "t200":  # a T200 RAM bank is too small for Z100.CO
                self.rex_widgets.append(w)
        ttk.Label(opts, text="REX").grid(row=1, column=0, sticky="w")
        row = ttk.Frame(opts)
        row.grid(row=1, column=1, sticky="w", padx=6)
        for text, val in (("v4.8 or older (and VirtualT)", "48"), ("v4.9 or newer", "49"),
                          ("REX#", "sharp")):
            w = ttk.Radiobutton(row, text=text, value=val, variable=self.rex)
            w.pack(side="left", padx=(0, 12))
            self.opt_widgets.append(w)
            self.rex_widgets.append(w)
        w = ttk.Checkbutton(opts, text="Status line (location, score and moves on the bottom row)",
                            variable=self.status)
        w.grid(row=3, column=1, sticky="w", padx=6)
        self.opt_widgets.append(w)
        ttk.Label(opts, text="TPDD").grid(row=2, column=0, sticky="w")
        row = ttk.Frame(opts)
        row.grid(row=2, column=1, sticky="w", padx=6)
        for val, text in DRIVES.items():
            w = ttk.Radiobutton(row, text=text, value=val, variable=self.drive, command=self.show_info)
            w.pack(side="left", padx=(0, 12))
            self.opt_widgets.append(w)
            self.tpdd_widgets.append(w)
        ttk.Label(opts, text="Features").grid(row=4, column=0, sticky="w")
        row = ttk.Frame(opts)
        row.grid(row=4, column=1, sticky="w", padx=6)
        self.feature_widgets = {}
        for var in FEATURES:
            w = ttk.Checkbutton(row, text=TITLE[var], variable=self.features[var],
                                command=self.enable_options)
            w.pack(side="left", padx=(0, 12))
            self.opt_widgets.append(w)
            self.feature_widgets[var] = w
        ttk.Label(opts, text="Or use file").grid(row=5, column=0, sticky="w", pady=(6, 0))
        row = ttk.Frame(opts)
        row.grid(row=5, column=1, sticky="ew", padx=6, pady=(6, 0))
        row.columnconfigure(0, weight=1)
        ttk.Entry(row, textvariable=self.interp_path, state="readonly").grid(row=0, column=0, sticky="ew")
        ttk.Button(row, text="Choose…", command=self.choose_interp).grid(row=0, column=1, padx=(6, 0))
        ttk.Button(row, text="Clear", command=lambda: self.set_interp("")).grid(row=0, column=2, padx=(6, 0))
        self.interp_note = ttk.Label(opts, foreground="gray")
        self.interp_note.grid(row=6, column=1, sticky="w", padx=6)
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
        self.target_changed()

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
        if self.target.get() == "tpdd":
            types = [("z100 TPDD interpreter", "*.CO *.co"), ("All files", "*")]
        else:
            types = [("z100 interpreter", "*.bin"), ("All files", "*")]
        path = filedialog.askopenfilename(title="Choose an assembled z100 interpreter", filetypes=types)
        if path:
            self.set_interp(path)

    def set_interp(self, path: str):
        self.interp_path.set(path)
        self.enable_options()
        if path:
            self.interp_note.configure(text="The options above are ignored: this file is used as it is.")
        elif self.have_source:
            self.interp_note.configure(text="Assembled from src/z100.asm with the options above.")
        else:
            self.interp_note.configure(
                text="src/z100.asm isn't next to this tool: choose an interpreter "
                     + (".CO." if self.target.get() == "tpdd" else ".bin."))
        self.update_state()

    def make_cfg(self) -> dict[str, str]:
        """The window's choices as make menuconfig settings."""
        cfg = {"TARGET": self.target.get(), "MODEL": MODEL[self.machine.get()],
               "REX": self.rex.get(), "STATUS": str(int(self.status.get()))}
        cfg.update({var: str(int(v.get())) for var, v in self.features.items()})
        return cfg

    def options(self) -> dict[str, bool]:
        """The feature options to build with, passed on as they are, as make
        does: the assembler itself leaves out one that doesn't apply (direct
        LCD drawing off the Model 100, or without the fast screen)."""
        return {var: v.get() for var, v in self.features.items()}

    def options_text(self) -> str:
        """The options that differ from make's defaults, for the log."""
        cfg = self.make_cfg()
        changed = [f"{TITLE[var].lower()} {'on' if on else 'off'}" for var, on in self.options().items()
                   if on != (menuconfig.DEFAULTS[var] == "1") and not menuconfig.unused(var, cfg)]
        return ", " + ", ".join(changed) if changed else ""

    def enable_options(self):
        fixed = bool(self.interp_path.get())
        tpdd = self.target.get() == "tpdd"
        cfg = self.make_cfg()
        for w in self.opt_widgets:
            off = fixed or (tpdd and w in self.rex_widgets) or (not tpdd and w in self.tpdd_widgets)
            # the drive choice still matters with a chosen .CO
            if tpdd and w in self.tpdd_widgets:
                off = False
            w.configure(state="disabled" if off else "normal")
        for var, w in self.feature_widgets.items():
            if not fixed and menuconfig.unused(var, cfg):
                w.configure(state="disabled")

    def target_changed(self):
        tpdd = self.target.get() == "tpdd"
        if tpdd and self.machine.get() == "t200":
            self.machine.set("m100")
        self.name_note.configure(text="  up to 5 capitals or digits; " + (
            "the disk image is NAME.pdd1 / .pdd2, or the file NAME.Z3" if tpdd
            else "blocks are NAME0, NAME1, …"))
        if self.interp_path.get():
            # a .bin is no use for TPDD, nor a .CO for REX
            self.interp_path.set("")
        self.set_interp("")
        if self.info:
            self.show_info()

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
        problem = self.problem()
        if problem:
            lines.append(problem)
            self.info_label.configure(text="\n".join(lines), foreground="red")
            self.update_state()
            return
        if self.target.get() == "tpdd":
            ram = (CO_SIZE + i["dynamic"] + CO_OVERHEAD + MIN_CACHE + 1023) // 1024
            ram_save = (CO_SIZE + i["dynamic"] + CO_OVERHEAD + MIN_CACHE + SAVE_CACHE + 1023) // 1024
            if self.drive.get() == "split":
                n = (i["tpdd_length"] + z100disk.PIECE - 1) // z100disk.PIECE
                where = f"{n} 512-byte files (for drives that can't seek)"
            else:
                where = "a " + DRIVES[self.drive.get()]
            lines.append(f"Goes on {where}; needs about {ram}K of free RAM to play, "
                         f"{ram_save}K to SAVE and RESTORE (more RAM caches more of the story).")
        else:
            ram = (i["dynamic"] + RAM_OVERHEAD + 1023) // 1024
            lines.append(f"Needs {i['blocks']} REX block{'s' if i['blocks'] > 1 else ''} "
                         f"and about {ram}K of free RAM to play.")
        self.info_label.configure(text="\n".join(lines), foreground="")
        self.update_state()

    def problem(self) -> str | None:
        """Why the story can't be packaged the chosen way, or None."""
        i = self.info
        if i is None:
            return None
        if "error" in i:
            return i["error"]
        if self.target.get() == "tpdd":
            return i.get("tpdd_error") or (i.get("tpdd1_error") if self.drive.get() == "1" else None)
        return i.get("rex_error")

    def update_state(self):
        ready = (self.info is not None and self.problem() is None and len(self.name.get()) > 0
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
            messagebox.showerror("No output folder", "Choose a folder for the files.")
            return
        if self.target.get() == "tpdd":
            self.package_tpdd(name, out)
            return
        try:
            if self.interp_path.get():
                with open(self.interp_path.get(), "rb") as fh:
                    interp = fh.read()
                what = os.path.basename(self.interp_path.get())
            else:
                self.root.config(cursor="watch")
                self.root.update_idletasks()
                machine, rex = self.machine.get(), self.rex.get()
                interp = assemble_interp(machine, rex, self.status.get(), self.options())
                what = "{}, {}, {}{}".format(MACHINES[machine], REX_LABEL[rex],
                                             "status line" if self.status.get() else "no status line",
                                             self.options_text())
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


    def package_tpdd(self, name: str, out: str):
        drive = self.drive.get()
        disk_name = {"file": f"{name}.Z3", "split": None}.get(drive, f"{name}.pdd{drive}")
        try:
            if self.interp_path.get():
                with open(self.interp_path.get(), "rb") as fh:
                    co = fh.read()
                if len(co) < 7:
                    raise ValueError("That isn't a .CO file.")
                org = co[0] | co[1] << 8
                what = os.path.basename(self.interp_path.get())
                sv = os.path.join(os.path.dirname(self.interp_path.get()), "Z100SV.DO")
                if not os.path.exists(sv):
                    raise ValueError("Z100SV.DO (SAVE and RESTORE) isn't next to that .CO: "
                                     "they're built together.")
                with open(sv, "rb") as fh:
                    ov = fh.read()
            else:
                self.root.config(cursor="watch")
                self.root.update_idletasks()
                org, co, ov = assemble_co(self.machine.get(), self.status.get(), self.options())
                what = "{}, TPDD, {}{}".format(MACHINES[self.machine.get()],
                                               "status line" if self.status.get() else "no status line",
                                               self.options_text())
            if drive == "split":
                pieces = z100disk.split(self.story, name)
            elif drive == "file":
                disk = z100disk.check_story(self.story)
            else:
                disk = z100disk.image(self.story, name, int(drive), [ov])
        except Exception as e:  # DiskError, AsmError, OSError, ValueError
            messagebox.showerror("Packaging failed", str(e))
            return
        finally:
            self.root.config(cursor="")

        import z100co
        nec = self.machine.get() == "pc8201"
        ba = z100co.loader_ba(org, nec, len(co) - 6)
        if drive == "split":
            files = dict(pieces, **{"Z100.CO": co, "Z100.BA": ba, "Z100SV.DO": ov})
            first, last = min(pieces), max(pieces)
            disk_name = f"{first} … {last}"
            # pieces of an earlier, longer story with the same prefix go too
            prefix = first[:-5]
            stale = [fn for fn in (os.listdir(out) if os.path.isdir(out) else [])
                     if re.fullmatch(re.escape(prefix) + r"[0-9A-F]{2}\.DO", fn, re.IGNORECASE)]
        else:
            files = {"Z100.CO": co, "Z100.BA": ba, disk_name: disk}
            if drive == "file":
                files["Z100SV.DO"] = ov
            stale = []
        existing = sorted(set(fn for fn in files if os.path.exists(os.path.join(out, fn))) | set(stale))
        if len(existing) > 4:
            existing = existing[:3] + [f"and {len(existing) - 3} more"]
        if existing and not messagebox.askyesno(
                "Replace files?", f"{', '.join(existing)} already in {out}.\nReplace them?"):
            return
        try:
            os.makedirs(out, exist_ok=True)
            for fn in stale:
                os.remove(os.path.join(out, fn))
            for fn, data in files.items():
                with open(os.path.join(out, fn), "wb") as fh:
                    fh.write(data)
        except OSError as e:
            messagebox.showerror("Can't write the files", str(e))
            return
        self.say(f"{os.path.basename(self.story_path.get())} -> Z100.CO, Z100.BA, {disk_name}  ({what})")
        self.say(f"  in {out}")
        if drive == "split":
            self.say(f"  Copy all {len(pieces)} story .DO files and Z100SV.DO (SAVE and RESTORE) to "
                     "the drive (a Backpack Drive's SD card, say), or serve them with "
                     "tools/tpddemu.py --files.")
        elif drive == "file":
            self.say(f"  Serve {disk_name} and Z100SV.DO (SAVE and RESTORE) from a TPDD emulator "
                     "that supports Seek (e.g. tools/tpddemu.py --files).")
        else:
            self.say(f"  Serve {disk_name} with a TPDD emulator (tools/tpddemu.py --image, or dl2), "
                     "or write it to a disk.")
        self.say(f"  Copy Z100.CO and Z100.BA to the {'PC-8201A' if nec else 'Model 100'} and pick "
                 "Z100.BA in the menu, or in BASIC: " + z100co.start_line(org, nec))


def main() -> int:
    root = tk.Tk()
    App(root)
    root.minsize(640, 480)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
