#!/bin/bash
# add the newly compiled units (res10.tsv rc==0) to the object map, restitch into stitch20, refresh emulator obj/
set -e
cp /tmp/claude-0/fix/objmap9.tsv /tmp/claude-0/fix/objmap10.tsv
awk -F'\t' '$2==0 && $3!=""{print $1"\t"$3}' /tmp/claude-0/fix/res10.tsv >> /tmp/claude-0/fix/objmap10.tsv
wc -l /tmp/claude-0/fix/objmap10.tsv
cd /home/claude
python3 tools/stitch/stitch.py --decomp ext/fnv_decomp --objmap /tmp/claude-0/fix/objmap10.tsv --out /tmp/claude-0/stitch20 --apply > /tmp/claude-0/stitch20.log 2>&1
tail -3 /tmp/claude-0/stitch20.log
