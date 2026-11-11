#!/usr/bin/env bash
# Visual A/B on Azahar with the camera pinned (freeze.txt).
#
# Usage: tools/azahar_shot.sh <tag> [switch ...]
# Writes $OUT/<tag>.png and $OUT/<tag>.log.  Because freeze.txt pins the camera
# to its spawn pose, two runs of the same build produce the same view, so a
# pixel diff between them isolates the rendering change under test.
set -u

AZAHAR="/c/Program Files/Azahar/azahar.exe"
FNV="/c/Users/vasya/AppData/Roaming/Azahar/sdmc/3ds/fnv"
SHOT="C:/devkitPro/msys2/tmp/shot2.ps1"
OUT="${OUT:-/tmp/shots}"
SETTLE="${SETTLE:-45}"

tag="$1"; shift
mkdir -p "$OUT"

taskkill //F //IM azahar.exe >/dev/null 2>&1
sleep 2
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
powershell -NoProfile -ExecutionPolicy Bypass -File "$SHOT" \
    -OutTop "$(cygpath -w "$OUT/$tag.top.png")" \
    -OutBot "$(cygpath -w "$OUT/$tag.bot.png")" >/dev/null 2>&1
cp "$FNV/fnvplat.log" "$OUT/$tag.log" 2>/dev/null
taskkill //F //IM azahar.exe >/dev/null 2>&1
sleep 1
for sw in "$@"; do rm -f "$FNV/${sw%%=*}"; done

echo "== $tag"
grep "^perf:" "$OUT/$tag.log" 2>/dev/null \
    | sed 's/ /\n/g' \
    | grep -E "^(fps|frame_ms|gpu_ms|tris)=" \
    | paste - - - -
