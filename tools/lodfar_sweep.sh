#!/usr/bin/env bash
# Sweep the LOD distance cut (sdmc:/3ds/fnv/lodfar.txt) on Azahar.
#
# For each distance: launch, let the world settle, grab a screenshot, then read
# the steady-state perf windows out of fnvplat.log.  "off" removes the switch
# and is the reference the screenshots are diffed against.
#
# Usage: tools/lodfar_sweep.sh [dist ...]      (default: off 25000 20000 16000)
set -u

AZAHAR="/c/Program Files/Azahar/azahar.exe"
SDMC="/c/Users/vasya/AppData/Roaming/Azahar/sdmc/3ds"
FNV="$SDMC/fnv"
SHOT="C:/Users/vasya/AppData/Local/Temp/shot_game.ps1"
OUT="${OUT:-/tmp/lodfar}"
SETTLE="${SETTLE:-48}"

mkdir -p "$OUT"

run_one() {
    local tag="$1"
    taskkill //F //IM azahar.exe >/dev/null 2>&1
    sleep 2
    if [ "$tag" = "off" ]; then
        rm -f "$FNV/lodfar.txt"
    else
        echo "$tag" > "$FNV/lodfar.txt"
    fi
    rm -f "$FNV/fnvplat.log"
    "$AZAHAR" "C:\\Users\\vasya\\AppData\\Roaming\\Azahar\\sdmc\\3ds\\fnvload.3dsx" \
        >/dev/null 2>&1 &
    sleep "$SETTLE"
    powershell -NoProfile -ExecutionPolicy Bypass -File "$SHOT" >/dev/null 2>&1
    cp "C:/Users/vasya/AppData/Local/Temp/azahar_game.png" "$OUT/$tag.png" 2>/dev/null
    # Snapshot the log before the kill: the app exits after its world run and
    # Azahar relaunches it, which truncates fnvplat.log.
    cp "$FNV/fnvplat.log" "$OUT/$tag.log" 2>/dev/null
    taskkill //F //IM azahar.exe >/dev/null 2>&1
    sleep 1
    echo "== lodfar=$tag"
    grep "^perf:" "$OUT/$tag.log" 2>/dev/null \
        | sed 's/ /\n/g' \
        | grep -E "^(fps|frame_ms|gpu_ms|tris|draws)=" \
        | paste - - - - - | tail -3
}

for d in "${@:-off 25000 20000 16000}"; do
    run_one "$d"
done
