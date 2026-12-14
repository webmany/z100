# z100

Z-machine version 3 interpreter (8085 assembly) for the TRS-80 Model 100 /
Tandy 102, Tandy 200 and NEC PC-8201A. It runs Infocom games from REX
blocks or, as `Z100.CO`, from a TPDD drive. It is based on Clinton
Reddekop's z100 v0.1 (GPL v3). README.md is the full manual; its Layout
section lists every file.

- `src/z100.asm`: the interpreter, one file, with build options set by `-D`.
- `tools/`: the Python tools (standard library only, Python 3.7+): the
  assembler `asm85.py`, the packagers `z100pkg.py` (REX), `z100disk.py`
  (TPDD) and `z100co.py`, the window `z100pkg_gui.py`, and `tpddemu.py`.
- `harness/` and `tests/`: the VirtualT test runner and the test specs.
- `reference/z100v0.1-portable/`: the original v0.1. Never change it.

## Build

```bash
make                     # all REX interpreters: build/z100-[pc8201-|t200-]rex{48,49,sharp}.bin
make build               # the interpreter (or Z100.CO) for the current options
make co                  # build/Z100.CO + Z100.BA (MODEL=8201: build/pc8201/)
make stories             # build/stories/far_side.z3, the self-test story
make package             # the self-test story as REX blocks, build/rex/FARSD?.bx
make GAME=story.z3 NAME=ZORK1 game            # any v3 story -> build/rex/ZORK1?.bx
make GAME=story.z3 NAME=ZORK1 DRIVE=1 disk    # TPDD1 disk image (DRIVE=2: TPDD2) -> build/disks/
make GAME=story.z3 NAME=ZORK1 split           # 512-byte files for split mode
make clean
```

Options for any target: `MODEL=100|200|8201`, `REX=48|49|sharp`,
`STATUS=0`, `DEBUG=1`, and `FASTSCREEN=0` `FASTLCD=0` `CMDKEYS=0`
`TRANSCRIPT=0` to leave out those features. `make menuconfig` saves
choices in `.config`, which every `make` reads; the command line wins over
it. Each set of options builds to its own file name.

The Makefile runs the tools with `python3 -I` (`PY` overrides it). Under
`-I` a script's own folder isn't on `sys.path`, so a tool that imports
another tool adds its folder itself (see `z100disk.py`).

## Test

The tests launch VirtualT, driven over its socket, in a sandbox with a
private `$HOME` holding copies of the user's ROMs, RAM, REX flash and
prefs. The user's own setup is never written to. They need VirtualT
installed (`VIRTUALT=<binary>` and `VIRTUALT_DIR=<emulation folder>`
override where to find it). The REX tests also need `M100/rex_flash.bin`
in the emulation folder. The harness supports macOS and Linux.

```bash
make test                # self test (direct and from REX Manager) + BASIC smoke test
make test-tpdd           # self test from an emulated TPDD2 disk, a .Z3 file and split files
make ZORK1=/path/zork1.dat test-zork1         # Zork I r88 opening moves, from REX
make ZORK1=/path/zork1.dat test-zork1-tpdd    # Zork I: TPDD1, TPDD2, file, split
make HITCH=/path/HITCHHIK.DAT test-hitch      # also ZORK2= test-zork2, ZORK3= test-zork3,
                                              # LGOP=/path/LEATHER.DAT test-lgop
make STATUS=0 test       # against the build without the status line
make DEBUG=1 test        # with the stack checks on
VIRTUALT=/path/to/webmany-virtualt make REX=sharp test   # REX# build (needs the webmany fork)
python3 harness/run_test.py [--model pc8201|t200] [--co build/Z100.CO] tests/X.json   # one spec
```

The Infocom story files aren't redistributable and aren't in this repo.
The game tests need the user's own copies.

## Checking changes

- `asm85.py` reproduces v0.1's `z100.hex` byte for byte, and `z100pkg.py`
  produces exactly what the original `z100pkg.c` did. Keep both true.
- For a change to `src/z100.asm` that shouldn't change the code (comments,
  names, tidying), assemble every variant before and after and compare the
  binaries: `make all`, `make co` and `MODEL=8201 co`, plus a build with
  every option off.
- For a change to a packager, compare its output for the same stories
  before and after (REX blocks, `.pdd1`/`.pdd2` images, split files).
- Then run `make test` and `make test-tpdd`, plus the game tests when story
  files are at hand.
