#!/bin/bash
# relink emu.elf from current obj/ + src/ (after changes)
cd /tmp/emu/w
CC=arm-linux-gnueabihf-gcc
ARCH="-march=armv6k -marm -mfpu=vfp -mfloat-abi=hard"
CF="$ARCH -O1 -g -std=gnu11 -w -Isrc"
for f in core sync thread timemem file misc msvcrt crt init shims imports os_posix; do $CC $CF -c src/$f.c -o build/$f.o || exit 1; done
rm -f libfnvplat.a; arm-linux-gnueabihf-ar rcs libfnvplat.a $(ls build/*.o | grep -v imports.o)
$CC $CF -c emu_main.c -o main.o
LIBS="$($CC $ARCH -print-file-name=libc.a) $($CC $ARCH -print-file-name=libm.a) $($CC $ARCH -print-libgcc-file-name) $($CC $ARCH -print-file-name=libpthread.a)"
ls obj/*.o > objs.txt
python3 tools/gen_named_traps.py --nm arm-none-eabi-nm --tls inputs/tls_own.txt --provided inputs/aliases.ld fnv_data.ld data_alias.ld --out named_traps.s @objs.txt fnv_data.o tls_own.o libfnvplat.a main.o $LIBS >/dev/null || exit 1
arm-none-eabi-as -march=armv6k named_traps.s -o named_traps.o || exit 1
$CC -static $ARCH -Wl,--no-warn-mismatch -Wl,-Map,emu.map main.o stubs_emu.o @objs.txt fnv_data.o tls_own.o build/imports.o named_traps.o libfnvplat.a fnv_data.ld data_alias.ld inputs/aliases.ld -lm -lpthread -o emu.elf 2>&1 | grep -v warning > link.log; true
