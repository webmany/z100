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
"""A TPDD1 / TPDD2 emulator on a pseudo-terminal, for running Z100.CO in
VirtualT (whose built-in TPDD server can't seek and has no sector access),
or on a real serial port, for a real Model 100 or PC-8201A.

    tpddemu.py [--image ZORK1.pdd1 | --image ZORK1.pdd2] [--files DIR]
               [--link /tmp/z100tpdd | --port /dev/cu.usbserial-XXXX]

With --port the emulator serves the computer on the other end of a
null-modem cable at 19200 baud, 8N1, no flow control.

Windows has no pseudo-terminals, so there --port is always given: a COM
port with the computer on the cable, or for VirtualT one end of a com0com
null-modem pair (com0com.sourceforge.net), with VirtualT's serial port set
to the pair's other end ("tpddemu.py --port COM20" and VirtualT on COM21).

It prints the pty's path (and makes --link point at it). In VirtualT, set
the serial port to "Other Host Port" with that path, then start z100.
Start the emulator before VirtualT, or press OK in VirtualT's port setup
again afterwards: VirtualT opens the port when it starts and on OK.

With --write the computer may also save files to the folder, add to them,
delete them and rename them (TS-DOS Save, Kill and Name); without it the
drive answers as a write-protected disk.

What z100, TS-DOS and REX Manager use is emulated, after the TPDD1 Software
Manual and the dl2 emulator (github.com/bkw777/dl2):
  operation mode   "ZZ" cmd len data checksum; checksum = ~(sum of cmd..data)
    00h  Dir: find first (1), next (2), or reference a name (0), in --files
    01h  Open: 1 write a new file (over an old one), 2 append, 3 read
    02h  Close                     04h  Write: up to 128 bytes (--write)
    05h  Delete (--write)          0Dh  Rename to a 24-byte name (--write)
    03h  Read: up to 128 bytes     09h  Seek (NADSBox-style extension:
                                        whence 1 set / 2 cur / 3 end, then a
                                        4-byte offset, low byte first)
    07h  drive status
    23h  version: a TPDD2 answers 14h ..., a TPDD1 stays silent
    08h  TPDD1: switch to FDC mode (no reply); TPDD2: error 36h
    30h  TPDD2: load (track, sector) of --image into the sector cache
    32h  TPDD2: read up to FCh bytes of the cache
  FDC mode (TPDD1): ASCII command, CR
    "R P,L"  8-char result "EEPPLLLL"; a CR from the computer then gets
             the logical sector's bytes
    "M1"     back to operation mode
    "D"      condition
Disk images are dl2's .pdd1 / .pdd2 files (see tools/z100disk.py); the drive
type follows the image's extension (TPDD1 without an image).
"""

from __future__ import annotations

import argparse
import os
import struct
import sys
import threading
import time

WINDOWS = sys.platform == "win32"
if WINDOWS:
    import ctypes
    from ctypes import wintypes
else:
    import fcntl
    import select
    import termios
    import tty

SIZES = [64, 80, 128, 256, 512, 1024, 1280]
RECORD = 1293


class Transfer:
    """A file the computer opened, deleted or renamed: what, how far, when.

    kind is "read", "write" (a new file, or one written over), "append",
    "delete" or "rename" (then new_name is set); the last two are done as
    soon as they're made."""

    def __init__(self, name: str, size: int, kind: str = "read"):
        self.name = name
        self.kind = kind
        self.size = size    # for a write: the bytes in the file so far
        self.pos = 0        # the file position: the next byte read or written
        self.sent = 0       # file bytes sent or received, seeks and re-reads included
        self.new_name: str | None = None
        self.start = time.monotonic()
        self.last = self.start
        self.end: float | None = None  # set when the file is closed

    @property
    def done(self) -> bool:
        return self.end is not None


def checksum(body: bytes) -> int:
    return (~sum(body)) & 0xFF


def packet(cmd: int, data: bytes) -> bytes:
    body = bytes([cmd, len(data)]) + data
    return body + bytes([checksum(body)])


