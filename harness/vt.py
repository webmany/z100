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
"""Client for VirtualT's socket interface (see VirtualT doc/sockets.html).

Protocol summary:
  * Each command is sent as one socket message, with no trailing newline.
  * Data-bearing replies are lines ending in "\\n"; every reply ends with "Ok"
    (or an error string such as "Parameter error" / "Load Error").
  * Unsolicited events arrive as "event, <name>, <data>\\n" at any time,
    e.g. "event, break, PC=1234" or "event, lcdwrite, (r,c),data".
"""

from __future__ import annotations

import os
import re
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field

# Where VirtualT lives and keeps its files, relative to $HOME:
#   macOS: the app bundle; "VT Emulation" under Documents; FLTK prefs under
#          Library/Preferences.
#   Linux: the binary the distro launcher (/usr/bin/virtualt) runs after
#          cd ~/.virtualt: VirtualT uses its working directory as the
#          emulation folder. FLTK keeps prefs under $XDG_CONFIG_HOME (~/.config).
# VIRTUALT=<binary> and VIRTUALT_DIR=<emulation folder> override these.
MACOS = sys.platform == "darwin"
REAL_HOME = os.path.expanduser("~")
if MACOS:
    VIRTUALT_BIN = "/Applications/VirtualT.app/Contents/MacOS/virtualt"
    VT_SUBDIR = os.path.join("Documents", "VT Emulation")
    REAL_CONFIG = os.path.join(REAL_HOME, "Library", "Preferences")
    PREFS_SUBDIR = os.path.join("Library", "Preferences", "virtualt.")
else:
    VIRTUALT_BIN = "/usr/lib/virtualt/virtualt"
    VT_SUBDIR = ".virtualt"
    REAL_CONFIG = os.environ.get("XDG_CONFIG_HOME") or os.path.join(REAL_HOME, ".config")
    PREFS_SUBDIR = os.path.join(".config", "virtualt.")
VIRTUALT_BIN = os.environ.get("VIRTUALT", VIRTUALT_BIN)
REAL_VT_DIR = os.environ.get("VIRTUALT_DIR", os.path.join(REAL_HOME, VT_SUBDIR)).rstrip("/")
REAL_PREFS = os.path.join(REAL_CONFIG, "virtualt.", "virtualt.prefs")
# a fresh install has no prefs file yet
EMPTY_PREFS = "; FLTK preferences file format 1.0\n; vendor: virtualt.\n; application: virtualt\n\n[.]\n\n"
# prefs "<model>_MemMode" value for REX (VirtualT's SETUP_MEM_REX)
MEM_MODE_REX = 4
# ... and SETUP_MEM_REXSHARP, REX# (only in VirtualT builds that emulate it)
MEM_MODE_REXSHARP = 8


# VirtualT's model numbers (prefs "Model"), pref-name prefixes and folders.
MODELS = {"m100": (0, "m100", "M100"), "m102": (1, "m102", "M102"),
          "pc8201": (3, "pc8201", "PC8201"), "t200": (2, "t200", "T200")}


def sandbox_vt_dir(home: str) -> str:
    """The emulation folder ("VT Emulation" / .virtualt) inside a sandbox HOME."""
    return os.path.join(home, VT_SUBDIR)


