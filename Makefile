# z100: Z-machine v3 interpreter for the TRS-80 Model 100, run from REX.
#
# Based on z100 v0.1, Copyright (C) 2015 Clinton Reddekop, under the GNU
# General Public License v3 or later (see COPYING); modified in 2026, see
# README.md. The original is in reference/z100v0.1-portable/.
#
#   make            assemble z100 (Model 100 and PC-8201, both REX layouts)
#   make menuconfig pick build options in a menu (saved in .config)
#   make showconfig print them
#   make build      build z100 as configured (REX interpreter or Z100.CO)
#   make stories    build the test stories
#   make package    package the self-test story into REX blocks
#   make test       run the VirtualT tests (sandboxed; your setup is untouched)
#   make GAME=zork1.z3 NAME=ZORK1 game   package any v3 story for REX
#   make ZORK1=~/Downloads/zork1.dat test-zork1   play Zork I's opening moves
#   make HITCH=~/Downloads/HITCHHIK.DAT test-hitch  same for Hitchhiker's (r59)
#   make ZORK2=~/Downloads/ZORK2.DAT test-zork2      same for Zork II (r48)
#   make ZORK3=~/Downloads/ZORK3.DAT test-zork3      same for Zork III (r17)
#   make LGOP=~/Downloads/LEATHER.DAT test-lgop      same for Leather Goddesses (r59)
#
# TPDD version (Z100.CO, Model 100 / Tandy 102 or PC-8201A, no REX):
#   make co         build/Z100.CO, its menu loader Z100.BA and Z100SV.DO (SAVE and
#                   RESTORE, read from the drive) (MODEL=8201: build/pc8201/)
#   make GAME=zork1.z3 NAME=ZORK1 DRIVE=1 disk   story disk image for a TPDD1
#                   (DRIVE=2: TPDD2) -> build/disks/ZORK1.pdd1
#   make GAME=zork1.z3 NAME=ZORK1 split   512-byte files for split mode (drives that
#                   serve files but can't seek) -> build/disks/ZORK1/ZORK00.DO ...
#                   (and Z100SV.DO)
#   make test-tpdd  self-test from an emulated TPDD2 disk, a file and 512-byte files
#   make ZORK1=~/Downloads/zork1.dat test-zork1-tpdd  Zork I: TPDD1, TPDD2, file,
#                   512-byte files, and SAVE/RESTORE from each
#
# Options for any of these:
#   MODEL=8201  NEC PC-8201A instead of the Model 100 / Tandy 102
#   MODEL=200   Tandy 200
#   STATUS=0    no status line (z100 v0.1's 8-row screen)
#   REX=49      REX v4.9+ directory layout; REX=sharp for REX#
#   DEBUG=1     turn on the debug checks (see "debug" in src/z100.asm)
#   FASTSCREEN=0 FASTLCD=0 CMDKEYS=0 TRANSCRIPT=0  leave out those features
#               (see BUILD OPTIONS in src/z100.asm)
#   TARGET=tpdd make build builds Z100.CO instead of the REX interpreter
# .config (make menuconfig) sets any of these; the command line wins over it.
# The interpreter is build/z100-[pc8201-|t200-]rex{48,49,sharp}[-nostatus][-debug]
# [-nofast][-nolcd][-nokeys][-noscript].bin.

PY      ?= python3 -I
-include .config
ASM      = $(PY) tools/asm85.py
PKG      = $(PY) tools/z100pkg.py
DISK     = $(PY) tools/z100disk.py
DRIVE   ?= 1
# REX v4.8 and below keep the directory at 4400h (VirtualT's REX image);
# v4.9+ at 6400h, REX# (2.x) at 6100h. REX=49 or REX=sharp builds for those.
# (The addresses are listed once, in tools/rexflash.py's NAMDIR.)
REX     ?= 48
# 100 = TRS-80 Model 100 and Tandy 102 (same ROM entry points); 8201 = NEC PC-8201A;
# 200 = Tandy 200
MODEL   ?= 100
# Status line on LCD row 8 (1) or not (0).
STATUS  ?= 1
# Debug checks off (0) or on (1).
DEBUG   ?= 0
# Features (1 = in, 0 = left out): deferred screen output, direct LCD drawing
# (Model 100/102), command keys, the transcript
FASTSCREEN ?= 1
FASTLCD    ?= 1
CMDKEYS    ?= 1
TRANSCRIPT ?= 1
# what make build makes: rex (the REX interpreter) or tpdd (Z100.CO)
TARGET  ?= rex
IS8201   = $(filter 8201,$(MODEL))
IS200    = $(filter 200,$(MODEL))
VARIANT  = $(if $(IS8201),pc8201-)$(if $(IS200),t200-)rex$(REX)$(if $(filter 0,$(STATUS)),-nostatus)$(if $(filter 1,$(DEBUG)),-debug)$(FEATURES)
FEATURES = $(if $(filter 0,$(FASTSCREEN)),-nofast)$(if $(filter 0,$(FASTLCD)),-nolcd)$(if $(filter 0,$(CMDKEYS)),-nokeys)$(if $(filter 0,$(TRANSCRIPT)),-noscript)
INTERP   = build/z100-$(VARIANT).bin
# the test runner must know the machine and whether row 8 is a status line
RUNTEST  = $(PY) harness/run_test.py $(if $(IS8201),--model pc8201)$(if $(IS200),--model t200) \
           $(if $(filter 0,$(STATUS)),--no-status-line) $(if $(filter sharp,$(REX)),--rex-sharp)