def tpdd_name(host: str) -> bytes | None:
    """"ZORK1.Z3" -> b"ZORK1 .Z3" padded to 24, or None if it isn't 6.2."""
    stem, dot, ext = host.upper().partition(".")
    if not stem or len(stem) > 6 or len(ext) > 2 or not dot:
        return None
    return (stem.ljust(6) + "." + ext.ljust(2)).ljust(24).encode("latin-1")


def host_name(tpdd: bytes) -> str | None:
    """b"ZORK1 .Z3" (padded) -> "ZORK1.Z3", or None if it isn't a 6.2 name."""
    name = tpdd.decode("latin-1").rstrip(" \0").replace(" ", "").upper()
    if tpdd_name(name) is None or any(c in name for c in "/\\:\0") or name.startswith("."):
        return None
    return name


class WinSerial:
    """A Windows COM port, raw at 19200 baud 8N1, no flow control, DTR and
    RTS on. read() returns what has come in, waiting at most 100 ms for the
    first byte (b"" if nothing came)."""

    def __init__(self, name: str):
        k32 = self.k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.restype = wintypes.HANDLE
        k32.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                    wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
        for f in ("GetCommState", "SetCommState", "SetCommTimeouts", "PurgeComm", "ReadFile",
                  "WriteFile", "CloseHandle", "GetCommModemStatus"):
            getattr(k32, f).argtypes = None  # ctypes' default conversions
        # COM10 and up need the \\.\ form; it works for all of them
        h = k32.CreateFileW("\\\\.\\" + name, 0xC0000000, 0, None, 3, 0, None)
        if h in (None, wintypes.HANDLE(-1).value):
            err = ctypes.get_last_error()
            raise OSError(err, f"can't open {name}: {ctypes.FormatError(err).strip()}")
        self.h = wintypes.HANDLE(h)

        class DCB(ctypes.Structure):
            _fields_ = [("DCBlength", wintypes.DWORD), ("BaudRate", wintypes.DWORD),
                        ("flags", wintypes.DWORD), ("wReserved", wintypes.WORD),
                        ("XonLim", wintypes.WORD), ("XoffLim", wintypes.WORD),
                        ("ByteSize", ctypes.c_ubyte), ("Parity", ctypes.c_ubyte),
                        ("StopBits", ctypes.c_ubyte), ("XonChar", ctypes.c_char),
                        ("XoffChar", ctypes.c_char), ("ErrorChar", ctypes.c_char),
                        ("EofChar", ctypes.c_char), ("EvtChar", ctypes.c_char),
                        ("wReserved1", wintypes.WORD)]

        dcb = DCB(DCBlength=ctypes.sizeof(DCB))
        k32.GetCommState(self.h, ctypes.byref(dcb))
        dcb.BaudRate, dcb.ByteSize, dcb.Parity, dcb.StopBits = 19200, 8, 0, 0
        dcb.flags = 0x1 | 0x10 | 0x1000  # fBinary, DTR on, RTS on; no flow control
        if not k32.SetCommState(self.h, ctypes.byref(dcb)):
            err = ctypes.get_last_error()
            self.close()
            raise OSError(err, f"can't set up {name}: {ctypes.FormatError(err).strip()}")
        # ReadIntervalTimeout and ReadTotalTimeoutMultiplier MAXDWORD with a
        # constant: return at once with what's there, else wait for a byte
        timeouts = (wintypes.DWORD * 5)(0xFFFFFFFF, 0xFFFFFFFF, 100, 0, 0)
        k32.SetCommTimeouts(self.h, ctypes.byref(timeouts))
        k32.PurgeComm(self.h, 0xF)
        self.last_lines = self._lines()

    def read(self, n: int) -> bytes:
        buf = ctypes.create_string_buffer(n)
        got = wintypes.DWORD()
        if not self.k32.ReadFile(self.h, buf, n, ctypes.byref(got), None):
            raise OSError(ctypes.get_last_error(), "ReadFile")
        # Windows runs one call at a time on a port opened like this, so a
        # front end's lines() from another thread would wait behind these
        # reads for ever: read the lines here, between reads, instead
        self.last_lines = self._lines()
        return buf.raw[:got.value]

    def write(self, b: bytes) -> None:
        done = wintypes.DWORD()
        if not self.k32.WriteFile(self.h, b, len(b), ctypes.byref(done), None):
            raise OSError(ctypes.get_last_error(), "WriteFile")

    def lines(self) -> dict[str, bool] | None:
        """The lines as last read (by the thread that reads the port)."""
        return self.last_lines

    def _lines(self) -> dict[str, bool] | None:
        v = wintypes.DWORD()
        if not self.k32.GetCommModemStatus(self.h, ctypes.byref(v)):
            return None
        return {"CTS": bool(v.value & 0x10), "DSR": bool(v.value & 0x20), "CD": bool(v.value & 0x80)}

    def close(self) -> None:
        if self.h:
            self.k32.CloseHandle(self.h)
            self.h = None