def make_sandbox(home: str, rex_flash: str | None = None, ram: str | None = None,
                 model: str = "m100", com_other: str | None = None,
                 mem_mode: int | None = None) -> str:
    """Build a private $HOME for VirtualT so tests never touch the real setup.

    On macOS VirtualT finds "VT Emulation" under $HOME/Documents and FLTK
    keeps its prefs under $HOME/Library/Preferences, so launching with
    HOME=<home> isolates ROMs, RAM.bin, the REX flash and preferences. On
    Linux the emulation folder is <home>/.virtualt (VirtualT.launch starts
    there) and the prefs are under <home>/.config. The M100 files are
    copied from the real setup; rex_flash / ram replace those copies.

    model "m102" emulates a Tandy 102 instead, with the same memory setup
    (REX) and a copy of the M100 REX flash. Returns the model's folder, which
    holds the rex_flash.bin VirtualT will use.

    com_other connects the emulated serial port to that host device (a pty
    from harness/tpdd.py), VirtualT's "Other Host Port" setting.

    mem_mode sets the memory emulation (MEM_MODE_REXSHARP for REX#) instead
    of the real setup's.
    """
    import shutil

    # Copy every model folder: VirtualT checks all models' ROMs at startup and
    # shows a blocking "no ROM file" dialog for any that are missing.
    if not os.path.isdir(REAL_VT_DIR):
        raise VTError(f"no VirtualT setup at {REAL_VT_DIR}: run VirtualT once to create it "
                      "(or set VIRTUALT_DIR to its emulation folder)")
    vt_dir = sandbox_vt_dir(home)
    for sub in os.listdir(REAL_VT_DIR):
        src = os.path.join(REAL_VT_DIR, sub)
        if os.path.isdir(src) and sub != "doc":
            dst = os.path.join(vt_dir, sub)
            os.makedirs(dst, exist_ok=True)
            for name in os.listdir(src):
                # Other models start from a cold boot: a saved RAM.bin from
                # the user's own sessions can resume into any state.
                if name.lower() == "ram.bin" and sub != "M100":
                    continue
                if os.path.isfile(os.path.join(src, name)):
                    shutil.copy2(os.path.join(src, name), dst)
    m100 = os.path.join(vt_dir, "M100")
    if rex_flash:
        shutil.copy2(rex_flash, os.path.join(m100, "rex_flash.bin"))
    if ram:
        shutil.copy2(ram, os.path.join(m100, "RAM.bin"))

    prefs_dir = os.path.join(home, PREFS_SUBDIR)
    os.makedirs(prefs_dir, exist_ok=True)
    prefs = (open(REAL_PREFS, encoding="latin-1").read() if os.path.exists(REAL_PREFS)
             else EMPTY_PREFS)
    prefs = prefs.replace(REAL_VT_DIR, vt_dir)
    if "[.]\n" not in prefs:
        prefs += "\n[.]\n"
    if (not re.search(r"(?m)^m100_MemMode:", prefs)
            and os.path.exists(os.path.join(m100, "rex_flash.bin"))):
        # A setup that never had REX turned on (a fresh Linux install): turn
        # it on, since the tests run from REX. Without a flash image VirtualT
        # would complain, so leave it off then (TPDD tests don't need REX).
        prefs = prefs.replace("[.]\n", f"[.]\nm100_MemMode:{MEM_MODE_REX}\n", 1)
    if mem_mode is not None:
        prefs = re.sub(r"(?m)^m100_MemMode:.*\n", "", prefs)
        prefs = prefs.replace("[.]\n", f"[.]\nm100_MemMode:{mem_mode}\n", 1)
    number, prefix, folder = MODELS[model]
    # Always set the model: the real prefs remember whatever model VirtualT
    # last ran as.
    # Pin settings the real prefs remember from the user's own sessions:
    # the model VirtualT last ran as, and its speed (2.4 MHz; tests that want
    # more use the "speed" command).
    prefs = re.sub(r"(?m)^(Model|fullspeed|ComMode|ComOther):.*\n", "", prefs)
    com = f"ComMode:3\nComOther:{com_other}\n" if com_other else "ComMode:0\n"
    prefs = prefs.replace("[.]\n", f"[.]\n\nModel:{number}\nfullspeed:0\n{com}", 1)
    if model != "m100":
        # copy the M100 memory settings (REX mode, file names) to this model
        dst = os.path.join(vt_dir, folder)
        if model == "t200" and ram is None:
            # Same quirk on the Tandy 200: without a RAM.bin, REX reads give
            # FFh. Three 24K banks of zeros, then 00 02, boots to the menu
            # with REX working.
            with open(os.path.join(dst, "RAM.bin"), "wb") as f:
                f.write(bytes(72 * 1024) + b"\x00\x02")
        if model == "pc8201" and ram is None:
            # VirtualT 1.7.1 quirk: REX reads give FFh on a PC-8201 unless
            # RAM.bin's last byte is 1 (as saved with the option ROM in use).
            # 96K of zeros plus 00 01 does it; VirtualT.launch then restarts
            # the machine in the main ROM.
            with open(os.path.join(dst, "RAM.bin"), "wb") as f:
                f.write(bytes(96 * 1024) + b"\x00\x01")
        for name in ("rex_flash.bin", "RAM.bin"):
            src = os.path.join(m100, name)
            if os.path.exists(src) and not (name == "RAM.bin" and ram is None):
                shutil.copy2(src, os.path.join(dst, name))
        extra = "".join(
            line.replace("m100_", prefix + "_").replace("/M100/", f"/{folder}/") + "\n"
            for line in prefs.splitlines()
            if line.startswith("m100_") and "Time:" not in line)
        prefs = re.sub(rf"(?m)^{prefix}_.*\n(\+.*\n)*", "", prefs)  # this model's own settings
        prefs = prefs.replace(f"Model:{number}\n", f"Model:{number}\n{extra}", 1)
        m100 = dst
    open(os.path.join(prefs_dir, "virtualt.prefs"), "w", encoding="latin-1").write(prefs)
    return m100

