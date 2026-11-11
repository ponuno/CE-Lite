#!/bin/bash
# Sweep the sub-pixel cull threshold and record the canonical route for each
# value.  One Azahar instance at a time: two corrupt the log and crash.
set -u
SDMC="/c/Users/vasya/AppData/Roaming/Azahar/sdmc/3ds/fnv"
AZ="/c/Program Files/Azahar/azahar.exe"
OUT="$SDMC/cull-sweep.txt"
: > "$OUT"

for px in 2 6 12 24; do
    taskkill //F //IM azahar.exe >/dev/null 2>&1
    sleep 2
    printf '%s\n' "$px" > "$SDMC/lodpx.txt"
    : > "$SDMC/fnvplat.log"
    "$AZ" "C:\\Users\\vasya\\AppData\\Roaming\\Azahar\\sdmc\\3ds\\fnvload.3dsx" >/dev/null 2>&1 &
    ok=0
    for i in $(seq 1 100); do
        sleep 5
        if grep -q "worldonly: done" "$SDMC/fnvplat.log" 2>/dev/null; then
            ok=1
            break
        fi
    done
    taskkill //F //IM azahar.exe >/dev/null 2>&1
    sleep 2
    cp "$SDMC/fnvplat.log" "$SDMC/fnvplat.log.cull-$px"
    if [ "$ok" = "1" ]; then
        echo "=== cull_px=$px" >> "$OUT"
        grep "world: submit avg" "$SDMC/fnvplat.log" >> "$OUT"
        grep -o "fps=[0-9.]* frame_ms=[0-9.]* worst_ms=[0-9.]* low1_fps=[0-9.]* cpu_update_ms=[0-9.]* cpu_draw_ms=[0-9.]* gpu_ms=[0-9.]*" "$SDMC/fnvplat.log" >> "$OUT"
    else
        echo "=== cull_px=$px TIMEOUT" >> "$OUT"
    fi
    echo "" >> "$OUT"
done
echo "SWEEP DONE" >> "$OUT"
