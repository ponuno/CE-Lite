# emu: fnvload under qemu-arm (Linux, armv6k objects, glibc static)

Runs the same stitched objects + platform layer (os_posix.c) as the 3DS build, in user-mode qemu, so crashes can be found
without the console. Needs: gcc-arm-none-eabi, gcc-arm-linux-gnueabihf, qemu-user, gdb-multiarch (apt).

Layout (/tmp/emu/w): obj/ (stitched objects, with the init_array rename + fix_sections.py applied), inputs/, tools/, src/ (platform copy:
init.c has the unit-ctor runner unconditional and no __libc_init_array override), fnv_data.o + fnv_data.ld (from the user's `make data`:
they contain data from the exe: never publish them), emu_main.c (stages 0, 1a, 1b, 2, then stage 3 experiments).
  rebuild.sh   relink emu.elf (platform + named traps + link)
  dbg.sh       run under qemu+gdb until the first fault: registers, backtrace, disassembly around PC
  cycle.sh N src/x.cpp...   recompile units, restitch (2 min) into /tmp/claude-0/stitch<N>, update obj/, rebuild
Differences from the console: qemu -cpu max (glibc needs more than ARM11), so alignment faults of ARM11 are not reproduced;
os_posix.c instead of libctru; linker-defined names (__init_array_start, __start_*, _end...) must not get named traps
(gen_named_traps.py RUNTIME_PREFIXES in the emulator copy).
