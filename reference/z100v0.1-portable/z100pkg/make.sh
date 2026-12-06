cc hex2inc.c -o hex2inc 
./hex2inc ../z100asm/z100.hex interp.h interp \
    && cc z100pkg.c -o z100pkg

