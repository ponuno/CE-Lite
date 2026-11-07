#!/usr/bin/env python3
"""vtstores.py --exe FalloutNV.exe --out vtstores.tsv

Finds every place in the exe code that holds the address of a vtable (a table with RTTI): in a constructor that is the
store of the vtable pointer into the object. An absolute address in code is a relocation site (.reloc), so the code bytes
are not read at all (they may be encrypted by the Steam wrapper); the offset of the vtable inside the object comes from
its RTTI (complete object locator).
Output (tab separated): site  this_offset  vtable  rtti_name  (addresses in hex)
Only addresses are written, no game data. Runs on your machine, takes a few seconds. Python 3, no packages."""
import argparse
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--exe', required=True)
    ap.add_argument('--out', default='vtstores.tsv')
    a = ap.parse_args()
    from dataextract import PE
    pe = PE(a.exe)
    text = [s for s in pe.sections if s['flags'] & 0x20000000]   # IMAGE_SCN_MEM_EXECUTE
    if not text:
        sys.exit('no executable section')
    lo = min(s['va'] for s in text); hi = max(s['va'] + max(s['vsize'], s['rsize']) for s in text)

    def vtable_name(vt):
        col = pe.u32(vt - 4)
        if not col or pe.off(col) is None or pe.u32(col) != 0:
            return None
        td = pe.u32(col + 12)
        if not td or pe.off(td + 8) is None:
            return None
        n = pe.cstr(td + 8)
        return (n, struct.unpack('<i', struct.pack('<I', pe.u32(col + 4)))[0]) if n.startswith('.?A') else None

    rows = []; n_text = 0
    for site in pe.relocs():
        if not lo <= site < hi:
            continue
        n_text += 1
        vt = pe.u32(site)
        if vt is None or pe.off(vt) is None:
            continue
        r = vtable_name(vt)
        if not r:
            continue
        rows.append((site, r[1], vt, r[0]))
    rows.sort()
    with open(a.out, 'w') as f:
        for site, off, vt, nm in rows:
            f.write('%08x\t%d\t%08x\t%s\n' % (site, off, vt, nm))
    print('code relocations: %d, of them vtable addresses: %d, written to %s' % (n_text, len(rows), a.out))
    if len(rows) < 3000:
        print('few vtable stores found: the code section may be encrypted (then only this number matters to me, send it anyway)')


if __name__ == '__main__':
    main()
