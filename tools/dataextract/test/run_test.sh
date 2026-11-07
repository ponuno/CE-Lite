#!/bin/sh
# Synthetic end-to-end test: a small x86 PE (clang + lld-link) -> dataextract -> ARM link -> check every pointer.
# Needs: clang, lld-link, llvm-dlltool (LLVM), arm-none-eabi-gcc (devkitARM or any), python3. ARMGCC=prefix of the ARM gcc.
set -e
cd "$(dirname "$0")"
ARMGCC=${ARMGCC:-arm-none-eabi}
llvm-dlltool -m i386 -d k.def -l k.lib -k
clang --target=i686-pc-windows-msvc -O1 -c t.c -o t.obj
lld-link /entry:entry /subsystem:console /nodefaultlib /base:0x400000 /dynamicbase /merge:.bss=.data /merge:.tls\$=.tls /out:t.exe t.obj k.lib
python3 ../dataextract.py --exe t.exe --units units.json --needed data_refs.tsv --decomp-data data_defs.tsv --decomp-funcs func_defs.tsv --out fnv_data.o
clang --target=armv6k-none-eabihf -mcpu=mpcore -mfpu=vfp2 -mfloat-abi=hard -O2 -c arm.c -o arm.o
$ARMGCC-gcc -march=armv6k -mfloat-abi=hard -mfpu=vfp -nostdlib -Wl,--gc-sections arm.o fnv_data.o fnv_data.ld -o out.elf
ARMGCC=$ARMGCC python3 verify.py
