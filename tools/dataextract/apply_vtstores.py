#!/usr/bin/env python3
"""apply_vtstores.py --src <fork>/src --table vtstores.tsv [--dry] [--list changed.txt]

The decompilation's constructors rely on the compiler to store the vtable pointer(s); the compiler builds its own vtables
(often one slot for a stand-in class), but the exe's data holds the real ones. For every constructor definition whose address
has vtable stores in the table (from vtstores.py), insert the stores at the start of the body:
    *(void**)((char*)this + off) = (void*)&fnv_<vtable>;     (global `extern int fnv_<vtable>;` at the top of the file)
stitch turns fnv_<8 hex> into __fnv_D_<address> and dataextract provides the exe's bytes. Idempotent."""
import argparse
import bisect
import collections
import os
import re
import sys

FNV = re.compile(r'^\s*//\s*@fnv\s+0x([0-9a-fA-F]{8})\s*$')
SIG = re.compile(r'([A-Za-z_]\w*(?:::[A-Za-z_]\w*)*)::(~?[A-Za-z_]\w*)\s*\(')
MARK = '// fnv-vtstores'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--src', required=True)
    ap.add_argument('--table', required=True)
    ap.add_argument('--dry', action='store_true')
    ap.add_argument('--list', default='')
    a = ap.parse_args()
    sites = []
    for ln in open(a.table):
        p = ln.rstrip('\n').split('\t')
        if len(p) >= 4:
            sites.append((int(p[0], 16), int(p[1]), int(p[2], 16), p[3]))
    files = []
    for dp, _, fs in os.walk(a.src):
        for f in fs:
            if f.endswith('.cpp'):
                files.append(os.path.join(dp, f))
    # pass 1: every function address in the fork (to attribute a store site to its function)
    all_addr = set()
    texts = {}
    for p in files:
        t = open(p, encoding='utf-8', errors='replace').read()
        texts[p] = t
        for m in re.finditer(r'^\s*//\s*@fnv\s+0x([0-9a-fA-F]{8})\s*$', t, re.M):
            all_addr.add(int(m.group(1), 16))
    order = sorted(all_addr)
    stores = collections.defaultdict(dict)    # func -> {offset: (vtable, name)}  (the last store per offset wins)
    for site, off, vt, nm in sites:
        i = bisect.bisect_right(order, site) - 1
        if i < 0 or site - order[i] > 0x600:
            continue
        stores[order[i]][off] = (vt, nm)
    changed = []; n_ctor = 0
    for p, t in texts.items():
        lines = t.split('\n')
        out = []; need = set(); i = 0; touched = False
        while i < len(lines):
            m = FNV.match(lines[i])
            addr = int(m.group(1), 16) if m else None
            if m and addr in stores:
                # signature: the next non-comment lines up to the opening brace
                j = i + 1
                while j < len(lines) and lines[j].lstrip().startswith('//'):
                    j += 1
                k = j; sig = ''
                while k < len(lines) and '{' not in lines[k] and k < j + 6:
                    sig += lines[k] + ' '; k += 1
                if k < len(lines) and '{' in lines[k]:
                    sig += lines[k].split('{')[0]
                    ms = SIG.search(sig)
                    if ms and ms.group(1).split('::')[-1] == ms.group(2) and MARK not in ''.join(lines[k:k + 4]):
                        pre, post = lines[k].split('{', 1)
                        ins = [MARK]
                        for off in sorted(stores[addr]):
                            vt, nm = stores[addr][off]
                            need.add(vt)
                            ins.append('    *(void**)((char*)this + %d) = (void*)&fnv_%08x;  // %s' % (off, vt, nm))
                        out.extend(lines[i:k])
                        if post.strip() == '}':
                            out.append(pre + '{'); out.extend(ins); out.append('}')
                        else:
                            out.append(pre + '{'); out.extend(ins)
                            if post.strip():
                                out.append(post)
                        i = k + 1; touched = True; n_ctor += 1
                        continue
            out.append(lines[i]); i += 1
        if touched:
            decl = ['extern int fnv_%08x;' % v for v in sorted(need)]
            out = ['// fnv-vtstores: exe vtables referenced by the constructors below'] + decl + out
            changed.append(p)
            if not a.dry:
                open(p, 'w', encoding='utf-8').write('\n'.join(out))
    print('%d constructors patched in %d files' % (n_ctor, len(changed)))
    if a.list:
        open(a.list, 'w').write('\n'.join(os.path.relpath(c, a.src) for c in changed) + '\n')


if __name__ == '__main__':
    main()
