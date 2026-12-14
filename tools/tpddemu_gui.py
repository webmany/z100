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
"""Window for tpddemu.py, the TPDD emulator: serve a folder (and/or a z100
story disk image) to a Model 100 or PC-8201A on a serial port, or to
VirtualT on a pseudo-terminal, and watch the transfers as they happen.

    python3 tools/tpddemu_gui.py

Pick the folder, the serial port (or "VirtualT (pseudo-terminal)") and
press Start. With "Let the computer save, delete and rename files" ticked,
the computer can also save files to the folder (TS-DOS Save, Kill and
Name); otherwise the drive acts as a write-protected disk. The window
lists the files the computer will see, shows the file being read (with a
progress bar) or saved, keeps a list of finished transfers, saves,
deletes and renames, and on a serial port shows the cable's lines from the far computer and
how many bytes have come in, which tells a cable problem from a protocol
one. macOS, Linux and Windows. Windows has no pseudo-terminals: for
VirtualT, install com0com (a pair of linked virtual COM ports), pick one
end here and set VirtualT's serial port to the other, which the window
names. Needs Python 3.7+ with Tk (python.org installers include it;
Homebrew: brew install python-tk; Linux: python3-tk).
"""

from __future__ import annotations

import glob
import json
import os
import sys
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tpddemu  # noqa: E402

PTY = "VirtualT (pseudo-terminal)"
PREFS = os.path.join(os.path.expanduser("~"), ".tpddemu_gui.json")
POLL_MS = 200


def serial_ports() -> list[str]:
    """USB-serial adapters first; Bluetooth and the like last. On Windows
    the COM ports, com0com's last."""
    if tpddemu.WINDOWS:
        return tpddemu.serial_ports()
    found = (glob.glob("/dev/cu.*") if sys.platform == "darwin"
             else glob.glob("/dev/ttyUSB*") + glob.glob("/dev/ttyACM*") + glob.glob("/dev/ttyS[0-9]*"))

    def rank(p: str) -> tuple[int, str]:
        usb = "usbserial" in p or "ttyUSB" in p or "usbmodem" in p or "ttyACM" in p
        return (0 if usb else 1, p)
    return sorted(found, key=rank)


def size_text(n: int) -> str:
    return f"{n:,}" if n < 10240 else f"{n / 1024:,.1f}K"


def amount(n: int) -> str:
    """size_text for a sentence: "373 bytes", "83.0K"."""
    return size_text(n) + (" bytes" if n < 10240 else "")


