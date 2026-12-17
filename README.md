# z100 — Z-machine interpreter for the TRS-80 Model 100, Tandy 200 and NEC PC-8201A

Plays version 3 Z-code games (Zork and friends) on a Model 100, Tandy 102,
Tandy 200 or NEC PC-8201A, with the game stored in a REX flash cartridge,
or on a Model 100, Tandy 102 or PC-8201A with the game on a TPDD disk drive (see
[TPDD version](#tpdd-version-no-rex)). Built on **z100 v0.1** by Clinton
Reddekop (2015, GPL v3); the original is kept unmodified in
`reference/z100v0.1-portable/`.

To turn a game's `.DAT` file into REX blocks, or into `Z100.CO` and a
TPDD story disk, run the packager window, `python3 tools/z100pkg_gui.py`. See [Putting a game into
REX](#putting-a-game-dat-file-into-rex).

## How it works

`tools/z100pkg.py` splits a story into up to five 32K REX blocks
(`NAME0.BX` … `NAME4.BX`). Block 0 holds the interpreter (8.5K of 8085 code)
plus the start of the story; the other blocks hold the rest, each with a copy
of the interrupt stubs. You load the blocks into REX and start block 0 from
REX Manager's ROM group. At startup z100 copies the game's dynamic memory
into RAM and finds its other blocks by scanning the REX directory; story pages
are then read straight out of flash.

On a real 32K Model 100 with REX v4.9, both builds have run Zork I,
with `tools/tpddemu.py` on a Mac serving files over a USB-serial cable:
the REX build from blocks loaded by REX Manager, and `Z100.CO` (loaded
with TS-DOS and started from `Z100.BA`) reading the story as a `.Z3`
file. The status line, command history and screen were as in VirtualT.
On a real PC-8201A with REX# 2.1, the REX build (`REX=sharp`) has run
Zork I from blocks loaded by REX# Manager; the Model 100, Tandy 200 and
PC-8201A REX# builds pass the self-test in VirtualT's REX# emulation. The Tandy 200 and a real TPDD
drive have been tested only in VirtualT or against the emulator.

## Putting a game (.DAT file) into REX

Infocom's PC releases store each game as a `.DAT` file (`ZORK1.DAT`,
`HITCHHIK.DAT`, …). It's the Z-code story file itself, the same thing other
interpreters call `.z3` or `.zip`, so no conversion is needed.

### The easy way: the packager window

![The z100 story packager window after packaging ZORK1.DAT for a Model 100 as 512-byte files: the story's version, release, serial and size, 166 pieces, about 28K of free RAM needed, and Z100.CO and ZORK00.DO to ZORKA5.DO written, with the LOADM and CALL line that starts z100](docs/z100pkg_gui.png)

`tools/z100pkg_gui.py` does the checking and packaging (steps 1 and 2 under
"From the command line") in one window, with no
`make` and no command-line options to remember:

```bash
python3 tools/z100pkg_gui.py
```

(On Windows: `py tools\z100pkg_gui.py`, or double-click the file if `.py`
files open with Python.)

1. **Story file → Choose…** and pick the `.DAT` (or `.z3`). The window shows
   its version, release and serial number, how many REX blocks it needs and
   about how much free RAM it will want. A file z100 can't run (version 4 or
   later, or too big) is explained in red, and Package stays off.
2. **Game name** is filled in from the file name: up to 5 capitals or
   digits. Change it if you like; it's what you'll see in REX Manager.
   **Story goes on**: REX, or a TPDD disk drive (see [TPDD
   version](#tpdd-version-no-rex); the rest of this list is about REX).
3. **Interpreter**: pick the machine (Model 100 / Tandy 102, Tandy 200 or
   NEC PC-8201A), your REX version (v4.8 and older, which includes VirtualT,
   v4.9+, or REX#), and whether you want the status line. **Features** turns
   the optional parts on or off: fast screen, direct LCD drawing (Model 100 /
   102 only, with the fast screen; greyed out otherwise), command keys, the
   transcript and the debug checks. The window starts from the choices `make
   menuconfig` saved in `.config`, if any. It assembles the matching
   interpreter from `src/z100.asm` itself. If you copied the
   tool somewhere without the source, use **Or use file** to choose an
   interpreter `.bin` built elsewhere.
4. **Output folder**: where the `.bx` files go (default `build/rex`).
5. **Package**. It writes `NAME0.bx`, `NAME1.bx`, … and says what to do
   next. If blocks with the same name are already in the folder, it asks
   before replacing them and removes leftover extra blocks.

For a TPDD, the machine is the Model 100 / Tandy 102 or the PC-8201A, and
**TPDD** picks a TPDD1 story disk, a TPDD2 story disk, a plain `.Z3` file
for a TPDD emulator that can seek, or 512-byte files for a drive that only
serves files (such as the Backpack Drive). **Package** writes `Z100.CO`
and `NAME.pdd1`, `NAME.pdd2`, `NAME.Z3` or `NAME00.DO`, `NAME01.DO`, …,
and shows the BASIC line that starts z100. **Or
use file** takes a ready-made `Z100.CO` here.

Then load the blocks into REX: see [Loading and starting the
game](#loading-and-starting-the-game).

The window needs Python 3.7+ with Tk. The python.org installers for Windows
and macOS include it. On Linux, install `python3-tk`. With Homebrew, install
`python-tk@3.x` for your Python version. Apple's own `/usr/bin/python3`
comes with an old Tk 8.5 that aborts on recent macOS, so use another Python
there.

### From the command line

**1. Check the file.** z100 runs version 3 games only (Zork I–III,
Hitchhiker's, Planetfall, Enchanter, Deadline and most of Infocom's other
early titles). The first byte of the file is the version:

```bash
python3 -c "import sys; d=open(sys.argv[1],'rb').read(); print('version', d[0], ' release', d[2]*256+d[3], ' dynamic memory', d[14]*256+d[15], 'bytes')" ZORK1.DAT
```

It must say `version 3`. Versions 4 and up (A Mind Forever Voyaging, Trinity,
Beyond Zork, …) won't package. The game's dynamic memory can be at most
20480 bytes; the packager says so if a game is over either limit.

**2. Package it.** Pick a name of up to 5 letters or digits, in capitals
(REX finds the blocks by name, and z100 matches the case exactly):

```bash
make GAME=~/Downloads/ZORK1.DAT NAME=ZORK1 game
```

This writes `build/rex/ZORK10.bx`, `ZORK11.bx`, … One block holds about 20K
of story, and each further block about 31.5K. Zork I (85K) needs 3 blocks and
Hitchhiker's (111K) 4; the limit is 5. Add `MODEL=8201` for the PC-8201A,
`MODEL=200` for the Tandy 200,
`REX=49` for REX v4.9 and later (the directory moved from 4400h to 6400h),
`REX=sharp` for REX# (directory at 6100h),
or `STATUS=0` for no status line. Without `make`, the same thing is

```bash
python3 tools/z100pkg.py ZORK1.DAT --interp build/z100-rex48.bin --name ZORK1 -o build/rex
```

Repackaging overwrites the files, but delete any old `ZORK1*.bx` first if
the new interpreter or story needs fewer blocks. Stale extra blocks would
otherwise be left behind. (The packager window does this for you.)

### Loading and starting the game

**3. Load the blocks into REX.** In REX Manager's ROM Group page, load every
`NAME?.bx` file of the game into its own REX block. Each block takes one
32K sector, and z100 looks for them anywhere in sectors 6–31. Several games
can be installed at once as long as their names differ.

**4. Start it.** In the same ROM Group page, select `ZORK10` (the block
ending in 0) and press Enter to install it. Once it's installed,
`CALL 63012` from BASIC starts the game again (`EXEC 62394` on the PC-8201A).

**Free RAM.** z100 copies the game's dynamic memory into RAM and needs about
3.4K more for its stack, screen copy, command history and transcript buffer.
So Zork I needs about 15K free and Hitchhiker's about 13K. If there isn't enough, z100 returns to the menu
without a message; delete some files and try again. Saved games are
machine-language (`.CO` type) files in RAM and need room too.

**In VirtualT**, you can install blocks straight into a copy of its flash
image instead of using REX Manager:

```bash
cp ~/Documents/"VT Emulation"/M100/rex_flash.bin /tmp/rex_flash.bin   # work on a copy
python3 tools/rexflash.py /tmp/rex_flash.bin install build/rex/ZORK1?.bx
python3 tools/rexflash.py /tmp/rex_flash.bin ls
```

Copy it back with VirtualT closed, after keeping a backup of the original.

## Tandy 102

The 102 runs the same build; there's no separate option. Its ROM differs from
the Model 100's in only 355 bytes (mostly the menu and date code), and every
ROM routine and RAM address z100 uses is identical on both. Start it the
same way, from REX Manager or with `CALL 63012`.

VirtualT 1.7.1 can emulate a 102 (`run_test.py --model m102`), but its REX
emulation doesn't work there: on the 102 the option ROM reads as FFh. So the REX tests run on the Model 100 only; the BASIC smoke test runs on
both.

## NEC PC-8201A

`MODEL=8201` builds for the PC-8201A (REX# supports it). Its ROM is a sibling
of the Model 100's, so z100 is the same program with different addresses:
ROM routines (`LCD` 4CFAh, `CHGET` 174Dh, …), RAM variables (cursor F3E5h,
file directory F886h, BASIC pointers FAE3h–FAE9h, …) and bank switching
through port A1h, which port A0h reads back, instead of port E8h with its
RAM copy at FF45h. All the addresses are in the `if pc8201` block at the
top of `src/z100.asm`.

```bash
make MODEL=8201 GAME=zork1.z3 NAME=ZORK1 game   # uses build/z100-pc8201-rex48.bin
```

Start a game from BASIC with `EXEC 62394`, the PC-8201's equivalent of
`CALL 63012`. It always switches in RAM bank 0, so run z100 from bank 0.

The emulated PC-8201 passes the self-test (all 5 REX blocks), the Zork I and
Hitchhiker's openings, and save/restore. It hasn't been tried on a real
PC-8201A, and REX Manager for the NEC isn't emulated, so tests start the game
directly. `make MODEL=8201 test` runs the PC-8201 tests.

## Tandy 200

`MODEL=200` builds for the Tandy 200. Its ROM is another sibling of the
Model 100's, so again z100 is the same program with different addresses:
ROM routines (`LCD` 5A05h, `CHGET` 12F7h, `MAKHOL` 82A8h in the 8K ROM at
8000h, …), RAM variables (cursor EF06h, file directory F2AAh, BASIC
pointers F663h–F669h, …) and bank switching through port D8h, which reads
back: bits 0–1 pick the ROM bank (2 = option ROM) and z100 keeps the other
bits, which pick the RAM bank. The addresses are in the `if t200` blocks at
the top of `src/z100.asm`.

```bash
make MODEL=200 GAME=zork1.z3 NAME=ZORK1 game   # uses build/z100-t200-rex48.bin
```

The screen is 16 rows: text scrolls in rows 1–15, the status line is row
16, and `[more]` comes after 14 lines. The Tandy 200 scrolls its LCD in
hardware, so its copy of the screen text (FA30h) is a ring of rows that
starts at the row in FEAEh; z100 reads it that way. z100 runs in whichever
RAM bank is active, and that bank needs the free RAM given above.

The emulated Tandy 200 passes the self-test, plays the Zork I and
Hitchhiker's openings (with `[more]`), and save/restore, F1, ↑, SCRIPT and
QUIT work. It hasn't been tried on a real Tandy 200, and two things are
unknown there:

- **Starting it.** On the Model 100, REX puts `CALL 63012` in RAM to start
  the option ROM. On the Tandy 200, start it however your REX starts
  option ROM images. (In VirtualT's Tandy 200, BASIC's `CALL` gave `?SN
  Error` with an argument, so the tests start z100 with a few bytes poked
  into free RAM: `in D8h / ani FCh / ori 2 / out D8h / jmp 0`.)
- **REX's directory.** z100 finds a game's blocks in REX's directory at
  4400h (v4.8 and older), 6400h (v4.9+) or 6100h (REX#) of REX's own sector. The tests
  use the Model 100 REX image; if REX's Tandy 200 software keeps its
  directory somewhere else, z100 won't find the game's blocks.

`make MODEL=200 test` runs the Tandy 200 self-test. VirtualT needs a saved
`RAM.bin` for REX to work on the Tandy 200, so the sandbox writes one
(72K of zeros, then `00 02`).

## TPDD version (no REX)

`Z100.CO` is z100 built to run from RAM on a Model 100, Tandy 102 or
NEC PC-8201A with no REX, reading the story from a Tandy Portable Disk Drive (TPDD1 or
TPDD2) or a TPDD emulator on a PC. It's the same interpreter with the
same screen, keys, save/restore and transcripts; only where the story
comes from changes. It has run on a real Model 100 against the emulator
described below (file mode, over a serial cable), but not with a real
drive.

There's no TPDD version for the Tandy 200. A Tandy 200 RAM bank has
about 19.5K for programs, and z100's 10K of code plus a game's dynamic
memory (Zork I: 11.6K) doesn't fit in that, so on the Tandy 200 z100 runs
from REX.

```bash
make co                                          # build/Z100.CO
make MODEL=8201 co                               # build/pc8201/Z100.CO
make GAME=zork1.z3 NAME=ZORK1 DRIVE=1 disk       # build/disks/ZORK1.pdd1
```

or use the [packager window](#the-easy-way-the-packager-window) with
**Story goes on: TPDD disk drive**.

**Where the story comes from.** At start, z100 opens the RS-232 port
(19200 baud, 8N1) and looks for, in order:

1. **A `.Z3` file it can seek in** (file mode). The first file named
   `NAME.Z3` on the drive is the story, read with the TPDD Seek command.
   Real TPDDs don't have Seek, but TPDD emulators on a PC often do. z100
   checks that Seek really works before using it.
2. **The story split into 512-byte files** (split mode), for drives that
   serve files but can't seek or read sectors, such as the Backpack Drive
   (an SD card TPDD2). `tools/z100disk.py STORY --name ZORK1 --split DIR`
   (or `make GAME=... NAME=ZORK1 split`) writes `ZORK00.DO`, `ZORK01.DO`, …
   up to `ZORKA5.DO` for Zork I's 83K: the first 4 characters of the name,
   then the piece number in hex. Copy them all to the drive (with
   `Z100SV.DO`, below). z100 reads a
   page by opening its piece and reading forward to it, and keeps the
   piece open, so reading on from there costs nothing extra. It's slower
   than the other ways on pages scattered across the story (in tests with
   an emulated drive, Zork I spent about half again as long waiting on the
   drive as from a TPDD1 story disk), but needs only the drive's basic file
   commands. The files are `.DO` so that a
   Backpack in its usual mode (MT, which shows only `.BA`, `.DO` and `.CO`
   files) lists them.
3. **A z100 story disk** made by `tools/z100disk.py` (or `make disk`). A
   TPDD1 file can't be longer than 64K, so the story goes on its own disk in
   z100's layout, read by sector: TPDD1 FDC-mode reads of 256-byte logical
   sectors, or TPDD2 sector-cache reads. The disk holds just the one story
   and z100's SAVE and RESTORE code (below), and a TPDD1 disk holds stories
   up to 97,024 bytes (Zork I fits; Hitchhiker's, 113K, needs a TPDD2
   disk). Don't save other files on a story disk. The image files are in the formats of the dl2 TPDD emulator
   (`.pdd1`, `.pdd2`); dl2 can serve them, and writing one to a real disk
   needs a tool that writes TPDD disk images.

z100 keeps story pages in a RAM cache that uses whatever RAM is left. When
a save file or transcript needs room, the cache gives it pages.

**SAVE and RESTORE** aren't in `Z100.CO`: to leave more RAM for the cache,
their code is a separate file, `Z100SV.DO`, which z100 reads from the drive
into 10 of the cache's pages while a SAVE or RESTORE runs (about 4 s from
`tools/tpddemu.py`), then gives the pages back to the cache. `make co` and
the packager window write it next to `Z100.CO`. In file and split modes,
copy `Z100SV.DO` to the drive with the story. A story disk has it built in
(`make disk` puts on the copies for the Model 100 and the PC-8201A that
`make co` has built), so remake the disk when you rebuild `Z100.CO`. Each
build has its own `Z100SV.DO`: with a missing or old one, SAVE and RESTORE
say `No SAVE/RESTORE code for this Z100.CO` and fail, and the game goes
on. With less than 14 pages of cache (very little free RAM) they say `Not
enough RAM`.

**Loading it.** Put `Z100.CO` and `Z100.BA` in RAM (with TS-DOS, TEENY
or a serial transfer), then pick `Z100.BA` in the main menu. `make co` and
the packager window write `Z100.BA` next to `Z100.CO`: a short BASIC
program that runs the line below for you, made for that build's address
and machine (rebuild it with the .CO). On the Model 100 it first checks
that the RAM directory points at `Z100.CO`'s header, and corrects it if
the header is a few bytes further on.

Or skip `Z100.BA` and type the line in BASIC, using the address `make co`
(or the window) prints:

```basic
CLEAR 0,52672: LOADM "Z100": KILL "Z100.CO": CALL 52672
```

On the PC-8201A, whose BASIC says `BLOAD` and `EXEC` instead:

```basic
CLEAR 0,52368: BLOAD "Z100": KILL "Z100.CO": EXEC 52368
```

`KILL` removes the file's copy so it doesn't take RAM twice: on a 32K
machine, z100 can't start straight from `Z100.CO` in the menu, because the
file and the loaded code together leave too little RAM for the game. Next
time, copy `Z100.CO` in again and pick `Z100.BA` (a second `CALL` says
"Load Z100.CO again to play": z100 lets its buffers use the RAM of the
code that only runs at start, which gives the story cache about 710 more
bytes). The address changes when z100 does, so use the one `make co`
prints.

**Changing games.** `Z100.CO`, `Z100.BA` and `Z100SV.DO` work with any
version 3 game: they depend only on the z100 build, so they need replacing
only when you rebuild z100 (new options or a new version), and then
together. The game is picked
at each start from what's on the drive: in file mode the first `.Z3` file
in the drive's directory (`tools/tpddemu.py` lists files alphabetically,
so `HITCH.Z3` comes before `ZORK1.Z3`). The simplest is one `.Z3` on the
drive at a time; swap it to play another game. A story disk holds one
story, so change disks; split-mode pieces of two games need different
4-character prefixes, and z100 plays the first it finds.

**Using a story disk (`.pdd1` / `.pdd2`).** A story disk image is a whole
TPDD floppy in one file, holding one game in z100's layout. Use one when
the drive can't seek: it's the way to play a story over 64K from a real
TPDD1, and from a TPDD emulator it plays about as fast as a `.Z3` file
(see the load times below). Pick `.pdd1` for a TPDD1 and `.pdd2` for a TPDD2; a
TPDD1 disk holds stories up to 97,024 bytes (with the SAVE code for both
machines), a TPDD2 disk any version 3 story.

1. Make the image, with the packager window (**Story goes on: TPDD disk
   drive**, then **TPDD1 story disk** or **TPDD2 story disk**) or:

   ```bash
   python3 tools/z100disk.py ZORK1.DAT --name ZORK1 --drive 1 -o ZORK1.pdd1
   make GAME=ZORK1.DAT NAME=ZORK1 DRIVE=1 disk      # the same, into build/disks/
   ```

2. Serve it from a PC with `tools/tpddemu.py --image`, or choose it as the
   **Disk image** in the [emulator window](tools/README.md#tpddemu_guipy-the-emulator-window).
   The drive is a TPDD1 or a TPDD2 by the image's extension. Add
   `--files` with a folder holding `Z100.CO` and `Z100.BA`, and the same
   drive serves them to TS-DOS while z100 reads the story from the image:

   ```bash
   python3 tools/tpddemu.py --image ZORK1.pdd1 --files ~/z100 --port /dev/cu.usbserial-XXXX --gap 1
   ```

   Keep `.Z3` files and split-mode pieces out of that folder: z100 looks
   for those first. The dl2 emulator serves these images too. For a real
   drive, the image has to be written to a floppy with a tool that writes
   TPDD disk images.
3. Load `Z100.CO` and `Z100.BA` and pick `Z100.BA` in the menu, as above.
   z100 finds the story disk and starts the game.

The emulator never writes to an image, so the game's saves and transcripts
go in RAM as usual; on a real story disk, don't save other files to it. To
change games, serve another image (or change floppies).

**Disk errors during play.** z100 tries a failed read 4 times. If the
drive still doesn't answer, it shows the error and `R: try again, other
key: quit`: fix the cable or switch the drive back on, press R, and the
game carries on where it was (a TPDD1 is put back in FDC mode first). Any
other key ends z100 as before. In file mode the drive has to have kept the
`.Z3` file open: if `tools/tpddemu.py` was restarted, trying again doesn't
help.

**RAM.** z100 takes 10K at the top of RAM, plus the game's dynamic memory
(Zork I: 11.6K) and a few K of working space. A 32K Model 100 with no
other files has room for that and a 20-page cache with Zork I; every other
page means a disk read (about 0.4 s from the emulator at 19200 baud), so
more free RAM makes play faster. A 32K PC-8201A has about 600 bytes less
(its RAM ends at F380h), so a slightly smaller cache. A 16K or 24K
PC-8201A doesn't have room (one with about 20K free gave `?OM` at
`CLEAR`); use the REX build there.

**Load times.** Zork I on a 32K Model 100 in VirtualT at real speed (2.4
MHz), from the command that starts z100 to the first `>` prompt, then the
7 moves of `make test-zork1` (open mailbox, south, east, open window,
enter house, take bottle, west; typing included). Measured on Linux with
VirtualT's speed checked against a timed loop: older VirtualT builds run
"real speed" about 1.6 times too fast on Linux and macOS (fixed in the
[webmany fork](https://github.com/webmany/VirtualT)).

| Story on | Start to first prompt | 7 moves |
|---|---|---|
| REX | 7 s | 24 s |
| TPDD1 story disk | 30 s | 113 s |
| TPDD2 story disk | 32 s | 124 s |
| `.Z3` file (file mode) | 31 s | 118 s |
| 512-byte files (split mode) | 41 s | 162 s |

The TPDD times come from `tools/tpddemu.py`, which VirtualT receives
from about 3 times slower than a real drive's 19200 baud, so a real drive
should be quicker; how much is untested. They also depend on free RAM:
more RAM means a bigger cache and fewer reads. `harness/run_test.py
--timing --real-speed TEST.json` measures them.

On a real 32K Model 100, with `tools/tpddemu.py --gap 1` on a Mac over a
USB-serial cable serving `ZORK1.Z3` (file mode), picking `Z100.BA` in the
menu took 26 s to Zork I's copyright screen.

On the PC-8201A, the drive goes on the RS-232C port.

**In VirtualT.** VirtualT's built-in TPDD server can't be used: it has no
sector access, and its Seek command doesn't work (VirtualT 1.7). Instead
run the emulator in `tools/tpddemu.py`, which serves a story disk image
and/or a folder of files:

```bash
python3 tools/tpddemu.py --image build/disks/ZORK1.pdd1 --link /tmp/z100tpdd
python3 tools/tpddemu.py --files ~/stories --link /tmp/z100tpdd
```

In VirtualT's serial port setup, pick "Other Host Port" and enter
`/tmp/z100tpdd`. Start the emulator first, or press OK in that setup again
after starting it: VirtualT opens the port when it starts and on OK.

On Windows, which has no pseudo-terminals, install
[com0com](https://com0com.sourceforge.net/), which makes a pair of linked
virtual COM ports (COM20 and COM21, say). Serve one end and give VirtualT
the other as its "Other Host Port":

```bat
py tools\tpddemu.py --image build\disks\ZORK1.pdd1 --port COM20
```

and in VirtualT, "Other Host Port" `COM21`.

**From a PC to a real machine.** `--port` serves a real serial port
instead (19200 baud, 8N1, no flow control) through a USB-serial adapter
and a null-modem cable, for TS-DOS, REX Manager or `Z100.CO`:

```bash
python3 tools/tpddemu.py --files ~/stories --port /dev/cu.usbserial-XXXX --gap 1 -v   # Linux: /dev/ttyUSB0; Windows: COM3
```

`--gap 1` waits 1 ms after each byte sent; without it a REX Manager load
and a TS-DOS load once came up short. `-v` prints each drive command.
Load `Z100.CO` and `Z100.BA` with TS-DOS, but not the `.Z3` story: z100
reads it from the drive, and an 85K story doesn't fit in RAM.

Files on the drive are as TS-DOS keeps them: when it loads a file into
RAM it adds the end that RAM files have (two zero bytes after a `.BA`
program, an end-of-file byte 1Ah after a `.DO` file), so those files
must not already end with one. A `.BA` or `.DO` that does leaves the
Model 100's file addresses wrong, and `LOADM` then says `?OM`.

`make test-tpdd` runs the self-test from an emulated TPDD2 disk and from a
file (add `MODEL=8201` for the PC-8201A); `make ZORK1=~/Downloads/zork1.dat test-zork1-tpdd` plays the Zork I
opening from a TPDD1 disk, a TPDD2 disk and a file.

## Screen

Game text scrolls in rows 1–7. Row 8, the Model 100's function-key label
row, holds a reverse-video status line: the location on the left, and
`Score:N  Moves:N` (or `Time: H:MM am` for time games) on the right. z100
locks that row with the ROM's `ESC T` while a game runs, so text never scrolls
over it, and unlocks it (`ESC U`) on exit. `[more]` appears after six lines,
but only if more text follows: a screenful that ends with a blank line and
the `>` prompt needs no key press, and a blank line after a full screen is
dropped rather than shown after `[more]`.

The status line is a build option. `STATUS=0` builds v0.1's screen instead:
no status line, 8 rows of text, `[more]` after seven lines, and the header
flag telling the game there is no status line.

Screen output is buffered. z100 keeps a RAM copy of the text rows, writes
game text into it, and only redraws the LCD cells that changed when it needs
input or shows `[more]`. The status line likewise replots only the cells that
changed. That spares the ROM from scrolling (redrawing all 320 cells per line
of text), which used to take most of each move's time. On a real-speed
Model 100, the Zork I opening takes about 11 s instead of 21 s, and eight
moves take about 22 s instead of 122 s. Assembling with `-D fastscreen=0`
brings back v0.1's direct output; with `-D statusline=0`, `-D cmdkeys=0`,
`-D transcript=0` and `-D debug=1` as well, the result is byte-for-byte v0.1
apart from the REX key fix below.

```bash
make STATUS=0 GAME=zork1.z3 NAME=ZORK1 game   # uses build/z100-rex48-nostatus.bin
```

On the Model 100 and Tandy 102, z100 also draws the changed text cells
itself, writing font bytes straight to the LCD controllers instead of
calling the ROM's plot routine for each character. In VirtualT this makes
the eight Zork moves about 13% faster (24 s to 21 s). It draws the same
pixels as the ROM but has only been tested in emulation; `-D fastlcd=0`
goes back to the ROM routine. The PC-8201A and Tandy 200 builds always use
the ROM.

## Commands

The game understands its own commands (`north`, `take lamp`, …). These ones
also reach z100 itself:

| Command | Does |
|---|---|
| `SAVE` | Asks `enter filename:` and saves the game to RAM as `NAME.CO`, replacing a save of the same name. |
| `RESTORE` | Asks `enter filename:` and loads that save. |
| `RESTART` | Starts the game again from the beginning. Command history is cleared; a transcript stays on. |
| `SCRIPT` | Starts a transcript to a text file in RAM (see [Transcript](#transcript)). |
| `UNSCRIPT` | Stops the transcript. |
| `VERIFY` | Reports that the story file is good. z100 already checks the story's checksum each time the game starts (while the dots appear), and stops with `ERROR #xxxx` if the story in REX is damaged. |
| `QUIT` | After the game asks you to confirm, returns to the menu. Any transcript is written out first. |

**Save filenames** are 1 to 6 characters. The first must be a letter, and
the rest letters or digits; lowercase becomes uppercase, and other keys are
ignored. BKSP, DEL and ← erase. A save records the game's release, serial
number and checksum, so a save from another game, or another release of
this one, isn't loaded. If saving or loading fails (not enough RAM, no such file, an
empty name), the game says so in its own words and play carries on. Saves
are machine-language (`.CO`) files: they show in the menu and can be deleted
with `KILL "NAME.CO"` in BASIC.

Other commands such as `SCORE`, `BRIEF`, `VERBOSE`, `SUPERBRIEF` and
`DIAGNOSE` belong to the game, so which ones work depends on the game.

## Keys

While you type a command:

| Key | Does |
|---|---|
| ↑ | Brings back the previous command, replacing what you've typed. Press again to go further back. |
| ↓ | Steps forward again; past the newest command, the line is empty. |
| BKSP, DEL, ← | Erase the last character. |
| F1 | types `look` |
| F2 | types `inventory` |
| F3 | types `examine ` |
| F4 | types `take ` |
| F5 | types `drop ` |
| F6 | types `open ` |
| F7 | types `save` |
| F8 | types `restore` |

Function keys only type the word: add to it if you like (F4 then `lamp`), and
press ENTER to send it. The Tandy 200 has F1–F8 keys. On the PC-8201A, F1–F5 are the keys themselves and
F6–F8 are SHIFT+F1–F3. SHIFT+F4 and SHIFT+F5 (F9, F10) do nothing. The
function-key labels aren't shown, since the status line uses that row.

z100 keeps about the last 200 characters of commands (usually 15–30 of
them). Empty lines and a command repeated straight away aren't stored twice.
History starts empty when the game starts or restarts. It takes 200 bytes of
RAM.

Version 3 games can't receive these keys themselves. The Z-machine only
passes cursor and function keys to games from version 4 on. So z100 handles
them while you type, and the game sees an ordinary line of text. Build with
`-D cmdkeys=0` for v0.1's input instead: ← erases, and the other keys do
nothing.

## Transcript

Type `SCRIPT` in a game and z100 starts recording the game to a text file in
RAM named after it: `ZORK1.DO` for a game packaged as `ZORK1`. Everything
the game prints goes in, along with the commands you type, until you type
`UNSCRIPT` or quit. Afterwards you can open the file in TEXT, print it, or
upload it with TELCOM.

- **Adds to the end.** If the file is already there, the new transcript
  goes after it, so several sessions build one file. Delete it in BASIC
  (`KILL "ZORK1.DO"`) to start afresh.
- **Survives RESTART and RESTORE.** The transcript stays on (or off) when
  the game restarts or you restore a saved game.
- **Whole lines.** Text is written as the game prints it, not wrapped at
  40 columns, with normal line endings, so TEXT wraps it to fit.
- **Uses free RAM** as it grows: about as many bytes as the text it holds.
  That RAM is shared with saved games. If it runs out, z100 stops the
  transcript with `[Transcript stopped: not enough RAM]` and the game
  carries on; the file keeps everything up to that point.

z100 collects text in a 250-byte buffer and adds it to the file when you
press ENTER (or when the buffer fills), so there's a short pause after
commands with a lot of output. Games that use the Z-machine's
`output_stream 2` instead of the SCRIPT flag work the same way. Build with
`-D transcript=0` to leave transcripts out.

## Layout

| Path | What |
|---|---|
| `src/z100.asm` | Interpreter source (8085) |
| `tools/asm85.py` | 8085 assembler (reproduces v0.1's `z100.hex` byte for byte; `-D NAME=VALUE`, `if`/`else`/`endif`, `error`) |
| `tools/z100pkg.py` | Story → REX blocks (same output as the original `z100pkg.c`) |
| `tools/z100pkg_gui.py` | Window for the same job: pick a story, machine and REX version, or a TPDD disk type |
| `tools/rexflash.py` | List / install / remove images in a REX flash image file |
| `tools/z100co.py` | Builds `Z100.CO`, the TPDD version (Model 100 / 102 or PC-8201A) |
| `tools/z100disk.py` | Story → TPDD1 / TPDD2 story disk image |
| `tools/tpddemu.py` | TPDD1 / TPDD2 emulator on a serial port, or for VirtualT on a pseudo-terminal (Windows: com0com) |
| `tools/zstory.py` | Builds small v3 test stories from Python |
| `tests/` | Test stories and VirtualT test definitions |
| `harness/` | VirtualT socket driver and test runner |
| `reference/z100v0.1-portable/` | Clinton Reddekop's original z100 v0.1, unmodified |
| `COPYING` | GNU General Public License v3 |
| `docs/` | Images for this README |

## Building

```bash
make                                  # Model 100, Tandy 200 and PC-8201, all REX layouts
make GAME=zork1.z3 NAME=ZORK1 game    # -> build/rex/ZORK10.bx ...
```

REX v4.8 and older keep their directory at `4400h`, v4.9+ at `6400h`,
and REX# (any version, all three machines) at `6100h`. `make` builds all
three; `REX=49` or `REX=sharp` picks one for `game`/`package` (the
default, 48, matches VirtualT's REX image).

### Build options: make menuconfig

```bash
make menuconfig     # pick the options in a menu; saved in .config
make showconfig     # print them
make build          # the REX interpreter (or Z100.CO) they describe
```

![make menuconfig: the build options menu](docs/menuconfig.png)

The menu sets the machine (`MODEL`), REX or TPDD build (`TARGET=rex` or
`tpdd`), REX layout (`REX`), the status line (`STATUS`), the debug checks
(`DEBUG`), and whether these features go in: the fast screen
(`FASTSCREEN`), direct LCD drawing on the Model 100/102 (`FASTLCD`),
command keys (`CMDKEYS`) and the transcript (`TRANSCRIPT`). Up/down picks
an option, space or left/right changes it, S saves, Q quits. Options that
don't apply to the other settings are dimmed.

Every `make` command reads `.config`, so `make GAME=… game`, `make co`
and `make test` then use those choices. A setting on the command line
still wins (`make MODEL=100 build`). Each set of options builds to its own
file, such as `build/z100-pc8201-rex48-nokeys.bin` for a PC-8201A build
without command keys; the defaults keep the names above. Delete `.config`
to go back to the defaults.

### Windows, macOS and Linux

The assembler (`tools/asm85.py`) and the packager (`tools/z100pkg.py`) are
plain Python 3.7 or newer, using only the standard library, so they run
on any of the three. They have been run on macOS and Linux. On macOS and
Linux, `make` works as shown. Windows has no `make` by default, so run the
scripts directly, with `py` in place of `python3`:

```bat
py tools\asm85.py src\z100.asm -D namdir=04400h --bin build\z100-rex48.bin --start 0 --end 0x7fff
py tools\z100pkg.py ZORK1.DAT --interp build\z100-rex48.bin --name ZORK1 -o build\rex
```

The `-D` options match the `make` options: `namdir=06400h` for `REX=49`,
`namdir=06100h` for `REX=sharp`,
`pc8201=1` for `MODEL=8201`, `t200=1` for `MODEL=200`, `statusline=0` for `STATUS=0`, `debug=1` for
`DEBUG=1`, and `fastscreen=0`, `fastlcd=0`, `cmdkeys=0`, `transcript=0` for
the features. Create the
`build` folder first if it doesn't exist (the packager makes `build\rex`
itself). To package games only, you need just `z100pkg.py` and an
already-built interpreter `.bin`, copied from any machine.

The packager window (`tools/z100pkg_gui.py`) uses Tk, which also comes with
Python. On Linux it may need the `python3-tk` package.

The test harness (`harness/`) drives VirtualT on macOS and Linux (see
[Testing in VirtualT](#testing-in-virtualt)).

## Testing in VirtualT

```bash
make test
```

Zork I (release 88) and The Hitchhiker's Guide to the Galaxy (release 59)
aren't included; to play their opening moves against your own copies:

```bash
make ZORK1=~/Downloads/zork1.dat test-zork1
make HITCH=~/Downloads/hitchhiker/HITCHHIK.DAT test-hitch   # Hitchhiker's r59
```

In specs with a `"prompt"`, the runner types each command, waits for its
echo, then presses Enter. With output buffered, a reply long enough to reach
`[more]` scrolls the command line away almost at once (v0.1 does the same,
only more slowly), so a queued Enter could hide it from the transcript.

Test specs for z100 set `"status_line": true`, so the runner looks for the
`>` prompt and `[more]` in rows 1–7. `"status"` checks the final status row.
`make STATUS=0 test` (or `run_test.py --no-status-line`) runs the same tests
against the build without the status line.

`DEBUG=1` (assembler `-D debug=1`) builds `build/z100-…-debug.bin` with v0.1's
debug check turned on: before every Z-machine instruction, z100 checks that
the 8085 stack pointer is back where it started, and stops with
`ERROR #xxxx` (the address of the check) if an opcode left it unbalanced.
It is off by default. `make DEBUG=1 test` runs the tests against that build.
z100's other error checks (bad story version, division by zero, Z-machine
stack out of range, writes outside dynamic memory) are always on.

Each test launches VirtualT with a private `$HOME` holding copies of your
ROMs, RAM, REX flash and preferences, installs the blocks into that flash
copy, starts the game (directly, or through REX Manager's menus) and checks
the screen text. Your own VirtualT setup is never written to.

Where the harness looks for VirtualT and your setup:

| | macOS | Linux |
|---|---|---|
| VirtualT | `/Applications/VirtualT.app` | `/usr/lib/virtualt/virtualt` (the binary `/usr/bin/virtualt` starts) |
| Emulation folder | `~/Documents/VT Emulation` | `~/.virtualt` |
| Preferences | `~/Library/Preferences/virtualt.` | `~/.config/virtualt.` (or `$XDG_CONFIG_HOME`) |

`VIRTUALT=<binary>` and `VIRTUALT_DIR=<folder>` override the first two. Run
VirtualT once so the emulation folder exists.

The REX tests (`make test` and the game tests) need a REX flash image with
REX's own software, `M100/rex_flash.bin` in the emulation folder; VirtualT
doesn't come with one. If your preferences don't turn REX on, the sandbox
does (when that file exists).

`make REX=sharp test` (with `MODEL=200` or `MODEL=8201` too) runs the
tests against the REX# build. That needs a VirtualT that emulates REX#,
the [webmany/VirtualT](https://github.com/webmany/VirtualT) fork:
point `VIRTUALT` at its binary. The harness builds the fork's default
REX# 2.2 flash image (its "Create Default Flash") from the fork's
`src` folder next to that binary, or `VIRTUALT_SRC=<folder>`;
`REX_FLASH=<image>` uses an image of your own. The REX Manager test is
left out, since REX# has its own manager.

```bash
VIRTUALT=~/VirtualT/virtualt make REX=sharp test
```

The TPDD tests (`make test-tpdd`,
`test-zork1-tpdd`) don't use REX, so they run on a fresh VirtualT install.
On Linux the harness runs VirtualT as an X11 program (`FLTK_BACKEND=x11`, on
XWayland under Wayland), so its window can be captured for screenshots.

Things learned the hard way about VirtualT 1.7.1 on macOS (and 1.7 on Linux):

- The socket commands `key`, `cold_boot`, `reset` and `step` crash the app
  (they run GUI code off the main thread). The harness types by filling the
  ROM's keyboard buffer (`FFAAh` count, 2-byte entries from `FFABh`; Enter is
  `13,1`) and restarts by jumping to address 0.
- Port 7000 belongs to macOS AirPlay; the harness uses 7310.
- VirtualT reads socket commands in 128-byte pieces, so a longer `load`
  (a deep checkout path) arrives split and fails with `Load Error`. The
  harness loads such files from a short copy in `/tmp`.
- The prefs file remembers the model and speed VirtualT last ran with, so the
  sandbox sets `Model` and `fullspeed` itself.
- REX works on an emulated Model 100, Tandy 200 and PC-8201 (option ROM
  switched in via port D8h and A1h there), but not on the Tandy 102.
- On the Tandy 200, VirtualT's `out` command switches the bank port without
  remapping memory (the CPU then reads FFh), so the harness starts z100
  with a real OUT instruction from a stub in RAM. The screen text in RAM
  is a ring (see [Tandy 200](#tandy-200)), and the harness unrolls it.
- On the PC-8201, REX reads give FFh unless VirtualT started from a RAM.bin
  whose last byte is 1. The sandbox writes one (96K of zeros, then `00 01`),
  and the launcher then restarts the machine in the main ROM.
- The sandbox doesn't copy your saved RAM for models other than the Model 100,
  since it can resume into any state.
- Socket memory reads of `0000–7FFF` go through the REX state machine while
  the option ROM is banked in, so `rr all` (which reads `M`) can disturb REX.
- **REX key bug:** VirtualT's REX emulation keeps counting its unlock-key
  matcher past the 6-byte key on reads of `0000h` after an unlock, then drops
  the first byte of the next key. z100 v0.1 failed with `ERROR #f22c` because
  of it; `rexkey` in `src/z100.asm` now reads `0008h` first to reset the
  matcher (harmless on real hardware).

## Credits and license

z100 was written by **Clinton Reddekop**: z100 v0.1, Copyright (C) 2015
Clinton Reddekop, released under the GNU General Public License version 3 or
later. The Z-machine interpreter, its REX paging and the original story
packager `z100pkg.c` are his work. This project is a modified version of it.
His release is kept unchanged in `reference/z100v0.1-portable/`, and his
copyright and license notice stay at the top of `src/z100.asm`.

Changes made in 2026, all in this repository:

- status line on LCD row 8 and the `show_status` opcode (`STATUS=0` to leave out)
- NEC PC-8201A port (`MODEL=8201`)
- Tandy 200 port (`MODEL=200`)
- buffered screen output that redraws only changed cells (`-D fastscreen=0` to leave out)
- direct LCD drawing on the Model 100 (`-D fastlcd=0` to leave out)
- command history on ↑/↓ and word shortcuts on F1–F8 (`-D cmdkeys=0` to leave out)
- transcripts (SCRIPT) to a text file in RAM (`-D transcript=0` to leave out)
- v0.1's per-instruction stack check is now a build option, off by default (`DEBUG=1`)
- the REX key reset that lets z100 run under VirtualT
- REX v4.9+ and REX# directory layouts as build options (`REX=49`, `REX=sharp`)
- Python tools: the assembler, the packager (a port of `z100pkg.c`), the
  packager window, the REX flash tool and the VirtualT test harness

z100 and these changes are free software under the GNU General Public License
v3 or later; see `COPYING`. They come with no warranty. Every file added in
this project is under the same license. The source files carry the notice at
the top. The other files (the test specs and expected output in `tests/`
and `harness/tests/`, `HELLO.DO`, the screenshots in `docs/`,
`tools/README.md` and `CLAUDE.md`) are covered by this paragraph. The one
exception is the game text quoted in the Infocom games' expected output,
`tests/zork1.expected`, `zork2.expected`, `zork3.expected`,
`hitchhiker.expected` and `leather.expected`: that is Infocom's output,
used only to check the interpreter, and isn't licensed here.

z100 follows Graham Nelson's *Z-Machine Standards Document* and Marnix
Klooster's *The Z-machine, And How To Emulate It*, as the original credits.
Zork, The Hitchhiker's Guide to the Galaxy and the other Infocom games are
not part of this project; use your own copies.
