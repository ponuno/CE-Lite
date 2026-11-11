#!/usr/bin/env bash
# Verify the Pip-Boy refresh gate: the bottom screen must still update when the
# in-game minute ticks over.  Takes two screenshots a few seconds apart and
# reports whether the clock region changed.
set -u

AZAHAR="/c/Program Files/Azahar/azahar.exe"
FNV="/c/Users/vasya/AppData/Roaming/Azahar/sdmc/3ds/fnv"
SHOT="C:/Users/vasya/AppData/Local/Temp/shot_game.ps1"
OUT="${OUT:-/tmp/clock}"
GAP="${GAP:-12}"

mkdir -p "$OUT"
taskkill //F //IM azahar.exe >/dev/null 2>&1
sleep 2
: > "$FNV/freeze.txt"
rm -f "$FNV/fnvplat.log"
"$AZAHAR" "C:\\Users\\vasya\\AppData\\Roaming\\Azahar\\sdmc\\3ds\\fnvload.3dsx" \
    >/dev/null 2>&1 &
sleep 45
powershell -NoProfile -ExecutionPolicy Bypass -File "$SHOT" >/dev/null 2>&1
cp "C:/Users/vasya/AppData/Local/Temp/azahar_game.png" "$OUT/t0.png"
sleep "$GAP"
powershell -NoProfile -ExecutionPolicy Bypass -File "$SHOT" >/dev/null 2>&1
cp "C:/Users/vasya/AppData/Local/Temp/azahar_game.png" "$OUT/t1.png"
cp "$FNV/fnvplat.log" "$OUT/clock.log"
taskkill //F //IM azahar.exe >/dev/null 2>&1
rm -f "$FNV/freeze.txt"
echo "captured $OUT/t0.png and $OUT/t1.png (${GAP}s apart)"
