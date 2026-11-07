#!/usr/bin/env python3
"""Turn the data sections of the user's own FalloutNV.exe into an ARM ELF object for the stitched build.

Runs on the user's machine against their copy of the game; nothing of the game is distributed.
Python 3 standard library only.

What it does
  * copies .rdata, .data (full virtual size, zero tail included), CONST and .tls byte for byte,
    keeping every offset, into sections .rodata.fnv / .data.fnv / .data.fnv_const / .tdata.fnv
    (names that the standard ARM linker scripts already place);
  * defines __fnv_D_<address> for every data address the stitched code needs (data_refs.tsv);
  * turns every IMAGE_REL_BASED_HIGHLOW entry inside those sections into an R_ARM_ABS32
    relocation, so each absolute pointer is rebuilt at link time:
      - pointer to data the decompilation defines itself (data_defs.tsv) -> that definition (+offset),
        so a variable never exists twice;
      - pointer into a copied section                                    -> the copied bytes (+offset);
      - pointer to a function the stitched objects define (func_defs.tsv) -> that symbol;
      - pointer to a function start that is not compiled yet (units.json) -> weak __fnv_F_<address>,
        defined here as a numbered trap, so a finished function replaces it with no other change;
      - any other pointer into code or outside the image                 -> a numbered trap;
  * fills every import address table slot (filled by the Windows loader, so not in .reloc) with a
    relocation to __fnv_imp_<Function>; the platform layer defines those, unimplemented ones are
    weak traps here;
  * writes <out>.ld (PROVIDE aliases for needed addresses inside data the decompilation defines),
    <out>.traps.tsv (trap number -> what it stands for) and <out>.report.txt.

A trap is `udf #n`; on a crash, n = (PC - __fnv_traps) / 4 is the row of the traps table.
The stitched objects must be linked as objects (or with --whole-archive): a weak trap here must
not keep an archive member from being loaded.

Usage
  python dataextract.py --exe FalloutNV.exe --units units.json --needed data_refs.tsv \\
                        [--decomp-data data_defs.tsv] [--decomp-funcs func_defs.tsv] --out fnv_data.o
"""
import argparse
import bisect
import json
import re
import struct
import sys
from collections import Counter

R_ARM_ABS32 = 2
SHT_PROGBITS, SHT_SYMTAB, SHT_STRTAB, SHT_REL = 1, 2, 3, 9
SHF_WRITE, SHF_ALLOC, SHF_EXECINSTR, SHF_TLS = 0x1, 0x2, 0x4, 0x400
STB_LOCAL, STB_GLOBAL, STB_WEAK = 0, 1, 2
STT_NOTYPE, STT_OBJECT, STT_FUNC, STT_SECTION, STT_TLS = 0, 1, 2, 3, 6
TLS_SECTION = '.tls'
SHN_ABS = 0xFFF1


def udf(n):
    n &= 0xFFFF
    return struct.pack('<I', 0xE7F000F0 | ((n >> 4) << 8) | (n & 0xF))