def com0com_pairs() -> dict[str, str]:
    """Windows: each com0com port's partner, {"COM20": "COM21", "COM21": "COM20"}."""
    if not WINDOWS:
        return {}
    import winreg
    dev = {}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM") as k:
            for i in range(winreg.QueryInfoKey(k)[1]):
                name, port, _ = winreg.EnumValue(k, i)
                dev[name] = port
    except OSError:
        return {}
    pairs = {}
    # pair n is \Device\com0com1n (CNCAn) and \Device\com0com2n (CNCBn)
    for name, port in dev.items():
        if name.startswith("\\Device\\com0com1"):
            other = dev.get("\\Device\\com0com2" + name[len("\\Device\\com0com1"):])
            if other:
                pairs[port], pairs[other] = other, port
    return pairs


def serial_ports() -> list[str]:
    """Windows: the COM ports, real ones first, then com0com's."""
    if not WINDOWS:
        return []
    import winreg
    ports = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM") as k:
            for i in range(winreg.QueryInfoKey(k)[1]):
                ports.append(winreg.EnumValue(k, i)[1])
    except OSError:
        pass
    pairs = com0com_pairs()
    return sorted(ports, key=lambda p: (p in pairs, len(p), p))


# operation-mode error codes (TPDD1 Software Manual)
ERR_NOT_FOUND, ERR_EXISTS, ERR_NO_NAME, ERR_PARAM = 0x10, 0x11, 0x30, 0x36
ERR_OPEN_MODE, ERR_EOF, ERR_PROTECTED, ERR_FULL = 0x37, 0x3F, 0x50, 0x61


