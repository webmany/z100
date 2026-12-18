# tools

The Python tools that build z100, package games for it, and serve them to
a Model 100, Tandy 102, Tandy 200 or NEC PC-8201A. All of them need Python
3.7 or later and nothing outside the standard library. The two windows also
need Tk. Run them from the top of the repository, as below. On Windows, use
`py` in place of `python3`. Each command-line tool prints its options with
`--help`.

| File | What it does |
|---|---|
| [`z100pkg_gui.py`](#z100pkg_guipy-the-packager-window) | Window: package a game for REX or a TPDD, with no `make` needed |
| [`z100pkg.py`](#z100pkgpy-story-to-rex-blocks) | Story → REX blocks (`NAME0.BX` …) |
| [`z100disk.py`](#z100diskpy-story-to-tpdd-story-disk) | Story → TPDD story disk image |
| [`z100co.py`](#z100copy-build-z100co) | Builds `Z100.CO` and `Z100.BA`, the TPDD version |
| [`asm85.py`](#asm85py-the-8085-assembler) | 8080/8085 assembler that builds `src/z100.asm` |
| [`menuconfig.py`](#menuconfigpy-build-options) | Text menu for the build options (`make menuconfig`) |
| [`tpddemu.py`](#tpddemupy-the-tpdd-emulator) | TPDD1/TPDD2 emulator, on a serial port, or for VirtualT a pseudo-terminal (Windows: com0com) |
| [`tpddemu_gui.py`](#tpddemu_guipy-the-emulator-window) | Window for the emulator: choose a folder and port, allow saving, watch transfers |
| [`rexflash.py`](#rexflashpy-rex-flash-images) | Lists, installs and removes images in a REX flash image file |
| [`zstory.py`](#zstorypy-test-stories) | Python library for writing small version 3 test stories |

## Packaging games

### z100pkg_gui.py: the packager window

```bash
python3 tools/z100pkg_gui.py
```

Choose an Infocom `.DAT` (or `.z3`) story, then whether it goes on REX or a
TPDD drive, the machine, the REX version (v4.8 and older, v4.9+, or REX#)
or how the story goes on the drive (a TPDD1 story disk, a TPDD2 story disk,
or a `.Z3` file for an emulator that can seek), whether to have the status
line, and the other build options (fast screen, direct LCD drawing, command
keys, transcript, debug checks). It starts from the options in `.config`
(`make menuconfig`) and builds what `make` would build with them. The
window checks the story first: its version (z100 runs version 3 only), how
many REX blocks it needs or whether it fits a TPDD1 disk, and about how
much free RAM it wants (for a TPDD, also how much SAVE and RESTORE need).
Then it writes the files: the REX blocks, or `Z100.CO`, `Z100.BA` and the
disk image or `.Z3` file (with `Z100SV.DO` beside a `.Z3`). When
`src/z100.asm` is in its usual place, the window assembles the matching
interpreter itself. Otherwise, under **Or use file**, choose an assembled
interpreter (`.bin` for REX, `Z100.CO` for a TPDD). The main README's "The
easy way: the packager window" has a screenshot and more.

### z100pkg.py: story to REX blocks

```bash
python3 tools/z100pkg.py ZORK1.DAT --interp build/z100-rex49.bin --name ZORK1 -o build/rex
```

This splits a story into up to five 32K REX blocks, `ZORK10.BX` to
`ZORK1n.BX`. Block 0 holds the interpreter and the start of the story,
and the other blocks hold the rest. `--interp` is an assembled
interpreter for your machine and REX version (`make` builds them in
`build/`). `--name` is up to 5 capitals or digits, the name REX Manager
shows (default: the story's file name). It's a Python port of v0.1's
`z100pkg.c` and writes the same bytes.

### z100disk.py: story to TPDD story disk

```bash
python3 tools/z100disk.py ZORK1.DAT --name ZORK1 --drive 1 -o ZORK1.pdd1   # TPDD1 story disk
python3 tools/z100disk.py ZORK1.DAT --name ZORK1 --drive 2 -o ZORK1.pdd2   # TPDD2 story disk
```

These are for `Z100.CO`, the TPDD version. A story disk image holds one
story in z100's own layout, read by sector, in the dl2 emulator's
`.pdd1`/`.pdd2` formats, followed by z100's SAVE and RESTORE code: the
`Z100SV.DO` files that `make co` built (`build/Z100SV.DO` and
`build/pc8201/Z100SV.DO`, those that exist; `--save FILE` picks others).
Remake the disk whenever you rebuild `Z100.CO`, or SAVE and RESTORE say
there's no code for it. A TPDD1 disk holds stories up to 97,024 bytes with
both machines' copies (99,584 with one), and a TPDD2 disk holds any
version 3 story. For an emulator that can seek (`tpddemu.py`, for one), no
tool is needed: copy the story to the drive as `NAME.Z3`, and `Z100SV.DO`.

## Building z100

### z100co.py: build Z100.CO

```bash
python3 tools/z100co.py src/z100.asm -o build/Z100.CO               # Model 100 / Tandy 102
python3 tools/z100co.py src/z100.asm -o build/pc8201/Z100.CO -D pc8201=1  # NEC PC-8201A
```

This assembles z100 with `tpdd=1` so that its code ends just below MAXRAM.
It writes `Z100.CO`, plus two files next to it: `Z100.BA`, a short BASIC
loader made for that build, and `Z100SV.DO`, the SAVE and RESTORE code,
which z100 reads from the drive only while one of them runs (it's assembled
twice, at two page addresses, to list the bytes z100 relocates when it
loads it; a build id stops z100 running one from another build). Pick
`Z100.BA` in the menu to start z100. The tool prints the size, the load
address and the `CLEAR … CALL` line, for starting it by hand. `make co`
runs it. `-D` takes the same build options as `asm85.py`, such as
`-D statusline=0`.

### asm85.py: the 8085 assembler

```bash
python3 tools/asm85.py src/z100.asm --bin build/z100.bin --lst build/z100.lst \
    --start 0 --end 0x7fff -D namdir=06400h
```

A small two-pass 8080/8085 assembler for the syntax of VirtualT's IDE
assembler, as far as `src/z100.asm` uses it: `equ`, `org`, `db`, `dw`,
`ds`, `if`/`else`/`endif`, `error`, the usual number forms (`0FFh`,
`0xFF`, `1010b`, `'c'`) and expressions. `-o` writes Intel hex, `--bin`
a binary image from `--start` to `--end`, and `--lst` a listing.
`-D NAME=VALUE` overrides an `equ`. That's how the Makefile picks the REX
directory (`namdir`: `04400h`, `06400h` or `06100h` for REX#), the machine
(`pc8201=1`, `t200=1`) and the features (`statusline`, `fastscreen`,
`fastlcd`, `cmdkeys`, `transcript`, `debug`). It reproduces v0.1's
`z100.hex` byte for byte. Normally `make` runs it.

### menuconfig.py: build options

```bash
make menuconfig      # or: python3 tools/menuconfig.py
make showconfig      # or: python3 tools/menuconfig.py --show
```

A text menu for the machine, REX or TPDD build, REX directory, status
line, features and debug checks. Up/down picks an option, space, Enter or
left/right changes it, S saves, Q quits and D restores the defaults. The
choices go into `.config` as make variables. Every `make` command reads
them, but a variable given on make's command line still wins. The packager
window starts from them too. Where Python has no curses (Windows), the
menu can't run and `menuconfig.py` prints the current choices instead.

## Serving games over a cable

### tpddemu.py: the TPDD emulator

```bash
python3 tools/tpddemu.py --files ~/stories --port /dev/cu.usbserial-XXXX --gap 1 -v   # a real machine
python3 tools/tpddemu.py --files ~/saves --port /dev/cu.usbserial-XXXX --gap 1 --write # and let it save
python3 tools/tpddemu.py --files ~/stories --link /tmp/z100tpdd                       # VirtualT
python3 tools/tpddemu.py --image ZORK1.pdd1 --link /tmp/z100tpdd                      # a story disk
py tools\tpddemu.py --files C:\stories --port COM20                                   # Windows: VirtualT on COM21
```

This acts as a Tandy Portable Disk Drive, serving the files in a folder
(`--files`) and/or a story disk image (`--image`; a `.pdd2` makes it a
TPDD2). The computer can be on a serial port (`--port`: 19200 baud, 8N1,
on a null-modem cable; on Linux, `/dev/ttyUSB0` for example), or VirtualT
on a pseudo-terminal: `--link` makes a fixed path for VirtualT's "Other
Host Port". It answers TS-DOS, REX Manager and `Z100.CO`: directory, open,
read, Seek, and TPDD1 FDC-mode and TPDD2 sector reads.

The drive lists the folder's files alphabetically, and TS-DOS shows only
the first 20, so a file further down can't be loaded from TS-DOS. Keep the
folder small, or keep the files to load (`Z100.CO`, `Z100.BA`) among the
first 20.

Without `--write` the folder is read only: the drive answers saves,
deletes and renames as a write-protected disk would. With `--write` the
computer can also save files into the folder (a new file, or one written
over), add to the end of a file, delete files and rename them, which is
what TS-DOS's Save, Kill and Name do. Files are saved under the name the
computer gives, in capitals (`NOTES.DO`). Names that aren't 6.2, or that
try to leave the folder, are refused. A story disk image (`--image`) is
always read only. `--gap MS` pauses after each byte sent. 1 ms is the default
on a pseudo-terminal or com0com, and you need it on a real port for REX
Manager and TS-DOS loads. `-v` prints each drive command.

It runs on macOS, Linux and Windows. Windows has no pseudo-terminals, so
there `--port` is always given: a COM port (`COM3`) for a real machine, or
for VirtualT one end of a [com0com](https://com0com.sourceforge.net/) pair
of linked virtual ports, with the other end as VirtualT's "Other Host
Port" (`--port COM20`, VirtualT on `COM21`). Windows can't sleep for as
little as 1 ms, so there the emulator times the gap on the clock instead,
which keeps a CPU core busy while it sends.

### tpddemu_gui.py: the emulator window

`tpddemu_gui.py` runs the TPDD emulator in `tpddemu.py` in a window.
Choose the folder to serve (and, if you like, a z100 story disk image,
`.pdd1` or `.pdd2`) and the port, then press Start:

```bash
python3 tools/tpddemu_gui.py
```

![The TPDD emulator window serving a folder for VirtualT with saving allowed: ZORK1.Z3 being read at 57% with a progress bar, speed and time left, and a history of a partial read, a deleted NOTES.DO, Z100.BA renamed to LOADER.BA, ADVENT.DO saved and then added to, and GAME.DO saved](../docs/tpddemu_gui.png)

**Port** lists the serial ports, USB-serial adapters first, for a real
Model 100 or PC-8201A on a null-modem cable (19200 baud, 8N1). The last
choice, "VirtualT (pseudo-terminal)", serves VirtualT instead. The window
makes the link named under it (`/tmp/z100tpdd` by default). Enter that path
in VirtualT's serial port setup as "Other Host Port". On Windows there is
no pseudo-terminal choice: the list has the COM ports, com0com's last;
pick one end of a com0com pair and the window names the other end to give
VirtualT as its "Other Host Port". **Gap** is the
pause after each byte sent, in milliseconds. 1 ms has worked for REX
Manager and TS-DOS loads on a real Model 100. **Let the computer save,
delete and rename files in the folder** is the window's `--write`: when it
isn't ticked, the folder is read only. It can't be changed while the
emulator runs.

While it runs, the window shows:

- **Files the computer sees**: the folder's files, in the order the drive
  lists them. Names that aren't 6.2 (such as `ZORK1.DAT`) are dimmed,
  because the drive doesn't serve them.
- **Now**: the file being read, with a progress bar, how much has been read,
  the speed and the time left. For a file being saved, how much has come
  in and the speed: the computer doesn't say how long the file will be,
  so the bar only moves to show bytes are arriving. If the computer pauses
  for 2 s or more, it says how long it has been waiting.
- **Transfers**, newest first: each file read ("done" or "partly read",
  with how much of it), saved, or added to, with its size, the bytes
  moved, the time and the speed, plus each delete and rename (with the
  new name). The file list updates as files are saved, deleted or
  renamed.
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
on macOS, Linux and Windows (`py tools\tpddemu_gui.py`).

## Testing

### rexflash.py: REX flash images

```bash
python3 tools/rexflash.py rex_flash.bin ls
python3 tools/rexflash.py rex_flash.bin install build/rex/ZORK1?.bx
python3 tools/rexflash.py rex_flash.bin rm ZORK10 ZORK11 ZORK12
```

This edits a REX flash image file, such as VirtualT's 1 MB
`rex_flash.bin`: 32 sectors of 32K, with REX's directory in sector 0.
`ls` lists the images and the free sectors. `install` puts each 32K block
in the first free sector and adds it to the directory, named after its
file (`ZORK10.bx` becomes `ZORK10`). `rm` removes blocks by those names,
one per block. On REX 4.x every change is copied to sector 1 too, REX's
directory backup, or REX Manager says "Directories are different"; REX#
has no backup. The tool finds the directory at 4400h (REX v4.8 and older,
VirtualT's REX image), 6400h (v4.9+) or 6100h (REX#) by itself;
`--namdir` overrides that. The test harness uses it to load games into
VirtualT.

Those three addresses are listed once, in `rexflash.py`'s `NAMDIR`; the
packager window and the harness import it, and the Makefile asks for the
one it builds with: `python3 tools/rexflash.py --namdir-for 49` prints
`06400h`.

### zstory.py: test stories

A Python library, with no command line, for building small version 3
Z-machine story files to test the interpreter. A story is written as
calls (`print_`, `add`, `call`, `je` with branches to labels, …),
routines can be placed at chosen addresses (to land in a given REX block),
and `build()` returns the story file's bytes:

```python
from zstory import Story, SP, L, G
s = Story()
s.print_("hello"); s.new_line()
s.add(5, 2, store=SP); s.print_num(SP)
s.quit()
open("t.z3", "wb").write(s.build())
```

The tests' stories in `tests/stories/` use it, and `make stories` builds
them. For example, `far_side.py` is the self-test that spans all five REX
blocks.
