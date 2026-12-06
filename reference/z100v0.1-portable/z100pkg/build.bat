hex2inc ..\z100asm\z100.hex interp.h interp
@if errorlevel 1 goto end
gcc z100pkg.c -o z100pkg
@:end