# TPDD version: the file is Z100.CO on every machine
CO       = build/$(if $(IS8201),pc8201/)Z100.CO
SV       = $(dir $(CO))Z100SV.DO
TPTEST   = $(RUNTEST) --co $(CO)
# REX Manager and the BASIC smoke test only run on the Model 100, and the
# REX Manager test drives REX 4.x's menus (REX# has its own manager)
TESTS    = tests/far_side.json $(if $(IS8201)$(IS200),,$(if $(filter sharp,$(REX)),,tests/far_side_rexmgr.json) harness/tests/smoke.json)

all: build/z100-rex48.bin build/z100-rex49.bin \
     build/z100-t200-rex48.bin build/z100-t200-rex49.bin \
     build/z100-pc8201-rex48.bin build/z100-pc8201-rex49.bin \
     build/z100-rexsharp.bin build/z100-t200-rexsharp.bin build/z100-pc8201-rexsharp.bin

# build/z100-rex48.bin, build/z100-pc8201-rex49-nostatus.bin, ...
build/z100-%.bin: src/z100.asm tools/asm85.py tools/rexflash.py
	@mkdir -p build
	$(ASM) $< -D namdir=$(shell $(PY) tools/rexflash.py --namdir-for \
	        $(if $(findstring rex49,$*),49,$(if $(findstring rexsharp,$*),sharp,48))) \
	    -D statusline=$(if $(findstring nostatus,$*),0,1) \
	    -D pc8201=$(if $(findstring pc8201,$*),1,0) \
	    -D t200=$(if $(findstring t200,$*),1,0) \
	    -D debug=$(if $(findstring debug,$*),1,0) \
	    -D fastscreen=$(if $(findstring nofast,$*),0,1) \
	    -D fastlcd=$(if $(findstring nolcd,$*),0,1) \
	    -D cmdkeys=$(if $(findstring nokeys,$*),0,1) \
	    -D transcript=$(if $(findstring noscript,$*),0,1) \
	    --bin $@ --lst $(@:.bin=.lst) --start 0 --end 0x7fff

menuconfig:
	@$(PY) tools/menuconfig.py

showconfig:
	@$(PY) tools/menuconfig.py --show

# the configured interpreter (TARGET=rex) or Z100.CO (TARGET=tpdd)
build: $(if $(filter tpdd,$(TARGET)),$(CO),$(INTERP))
	@echo "built $<"

stories: build/stories/far_side.z3

build/stories/%.z3: tests/stories/%.py tools/zstory.py
	@mkdir -p build/stories
	$(PY) $< $@

# always repackaged: MODEL, REX and STATUS pick different interpreters
package: build/stories/far_side.z3 $(INTERP) tools/z100pkg.py
	@rm -f build/rex/FARSD*.bx
	$(PKG) $< --interp $(INTERP) --name FARSD -o build/rex

game: $(INTERP)
	@test -n "$(GAME)" || (echo "usage: make GAME=story.z3 NAME=ZORK1 game" && false)
	$(PKG) $(GAME) --interp $(INTERP) $(if $(NAME),--name $(NAME)) -o build/rex

test: REX = 48
test: package
	$(RUNTEST) $(TESTS)

# The Infocom games aren't redistributable: point the variable at your own
# copy, e.g. make ZORK1=/path/to/zork1.dat test-zork1 (Zork I release 88).
# $(call game-test,target,variable (also the REX name),usual file name,test)
define game-test
$(1): REX = 48
$(1): $$(INTERP)
	@test -n "$$($(2))" || (echo "usage: make $(2)=/path/to/$(3) $(1)" && false)
	@rm -f build/rex/$(2)*.bx
	$$(PKG) $$($(2)) --interp $$(INTERP) --name $(2) -o build/rex
	$$(RUNTEST) tests/$(4).json
