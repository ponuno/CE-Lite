#!/usr/bin/env python3
"""audit_vslots.py: virtual methods that the decompilation wrote as FREE functions (no `this`).

A vtable slot is called with `this` (ecx on x86, r0 on ARM). The decompilation often defines such a method as a free
`__stdcall` function and leaves `this` out: MSVC does not care (ecx is simply ignored), but on ARM every argument is shifted
by one register (bsniallocator.cpp: AllocateZeroedMemory read its size from *this, the vtable pointer).

This lists every function that is an entry of a vtable-like run in the exe's .rdata/.data (>= 3 consecutive pointers to function
starts of units.json) and whose decompiled symbol is a free function (MSVC mangling `@@YG`/`@@YA`, not a member `@@Q/@@U/@@A..`).

  python audit_vslots.py --exe FalloutNV.exe --units units.json [--min-run 3] > vslots.tsv
Output columns: function address, the symbol, slot index, table address, source file.
"""
import argparse, json, re, sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from dataextract import PE

FREE = re.compile(r'^\?[^@]+(?:@[^@]+)*@@Y[AG]')        # ?name@@YA... / ?name@ns@@YG...: not a member


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--exe', required=True)
    ap.add_argument('--units', required=True)
    ap.add_argument('--min-run', type=int, default=3)
    a = ap.parse_args()
    pe = PE(a.exe)
    sym, src = {}, {}
    for u in json.load(open(a.units))['units']:
        for f in u['functions']:
            ad = int(f['address'], 16)
            sym[ad] = f['symbol']
            src[ad] = u['source']
    rows, seen = [], set()
    for name in ('.rdata', '.data'):
        s = pe.section(name)
        if not s:
            continue
        d = pe.image(s)
        n = len(d) // 4
        words = [int.from_bytes(d[4 * i:4 * i + 4], 'little') for i in range(n)]
        i = 0
        while i < n:
            j = i
            while j < n and words[j] in sym:      # a run of pointers to functions the decompilation defines
                j += 1
            if j - i >= a.min_run:
                for k in range(i, j):
                    f = words[k]
                    if FREE.match(sym[f]) and (f, i) not in seen:
                        seen.add((f, i))
                        rows.append((f, sym[f], k - i, s['va'] + 4 * i, src[f]))
                i = j
            else:
                i += 1
    best = {}
    for f, sy, slot, tab, sr in rows:     # one line per function: its first appearance
        best.setdefault(f, (sy, slot, tab, sr))
    for f in sorted(best):
        sy, slot, tab, sr = best[f]
        print('%08x\t%s\t%d\t%08x\t%s' % (f, sy, slot, tab, sr))
    print('# %d functions' % len(best), file=sys.stderr)


if __name__ == '__main__':
    main()
