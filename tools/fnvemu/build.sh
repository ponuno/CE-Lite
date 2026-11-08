#!/bin/bash
# usage: ./build.sh /mnt/c/msys64/home/<you>/Downloads/fnvload/fnvload
# takes the stitched objects and YOUR fnv_data.o / fnv_data.ld from the fnvload folder (after a normal `make` there)
# and links emu.elf (ARM Linux, static) for qemu-arm.  Nothing leaves your machine.
set -e
F="${1:?path to the fnvload folder}"
K="$(cd "$(dirname "$0")" && pwd)"; W="$K/work"
CC=arm-linux-gnueabihf-gcc; P=arm-linux-gnueabihf-
for f in fnv_data.o fnv_data.ld data_alias.ld inputs/aliases.ld inputs/tls_own.txt .initobjs.done .fixobjs.done; do
  [ -e "$F/$f" ] || { echo "missing $F/$f: run make data + make in the fnvload folder first"; exit 1; }
done
mkdir -p "$W/obj" "$W/build"
echo "copying objects..."
rm -f "$W"/obj/*.o; cp "$F"/obj/*.o "$W/obj/"
# the units' own global constructors must not run from .init_array before the exe start-up code (plat_run_unit_ctors runs them
# from main). The fnvload Makefile renames the section once; do it here again for any object that still has one (idempotent).
for o in "$W"/obj/*.o; do
  if ${P}objdump -h "$o" 2>/dev/null | grep -q '\.init_array'; then ${P}objcopy --rename-section .init_array=fnv_unit_init,alloc,load,data,contents "$o"; echo "  renamed .init_array in $(basename $o)"; fi
done
cp "$F/fnv_data.o" "$F/fnv_data.ld" "$F/data_alias.ld" "$W/"; cp "$F/inputs/aliases.ld" "$F/inputs/tls_own.txt" "$W/"
cd "$W"
ARCH="-march=armv6k -marm -mfpu=vfp -mfloat-abi=hard"
CF="$ARCH -O1 -g -std=gnu11 -w -DFNV_EMU -I$K/src"
echo "compiling the platform..."
for f in core sync thread timemem file misc msvcrt crt init shims imports os_posix; do $CC $CF -c "$K/src/$f.c" -o build/$f.o; done
rm -f libfnvplat.a; ${P}ar rcs libfnvplat.a $(ls build/*.o | grep -v imports.o)
$CC $CF -c "$K/emu_main.c" -o main.o
$CC $CF -c "$K/stubs_emu.c" -o stubs_emu.o
python3 "$K/tools/gen_tls_stubs.py" tls_own.txt tls_own.s && ${P}as -march=armv6k tls_own.s -o tls_own.o
LIBS="$($CC $ARCH -print-file-name=libc.a) $($CC $ARCH -print-file-name=libm.a) $($CC $ARCH -print-libgcc-file-name) $($CC $ARCH -print-file-name=libpthread.a)"
ls obj/*.o > objs.txt
echo "named traps..."
python3 "$K/tools/gen_named_traps.py" --nm ${P}nm --tls tls_own.txt --provided aliases.ld fnv_data.ld data_alias.ld --out named_traps.s \
    @objs.txt fnv_data.o tls_own.o build/imports.o libfnvplat.a main.o stubs_emu.o $LIBS > /dev/null
${P}as -march=armv6k named_traps.s -o named_traps.o
echo "linking..."
$CC -static $ARCH -Wl,--no-warn-mismatch -Wl,--wrap=__fnv_F_00401170 -Wl,--wrap=__fnv_F_008a1760 -Wl,--wrap=__fnv_F_00445a10 -Wl,--wrap=__fnv_F_00410020 -Wl,--wrap=__fnv_F_005f0b00 -Wl,-Map,emu.map main.o stubs_emu.o build/shims.o @objs.txt fnv_data.o tls_own.o build/imports.o named_traps.o \
    libfnvplat.a fnv_data.ld data_alias.ld aliases.ld -lm -lpthread -o emu.elf 2> link.log || { grep -v warning link.log | head -30; exit 1; }
grep -v -i warning link.log | head -5 || true
echo "built $W/emu.elf"