# Replies that end a command other than "Ok".
ERROR_REPLIES = (
    "Parameter error",
    "Parameter Error",
    "Load Error",
    "Invalid hex file",
    "File not found",
    "Syntax error",
)

# Not 7000: macOS's AirPlay Receiver (ControlCenter) listens there.
DEFAULT_PORT = 7310

LCD_ROWS, LCD_COLS = 8, 40

# Model 100 RAM locations (found by experiment against VirtualT, m100 ROM).
M100_LCD_BUF = 0xFE00   # 8x40 text copy of the screen, 320 bytes
M100_KEY_COUNT = 0xFFAA  # number of keys waiting in the typeahead buffer
M100_KEY_BUF = 0xFFAB    # typeahead buffer: 2 bytes per key (char, flag)
# Enter has to be (13, 1); plain characters are (char, 0).
M100_ENTER = (13, 1)
# Special keys for type_text. In the typeahead buffer a flag byte of FFh marks
# a function key (code 0 = F1); the arrow keys are plain control codes.
FKEY_BASE = 0xE000  # private-use characters stand for F1..F10


def fkey(n: int) -> str:
    """The character type_text turns into function key Fn (1-10)."""
    return chr(FKEY_BASE + n - 1)


UP, DOWN, LEFT, RIGHT = "\x1e", "\x1f", "\x1d", "\x1c"


@dataclass(frozen=True)
class Machine:
    """Where a model keeps the things the harness pokes at."""
    lcd_buf: int      # 8x40 text copy of the screen
    key_count: int    # typeahead count; (char, flag) pairs follow it
    rom_port: int     # port whose bit 0 selects the option ROM in 0000-7FFF
    start_rex: str    # BASIC command that runs the option ROM ("": jump there)
    rows: int = 8     # screen rows
    top: int = 0      # Tandy 200: byte holding the hardware-scrolled top row


MACHINES = {
    "m100": Machine(M100_LCD_BUF, M100_KEY_COUNT, 0xE8, "CALL 63012"),
    "m102": Machine(M100_LCD_BUF, M100_KEY_COUNT, 0xE8, "CALL 63012"),
    # PC-8201: port A1h bits 0-1 pick the 0000-7FFF bank (0 ROM, 1 option
    # ROM) and bits 2-3 the RAM bank; EXEC 62394 runs F3BAh: out A1h,1 / rst 0.
    "pc8201": Machine(0xFD00, 0xFE68, 0xA1, "EXEC 62394"),
    # Tandy 200: port D8h bits 0-1 pick the 0000-7FFF bank (0 main ROM,
    # 2 option ROM) and it reads back. Its BASIC CALL gives ?SN here, so the
    # runner starts the option ROM itself (start_rex "") with a stub in RAM.
    # Its LCD scrolls in hardware: row r's text is at
    # FA30h + 40 * ((FEAEh + r - 1) & 15).
    "t200": Machine(0xFA30, 0xFD1E, 0xD8, "", rows=16, top=0xFEAE),
}