class TPDD:
    def __init__(self, image: bytes | None = None, drive: int = 1, files: str | None = None,
                 port: str | None = None, gap_ms: float | None = None, writable: bool = False):
        self.drive = drive
        self.files = files
        # whether the computer may save, delete and rename files in the folder;
        # when False the drive answers as a write-protected disk
        self.writable = writable
        # seconds between bytes sent: the Model 100's receive queue holds 64
        # bytes and VirtualT hands each byte read from the pty straight to the
        # UART, so the emulator keeps to about a real drive's pace
        self.gap = 1 / 1000
        self.lsc: list[int] = []
        self.data: list[bytes] = []
        if image:
            n = len(image) // RECORD
            if drive == 1:
                self.lsc = [image[i * RECORD] for i in range(n)]
            else:
                self.lsc = [6] * n
            self.data = [image[i * RECORD + 13:(i + 1) * RECORD] for i in range(n)]
        self.fdc = False
        self.cache = None
        self.log: list[str] = []  # each line starts with seconds since start
        self._t0 = time.monotonic()
        self.reads = 0
        # for a front end such as tpddemu_gui.py: bytes over the cable, and
        # one Transfer per file opened, newest last (read from its thread)
        self.received = 0
        self.sent = 0
        self.transfers: list[Transfer] = []
        self._buf = b""
        self._line = b""
        self._pending = None  # FDC read data waiting for the CR
        self._list: list[str] = []
        self._again = False
        self._ref: str | None = None   # the file the last Dir found, in the folder
        self._want: str | None = None  # the name the last reference asked for
        self._fh = None
        self._mode = 0                 # what self._fh was opened for: 1/2 write, 3 read
        self.serial: WinSerial | None = None
        if WINDOWS:
            if not port:
                raise OSError("Windows has no pseudo-terminals: give a COM port "
                              "(for VirtualT, one end of a com0com pair)")
            self.serial = WinSerial(port)
            self.master = self.slave = None
            self.path = port
            # com0com passes bytes on as fast as they're written, like a
            # pty, so it keeps the pty's gap; a real port's UART paces itself
            self.gap = self.gap if port in com0com_pairs() else 0
        elif port:
            # a real serial port: the UART sends at 19200 baud by itself
            self.gap = 0
            self.master = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
            self.slave = None
            tty.setraw(self.master)
            a = termios.tcgetattr(self.master)
            a[2] = (a[2] & ~(termios.CSIZE | termios.PARENB | termios.CSTOPB | termios.CRTSCTS)
                    | termios.CS8 | termios.CREAD | termios.CLOCAL)
            a[0] &= ~(termios.IXON | termios.IXOFF | termios.IXANY)
            a[4] = a[5] = termios.B19200
            termios.tcsetattr(self.master, termios.TCSANOW, a)
            os.set_blocking(self.master, True)
            termios.tcflush(self.master, termios.TCIOFLUSH)
            self.path = port
        else:
            self.master, self.slave = os.openpty()
            tty.setraw(self.slave)  # VirtualT doesn't clear CR/LF translation itself
            self.path = os.ttyname(self.slave)
        if gap_ms is not None:
            self.gap = gap_ms / 1000
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> "TPDD":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop = True
        self._thread.join(5)
        if self._fh:
            self._fh.close()
        if self.serial:
            self.serial.close()
            return
        os.close(self.master)
        if self.slave is not None:
            os.close(self.slave)

    def lines(self) -> dict[str, bool] | None:
        """The modem-control lines driven by the far computer (through a
        null-modem cable, its DTR/RTS), or None on a pty."""
        if self.serial:
            return self.serial.lines()
        if self.slave is not None:
            return None
        try:
            v = struct.unpack("i", fcntl.ioctl(self.master, termios.TIOCMGET, b"\0" * 4))[0]
        except OSError:
            return None
        return {n: bool(v & getattr(termios, "TIOCM_" + n)) for n in ("CTS", "DSR", "CD")}

    def _note(self, text: str) -> None:
        self.log.append(f"{time.monotonic() - self._t0:8.3f} {text}")

    def _write(self, b: bytes) -> None:
        if self.serial:
            self.serial.write(b)
        else:
            os.write(self.master, b)

    def _read(self) -> bytes | None:
        """What has come in, waiting up to 0.1 s; None if nothing came, b""
        if the other end hung up."""
        if self.serial:
            return self.serial.read(4096) or None
        if not select.select([self.master], [], [], 0.1)[0]:
            return None
        return os.read(self.master, 4096)

    def _send(self, b: bytes) -> None:
        self.sent += len(b)
        if not self.gap:
            self._write(b)
            return
        for i in range(len(b)):
            if self._stop:  # stop() closes the port once this thread ends
                return
            self._write(b[i:i + 1])
            self._pause()

    def _pause(self) -> None:
        """Wait self.gap seconds after a byte."""
        if not WINDOWS:
            time.sleep(self.gap)
            return
        # Windows' time.sleep can't wait less than about 1.2 ms and often
        # waits longer, which made each byte take 1.5-1.9 ms instead of about
        # 1: wait on the clock instead, giving the CPU up between looks
        end = time.perf_counter() + self.gap
        while time.perf_counter() < end:
            time.sleep(0)

    def _run(self) -> None:
        while not self._stop:
            try:
                got = self._read()
            except OSError:
                return
            if got is None:
                continue
            if not got:
                # readable but empty: the other end hung up (a real port
                # whose computer was switched off); don't spin on it
                time.sleep(0.1)
                continue
            self.received += len(got)
            try:
                for c in got:
                    if self._stop:
                        return
                    self._byte(c)
            except OSError:
                return

    def _byte(self, c: int) -> None:
        if self.fdc:
            if self._pending is not None:
                data, self._pending = self._pending, None
                if c == 0x0D:
                    self._send(data)
                    self._note("sent")
                    self.reads += 1
                return
            if c == 0x0D:
                line, self._line = self._line.decode("latin-1").strip(), b""
                self._fdc(line)
            else:
                self._line += bytes([c])
            return
        self._buf += bytes([c])
        b = self._buf
        k = b.find(b"ZZ")
        if k < 0:
            keep = b[-1:] if b[-1:] == b"Z" else b""
            if len(b) > len(keep):
                self._note(f"ignored {b[:len(b) - len(keep)].hex()}")
            self._buf = keep
            return
        if k:
            self._note(f"ignored {b[:k].hex()}")
        b = self._buf = b[k:]
        if len(b) < 4 or len(b) < 5 + b[3]:
            return
        cmd, n = b[2], b[3]
        data, cs = b[4:4 + n], b[4 + n]
        self._buf = b[5 + n:]
        if checksum(b[2:4 + n]) != cs:
            self._note(f"bad checksum {b[:5 + n].hex()}")
            return
        self._op(cmd, data)

    def _close(self) -> None:
        if self._fh:
            self._fh.close()
            self._fh = None
            self._mode = 0
            self.transfers[-1].end = time.monotonic()

    def _find(self, name: str | None) -> str | None:
        """The folder's file with this 6.2 name, matched without case."""
        if not name:
            return None
        return next((f for f in sorted(os.listdir(self.files))
                     if tpdd_name(f) and f.upper() == name
                     and os.path.isfile(os.path.join(self.files, f))), None)

    def _open(self, mode: int) -> None:
        """Open the referenced file: 1 write a new file, 2 append, 3 read."""
        if mode not in (1, 2, 3):
            self._ret(ERR_PARAM)
            return
        if mode == 3 and self._ref is None:
            self._ret(ERR_NOT_FOUND)
            return
        if mode in (1, 2) and not self.writable:
            self._ret(ERR_PROTECTED)
            return
        if mode == 2 and self._ref is None:
            self._ret(ERR_NOT_FOUND)
            return
        if mode == 1 and self._ref is None and self._want is None:
            self._ret(ERR_NO_NAME)
            return
        self._close()
        # a new file keeps the name as the computer gave it; an existing one
        # keeps the folder's spelling
        name = self._ref or self._want
        path = os.path.join(self.files, name)
        try:
            self._fh = open(path, {1: "wb", 2: "ab", 3: "rb"}[mode])
        except OSError as e:
            self._note(f"open failed: {e}")
            self._ret(ERR_PROTECTED if mode != 3 else ERR_NOT_FOUND)
            return
        self._mode = mode
        self._ref = name
        size = os.path.getsize(path)
        t = Transfer(name, size, {1: "write", 2: "append", 3: "read"}[mode])
        if mode == 2:
            t.pos = size
        self.transfers.append(t)
        self._ret(0x00)

    def _delete(self) -> None:
        if self._ref is None:
            self._ret(ERR_NOT_FOUND)
            return
        if not self.writable:
            self._ret(ERR_PROTECTED)
            return
        self._close()
        path = os.path.join(self.files, self._ref)
        size = os.path.getsize(path)
        try:
            os.remove(path)
        except OSError as e:
            self._note(f"delete failed: {e}")
            self._ret(ERR_PROTECTED)
            return
        t = Transfer(self._ref, size, "delete")
        t.end = t.start
        self.transfers.append(t)
        self._ref = None
        self._ret(0x00)

    def _rename(self, new: str | None) -> None:
        if self._ref is None:
            self._ret(ERR_NOT_FOUND)
            return
        if not self.writable:
            self._ret(ERR_PROTECTED)
            return
        if new is None:
            self._ret(ERR_NO_NAME)
            return
        other = self._find(new)
        if other is not None and other != self._ref:
            self._ret(ERR_EXISTS)
            return
        self._close()
        old = self._ref
        try:
            os.rename(os.path.join(self.files, old), os.path.join(self.files, new))
        except OSError as e:
            self._note(f"rename failed: {e}")
            self._ret(ERR_PROTECTED)
            return
        t = Transfer(old, os.path.getsize(os.path.join(self.files, new)), "rename")
        t.new_name = new
        t.end = t.start
        self.transfers.append(t)
        self._ref = new
        self._ret(0x00)

    def _ret(self, code: int) -> None:
        self._send(packet(0x12, bytes([code])))

    def _entry(self, host: str | None) -> None:
        if host is None:
            # no such file: a blank name, as a real drive answers
            self._send(packet(0x11, bytes(27) + b"\x9d"))
            return
        size = min(os.path.getsize(os.path.join(self.files, host)), 0xFFFF)
        self._send(packet(0x11, tpdd_name(host) + b"F" + size.to_bytes(2, "big") + b"\x9d"))

    def _op(self, cmd: int, data: bytes) -> None:
        self._note(f"op {cmd:02x} {data.hex()}")
        if cmd == 0x00 and self.files is not None and len(data) == 26:
            form = data[25]
            if form == 1:
                self._list = sorted(f for f in os.listdir(self.files)
                                    if tpdd_name(f) and os.path.isfile(os.path.join(self.files, f)))
                # TS-DOS 4.00 lists a TPDD1's directory as find first, then
                # find next, and shows entries from the find-next replies
                # only: the first find next answers the first entry again
                self._again = self.drive == 1 and bool(self._list)
                self._ref = self._list[0] if self._list else None
                self._entry(self._ref)
            elif form == 2:
                if self._again:
                    self._again = False
                elif self._list:
                    self._list.pop(0)
                self._ref = self._list[0] if self._list else None
                self._entry(self._ref)
            elif form == 0:
                self._want = host_name(data[:24])
                self._ref = self._find(self._want)
                self._entry(self._ref)
            else:
                self._ret(0x36)
        elif cmd == 0x01 and self.files is not None and len(data) == 1:
            self._open(data[0])
        elif cmd == 0x04 and self.files is not None:
            if not self._fh or self._mode == 3:
                self._ret(ERR_OPEN_MODE)
            else:
                try:
                    self._fh.write(data)
                    self._fh.flush()
                except OSError as e:
                    self._note(f"write failed: {e}")
                    self._ret(ERR_FULL)
                    return
                t = self.transfers[-1]
                t.pos = t.size = self._fh.tell()
                t.sent += len(data)
                t.last = time.monotonic()
                self._ret(0x00)
        elif cmd == 0x05 and self.files is not None:
            self._delete()
        elif cmd == 0x0D and self.files is not None and len(data) >= 24:
            self._rename(host_name(data[:24]))
        elif cmd == 0x02:
            self._close()
            self._ret(0x00)
        elif cmd == 0x03 and self._fh and self._mode == 3:
            chunk = self._fh.read(128)
            t = self.transfers[-1]
            t.pos, t.last = self._fh.tell(), time.monotonic()
            if chunk:
                self.reads += 1
                t.sent += len(chunk)
                self._send(packet(0x10, chunk))
            else:
                self._ret(0x3F)
        elif cmd == 0x09 and self._fh and len(data) == 5 and 1 <= data[0] <= 3:
            self._fh.seek(int.from_bytes(data[1:5], "little", signed=True), data[0] - 1)
            self.transfers[-1].pos = self._fh.tell()
            self._ret(0x00)
        elif cmd == 0x23:
            if self.drive == 2:
                self._send(packet(0x14, bytes.fromhex("4110010050050002002800E1000000")))
        elif cmd == 0x08:
            if self.drive == 1:
                self.fdc = True
            else:
                self._ret(0x36)
        elif cmd == 0x07:
            self._ret(0x00)
        elif cmd == 0x30 and self.drive == 2 and len(data) == 5:
            track, sector = data[1] << 8 | data[2], data[4]
            r = track * 2 + sector
            if data[0] != 0 or sector > 1 or r >= len(self.data):
                self._send(packet(0x38, b"\x36"))
            else:
                self.cache = r
                self._send(packet(0x38, b"\x00"))
        elif cmd == 0x32 and self.drive == 2 and len(data) == 4:
            off, n = data[1] << 8 | data[2], data[3]
            if self.cache is None or off + n > 1280 or n > 0xFC:
                self._ret(0x36)
            else:
                self.reads += 1
                self._send(packet(0x39, data[:3] + self.data[self.cache][off:off + n]))
        else:
            self._ret(0x36)

    def _fdc(self, line: str) -> None:
        self._note(f"fdc {line!r}")
        if not line:
            self._send(b"C1000000")
            return
        letter, rest = line[0].upper(), line[1:].strip()
        try:
            nums = [int(x) for x in rest.split(",") if x.strip()] if rest else []
        except ValueError:
            self._send(b"21000000")
            return
        if letter == "M":
            if nums[:1] == [1]:
                self.fdc = False
            return
        if letter == "D":
            self._send(b"00000000")
            return
        if letter == "R":
            p = nums[0] if nums else 0
            l = nums[1] if len(nums) > 1 else 1
            if p >= len(self.data):
                self._send(b"13000000")
                return
            size = SIZES[self.lsc[p]]
            if not 1 <= l <= 1280 // size:
                self._send(f"11{p:02X}{size:04X}".encode())
                return
            self._send(f"00{p:02X}{size:04X}".encode())
            self._pending = self.data[p][(l - 1) * size:l * size]
            return
        self._send(b"C1000000")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", help="story disk image from z100disk.py (.pdd1 or .pdd2)")
    ap.add_argument("--files", help="folder of files to serve (e.g. ZORK1.Z3)")
    ap.add_argument("--link", help="make this path a symlink to the pty, for VirtualT's setting")
    ap.add_argument("--port", help="serve a real serial port (e.g. /dev/cu.usbserial-XXXX on macOS, "
                    "/dev/ttyUSB0 on Linux, COM3 on Windows) instead of a pty; on Windows also one "
                    "end of a com0com pair, for VirtualT")
    ap.add_argument("--gap", type=float, metavar="MS",
                    help="pause after each byte sent (default 1 ms on a pty or com0com, none on a real port)")
    ap.add_argument("--write", action="store_true",
                    help="let the computer save, delete and rename files in --files")
    ap.add_argument("-v", "--verbose", action="store_true", help="print each command")
    args = ap.parse_args()
    if not args.image and not args.files:
        ap.error("give --image, --files or both")
    image = open(args.image, "rb").read() if args.image else None
    drive = 2 if args.image and args.image.lower().endswith(".pdd2") else 1
    if args.port and args.link:
        ap.error("give --link or --port, not both")
    if WINDOWS and not args.port:
        pairs = com0com_pairs()
        ap.error("on Windows give --port: a COM port, or for VirtualT one end of a com0com pair"
                 + (" (" + ", ".join(f"{a} with VirtualT on {b}" for a, b in sorted(pairs.items())) + ")"
                    if pairs else ""))
    try:
        drive_ = TPDD(image, drive, args.files, args.port, args.gap, args.write).start()
    except OSError as e:
        print(f"tpddemu: {e.strerror or e}", file=sys.stderr)
        return 1
    print(f"TPDD{drive} emulator on {drive_.path}")
    if args.link:
        if os.path.islink(args.link):
            os.unlink(args.link)
        os.symlink(drive_.path, args.link)
        print(f"{args.link} -> {drive_.path}")
    other = com0com_pairs().get(args.port or "")
    if other:
        print(f"In VirtualT: serial port {other} (the other end of the com0com pair). "
              "Ctrl-C stops.", flush=True)
    elif args.port:
        print("Serving the computer on the cable at 19200 baud. Ctrl-C stops.", flush=True)
    else:
        print("In VirtualT: serial port \"Other Host Port\" = that path. Ctrl-C stops.", flush=True)
    seen = 0
    try:
        while True:
            time.sleep(0.5)
            if args.verbose:
                for line in drive_.log[seen:]:
                    print(line, flush=True)
                seen = len(drive_.log)
    except KeyboardInterrupt:
        pass
    finally:
        drive_.stop()
        if args.link and os.path.islink(args.link):
            os.unlink(args.link)
    return 0


if __name__ == "__main__":
    sys.exit(main())
