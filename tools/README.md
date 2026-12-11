# tools

## tpddemu_gui.py: the TPDD emulator window

`tpddemu_gui.py` runs the TPDD emulator in `tpddemu.py` in a window.
Choose the folder to serve (and, if you like, a z100 story disk image,
`.pdd1` or `.pdd2`) and the port, then press Start:

```bash
python3 tools/tpddemu_gui.py
```

![The TPDD emulator window serving a folder on a pseudo-terminal for VirtualT: the files the computer sees, ZORK10.bx being read at 86% with a progress bar, speed and time left, and the bytes in and out](../docs/tpddemu_gui.png)

**Port** lists the serial ports, USB-serial adapters first, for a real
Model 100 or PC-8201A on a null-modem cable (19200 baud, 8N1). The last
choice, "VirtualT (pseudo-terminal)", serves VirtualT instead. The window
makes the link named under it (`/tmp/z100tpdd` by default). Enter that path
in VirtualT's serial port setup as "Other Host Port". **Gap** is the
pause after each byte sent, in milliseconds. 1 ms has worked for REX
Manager and TS-DOS loads on a real Model 100.

While it runs, the window shows:

- **Files the computer sees**: the folder's files, in the order the drive
  lists them. Names that aren't 6.2 (such as `ZORK1.DAT`) are dimmed,
  because the drive doesn't serve them.
- **Now**: the file being read, with a progress bar, how much has been read,
  the speed and the time left. If the computer pauses for 2 s or more, it
  says how long it has been waiting.
- **Transfers**: each file once it's closed, with its size, how much of it
  was read, the time, the speed, and "done" or "partly read".
- **From the computer**: on a serial port, the CTS, DSR and CD lines (the
  far computer's RTS and DTR through the null-modem cable) and the bytes
  in and out. If REX Manager or TS-DOS says the drive doesn't answer and
  "In" stays at 0, nothing is reaching the PC: check the cable. Some
  machines raise their lines only while they use the port.
- **Show the command log**: every drive command, as `tpddemu.py -v`
  prints it.

The window remembers its settings in `~/.tpddemu_gui.json`. It needs
Python 3.7+ with Tk (python.org installers include it; Homebrew:
`brew install python-tk`; Linux: `python3-tk`). Like `tpddemu.py`, it runs
on macOS and Linux, not Windows.

The emulator serves files for reading only, which is all z100, REX
Manager and TS-DOS loads need. Saving from the computer to the drive
isn't supported.