def _lsappinfo(*args: str) -> str:
    try:
        return subprocess.run(["lsappinfo", *args], capture_output=True, text=True,
                              timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _front_app() -> tuple[str, str] | None:
    """(name, bundle id) of the frontmost macOS app, or None."""
    asn = _lsappinfo("front").strip()
    if not asn:
        return None
    info = _lsappinfo("info", "-only", "name", asn) + _lsappinfo("info", "-only", "bundleid", asn)
    name = re.search(r'"LSDisplayName"="([^"]*)"', info)
    bundle = re.search(r'"CFBundleIdentifier"="([^"]*)"', info)
    if not (name and bundle) or name.group(1).lower().startswith("virtualt"):
        return None
    return name.group(1), bundle.group(1)


def _give_back_focus(front: tuple[str, str], wait: float = 5.0) -> None:
    """Make `front` (from _front_app) the active app again.

    VirtualT.app's launcher script makes the app frontmost with AppleScript,
    and it has to: without being activated, FLTK never finishes starting and
    the socket never opens. While VirtualT has keyboard focus, whatever the
    person at the Mac types goes to the emulated Model 100, and a key that
    goes down there but comes up after focus moves stays held in VirtualT
    for the rest of the run: auto-repeat ("gggg..." on the command line) or
    a held key that leaves the test waiting for a prompt. So hand focus back
    as soon as the socket is up (the launcher's last "frontmost" can come a
    moment later, hence the loop)."""
    name, bundle = front
    deadline = time.monotonic() + wait
    steady = 0
    while time.monotonic() < deadline and steady < 3:
        now = _lsappinfo("info", "-only", "name", _lsappinfo("front").strip())
        if "virtualt" in now.lower():
            steady = 0
            try:
                subprocess.run(["open", "-b", bundle], capture_output=True, timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                return
        else:
            steady += 1
        time.sleep(0.25)


_LCD_EVENT = re.compile(r"\((\d+),\s*(\d+)\),(.*)", re.S)


class VTError(RuntimeError):
    pass


def new_rows(prev: list[str], cur: list[str]) -> list[int]:
    """Indexes of the rows of cur that weren't on screen in prev, allowing
    for a scroll: the scroll is the one that lines up the most non-blank
    rows of prev with cur (the smallest one on a tie)."""
    n = len(cur)
    best_k, best = 0, 0
    for k in range(1, n):
        score = sum(1 for i in range(n - k) if cur[i] and cur[i] == prev[i + k])
        if score > best:
            best_k, best = k, score
    if best_k:
        same = sum(1 for i in range(n) if cur[i] and cur[i] == prev[i])
        if same >= best:
            best_k = 0
    return [i for i in range(n) if cur[i] and (i + best_k >= n or cur[i] != prev[i + best_k])]


@dataclass
class Screen:
    """8x40 text screen rebuilt from lcdwrite events, plus a raw transcript."""

    nrows: int = LCD_ROWS
    rows: list[list[str]] = field(default_factory=list)
    writes: list[tuple[int, int, str]] = field(default_factory=list)
    history: list[str] = field(default_factory=list)  # row texts in the order they appeared
    fixed: int = 0  # rows at the bottom that don't scroll (a status line)

    def __post_init__(self) -> None:
        if not self.rows:
            self.rows = [[" "] * LCD_COLS for _ in range(self.nrows)]

    def apply(self, row: int, col: int, text: str) -> None:
        self.writes.append((row, col, text))
        r, c = row - 1, col - 1  # events are 1-based
        for ch in text:
            if 0 <= r < self.nrows and 0 <= c < LCD_COLS:
                self.rows[r][c] = ch
            c += 1
            if c >= LCD_COLS:
                r, c = r + 1, 0
        for rr in range(row - 1, min(r + 1, self.nrows)):
            if 0 <= rr < self.nrows:
                line = "".join(self.rows[rr]).rstrip()
                if line and (not self.history or self.history[-1] != line):
                    self.history.append(line)

    def lines(self) -> list[str]:
        return ["".join(r).rstrip() for r in self.rows]

    def text(self) -> str:
        return "\n".join(self.lines())


class VirtualT:
    def __init__(self, host: str = "127.0.0.1", port: int = DEFAULT_PORT, timeout: float = 5.0,
                 model: str = "m100"):
        self.model = model
        self.machine = MACHINES[model]
        self.host, self.port, self.timeout = host, port, timeout
        self.sock: socket.socket | None = None
        self.proc: subprocess.Popen | None = None
        self._buf = ""
        self.events: list[tuple[str, str]] = []
        self.screen = Screen(nrows=self.machine.rows)
        self.log: list[str] = []  # every command and raw reply, for debugging

    # ---- connection -------------------------------------------------------

    def launch(self, binary: str = VIRTUALT_BIN, extra_args: list[str] | None = None,
               wait: float = 60.0, home: str | None = None) -> "VirtualT":
        """Start VirtualT listening on self.port, then connect."""
        try:  # refuse to start if something else already owns the port
            socket.create_connection((self.host, self.port), timeout=1).close()
        except OSError:
            pass
        else:
            raise VTError(f"port {self.port} is already in use by another program; "
                          "pick another with --port")
        args = [binary, "-p", str(self.port), *(extra_args or [])]
        # Own process group: the app bundle's launcher is a shell script that
        # stays alive next to virtualt-bin, so cleanup must kill both.
        env = dict(os.environ, HOME=os.path.abspath(home)) if home else dict(os.environ)
        cwd = None
        if not MACOS:
            # VirtualT on Linux uses its working directory as the emulation
            # folder, and FLTK puts prefs under $XDG_CONFIG_HOME before $HOME.
            cwd = sandbox_vt_dir(os.path.abspath(home)) if home else REAL_VT_DIR
            if home:
                env["XDG_CONFIG_HOME"] = os.path.join(os.path.abspath(home), ".config")
            # an X11 window (XWayland under Wayland) can be captured by id
            # for screenshots (xdotool + ImageMagick import)
            env.setdefault("FLTK_BACKEND", "x11")
        # macOS: the app takes keyboard focus as it starts (see _give_back_focus)
        front = _front_app() if MACOS else None
        try:
            self.proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, cwd=cwd,
                                         start_new_session=True, env=env)
        except FileNotFoundError:
            raise VTError(f"VirtualT not found at {binary} (set VIRTUALT to its binary)") from None
        deadline = time.monotonic() + wait
        while True:
            try:
                self.connect()
                if front:
                    _give_back_focus(front)
                if self.model == "pc8201":
                    self._pc8201_restart()
                return self
            except OSError:
                if self.proc.poll() is not None:
                    raise VTError(f"VirtualT exited with code {self.proc.returncode}")
                if time.monotonic() > deadline:
                    self._kill()
                    raise VTError(f"VirtualT did not open port {self.port} within {wait}s")
                time.sleep(0.25)

    def _pc8201_restart(self) -> None:
        """make_sandbox gives the PC-8201 a RAM.bin that wakes VirtualT's REX
        emulation but boots into the option ROM bank; restart in the main ROM
        (port A1h = 0, PC = 0) to get a clean machine with REX still working."""
        for attempt in range(4):
            self.pump(2)
            self.cmd("halt")
            self.cmd("out 0xA1, 0")
            self.cmd("wr pc=0")
            self.cmd("run")
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if any("TELCOM" in r for r in self.screen_ram()):
                    return
                self.pump(0.25)
        raise VTError("PC-8201 never reached its menu after restarting")

    def _kill(self) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
                self.proc.wait(timeout=5)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(self.proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def connect(self) -> "VirtualT":
        self.sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        return self

    def close(self, terminate: bool = False) -> None:
        if self.sock and terminate:
            try:
                self.cmd("terminate")
            except (OSError, VTError):
                pass
        if self.sock:
            self.sock.close()
            self.sock = None
        if self.proc and terminate:
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._kill()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close(terminate=self.proc is not None)

    # ---- low-level I/O ----------------------------------------------------

    def _recv(self, timeout: float) -> bool:
        assert self.sock
        self.sock.settimeout(timeout)
        try:
            data = self.sock.recv(65536)
        except socket.timeout:
            return False
        if not data:
            raise VTError("VirtualT closed the connection")
        text = data.decode("latin-1")
        self.log.append("<< " + text)
        self._buf += text
        return True

    def _take_events(self) -> None:
        """Move complete event lines out of the buffer, wherever they are."""
        out, rest = [], self._buf
        while True:
            m = re.search(r"(event,[^\n]*)\n", rest)
            if not m:
                break
            start = m.start(1)
            self._on_event(m.group(1))
            rest = rest[:start] + rest[m.end():]
        self._buf = rest

    def _on_event(self, line: str) -> None:
        _, name, data = (line.split(",", 2) + ["", ""])[:3]
        name, data = name.strip(), data.lstrip()
        self.events.append((name, data))
        if name == "lcdwrite":
            m = _LCD_EVENT.match(data)
            if m:
                self.screen.apply(int(m.group(1)), int(m.group(2)), m.group(3))

    def _reply_done(self) -> str | None:
        """Return the terminator if the buffer holds a complete reply."""
        tail = self._buf.rstrip("\r\n")
        for term in ("Ok", *ERROR_REPLIES):
            if tail == term or tail.endswith("\n" + term):
                return term
        return None

    def cmd(self, command: str, timeout: float | None = None) -> list[str]:
        """Send one command; return its data lines. Raises VTError on an error reply."""
        assert self.sock, "not connected"
        self.log.append(">> " + command)
        self.sock.sendall(command.encode("latin-1"))
        deadline = time.monotonic() + (timeout or self.timeout)
        while True:
            self._take_events()
            term = self._reply_done()
            if term:
                body = self._buf.rstrip("\r\n")[: -len(term)]
                self._buf = ""
                lines = [l for l in body.split("\n") if l.strip()]
                if term != "Ok":
                    raise VTError(f"{command!r} -> {term}")
                return lines
            left = deadline - time.monotonic()
            if left <= 0:
                raise VTError(f"no reply to {command!r}; buffer={self._buf!r}")
            self._recv(left)

    def pump(self, seconds: float) -> None:
        """Collect async events (LCD writes, breakpoints) for a while."""
        deadline = time.monotonic() + seconds
        while (left := deadline - time.monotonic()) > 0:
            self._recv(min(left, 0.2))
            self._take_events()

    # ---- convenience wrappers ---------------------------------------------

    def status(self) -> str:
        return " ".join(self.cmd("status"))

    def read_mem(self, addr: int, count: int = 1) -> list[int]:
        self.cmd("radix 10")
        out = " ".join(self.cmd(f"rm {addr} {count}"))
        return [int(x) for x in out.split()]

    def write_mem(self, addr: int, data: bytes | list[int]) -> None:
        # Keep each message modest; VirtualT reads one socket message per command.
        data = list(data)
        for i in range(0, len(data), 32):
            chunk = " ".join(str(b) for b in data[i:i + 32])
            self.cmd(f"wm {addr + i} {chunk}")

    def load(self, path: str) -> None:
        # VirtualT reads a command in 128-byte pieces, so a longer one arrives
        # split ("Load Error", then "Syntax error" for the rest). A file with a
        # long path is loaded from a short copy under the temp folder instead;
        # its name stays the same, since VirtualT names the Model T file from it.
        if len(f"load {path}".encode()) < 127:
            self.cmd(f"load {path}", timeout=30)
            return
        import shutil
        import tempfile
        short = tempfile.mkdtemp(prefix="vt-", dir="/tmp" if os.path.isdir("/tmp") else None)
        try:
            copy = os.path.join(short, os.path.basename(path))
            shutil.copy2(path, copy)
            if len(f"load {copy}".encode()) >= 127:
                raise VTError(f"can't load {path}: its name is too long for VirtualT")
            self.cmd(f"load {copy}", timeout=30)
        finally:
            shutil.rmtree(short, ignore_errors=True)

    def type_text(self, text: str, chunk: int = 8, settle: float = 0.15,
                  timeout: float = 30.0) -> None:
        """Type text by filling the ROM's typeahead buffer; "\n" presses Enter,
        fkey(n) presses function key Fn, and UP/DOWN/LEFT/RIGHT the arrows.

        Use this instead of keys() on macOS: VirtualT's "key" command aborts
        the app there (it pumps FLTK/AppKit events from the socket thread).
        The CPU is halted while the buffer is written, and each chunk is sent
        only after the ROM has drained the previous one.
        """
        entries = [M100_ENTER if ch == "\n"
                   else (ord(ch) - FKEY_BASE, 0xFF) if FKEY_BASE <= ord(ch) < FKEY_BASE + 10
                   else (ord(ch) & 0xFF, 0) for ch in text]
        for i in range(0, len(entries), chunk):
            deadline = time.monotonic() + timeout
            while self.read_mem(self.machine.key_count)[0]:
                if time.monotonic() > deadline:
                    raise VTError("keyboard buffer never drained (program not reading keys?)")
                self.pump(0.05)
            self.pump(settle)
            part = entries[i:i + chunk]
            self.cmd("halt")
            try:
                self.write_mem(self.machine.key_count + 1, [b for e in part for b in e])
                self.write_mem(self.machine.key_count, [len(part)])
            finally:
                self.cmd("run")

    # ---- REX ----------------------------------------------------------------

    REX_KEY = (0xB8, 0xF2, 0x34, 0xB0, 0x31, 0xBF)

    def _optrom(self, on: bool) -> int:
        """Switch the 0000-7FFF bank to the option ROM (on) or the main ROM;
        returns the old port value for _restore_rom."""
        port = self.machine.rom_port
        opt = 1
        if port == 0xE8:  # write-only port; the ROM keeps a copy at FF45
            old = self.read_mem(0xFF45)[0]
        elif port == 0xD8:  # Tandy 200: reads back; option ROM is bank 2
            self.cmd("radix 10")
            old, opt = int(self.cmd("in 0xD8")[0].split()[0]), 2
        else:             # PC-8201: port A0h reads back port A1h
            self.cmd("radix 10")
            old = int(self.cmd("in 0xA0")[0].split()[0]) & 0x0F
        self.cmd(f"out 0x{port:02X}, {(old | 1 if opt == 1 else (old & ~3) | opt) if on else (old & ~3)}")
        return old

    def _restore_rom(self, old: int) -> None:
        self.cmd(f"out 0x{self.machine.rom_port:02X}, {old}")

    def _rex_reads(self, addrs) -> list[int]:
        self.cmd("radix 10")
        return [int(self.cmd(f"rm {a}")[0].split()[0]) for a in addrs]

    def rex_select(self, sector: int) -> None:
        """Make REX map `sector` as the option ROM, driving REX's state machine
        with socket memory reads (VirtualT routes them through its REX code).
        The CPU is halted throughout and left halted."""
        self.cmd("halt")
        shadow = self._optrom(True)
        try:
            # 0008h resets VirtualT's key matcher (see rexkey in src/z100.asm)
            self._rex_reads([0, 0, 0, 8, *self.REX_KEY, 1, sector, 0, 0, 0, 8])
        finally:
            self._restore_rom(shadow)

    def rex_peek(self, addr: int, count: int) -> bytes:
        """Read bytes of the currently selected REX sector (CPU left halted)."""
        self.cmd("halt")
        shadow = self._optrom(True)
        try:
            return bytes(self._rex_reads(range(addr, addr + count)))
        finally:
            self._restore_rom(shadow)

    def screen_ram(self) -> list[str]:
        """The screen rows as held in RAM (FE00 on the M100; works without lcd_mon)."""
        n = self.machine.rows
        raw = bytes(self.read_mem(self.machine.lcd_buf, n * LCD_COLS)).decode("latin-1")
        rows = [raw[i:i + LCD_COLS].rstrip() for i in range(0, len(raw), LCD_COLS)]
        if self.machine.top:
            top = self.read_mem(self.machine.top)[0]
            rows = [rows[(top + r) % n] for r in range(n)]
        return rows

    def snapshot_screen(self) -> list[str]:
        """Read FE00 and record any new rows in screen.history; returns the rows.

        A row is new unless it was on screen at the last snapshot. The text
        may have scrolled up since then, so the old rows are lined up with
        the new ones first. (Looking for the row in recent history instead
        lost a line repeated soon after, such as RESTORE's "Ok." after
        SAVE's.) The screen.fixed rows at the bottom don't scroll and are
        compared in place.
        """
        rows = self.screen_ram()
        prev = self.screen.lines()
        if len(prev) != len(rows):
            prev = [""] * len(rows)
        n = len(rows) - self.screen.fixed
        new = new_rows(prev[:n], rows[:n]) + [i for i in range(n, len(rows)) if rows[i] != prev[i]]
        for i in new:
            if rows[i]:
                self.screen.history.append(rows[i])
        self.screen.nrows = len(rows)
        self.screen.rows = [list(r.ljust(LCD_COLS)) for r in rows]
        return rows

    def keys(self, *items: str) -> None:
        """Type keys with VirtualT's "key" command. CRASHES VirtualT ON macOS; see type_text.

        Plain strings are quoted; names like 'enter' or 'f8' pass through.

        keys("RUN \\"ZM\\"", "enter") -> key "RUN \\"ZM\\"" enter
        """
        parts = []
        for it in items:
            if it.startswith("@"):  # explicit special key / combo: "@ctrl+c"
                parts.append(it[1:])
            elif is_key_token(it):
                parts.append(it)
            else:
                parts.append('"' + it.replace("\\", "\\\\").replace('"', '\\"') + '"')
        self.cmd("key " + " ".join(parts), timeout=60)

    def lcd_monitor(self, on: bool = True) -> None:
        self.cmd(f"lcd_mon {'on' if on else 'off'}")

    def wait_for(self, predicate, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.snapshot_screen()
            if predicate():
                # predicate reads the screen again: record what it saw (a
                # command's echo, say, before Enter scrolls it away)
                self.snapshot_screen()
                return True
            self.pump(0.25)
        ok = predicate()
        self.snapshot_screen()
        return ok


_SPECIAL_KEYS = set(
    "enter shift code graph grph esc ctrl tab f1 f2 f3 f4 f5 f6 f7 f8 paste label "
    "print pause left right up down space insert ins delete del bksp back backspace "
    "home end pgup pageup pgdn pagedown".split()
)


def is_key_token(token: str) -> bool:
    """True for a special key name or a combo like ctrl+c / graph+a / shift+f8."""
    parts = token.lower().split("+")
    if all(p in _SPECIAL_KEYS for p in parts):
        return True
    return (len(parts) > 1 and all(p in _SPECIAL_KEYS for p in parts[:-1])
            and len(parts[-1]) == 1)
