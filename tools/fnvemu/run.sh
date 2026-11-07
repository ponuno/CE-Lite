#!/bin/bash
# usage: ./run.sh <game root> [stage]
#   <game root>: the same folder as sdmc:/3ds/fnv on the SD card (Data/, Fallout.ini, ...), e.g. a copy on the PC
#                or the SD card itself (/mnt/e/3ds/fnv).  Keep it on a Windows drive (/mnt/c, /mnt/d...): file names
#                there are case-insensitive, as the game expects.
#   stage:       3 (default) = up to LoadDataFiles; 2 = stop after the unit constructors
# Writes report.txt (send it) and run.log (the full log).
K="$(cd "$(dirname "$0")" && pwd)"; W="$K/work"
ROOT="${1:?game root folder}"; ROOT="${ROOT%/}/"
[ -f "$W/emu.elf" ] || { echo "run ./build.sh first"; exit 1; }
export FNV_ROOT="$ROOT" FNVEMU_STAGE="${2:-3}"
TMO="${FNVEMU_TIMEOUT:-900}"; PORT=$((20000 + RANDOM % 20000))
pkill -f "qemu-arm.*emu.elf" 2>/dev/null
cd "$W"
qemu-arm -cpu max -g $PORT ./emu.elf 2> "$K/run.log" &
QPID=$!
sleep 0.5
cat > gdbcmds <<G
set pagination off
set confirm off
set print thread-events off
handle SIGABRT nostop noprint pass
target remote :$PORT
continue
echo \n=== registers ===\n
info registers r0 r1 r2 r3 r4 r5 r6 r7 r8 r9 r10 r11 r12 sp lr pc cpsr
echo \n=== backtrace ===\n
bt 24
echo \n=== all threads ===\n
thread apply all bt 8
echo \n=== code at pc ===\n
python
import gdb
try:
    gdb.execute('x/16i \$pc-32')
except Exception as e:
    print('(cannot read code at pc: %s)' % e)
end
echo \n=== stack ===\n
python
import gdb
try:
    gdb.execute('x/320xw \$sp')
except Exception as e:
    print('(cannot read stack: %s)' % e)
end
echo \n=== memory behind registers ===\n
python
import gdb, struct
inf = gdb.selected_inferior()
for r in ['r0','r1','r2','r3','r4','r5','r6','r7','r8']:
    try:
        v = int(gdb.parse_and_eval('\$' + r)) & 0xffffffff
    except Exception:
        continue
    if v < 0x10000:
        continue
    try:
        w = struct.unpack('<8I', bytes(inf.read_memory(v, 32)))
    except Exception:
        continue
    try:
        sy = gdb.execute('info symbol 0x%x' % v, to_string=True).strip()
    except Exception:
        sy = '?'
    print('%s = 0x%x  [%s]' % (r, v, sy))
    print('    ' + ' '.join('%08x' % x for x in w))
    p = w[0]
    if p >= 0x10000:
        try:
            w2 = struct.unpack('<10I', bytes(inf.read_memory(p, 40)))
            try:
                sy2 = gdb.execute('info symbol 0x%x' % p, to_string=True).strip()
            except Exception:
                sy2 = '?'
            print('    *%s = 0x%x [%s]: ' % (r, p, sy2) + ' '.join('%08x' % x for x in w2))
        except Exception:
            pass
end
echo \n=== strings with % near sp ===\n
python
import gdb
inf = gdb.selected_inferior()
sp = int(gdb.parse_and_eval('\$sp'))
seen = set()
try:
    mem = bytes(inf.read_memory(sp, 4096))
except Exception:
    mem = b''
import struct
for i in range(0, len(mem) - 3, 4):
    v = struct.unpack('<I', mem[i:i+4])[0]
    if v < 0x10000 or v in seen: continue
    seen.add(v)
    try:
        b = bytes(inf.read_memory(v, 96)).split(b'\\0')[0]
    except Exception:
        continue
    if b'%' in b and all(32 <= c < 127 for c in b) and len(b) > 2:
        print("sp+0x%x -> 0x%x: %s" % (i, v, b.decode()))
end
G
START=$(date +%s)
gdb-multiarch -q -batch -x gdbcmds emu.elf > "$W/gdb.out" 2>&1 &
GPID=$!
while kill -0 $GPID 2>/dev/null; do
  sleep 2
  if [ $(( $(date +%s) - START )) -ge $TMO ]; then echo "timeout ${TMO}s: interrupting (hang?)"; echo "TIMEOUT ${TMO}s" >> "$K/run.log"; kill -INT $GPID; sleep 15; break; fi
done
wait $GPID 2>/dev/null
kill $QPID 2>/dev/null
python3 "$K/tools/report.py" "$W/emu.elf" "$K/run.log" "$W/gdb.out" $(( $(date +%s) - START )) > "$K/report.txt"
echo "--- report.txt (send this file) ---"; head -28 "$K/report.txt"; echo "..."; echo "(send the whole file: cp $K/report.txt /mnt/c/Users/<you>/Downloads/)"
