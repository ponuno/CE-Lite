#!/bin/sh
# --scan-initterm finds the table that a start-up call _initterm(begin, end) walks.
# Needs clang and lld-link.
set -e
cd "$(dirname "$0")"
clang --target=i686-pc-windows-msvc -O1 -c t_init.c -o t_init.obj
lld-link /entry:entry /subsystem:console /nodefaultlib /base:0x400000 /merge:.bss=.data /out:t_init.exe t_init.obj
out=$(python3 ../dataextract.py --exe t_init.exe --scan-initterm)
echo "$out"
echo "$out" | grep -q ' 2 /    4 ' && echo "initterm scan: ok"
