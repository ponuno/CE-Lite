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

## triage.py: one report -> the next thing to look at

`python3 tools/emu/triage.py ~/fnvemu/report.txt` maps every address in a report to the function, unit and
`@fnv` comment from `units.json`/the decompilation, classifies the fault (weak udf trap, null/bad pointer,
Free/destructor chain), prints the backtrace with exe addresses, the caller's instructions around the fault,
MISSING entries, and suggestions. Paths are found automatically (`FNV_UNITS`, `FNV_DECOMP`, `FNV_ELF`,
`FNV_TRAPS` override them).

- `--baseline old.txt` shows what changed since an older report (fault and MISSING diff).
- `--json` for machine processing.
- `--no-disasm` if an ARM objdump is not available.

The exe address is taken from the `__fnv_F_xxxxxxxx` name in the report, so the runtime layout of `emu.elf`
does not matter.

## luma_dump.py: console crash dump -> symbols

`python tools/emu/luma_dump.py H:/luma/dumps/arm11/crash_dump_XXXXXXXX.dmp fnvload.elf`
parses the Luma3DS ARM11 dump (`0xDEADC0DE 0xDEADCAFE`), prints the registers,
the ARM/Thumb code window around `pc`, and the stack words that land inside a
function of the matching ELF. The ELF and dump must come from the same build
(check the `fnvload build ...` line in `fnvplat.log`); `nm -S` supplies the
function sizes, so random heap words are not printed. Add `--stack` to show
every word.

## audit_symbols.py: the same address under many names

`python3 tools/stitch/audit_symbols.py units.json --elf work/emu.elf --traps named_traps.s` groups
`units.json` by address and reports the binding bugs that cause whole families of crashes:

- `def/ref-mismatch` -- the address has one definition and a binding to a different function
  (0x00402d50: AlchemyItem destructor vs `BaseFormComponent::Free`);
- `no-arg-vs-arg` -- a no-argument and an argument-taking declaration share one address, so the no-arg caller
  leaves `r1` stale (0x00629ab0 `FaceGenCoordinateValue::FUN_00629ab0`);
- `no-definition`/`weak-trap` -- a header-unit getter with no compiled definition (0x005d8a70, 0x007af430,
  0x008d8520); these become named udf traps;
- `many-aliases` -- a folded getter used by many classes; verify the offset once and add one shim.

Use `--from-report report.txt` to audit only the addresses on the current crash path, and `--out audit.md`
for the full table sorted by severity. This turns a 16k-row audit into a handful of rows that matter now.

## When it does not crash but does not finish

The loader's log is silent between the last MISSING line and the next event, so a hang cannot be located
from it. `tools/fnvemu/emu_main.c` (the emulator copy) has an opt-in PC/syscall sampler:

    FNVEMU_PC=1 ./run.sh /path/to/game

Every 2 s it appends a line such as

    PC sample: 0xa3f5c8 x58 0xa0b926 x6 | syscall: 0x3 x57 0xf0 x11 | read: fd=3/0x10000 x57

`python3 tools/emu/pc_hist.py ~/fnvemu/run.log --elf ~/fnvemu/work/emu.elf` aggregates those
lines, maps the runtime PC through `nm`/`units.json`, and prints the hottest PCs plus the syscall mix
(`read`, `clock_nanosleep`, `futex`, ...). A dominant game PC means a loop; a dominant
`clock_nanosleep`/`futex` means the process is waiting on a timer/lock/task, not spinning.

The sampler is emulator-only (it is inside `#if defined(__linux__) && defined(__arm__)`) and off unless
`FNVEMU_PC` is set; it adds a SIGALRM and a logging thread, so use it for diagnosis, not for the normal run.


