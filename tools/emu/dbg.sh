#!/bin/bash
# run emu.elf under qemu+gdb until it faults; print registers, backtrace (frame-pointer-less: stack scan), disassembly
cd /tmp/emu/w; export FNV_ROOT=/tmp/emu/w/root/
pkill -f 'qemu-arm.*emu.elf' 2>/dev/null
qemu-arm -cpu max -g 12345 ./emu.elf > run.out 2>&1 &
sleep 0.5
cat > gdbcmds <<'G'
set pagination off
set confirm off
target remote :12345
continue
info registers r0 r1 r2 r3 r4 r5 r6 r7 r8 r9 r10 r11 r12 sp lr pc
bt 12
x/12i $pc-24
echo \n-- stack words that look like code --\n
G
gdb-multiarch -q -batch -x gdbcmds emu.elf 2>&1 | grep -v '^\[' | head -${1:-60}