endef
$(eval $(call game-test,test-zork1,ZORK1,zork1.dat,zork1))
$(eval $(call game-test,test-hitch,HITCH,HITCHHIK.DAT,hitchhiker))
$(eval $(call game-test,test-zork2,ZORK2,ZORK2.DAT,zork2))
$(eval $(call game-test,test-zork3,ZORK3,ZORK3.DAT,zork3))
$(eval $(call game-test,test-lgop,LGOP,LEATHER.DAT,leather))

# TPDD version: Z100.CO, assembled to end just below MAXRAM
co: $(CO)

# always rebuilt: MODEL and STATUS pick different code
$(CO): src/z100.asm tools/asm85.py tools/z100co.py FORCE
	@test -z "$(IS200)" || (echo "the TPDD version is for the Model 100/102 and PC-8201A" && false)
	$(PY) tools/z100co.py src/z100.asm -o $@ --lst $(@:.CO=.lst) \
	    -D statusline=$(STATUS) -D debug=$(DEBUG) $(if $(IS8201),-D pc8201=1) \
	    -D fastscreen=$(FASTSCREEN) -D fastlcd=$(FASTLCD) -D cmdkeys=$(CMDKEYS) \
	    -D transcript=$(TRANSCRIPT)

# the disk holds Z100SV.DO from build/ and build/pc8201/ (those built)
disk: $(CO)
	@test -n "$(GAME)" || (echo "usage: make GAME=story.z3 NAME=ZORK1 DRIVE=1 disk" && false)
	@mkdir -p build/disks
	$(DISK) $(GAME) $(if $(NAME),--name $(NAME)) --drive $(DRIVE) \
	    -o build/disks/$(or $(NAME),story).pdd$(DRIVE)

split: $(CO)
	@test -n "$(GAME)" || (echo "usage: make GAME=story.z3 NAME=ZORK1 split" && false)
	$(DISK) $(GAME) $(if $(NAME),--name $(NAME)) --split build/disks/$(or $(NAME),story)
	cp $(SV) build/disks/$(or $(NAME),story)/

# the self-test story is 127K: too big for a TPDD1 disk, so TPDD2 and file mode
test-tpdd: $(CO) build/stories/far_side.z3
	@mkdir -p build/disks/files
	$(DISK) build/stories/far_side.z3 --name FARSD --drive 2 -o build/disks/FARSD.pdd2
	cp build/stories/far_side.z3 build/disks/files/FARSD.Z3
	cp $(SV) build/disks/files/
	rm -rf build/disks/split
	$(DISK) build/stories/far_side.z3 --name FARSD --split build/disks/split
	cp $(SV) build/disks/split/
	$(TPTEST) tests/far_side_tpdd2.json tests/far_side_tpddfile.json tests/far_side_tpddsplit.json

test-zork1-tpdd: $(CO)
	@test -n "$(ZORK1)" || (echo "usage: make ZORK1=/path/to/zork1.dat test-zork1-tpdd" && false)
	@mkdir -p build/disks/zfiles
	$(DISK) $(ZORK1) --name ZORK1 --drive 1 -o build/disks/ZORK1.pdd1
	$(DISK) $(ZORK1) --name ZORK1 --drive 2 -o build/disks/ZORK1.pdd2
	cp $(ZORK1) build/disks/zfiles/ZORK1.Z3
	cp $(SV) build/disks/zfiles/
	rm -rf build/disks/zsplit
	$(DISK) $(ZORK1) --name ZORK1 --split build/disks/zsplit
	cp $(SV) build/disks/zsplit/
	$(TPTEST) tests/zork1_tpdd1.json tests/zork1_tpdd2.json tests/zork1_tpddfile.json \
	    tests/zork1_tpddsplit.json tests/zork1_save_tpdd1.json tests/zork1_save_tpdd2.json \
	    tests/zork1_save_tpddfile.json tests/zork1_save_tpddsplit.json

clean:
	rm -rf build/z100-*.bin build/z100-*.lst build/stories build/rex/*.bx \
	    build/Z100.CO build/Z100.BA build/Z100.lst build/pc8201 build/disks

FORCE:

.PHONY: all menuconfig showconfig build stories package game test test-zork1 test-hitch test-zork2 test-zork3 test-lgop co disk split test-tpdd \
	test-zork1-tpdd clean FORCE
