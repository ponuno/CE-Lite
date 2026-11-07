#!/bin/bash
# usage: cycle.sh <n> src/path1.cpp [src/path2.cpp...]  -> recompile units, restitch into /tmp/claude-0/stitch<n>, update emulator obj/, relink
set -e
N=$1; shift; echo "prev will be:"
cd /home/claude/ext/fnv_decomp
for s in "$@"; do
  o=/tmp/claude-0/fix/objms9/$(echo $s | sed 's|[/ ]|_|g').o
  python3 /home/claude/tools/decompcc/decompcc.py $s --out $o 2>&1 | grep -E 'error|FAIL' | head -5 || true
  [ -s $o ] || { echo "no object for $s"; exit 1; }
done
cd /home/claude
PREV=$(find /tmp/claude-0 -maxdepth 1 -type d -name "stitch[0-9]*" | sort -V | tail -1)
python3 tools/stitch/stitch.py --decomp ext/fnv_decomp --objmap /tmp/claude-0/fix/objmap9.tsv --out /tmp/claude-0/stitch$N --apply > /tmp/claude-0/stitch$N.log 2>&1
cd /tmp/claude-0
CH=$(for f in stitch$N/obj/*.o; do b=$(basename $f); cmp -s $f $PREV/obj/$b || echo $b; done)
echo "changed: $CH"
echo "$CH" > /tmp/claude-0/changed_$N.txt
for b in $CH; do
  cp stitch$N/obj/$b /tmp/emu/w/obj/$b
  if grep -q "obj/$b" /tmp/emu/w/inputs/init_objs.txt; then arm-none-eabi-objcopy --rename-section .init_array=fnv_unit_init,alloc,load,data,contents /tmp/emu/w/obj/$b; fi
  python3 /tmp/emu/w/tools/fix_sections.py /tmp/emu/w/obj/$b > /dev/null
done
/tmp/emu/w/rebuild.sh
