#!/usr/bin/env python3
"""ctor_vtables.py --units units.json --vt vt.pkl --out ctorvt.tsv
Joins the exe's constructor symbols (units.json: ??0<Class>@@QAE... -> address) with the vtables found through RTTI
(vt.pkl from rtti_scan.py: RTTI name -> [(offset in object, vtable address)]). Output: ctor address, offset, vtable, rtti name."""
import argparse, json, pickle, re

a = argparse.ArgumentParser()
a.add_argument('--units', required=True); a.add_argument('--vt', required=True); a.add_argument('--out', required=True)
a = a.parse_args()
(vt,) = pickle.load(open(a.vt, 'rb'))
syms = {}
def walk(o):
    if isinstance(o, dict):
        for k, v in o.items():
            if isinstance(k, str) and k.startswith('?') and isinstance(v, str) and v.startswith('0x'): syms[k] = int(v, 16)
            else: walk(v)
    elif isinstance(o, list):
        for x in o: walk(x)
walk(json.load(open(a.units))['units'])
rows = []; seen = set(); miss = 0
for n, addr in sorted(syms.items(), key=lambda kv: kv[1]):
    m = re.match(r'^\?\?0(.+?)@@(?:QAE|QAA|IAE|AAE|IAA|AAA|E|Q)', n)
    if not m: continue
    cls = m.group(1)
    for pre in ('.?AV', '.?AU'):
        key = pre + cls + '@@'
        if key in vt:
            if addr in seen: break
            seen.add(addr)
            for off, v in sorted(vt[key]):
                rows.append((addr, off, v, key))
            break
    else:
        miss += 1
with open(a.out, 'w') as f:
    for addr, off, v, key in rows:
        f.write('%08x\t%d\t%08x\t%s\n' % (addr, off, v, key))
print('%d ctors with vtables, %d rows, %d ctor symbols without RTTI vtable' % (len(seen), len(rows), miss))