def duration(s: float) -> str:
    return f"{s:.1f} s" if s < 60 else f"{int(s // 60)}:{int(s % 60):02d}"


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        root.title("TPDD emulator")
        self.drive: tpddemu.TPDD | None = None
        self.link: str | None = None
        self.pairs: dict[str, str] = {}  # Windows: com0com port -> its partner
        self.seen_log = 0
        self.shown = 0          # transfers already in the history list
        self.files_seen = 0     # transfers seen by the folder listing
        self.files_sig = None   # folder listing last shown

        prefs = self.load_prefs()
        self.folder = tk.StringVar(value=prefs.get("folder", ""))
        self.image = tk.StringVar(value=prefs.get("image", ""))
        self.port = tk.StringVar(value=prefs.get("port", ""))
        self.gap = tk.StringVar(value=prefs.get("gap", "1"))
        self.link_path = tk.StringVar(value=prefs.get("link", "/tmp/z100tpdd"))
        self.show_log = tk.BooleanVar(value=prefs.get("show_log", False))
        self.writable = tk.BooleanVar(value=prefs.get("writable", True))

        f = ttk.Frame(root, padding=12)
        f.grid(sticky="nsew")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        f.columnconfigure(1, weight=1)
        r = 0

        # what to serve
        ttk.Label(f, text="Folder").grid(row=r, column=0, sticky="w")
        ttk.Entry(f, textvariable=self.folder).grid(row=r, column=1, sticky="ew", padx=6)
        ttk.Button(f, text="Choose…", command=self.choose_folder).grid(row=r, column=2, sticky="w")
        r += 1
        ttk.Label(f, text="Disk image").grid(row=r, column=0, sticky="w", pady=(4, 0))
        ttk.Entry(f, textvariable=self.image).grid(row=r, column=1, sticky="ew", padx=6, pady=(4, 0))
        row = ttk.Frame(f)
        row.grid(row=r, column=2, pady=(4, 0))
        ttk.Button(row, text="Choose…", command=self.choose_image).pack(side="left")
        ttk.Button(row, text="Clear", command=lambda: self.image.set("")).pack(side="left", padx=(4, 0))
        r += 1
        ttk.Label(f, text="Optional: a z100 story disk (.pdd1 / .pdd2). A .pdd2 makes the drive a TPDD2.",
                  foreground="gray").grid(row=r, column=1, columnspan=2, sticky="w", padx=6)
        r += 1

        # where
        ttk.Label(f, text="Port").grid(row=r, column=0, sticky="w", pady=(8, 0))
        row = ttk.Frame(f)
        row.grid(row=r, column=1, columnspan=2, sticky="ew", padx=6, pady=(8, 0))
        row.columnconfigure(0, weight=1)
        self.port_box = ttk.Combobox(row, textvariable=self.port)
        self.port_box.grid(row=0, column=0, sticky="ew")
        self.port_box.bind("<<ComboboxSelected>>", lambda e: self.update_state())
        ttk.Button(row, text="Refresh", command=self.refresh_ports).grid(row=0, column=1, padx=(6, 0))
        ttk.Label(row, text="Gap (ms)").grid(row=0, column=2, padx=(12, 4))
        ttk.Spinbox(row, from_=0, to=10, increment=0.5, width=5,
                    textvariable=self.gap).grid(row=0, column=3)
        r += 1
        self.link_row = ttk.Frame(f)
        self.link_row.grid(row=r, column=1, columnspan=2, sticky="ew", padx=6, pady=(4, 0))
        ttk.Label(self.link_row, text="Link for VirtualT's \"Other Host Port\"").pack(side="left")
        ttk.Entry(self.link_row, textvariable=self.link_path, width=24).pack(side="left", padx=6)
        # Windows: which port VirtualT goes on, for a com0com port
        self.pair_note = ttk.Label(f, foreground="gray")
        self.pair_note.grid(row=r, column=1, columnspan=2, sticky="w", padx=6, pady=(4, 0))
        r += 1
        self.write_box = ttk.Checkbutton(
            f, text="Let the computer save, delete and rename files in the folder",
            variable=self.writable)
        self.write_box.grid(row=r, column=1, columnspan=2, sticky="w", padx=6, pady=(6, 0))
        r += 1

        # start / stop and the cable
        row = ttk.Frame(f)
        row.grid(row=r, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        self.start_btn = ttk.Button(row, text="Start", command=self.start)
        self.start_btn.pack(side="left")
        self.stop_btn = ttk.Button(row, text="Stop", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=(6, 0))
        self.status = ttk.Label(row, text="Stopped.")
        self.status.pack(side="left", padx=(12, 0))
        r += 1
        row = ttk.Frame(f)
        row.grid(row=r, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        self.leds = {}
        ttk.Label(row, text="From the computer:").pack(side="left")
        for name in ("CTS", "DSR", "CD"):
            c = tk.Canvas(row, width=12, height=12, highlightthickness=0)
            c.pack(side="left", padx=(8, 2))
            c.create_oval(1, 1, 11, 11, fill="gray80", outline="gray50", tags="led")
            ttk.Label(row, text=name).pack(side="left")
            self.leds[name] = c
        self.traffic = ttk.Label(row, text="")
        self.traffic.pack(side="left", padx=(16, 0))
        r += 1

        # the current transfer
        cur = ttk.LabelFrame(f, text="Now", padding=8)
        cur.grid(row=r, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        cur.columnconfigure(0, weight=1)
        self.cur_label = ttk.Label(cur, text="No transfer.")
        self.cur_label.grid(row=0, column=0, sticky="w")
        self.bar = ttk.Progressbar(cur, maximum=1000)
        self.bar.grid(row=1, column=0, sticky="ew", pady=(4, 0))
        r += 1

        # files and transfers side by side
        panes = ttk.Frame(f)
        panes.grid(row=r, column=0, columnspan=3, sticky="nsew", pady=(10, 0))
        f.rowconfigure(r, weight=1)
        panes.columnconfigure(0, weight=2)
        panes.columnconfigure(1, weight=3)
        panes.rowconfigure(1, weight=1)
        ttk.Label(panes, text="Files the computer sees").grid(row=0, column=0, sticky="w")
        ttk.Label(panes, text="Transfers").grid(row=0, column=1, sticky="w", padx=(10, 0))
        self.files = self.tree(panes, 0, (("name", "Name", 110), ("size", "Size", 80)))
        self.files.tag_configure("hidden", foreground="gray55")
        self.hist = self.tree(panes, 1, (("name", "File", 95), ("kind", "", 65),
                                         ("size", "Size", 60), ("got", "Moved", 60),
                                         ("time", "Time", 50), ("rate", "Speed", 75),
                                         ("state", "", 110)), padx=(10, 0))
        r += 1

        # the protocol log
        ttk.Checkbutton(f, text="Show the command log", variable=self.show_log,
                        command=self.toggle_log).grid(row=r, column=0, columnspan=3, sticky="w", pady=(8, 0))
        r += 1
        self.log_frame = ttk.Frame(f)
        self.log_frame.grid(row=r, column=0, columnspan=3, sticky="nsew", pady=(4, 0))
        self.log_frame.columnconfigure(0, weight=1)
        font = {"darwin": ("Menlo", 10), "win32": ("Consolas", 9)}.get(sys.platform, ("Monospace", 9))
        self.log = tk.Text(self.log_frame, height=8, font=font, state="disabled", wrap="none")
        self.log.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(self.log_frame, command=self.log.yview)
        sb.grid(row=0, column=1, sticky="ns")
        self.log.configure(yscrollcommand=sb.set)
        self.log_row = r

        self.refresh_ports()
        self.toggle_log()
        self.update_state()
        root.protocol("WM_DELETE_WINDOW", self.quit)
        root.after(POLL_MS, self.poll)

    def tree(self, parent, col, columns, padx=(0, 0)) -> ttk.Treeview:
        frame = ttk.Frame(parent)
        frame.grid(row=1, column=col, sticky="nsew", padx=padx, pady=(2, 0))
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        t = ttk.Treeview(frame, columns=[c[0] for c in columns], show="headings", height=8)
        for key, text, width in columns:
            t.heading(key, text=text)
            t.column(key, width=width, anchor="w" if key in ("name", "kind", "state") else "e")
        t.grid(row=0, column=0, sticky="nsew")
        sb = ttk.Scrollbar(frame, command=t.yview)
        sb.grid(row=0, column=1, sticky="ns")
        t.configure(yscrollcommand=sb.set)
        return t

    # settings

    def load_prefs(self) -> dict:
        try:
            with open(PREFS) as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def save_prefs(self) -> None:
        try:
            with open(PREFS, "w") as fh:
                json.dump({"folder": self.folder.get(), "image": self.image.get(),
                           "port": self.port.get(), "gap": self.gap.get(),
                           "link": self.link_path.get(), "show_log": self.show_log.get(),
                           "writable": self.writable.get()}, fh)
        except OSError:
            pass

    def choose_folder(self):
        path = filedialog.askdirectory(title="Folder to serve", initialdir=self.folder.get() or None)
        if path:
            self.folder.set(path)
            self.files_sig = None

    def choose_image(self):
        path = filedialog.askopenfilename(title="z100 story disk image",
                                          filetypes=[("TPDD disk image", "*.pdd1 *.pdd2"), ("All files", "*")])
        if path:
            self.image.set(path)

    def refresh_ports(self):
        self.pairs = tpddemu.com0com_pairs()
        ports = serial_ports() + ([] if tpddemu.WINDOWS else [PTY])
        self.port_box["values"] = ports
        if self.port.get() not in ports:
            self.port.set(ports[0] if ports else "")
        self.update_state()

    def toggle_log(self):
        if self.show_log.get():
            self.log_frame.grid()
        else:
            self.log_frame.grid_remove()

    def update_state(self):
        running = self.drive is not None
        if self.port.get() == PTY:
            self.link_row.grid()
        else:
            self.link_row.grid_remove()
        other = self.pairs.get(self.port.get())
        if other:
            self.pair_note.configure(text=f"com0com: set VirtualT's serial port to {other}, "
                                          "the other end of the pair.")
        elif tpddemu.WINDOWS:
            self.pair_note.configure(text="For VirtualT, install com0com and pick one end of "
                                          "its pair." if not self.pairs else "")
        else:
            self.pair_note.configure(text="")
        self.start_btn.configure(state="disabled" if running else "normal")
        self.stop_btn.configure(state="normal" if running else "disabled")
        self.port_box.configure(state="disabled" if running else "normal")
        self.write_box.configure(state="disabled" if running else "normal")

    # running the drive

    def start(self):
        folder = self.folder.get().strip() or None
        image_path = self.image.get().strip() or None
        if not folder and not image_path:
            messagebox.showerror("Nothing to serve", "Choose a folder, a disk image or both.")
            return
        if folder and not os.path.isdir(folder):
            messagebox.showerror("No such folder", folder)
            return
        try:
            gap = float(self.gap.get())
        except ValueError:
            messagebox.showerror("Gap", "The gap is a number of milliseconds, such as 1.")
            return
        port = self.port.get()
        if not port:
            messagebox.showerror("No port", "Choose a serial port." + (
                " For VirtualT on Windows, install com0com (virtual null-modem COM port pairs)."
                if tpddemu.WINDOWS else ""))
            return
        try:
            image = open(image_path, "rb").read() if image_path else None
            kind = 2 if image_path and image_path.lower().endswith(".pdd2") else 1
            self.drive = tpddemu.TPDD(image, kind, folder, None if port == PTY else port, gap,
                                      self.writable.get() and folder is not None).start()
        except OSError as e:
            self.drive = None
            messagebox.showerror("Couldn't start", str(e))
            return
        self.link = None
        if port == PTY and self.link_path.get().strip():
            self.link = self.link_path.get().strip()
            try:
                if os.path.islink(self.link):
                    os.unlink(self.link)
                os.symlink(self.drive.path, self.link)
            except OSError as e:
                messagebox.showwarning("Link", f"Couldn't make {self.link}: {e}")
                self.link = None
        where = (f"{self.link} → {self.drive.path}" if self.link else self.drive.path)
        if port in self.pairs:
            where += f" (VirtualT on {self.pairs[port]})"
        self.status.configure(text=f"Serving as a TPDD{kind} on {where}"
                              + (" at 19200 baud" if port != PTY and port not in self.pairs else "")
                              + (", read and write." if self.drive.writable else ", read only."))
        self.seen_log = self.shown = self.files_seen = 0
        self.hist.delete(*self.hist.get_children())
        self.set_log("")
        self.save_prefs()
        self.update_state()

    def stop(self):
        if self.drive:
            self.drive.stop()
            self.drive = None
        if self.link and os.path.islink(self.link):
            os.unlink(self.link)
        self.link = None
        self.status.configure(text="Stopped.")
        for c in self.leds.values():
            c.itemconfigure("led", fill="gray80")
        self.update_state()

    def quit(self):
        self.stop()
        self.save_prefs()
        self.root.destroy()

    # the display, refreshed every POLL_MS

    def poll(self):
        try:
            self.show_files()
            if self.drive:
                self.show_cable()
                self.show_transfers()
                self.show_new_log()
        finally:
            self.root.after(POLL_MS, self.poll)

    def show_files(self):
        folder = self.folder.get().strip()
        try:
            names = sorted(os.listdir(folder)) if folder else []
        except OSError:
            names = []
        entries = []
        for n in names:
            p = os.path.join(folder, n)
            if n.startswith(".") or not os.path.isfile(p):
                continue
            entries.append((n, os.path.getsize(p), bool(tpddemu.tpdd_name(n))))
        sig = (folder, tuple(entries))
        if sig == self.files_sig:
            return
        self.files_sig = sig
        self.files.delete(*self.files.get_children())
        # the drive's view first (6.2 names, as it lists them), then the rest dimmed
        for n, size, ok in sorted(entries, key=lambda e: (not e[2], e[0].upper())):
            self.files.insert("", "end", values=(n if ok else f"{n}  (not a 6.2 name)",
                                                 size_text(size)), tags=() if ok else ("hidden",))

    def show_cable(self):
        d = self.drive
        lines = d.lines()
        for name, c in self.leds.items():
            on = lines.get(name) if lines else None
            c.itemconfigure("led", fill="gray80" if on is None else ("#2fbf4f" if on else "#d0d0d0"))
        text = f"In: {d.received:,} bytes   Out: {d.sent:,} bytes"
        if d.data:
            text += f"   Disk image reads: {d.reads:,}"
        if lines is not None and not d.received:
            text += "   (nothing from the computer yet)"
        self.traffic.configure(text=text)

    def show_transfers(self):
        d = self.drive
        ts = list(d.transfers)
        cur = ts[-1] if ts and not ts[-1].done else None
        if cur:
            now = time.monotonic()
            rate = cur.sent / max(now - cur.start, 1e-6)
            idle = now - cur.last
            if cur.kind == "read":
                frac = cur.pos / cur.size if cur.size else 1
                left = (cur.size - cur.pos) / rate if rate and cur.pos < cur.size else 0
                msg = (f"Reading {cur.name}: {amount(cur.pos)} of {amount(cur.size)} "
                       f"({frac:.0%}), {rate:,.0f} bytes/s")
                if left and idle < 2:
                    msg += f", about {duration(left)} left"
                self.bar.configure(mode="determinate", value=frac * 1000)
            else:
                # the computer doesn't say how long the file will be
                verb = "Saving" if cur.kind == "write" else "Adding to"
                msg = f"{verb} {cur.name}: {amount(cur.sent)} received, {rate:,.0f} bytes/s"
                if cur.kind == "append":
                    msg += f" (file now {amount(cur.size)})"
                self.bar.configure(mode="indeterminate")
                if idle < 2:
                    self.bar.step(15)
            if idle >= 2:
                msg += f"; waiting for the computer ({duration(idle)})"
            self.cur_label.configure(text=msg)
        else:
            self.cur_label.configure(text="No transfer.")
            self.bar.configure(mode="determinate", value=0)
        # finished transfers go into the list once, newest at the top
        while self.shown < len(ts) and ts[self.shown].done:
            self.hist.insert("", 0, values=self.history_row(ts[self.shown]))
            self.shown += 1
        if len(ts) > self.files_seen:
            self.files_seen = len(ts)
            self.files_sig = None  # a save, delete or rename changes the folder

    @staticmethod
    def history_row(t) -> tuple:
        took = t.end - t.start
        speed = f"{t.sent / max(took, 1e-6):,.0f} B/s" if t.sent else ""
        if t.kind == "read":
            return (t.name, "read", size_text(t.size), f"{t.sent / t.size:.0%}" if t.size else "-",
                    duration(took), speed, "done" if t.sent >= t.size else "partly read")
        if t.kind in ("write", "append"):
            return (t.name, "saved" if t.kind == "write" else "added", size_text(t.size),
                    size_text(t.sent), duration(took), speed, "done")
        if t.kind == "delete":
            return (t.name, "deleted", size_text(t.size), "", "", "", "")
        return (t.name, "renamed", size_text(t.size), "", "", "", f"now {t.new_name}")

    def show_new_log(self):
        new = self.drive.log[self.seen_log:]
        if not new:
            return
        self.seen_log += len(new)
        self.log.configure(state="normal")
        self.log.insert("end", "\n".join(new) + "\n")
        # keep it from growing without end
        extra = int(self.log.index("end-1c").split(".")[0]) - 2000
        if extra > 0:
            self.log.delete("1.0", f"{extra + 1}.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def set_log(self, text: str):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.insert("end", text)
        self.log.configure(state="disabled")


def main() -> int:
    root = tk.Tk()
    App(root)
    root.minsize(640, 520)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
