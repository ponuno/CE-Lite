#!/usr/bin/env python3
"""Reject 3DS builds in which game traps replace the host runtime or its data."""
import argparse
import subprocess


def symbols(nm, path):
    result = subprocess.run([nm, '-P', path], check=True, capture_output=True, text=True)
    return {p[0]: p[1:] for line in result.stdout.splitlines() if len(p := line.split()) >= 3}


def verify(elf, traps):
    functions = ('initSystem', 'gfxInitDefault', 'consoleInit', 'aptMainLoop',
                 '__libc_init_array', 'osSetSpeedupEnable')
    data = ('__system_argc', '__system_argv', '__data_start', '__bss_start__', '__bss_end__',
            '__end__', '__exidx_start', '__exidx_end', '__init_array_start', '__init_array_end')
    # Game functions that must come from platform/src/shims.c, not from the weak unit body they replace.
    strong = ('__fnv_F_0089f4e0',)   # PlayerCharacter::GetGrabObject, null-player safe
    errors = []
    for name in functions + data:
        if name in traps:
            errors.append(name + ': must not be supplied by named_traps.o')
        if name not in elf:
            errors.append(name + ': missing from ELF')
        elif name in data and elf[name][0].upper() not in ('A', 'B', 'D', 'R'):
            errors.append(name + ': runtime data resolves to ' + elf[name][0])
    for name in strong:
        if name not in elf or elf[name][0] != 'T':
            errors.append(name + ': shim did not override the weak unit body')
    for name in ('?gHungerStageCount~~3IA', '?gHungerStages~~3PAPAVBGSHungerStage~~A'):
        if name not in elf or elf[name][0].upper() not in ('B', 'D', 'V'):
            errors.append(name + ': game global has no data storage')
    if errors:
        raise ValueError('\n'.join(errors))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--nm', required=True)
    ap.add_argument('--elf', required=True)
    ap.add_argument('--traps', required=True)
    args = ap.parse_args()
    verify(symbols(args.nm, args.elf), symbols(args.nm, args.traps))
    print('boot audit: runtime functions, linker bounds and Hunger globals OK')


if __name__ == '__main__':
    main()
