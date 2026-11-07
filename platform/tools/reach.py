#!/usr/bin/env python3
"""reach.py: what a function pulls in, from the stitched objects' relocations.

  python3 reach.py --readelf arm-none-eabi-readelf --roots __fnv_F_00463070 --objs objs.txt \
      [--traps fnv_data.traps.tsv] [--plat plat_defs.txt] [--out reach.tsv]

Nodes are symbols. A symbol defined in a section points to every symbol that section's relocations
name, so vtables (data) lead to their virtual functions. Calls through the exe's own vtables
(fnv_data.o) are not followed: the result is a lower bound for code and an exact list of the traps
reached directly.
Each reached symbol is classified:
  compiled  defined by a unit          platform  defined by fnvplat/libc
  trap      __fnv_F_ without a unit    data      __fnv_D_ (exe data)      other   unresolved
"""
import argparse, collections, re, subprocess, sys
from concurrent.futures import ProcessPoolExecutor


def parse(args):
    readelf, path = args
    sec = subprocess.run([readelf, '-SW', path], capture_output=True, text=True).stdout
    names = {}
    for m in re.finditer(r'^\s*\[\s*(\d+)\]\s+(\S+)\s+\S+', sec, re.M):
        names[int(m.group(1))] = m.group(2)
    sizes = {}
    for m in re.finditer(r'^\s*\[\s*(\d+)\]\s+\S+\s+\S+\s+[0-9a-f]+\s+[0-9a-f]+\s+([0-9a-f]+)', sec, re.M):
        sizes[int(m.group(1))] = int(m.group(2), 16)
    syms = subprocess.run([readelf, '-sW', path], capture_output=True, text=True).stdout
    defs = collections.defaultdict(list)     # section name -> [(symbol, size)]
    undefined = set()
    for line in syms.splitlines():
        p = line.split()
        if len(p) < 8 or not p[0].endswith(':'):
            continue
        typ, bind, ndx, name = p[3], p[4], p[6], p[7] if len(p) > 7 else ''
        if not name or typ in ('SECTION', 'FILE'):
            continue
        if ndx == 'UND':
            undefined.add(name)
        elif ndx.isdigit() and int(ndx) in names:
            defs[names[int(ndx)]].append((name, int(p[2]) if p[2].isdigit() else 0, bind))
    rel = subprocess.run([readelf, '-rW', path], capture_output=True, text=True).stdout
    edges = collections.defaultdict(set)     # section name -> {symbol}
    cur = None
    for line in rel.splitlines():
        m = re.match(r"Relocation section '\.rel(?:a)?(\S*)'", line)
        if m:
            cur = m.group(1)
            continue
        p = line.split()
        if cur is not None and len(p) >= 5 and re.match(r'^[0-9a-f]{8}$', p[0]):
            sym = p[4]
            if not sym.startswith('.') and not sym.startswith('$'):
                edges[cur].add(sym)
    return path, dict(defs), {k: sorted(v) for k, v in edges.items()}, sorted(undefined)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--readelf', default='arm-none-eabi-readelf')
    ap.add_argument('--roots', nargs='+', required=True)
    ap.add_argument('--objs', required=True, help='file with one object path per line')
    ap.add_argument('--traps', help='fnv_data.traps.tsv (kind, address, name per trap)')
    ap.add_argument('--plat', help='symbols defined by the platform libraries, one per line')
    ap.add_argument('--out')
    ap.add_argument('--jobs', type=int, default=4)
    a = ap.parse_args()

    objs = open(a.objs).read().split()
    graph = collections.defaultdict(set)
    where = {}      # symbol -> (object, size)
    with ProcessPoolExecutor(a.jobs) as ex:
        for path, defs, edges, undef in ex.map(parse, [(a.readelf, o) for o in objs], chunksize=16):
            for sect, lst in defs.items():
                targets = edges.get(sect, [])
                for name, size, bind in lst:
                    graph[name].update(targets)
                    if name not in where or size > where[name][1]:
                        where[name] = (path, size)
            for u in undef:
                graph.setdefault(u, set())
    plat = set(open(a.plat).read().split()) if a.plat else set()
    trapinfo = {}
    if a.traps:
        for line in open(a.traps):
            if line.startswith('#'):
                continue
            f = line.rstrip('\n').split('\t')
            if len(f) >= 4:
                trapinfo[f[3]] = f[1]

    seen, order = set(), []
    stack = list(a.roots)
    while stack:
        s = stack.pop()
        if s in seen:
            continue
        seen.add(s)
        order.append(s)
        stack.extend(graph.get(s, ()))

    def classify(s):
        if s in where:
            return 'compiled'
        if s in plat:
            return 'platform'
        if s.startswith('__fnv_D_'):
            return 'data'
        if s.startswith('__fnv_F_'):
            return 'trap'
        return 'other'

    cls = collections.defaultdict(list)
    for s in order:
        cls[classify(s)].append(s)
    code = sum(where[s][1] for s in cls['compiled'] if s in where and not s.startswith(('??_7', '?_7')))
    print('reached: %d symbols' % len(order))
    for k in ('compiled', 'platform', 'data', 'trap', 'other'):
        print('  %-9s %d' % (k, len(cls[k])))
    print('  compiled bytes (functions and data): %d' % sum(where[s][1] for s in cls['compiled']))
    if a.out:
        with open(a.out, 'w') as f:
            for k in ('trap', 'other', 'platform', 'compiled', 'data'):
                for s in sorted(cls[k]):
                    f.write('%s\t%s\t%s\n' % (k, s, where[s][0].split('/')[-1] if s in where else ''))
        print('wrote', a.out)


if __name__ == '__main__':
    sys.exit(main())