# ------------------------------------------------------------------ PE reading
class PE:
    def __init__(self, path):
        d = open(path, 'rb').read()
        if d[:2] != b'MZ':
            sys.exit('not a PE file')
        pe = struct.unpack_from('<I', d, 0x3C)[0]
        if d[pe:pe + 4] != b'PE\0\0':
            sys.exit('no PE signature')
        nsec, opt_size = struct.unpack_from('<H', d, pe + 6)[0], struct.unpack_from('<H', d, pe + 20)[0]
        opt = pe + 24
        if struct.unpack_from('<H', d, opt)[0] != 0x10B:
            sys.exit('not a 32-bit PE')
        self.base = struct.unpack_from('<I', d, opt + 28)[0]
        ndirs = struct.unpack_from('<I', d, opt + 92)[0]
        self.dirs = [struct.unpack_from('<II', d, opt + 96 + 8 * i) for i in range(ndirs)]
        self.sections = []
        so = opt + opt_size
        for i in range(nsec):
            name, vsize, va, rsize, rptr = struct.unpack_from('<8sIIII', d, so + 40 * i)
            flags = struct.unpack_from('<I', d, so + 40 * i + 36)[0]
            self.sections.append(dict(name=name.rstrip(b'\0').decode('latin1'), va=self.base + va, vsize=vsize,
                                      rsize=rsize, rptr=rptr, flags=flags))
        self.lo = min(s['va'] for s in self.sections)
        self.hi = max(s['va'] + max(s['vsize'], s['rsize']) for s in self.sections)
        self.d = d

    def section(self, name):
        return next((s for s in self.sections if s['name'] == name), None)

    def image(self, s):
        """Section contents at its virtual size: zero tail beyond the raw data, file padding dropped."""
        n = s['vsize'] or s['rsize']
        raw = self.d[s['rptr']:s['rptr'] + min(s['rsize'], n)]
        return bytearray(raw) + bytearray(n - len(raw))

    def off(self, va):
        for s in self.sections:
            if s['va'] <= va < s['va'] + max(s['vsize'], s['rsize']):
                return s['rptr'] + va - s['va'] if va - s['va'] < s['rsize'] else None
        return None

    def u32(self, va):
        o = self.off(va)
        return None if o is None else struct.unpack_from('<I', self.d, o)[0]

    def cstr(self, va):
        o = self.off(va)
        return self.d[o:self.d.index(b'\0', o)].decode('latin1')

    def relocs(self):
        """Virtual addresses of all HIGHLOW relocation sites."""
        rva, size = self.dirs[5] if len(self.dirs) > 5 else (0, 0)
        if not rva:
            sys.exit('the executable has no relocation table: pointers cannot be identified exactly')
        off = self.off(self.base + rva)
        end = off + size
        out = []
        while off + 8 <= end:
            page, bsize = struct.unpack_from('<II', self.d, off)
            if bsize < 8:
                break
            for k in range((bsize - 8) // 2):
                e = struct.unpack_from('<H', self.d, off + 8 + 2 * k)[0]
                if e >> 12 == 3:
                    out.append(self.base + page + (e & 0xFFF))
            off += bsize
        return out

    def imports(self):
        """(slot address, dll, function name or '#ordinal') for every import address table slot."""
        rva, size = self.dirs[1] if len(self.dirs) > 1 else (0, 0)
        out = []
        if not rva:
            return out
        p = self.base + rva
        while True:
            ilt, _, _, name_rva, iat = struct.unpack_from('<IIIII', self.d, self.off(p))
            if not iat and not name_rva:
                break
            dll = self.cstr(self.base + name_rva)
            look = ilt or iat
            k = 0
            while True:
                e = self.u32(self.base + look + 4 * k)
                if not e:
                    break
                fn = '#%d' % (e & 0xFFFF) if e & 0x80000000 else self.cstr(self.base + e + 2)
                out.append((self.base + iat + 4 * k, dll, fn))
                k += 1
            p += 20
        return out


# ------------------------------------------------------------------ ELF writing
class Strtab:
    def __init__(self):
        self.b = bytearray(b'\0')
        self.idx = {}

    def add(self, s):
        if s not in self.idx:
            self.idx[s] = len(self.b)
            self.b += s.encode() + b'\0'
        return self.idx[s]


def write_elf(path, secs, syms_in, relocs):
    """secs: list of dict(name, data, flags, align).
    syms_in: (name, sec 1-based or 0 for undefined, value, size, type, bind).
    relocs: {sec 0-based: [(offset, target)]}, target = symbol name or int (0-based section);
    REL addends are already in the section bytes."""
    shstr, strtab = Strtab(), Strtab()
    loc = [s for s in syms_in if s[5] == STB_LOCAL]
    glob = [s for s in syms_in if s[5] != STB_LOCAL]
    syms = [(0, 0, 0, 0, 0)]
    for i in range(len(secs)):
        syms.append((0, 0, 0, (STB_LOCAL << 4) | STT_SECTION, i + 1))
    symidx = {}
    for name, sec, value, size, typ, bind in loc + glob:
        symidx[name] = len(syms)
        syms.append((strtab.add(name), value, size, (bind << 4) | typ, sec))
    first_global = 1 + len(secs) + len(loc)
    symtab = b''.join(struct.pack('<IIIBBH', n, v, sz, info, 0, sh) for n, v, sz, info, sh in syms)

    all_secs = [(s['name'], SHT_PROGBITS, s['flags'], bytes(s['data']), 0, 0, s['align'], 0) for s in secs]
    symtab_index = 2 + len(secs) + len(relocs)
    for si, rl in sorted(relocs.items()):
        body = b''.join(struct.pack('<II', off, ((1 + t if isinstance(t, int) else symidx[t]) << 8) | R_ARM_ABS32)
                        for off, t in rl)
        all_secs.append(('.rel' + secs[si]['name'], SHT_REL, 0, body, symtab_index, si + 1, 4, 8))
    all_secs.append(('.note.GNU-stack', SHT_PROGBITS, 0, b'', 0, 0, 1, 0))  # no executable stack
    all_secs.append(('.symtab', SHT_SYMTAB, 0, symtab, symtab_index + 1, first_global, 4, 16))
    all_secs.append(('.strtab', SHT_STRTAB, 0, bytes(strtab.b), 0, 0, 1, 0))
    names = [shstr.add(s[0]) for s in all_secs]
    names.append(shstr.add('.shstrtab'))
    all_secs.append(('.shstrtab', SHT_STRTAB, 0, bytes(shstr.b), 0, 0, 1, 0))

    out = bytearray(52)
    headers = [bytes(40)]
    for (name, typ, flags, data, link, info, align, entsize), nm in zip(all_secs, names):
        while len(out) % max(align, 1):
            out += b'\0'
        off = len(out)
        out += data
        headers.append(struct.pack('<IIIIIIIIII', nm, typ, flags, 0, off, len(data), link, info, align, entsize))
    while len(out) % 4:
        out += b'\0'
    shoff = len(out)
    out += b''.join(headers)
    e_ident = b'\x7fELF' + bytes([1, 1, 1, 0]) + bytes(8)  # ELFCLASS32, little endian, version 1
    struct.pack_into('<16sHHIIIIIHHHHHH', out, 0, e_ident, 1, 40, 1, 0, 0, shoff,
                     0x05000400,  # EABI version 5, hard-float
                     52, 0, 0, 40, len(headers), len(headers) - 1)
    open(path, 'wb').write(out)


def find_initterm_tables(pe):
    """The CRT start-up code calls  _initterm(&__xc_a, &__xc_z)  (and _initterm_e for the C initializers) as
         push offset end / push offset begin / call rel32.
    Returns [dict(begin, end, entries, calls)] for every such pair of data addresses with a plausible table
    between them (4-byte aligned, entries are 0 or an address in .text)."""
    text = pe.section('.text')
    code_lo, code_hi = text['va'], text['va'] + max(text['vsize'], text['rsize'])
    data = [s for s in pe.sections if s['name'] in ('.rdata', '.data', 'CONST')]
    def in_data(v):
        return any(s['va'] <= v < s['va'] + max(s['vsize'], s['rsize']) for s in data)
    tx = pe.image(text)
    found = {}
    i = 0
    tx = tx + bytes(32)
    n = len(tx) - 32
    def check(begin, end, at):
        if begin < end and (end - begin) % 4 == 0 and end - begin <= 0x8000 and in_data(begin) and in_data(end - 4):
            ptrs = [pe.u32(begin + 4 * k) for k in range((end - begin) // 4)]
            if all(p is not None and (p == 0 or code_lo <= p < code_hi) for p in ptrs):
                t = found.setdefault((begin, end), dict(begin=begin, end=end, entries=sum(1 for p in ptrs if p),
                                                       slots=len(ptrs), calls=[]))
                t['calls'].append(text['va'] + at)
    # push end / push begin (possibly with other instructions between) / ... call
    while True:
        i = tx.find(b'\x68', i)
        if i < 0 or i >= n:
            break
        end = struct.unpack_from('<I', tx, i + 1)[0]
        if in_data(end - 4) or in_data(end):
            for j in range(i + 5, i + 20):
                if tx[j] == 0x68:
                    check(struct.unpack_from('<I', tx, j + 1)[0], end, i)
                    break
        i += 1
    # mov reg, imm32 pairs (esi/edi/ebx = begin, end), as compilers do for  for (p = begin; p < end; ++p) (*p)()
    for op in range(0xB8, 0xC0):
        i = 0
        while True:
            i = tx.find(bytes([op]), i)
            if i < 0 or i >= n:
                break
            a_ = struct.unpack_from('<I', tx, i + 1)[0]
            if in_data(a_):
                for op2 in range(0xB8, 0xC0):
                    for j in range(i + 5, i + 12):
                        if tx[j] == op2:
                            b_ = struct.unpack_from('<I', tx, j + 1)[0]
                            if in_data(b_ - 4):
                                check(a_, b_, i)
            i += 1
    return sorted(found.values(), key=lambda t: -t['entries'])


def find_tables_by_data(pe):
    """When .text cannot be read (SteamStub encrypts it): the initializer tables are the long runs of code pointers (or
    zeros) in .rdata. The C++ table (__xc_a..__xc_z) is the run with the most non-null entries; the C table
    (__xi_a..__xi_z, int-returning) is the sizeable run just before it. Returns [xc, xi?] (xc first)."""
    text = pe.section('.text')
    lo, hi = text['va'], text['va'] + max(text['vsize'], text['rsize'])
    runs = []
    for s_ in pe.sections:
        if s_['name'] != '.rdata':
            continue
        img = pe.image(s_)
        run, start = 0, 0
        for k in range(0, len(img) - 3, 4):
            v = struct.unpack_from('<I', img, k)[0]
            if v == 0 or lo <= v < hi:
                if run == 0:
                    start = k
                run += 1
                continue
            if run >= 60:
                runs.append((s_['va'] + start, s_['va'] + start + 4 * run, run, [struct.unpack_from('<I', img, q)[0] for q in range(start, start + 4 * run, 4)]))
            run = 0
    out = []
    for b, e, n, vals in runs:
        out.append(dict(begin=b, end=e, entries=sum(1 for x in vals if x), slots=n, calls=[]))
    out = [t for t in out if t['entries'] >= 100]
    if not out:
        return []
    xc = max(out, key=lambda t: t['entries'])
    res = [xc]
    xi = [t for t in out if t is not xc and t['end'] <= xc['begin'] and xc['begin'] - t['end'] <= 0x200]
    if xi:
        t = max(xi, key=lambda t: t['end'])
        t['kind'] = 'xi'
        res.append(t)
    return res


def ident(s):
    return re.sub(r'[^0-9A-Za-z_]', '_', s)


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--exe', required=True)
    ap.add_argument('--units', help='fnv_decomp build/units.json (function start addresses)')
    ap.add_argument('--needed', help='data_refs.tsv from stitch.py: hex address in the first column')
    ap.add_argument('--scan-initterm', action='store_true',
                    help='only list the CRT initializer tables found in the exe (static constructors) and exit')
    ap.add_argument('--init-addrs', help='file with the addresses of the exe\'s dynamic initializers (hex, one per line; from the decompilation): '
                    'with --scan-initterm, finds the init tables by data alone (needed when .text is encrypted, e.g. SteamStub)')
    ap.add_argument('--dump', nargs=2, metavar=('VA', 'COUNT'), help='print COUNT dwords of the exe image from the (hex) address VA, and exit')
    ap.add_argument('--find', nargs='+', metavar='VA', help='list where the exe\'s data sections hold each of these (hex) values, with 6 dwords around')
    ap.add_argument('--vtables', help='file with __fnv_VT_<function address> names (srcfilter R13: Ghidra showed the first dwords of a vtable as a '
                    'string literal): each is defined as the exe table whose first entry is that function')
    ap.add_argument('--vt-override', help='file: `__fnv_VT_<function>_<unit> <hex table address>` per line, where the choice among several '
                    'tables cannot be made from the exe alone (decided by hand, e.g. from the sibling vtables a constructor installs)')
    ap.add_argument('--decomp-data', help='data_defs.tsv from stitch.py: hex address, size, symbol')
    ap.add_argument('--decomp-funcs', help='func_defs.tsv from stitch.py: hex address, symbol')
    ap.add_argument('--out')
    a = ap.parse_args()

    pe = PE(a.exe)
    if a.dump:
        va, cnt = int(a.dump[0], 16), int(a.dump[1])
        for k in range(0, cnt, 4):
            print('%08x: %s' % (va + 4 * k, ' '.join('%08x' % (pe.u32(va + 4 * (k + j)) or 0) for j in range(min(4, cnt - k)))))
        return
    if a.find:
        for v in a.find:
            want = int(v, 16)
            print('value %08x:' % want)
            for s_ in pe.sections:
                if s_['name'] not in ('.rdata', '.data', 'CONST'):
                    continue
                img = pe.image(s_)
                for k in range(0, len(img) - 3, 4):
                    if struct.unpack_from('<I', img, k)[0] == want:
                        va = s_['va'] + k
                        print('  at %08x (%s): %s' % (va, s_['name'], ' '.join('%08x' % (pe.u32(va + 4 * j) or 0) for j in range(-6, 7))))
        return
    tables = find_initterm_tables(pe) or find_tables_by_data(pe)
    if a.scan_initterm:
        print('initializer tables called by _initterm/_initterm_e (begin, end, non-null entries / slots, call sites):')
        for t in tables:
            print('  %08x..%08x  %4d / %4d   called from %s' % (t['begin'], t['end'], t['entries'], t['slots'],
                                                               ' '.join('%08x' % c for c in t['calls'])))
        if not tables:
            print('  none found')
        if a.init_addrs:
            S = set(int(x, 16) for x in open(a.init_addrs).read().split())
            print('clusters of known initializer addresses in the data sections (begin..end, hits / slots; gaps of up to 4 other dwords allowed):')
            for s_ in pe.sections:
                if s_['name'] not in ('.rdata', '.data', 'CONST'):
                    continue
                img = pe.image(s_); n_ = len(img) // 4
                vals = struct.unpack_from('<%dI' % n_, img, 0)
                k = 0
                while k < n_:
                    if vals[k] not in S:
                        k += 1
                        continue
                    first = last = k; hits = 1; j = k + 1; gap = 0
                    while j < n_ and gap <= 4:
                        if vals[j] in S:
                            hits += 1; last = j; gap = 0
                        else:
                            gap += 1
                        j += 1
                    if hits >= 40:
                        print('  %08x..%08x  %5d hits / %5d slots  (%s)' % (s_['va'] + 4 * first, s_['va'] + 4 * (last + 1), hits, last - first + 1, s_['name']))
                    k = last + 1
        text = pe.section('.text'); tx = pe.image(text)
        print('.text sanity: %d bytes, %d "push ebp; mov ebp,esp" prologues, %d call rel32 (a packed/encrypted .text has almost none)'
              % (len(tx), tx.count(b'\x55\x8b\xec'), tx.count(b'\xe8')))
        print('long runs of code pointers in the data sections (>= 60 entries; the init table is one of them):')
        lo, hi = text['va'], text['va'] + max(text['vsize'], text['rsize'])
        for s_ in pe.sections:
            if s_['name'] not in ('.rdata', '.data', 'CONST'):
                continue
            img = pe.image(s_); run = 0; start = 0
            for k in range(0, len(img) - 3, 4):
                v = struct.unpack_from('<I', img, k)[0]
                if v == 0 or lo <= v < hi:
                    if run == 0: start = k
                    run += 1
                else:
                    if run >= 60:
                        nz = sum(1 for q in range(start, start + 4 * run, 4) if struct.unpack_from('<I', img, q)[0])
                        print('  %08x..%08x  %4d non-null / %4d slots  (%s)' % (s_['va'] + start, s_['va'] + start + 4 * run, nz, run, s_['name']))
                    run = 0
        return
    if not (a.units and a.needed and a.out):
        ap.error('--units, --needed and --out are required')
    tls_flags = SHF_ALLOC | SHF_WRITE | SHF_TLS
    layout = [('.rdata', '.rodata.fnv', SHF_ALLOC), ('.data', '.data.fnv', SHF_ALLOC | SHF_WRITE),
              ('CONST', '.data.fnv_const', SHF_ALLOC | SHF_WRITE), (TLS_SECTION, '.tdata.fnv', tls_flags)]
    secs, ranges = [], []
    for pn, en, fl in layout:
        s = pe.section(pn)
        if not s:
            continue
        secs.append(dict(name=en, data=pe.image(s), flags=fl, align=64 if fl == tls_flags else 4096, pe=s))
        ranges.append((s['va'], s['va'] + len(secs[-1]['data']), len(secs) - 1))
    trap_si = len(secs)
    traps = bytearray()
    trap_rows = []      # (index, kind, address, name)
    trap_of = {}

    def trap(key, kind, addr, name=''):
        if key not in trap_of:
            trap_of[key] = len(trap_rows)
            traps.extend(udf(len(trap_rows)))
            trap_rows.append((len(trap_rows), kind, addr, name))
        return trap_of[key] * 4

    text = pe.section('.text')
    code_lo, code_hi = text['va'], text['va'] + max(text['vsize'], text['rsize'])

    def find_range(v):
        for lo, hi, si in ranges:
            if lo <= v < hi:
                return lo, si
        return None, None

    units = json.load(open(a.units))['units']
    func_starts = set(int(f['address'], 16) for u in units for f in u['functions'])
    # MSVC exception-handling code (unwind funclets, catch blocks): referenced only from MSVC EH tables in
    # .rdata, which ARM code never reads. eh_tails lists part of it; the rest sits in the same region.
    eh = sorted((int(t['address'], 16), t['size']) for u in units for t in u.get('eh_tails', []))
    eh_lo = eh[0][0] if eh else 0
    eh_hi = max(x[0] + x[1] for x in eh) + 0x10000 if eh else 0
    funcs = sorted((int(f['address'], 16), f.get('size', 0)) for u in units for f in u['functions'])
    fstarts = [f[0] for f in funcs]

    def code_kind(v):
        i = bisect.bisect_right(fstarts, v) - 1
        if i >= 0 and v < funcs[i][0] + funcs[i][1]:
            return 'code_inside_function'      # mostly catch blocks inside the function body
        if eh_lo <= v < eh_hi:
            return 'code_msvc_eh'
        return 'code_not_in_units'
    func_sym = {}
    if a.decomp_funcs:
        for line in open(a.decomp_funcs):
            p = line.split()
            if len(p) >= 2:
                func_sym[int(p[0], 16)] = p[1]
    decomp = []
    if a.decomp_data:
        for line in open(a.decomp_data):
            p = line.split()
            if len(p) >= 2:
                decomp.append((int(p[0], 16), max(int(p[1]), 1), p[2] if len(p) > 2 else '__fnv_D_%s' % p[0]))
    decomp.sort()
    dstarts = [x[0] for x in decomp]

    def decomp_obj(v):
        i = bisect.bisect_right(dstarts, v) - 1
        if i >= 0 and decomp[i][0] <= v < decomp[i][0] + decomp[i][1]:
            return decomp[i]
        return None

    st = Counter()
    syms = []           # (name, sec 1-based, value, size, type, bind)
    weak_funcs = {}     # name -> trap offset
    undefined = set()
    provide = []

    # ---- symbols for needed data addresses
    seen = set()
    for line in open(a.needed):
        p = line.split()
        if not p or p[0] in seen:
            continue
        seen.add(p[0])
        addr = int(p[0], 16)
        name = '__fnv_D_%08x' % addr
        obj = decomp_obj(addr)
        if obj:
            if obj[2] != name:
                provide.append('PROVIDE(%s = %s + %d);' % (name, obj[2], addr - obj[0]))
            st['needed_inside_decomp_data'] += 1
            continue
        lo, si = find_range(addr)
        if si is None:
            st['needed_outside_data_sections'] += 1  # e.g. a constant the decompiler took for an address
            print('warning: %s is outside the copied sections: defined as NULL' % name, file=sys.stderr)
            syms.append((name, SHN_ABS, 0, 0, STT_OBJECT, STB_WEAK))
            continue
        typ = STT_TLS if secs[si]['flags'] & SHF_TLS else STT_OBJECT
        syms.append((name, si + 1, addr - lo, 0, typ, STB_GLOBAL))
        st['needed_defined'] += 1

    # ---- vtables the decompilation wrote as 3-character string literals: __fnv_VT_<first function> -> the table in .rdata
    vt_over = {}
    if a.vt_override:
        for line in open(a.vt_override):
            p_ = line.split('#')[0].split()
            if len(p_) >= 2:
                vt_over[p_[0]] = int(p_[1], 16)
    if a.vtables:
        for line in open(a.vtables):
            nm = line.split()[0] if line.split() else ''
            if not nm.startswith('__fnv_VT_'):
                continue
            if nm in vt_over:
                lo_, si_ = find_range(vt_over[nm])
                if si_ is None:
                    print('warning: --vt-override %s: %08x is not in the copied sections' % (nm, vt_over[nm]), file=sys.stderr)
                else:
                    syms.append((nm, si_ + 1, vt_over[nm] - lo_, 0, STT_OBJECT, STB_GLOBAL))
                    st['vtable_defined'] += 1
                    continue
            parts = nm[9:].split('_', 1)
            fn = int(parts[0], 16)
            tag = parts[1] if len(parts) > 1 else ''
            cand = []
            for lo, hi, si in ranges:
                d = secs[si]['data']
                for off in range(0, len(d) - 3, 4):
                    if int.from_bytes(d[off:off + 4], 'little') == fn:
                        prev = int.from_bytes(d[off - 4:off], 'little') if off >= 4 else 0
                        starts = not (code_lo <= prev < code_hi)        # the previous dword is not a function: a table begins here
                        cand.append((0 if starts else 1, lo + off, si, off))
            cand.sort()
            if not cand:
                print('warning: no table starts with function %08x (%s): defined as NULL' % (fn, nm), file=sys.stderr)
                syms.append((nm, SHN_ABS, 0, 0, STT_OBJECT, STB_WEAK))
                st['vtable_not_found'] += 1
                continue
            best = [c for c in cand if c[0] == cand[0][0]]
            if len(best) > 1 and tag:
                # several tables start with the same function (a base class's destructor is shared): the right one holds the most
                # functions that the unit which wrote the assignment defines (its own overrides)
                hints = set(int(f['address'], 16) for u in units if re.sub(r'[^0-9A-Za-z_]', '_', u['source']) == tag for f in u['functions'])
                def score(c):
                    _, addr_, si_, off_ = c
                    d_, n_, o_ = secs[si_]['data'], 0, off_
                    while o_ + 4 <= len(d_) and n_ < 256:
                        v_ = int.from_bytes(d_[o_:o_ + 4], 'little')
                        if not (code_lo <= v_ < code_hi):
                            break
                        n_ += v_ in hints
                        o_ += 4
                    return n_
                sc = sorted(((score(c), c) for c in best), key=lambda t: (-t[0], t[1][1]))
                top = [c for n_, c in sc if n_ == sc[0][0]]
                print('note: %s: %d tables start with %08x; unit %s holds %s of their entries -> %08x%s' % (
                    nm, len(best), fn, tag, ', '.join('%08x:%d' % (c[1], n_) for n_, c in sc[:5]), top[0][1],
                    '' if len(top) == 1 else '  (TIE of %d: using the lowest)' % len(top)), file=sys.stderr)
                if sc[0][0] == 0 or len(top) > 1:
                    st['vtable_ambiguous'] += 1
                cand = [top[0]] + [c for c in cand if c is not top[0]]
            elif len(best) > 1:
                print('warning: %s: %d tables start with %08x (%s): using the first' % (nm, len(best), fn, ', '.join('%08x' % c[1] for c in best[:4])), file=sys.stderr)
                st['vtable_ambiguous'] += 1
            _, addr, si, off = cand[0]
            syms.append((nm, si + 1, off, 0, STT_OBJECT, STB_GLOBAL))
            st['vtable_defined'] += 1

    relocs = {}

    fixups = []  # pointers at offsets not divisible by 4: the 3dsx format cannot relocate those

    def add_reloc(si, off, target, addend):
        if off % 4:
            struct.pack_into('<I', secs[si]['data'], off, 0)
            fixups.append((si, off, target, addend))
            st['unaligned_ptr_fixups'] += 1
            return
        struct.pack_into('<I', secs[si]['data'], off, addend & 0xFFFFFFFF)
        relocs.setdefault(si, []).append((off, target))

    # ---- import address table: the Windows loader fills it, so it is not in .reloc
    iat_sites = set()
    imports = pe.imports()
    for slot, dll, fn in imports:
        lo, si = find_range(slot)
        if si is None:
            continue
        name = '__fnv_imp_' + (ident(fn) if not fn.startswith('#') else ident(dll.rsplit('.', 1)[0]) + '_ord' + fn[1:])
        if name not in weak_funcs:
            weak_funcs[name] = trap(name, 'import', slot, '%s!%s' % (dll, fn))
        add_reloc(si, slot - lo, name, 0)
        iat_sites.add(slot)
        st['import_slots'] += 1
    st['import_dlls'] = len(set(d for _, d, _ in imports))

    # ---- relocations
    _t = pe.section(TLS_SECTION)
    tls_lo, tls_hi = (_t['va'], _t['va'] + max(_t['vsize'], _t['rsize'])) if _t else (0, 0)
    for site in pe.relocs():
        lo, si = find_range(site)
        if si is None:
            st['reloc_in_code_or_other'] += 1  # code is rebuilt from the decompilation: ignore
            continue
        if site in iat_sites:
            continue
        off = site - lo
        v = struct.unpack_from('<I', secs[si]['data'], off)[0]
        if tls_lo <= v < tls_hi:   # the TLS directory etc.: thread-local storage is not addressable as data; leave the raw value
            st['ptr_to_tls_skipped'] += 1
            continue
        obj = decomp_obj(v)
        tlo, tsi = find_range(v)
        if obj:
            target, addend = obj[2], v - obj[0]
            undefined.add(target)
            st['ptr_to_decomp_data'] += 1
        elif tsi is not None:
            target, addend = tsi, v - tlo
            st['ptr_to_copied_data'] += 1
        elif v in func_sym:
            target, addend = func_sym[v], 0
            undefined.add(target)
            st['ptr_to_function'] += 1
        elif code_lo <= v < code_hi and v in func_starts:
            target, addend = '__fnv_F_%08x' % v, 0
            if target not in weak_funcs:
                weak_funcs[target] = trap(target, 'function_not_compiled', v, target)
            st['ptr_to_function_not_compiled'] += 1
        elif code_lo <= v < code_hi:
            kind = code_kind(v)
            target, addend = trap_si, trap(v, kind, v)
            st['ptr_' + kind] += 1
        elif pe.lo <= v < pe.hi:
            target, addend = trap_si, trap(v, 'other_section', v)
            st['ptr_other_section'] += 1
        else:
            target, addend = trap_si, trap(v, 'outside_image', v)
            st['ptr_outside_image'] += 1
        add_reloc(si, off, target, addend)

    secs.append(dict(name='.text.fnv_traps', data=traps or bytearray(udf(0)), flags=SHF_ALLOC | SHF_EXECINSTR, align=4))
    syms.append(('__fnv_traps', trap_si + 1, 0, len(traps), STT_FUNC, STB_GLOBAL))
    syms.append(('__fnv_traps_end', trap_si + 1, len(traps) or 4, 0, STT_FUNC, STB_GLOBAL))
    # the C++ static initializer table (__xc_a.._xc_z): the one with the most entries. The C table (__xi_*) holds
    # CRT internals that are not compiled; it is listed in the report only.
    init_tab = tables[0] if tables else None
    xi_tab = next((t for t in tables if t.get('kind') == 'xi'), None)
    if xi_tab:
        for lo_, hi_, si_ in ranges:
            if lo_ <= xi_tab['begin'] < hi_:
                syms.append(('__fnv_xi_begin', si_ + 1, xi_tab['begin'] - lo_, 0, STT_OBJECT, STB_GLOBAL))
                syms.append(('__fnv_xi_end', si_ + 1, xi_tab['end'] - lo_, 0, STT_OBJECT, STB_GLOBAL))
    if init_tab:
        for lo_, hi_, si_ in ranges:
            if lo_ <= init_tab['begin'] < hi_:
                syms.append(('__fnv_xc_begin', si_ + 1, init_tab['begin'] - lo_, 0, STT_OBJECT, STB_GLOBAL))
                syms.append(('__fnv_xc_end', si_ + 1, init_tab['end'] - lo_, 0, STT_OBJECT, STB_GLOBAL))
    # unaligned pointers: a table of (site, value) word pairs, both aligned and relocated normally; the platform
    # writes each value to its site at startup (__fnv_apply_fixups). Sites in .rdata need it writable.
    fix_si = len(secs)
    fix = bytearray(4 + 8 * len(fixups))
    struct.pack_into('<I', fix, 0, len(fixups))
    frel = []
    for n, (si, off, target, addend) in enumerate(fixups):
        struct.pack_into('<II', fix, 4 + 8 * n, off, addend & 0xFFFFFFFF)
        frel.append((4 + 8 * n, si))
        frel.append((8 + 8 * n, target))
    secs.append(dict(name='.rodata.fnv_fixups', data=fix, flags=SHF_ALLOC, align=4))
    if frel:
        relocs[fix_si] = frel
    syms.append(('__fnv_fixups', fix_si + 1, 0, len(fix), STT_OBJECT, STB_GLOBAL))
    if any(secs[si]['flags'] == SHF_ALLOC for si, _, _, _ in fixups):
        for sec in secs[:trap_si]:
            if sec['name'] == '.rodata.fnv':
                sec['name'], sec['flags'] = '.data.fnv_rdata', SHF_ALLOC | SHF_WRITE
    for i, sec in enumerate(secs[:trap_si]):  # bounds of each copied section, for range checks in tools and tests
        tag = {'.rodata.fnv': 'rdata', '.data.fnv_rdata': 'rdata', '.data.fnv': 'data', '.data.fnv_const': 'const', '.tdata.fnv': 'tls'}[sec['name']]
        if tag == 'tls':  # thread-local: the platform takes its per-thread address (Win32 TLS array, fs:[0x2c])
            syms.append(('__fnv_tls_begin', i + 1, 0, len(sec['data']), STT_TLS, STB_GLOBAL))
            continue
        syms.append(('__fnv_%s_begin' % tag, i + 1, 0, 0, STT_OBJECT, STB_GLOBAL))
        syms.append(('__fnv_%s_end' % tag, i + 1, len(sec['data']), 0, STT_OBJECT, STB_GLOBAL))
    for name, off in weak_funcs.items():
        syms.append((name, trap_si + 1, off, 4, STT_FUNC, STB_WEAK))
    defined = set(s[0] for s in syms)
    for t in sorted(undefined - defined):
        syms.append((t, 0, 0, 0, STT_NOTYPE, STB_GLOBAL))  # resolved by the stitched objects
    for rl in relocs.values():
        rl.sort()
    write_elf(a.out, secs, syms, relocs)

    base = a.out[:-2] if a.out.endswith('.o') else a.out
    open(base + '.ld', 'w').write('/* generated by dataextract.py */\n' + '\n'.join(provide) + '\n')
    with open(base + '.traps.tsv', 'w') as f:
        f.write('# trap\tkind\taddress\tname   (crash PC = __fnv_traps + 4 * trap)\n')
        for i, kind, addr, name in trap_rows:
            f.write('%d\t%s\t%08x\t%s\n' % (i, kind, addr, name))
    rep = ['exe: %s  image base %#x' % (a.exe, pe.base)]
    for k, t in enumerate(tables):
        rep.append('  initializer table %08x..%08x: %d / %d entries%s' % (t['begin'], t['end'], t['entries'], t['slots'],
                                                                         '  <- __fnv_xc_begin/end' if k == 0 else ('  <- __fnv_xi_begin/end' if t.get('kind') == 'xi' else '')))
    for s in secs[:trap_si]:
        rep.append('  %-16s from %-7s %#010x  %9d bytes' % (s['name'], s['pe']['name'], s['pe']['va'], len(s['data'])))
    st['traps'] = len(trap_rows)
    for k in ['needed_defined', 'needed_inside_decomp_data', 'needed_outside_data_sections', 'import_dlls', 'import_slots',
              'ptr_to_copied_data', 'ptr_to_tls_skipped', 'ptr_to_decomp_data', 'ptr_to_function', 'ptr_to_function_not_compiled',
              'ptr_code_inside_function', 'ptr_code_msvc_eh', 'ptr_code_not_in_units', 'ptr_other_section', 'ptr_outside_image', 'reloc_in_code_or_other', 'unaligned_ptr_fixups', 'vtable_defined', 'vtable_ambiguous', 'vtable_not_found', 'traps']:
        rep.append('%-30s %8d' % (k, st[k]))
    text_out = '\n'.join(rep)
    open(base + '.report.txt', 'w').write(text_out + '\n')
    print(text_out)


if __name__ == '__main__':
    main()
