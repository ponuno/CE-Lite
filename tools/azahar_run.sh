#!/usr/bin/env bash
# Run one Azahar benchmark pass and print the steady-state perf windows.
#
# Usage: tools/azahar_run.sh <tag> [switch ...]
#   Each switch is a file name created in sdmc:/3ds/fnv for the run and removed
#   afterwards.  A switch of the form name=value writes that value.
#
# The log is snapshotted before the kill: the app exits after its world run and
# Azahar relaunches it, which truncates fnvplat.log.
set -u

AZAHAR="/c/Program Files/Azahar/azahar.exe"
FNV="/c/Users/vasya/AppData/Roaming/Azahar/sdmc/3ds/fnv"
OUT="${OUT:-/tmp/runs}"
SETTLE="${SETTLE:-50}"

tag="$1"; shift
mkdir -p "$OUT"

taskkill //F //IM azahar.exe >/dev/null 2>&1
sleep 2
rm -f "$FNV"/*.txt.tmp
for sw in "$@"; do
    case "$sw" in
        *=*) printf '%s\n' "${sw#*=}" > "$FNV/${sw%%=*}" ;;
        *)   : > "$FNV/$sw" ;;
    esac
done
rm -f "$FNV/fnvplat.log"
"$AZAHAR" "C:\\Users\\vasya\\AppData\\Roaming\\Azahar\\sdmc\\3ds\\fnvload.3dsx" \
    >/dev/null 2>&1 &
sleep "$SETTLE"
cp "$FNV/fnvplat.log" "$OUT/$tag.log" 2>/dev/null
taskkill //F //IM azahar.exe >/dev/null 2>&1
sleep 1
for sw in "$@"; do rm -f "$FNV/${sw%%=*}"; done

echo "== $tag"
grep "^perf:" "$OUT/$tag.log" 2>/dev/null \
    | sed 's/ /\n/g' \
    | grep -E "^(fps|frame_ms|gpu_ms|cpu_update_ms|tris|draws)=" \
    | paste - - - - - -
