#!/usr/bin/env python3
"""fix_sections.py: make the decompilation's data safe on ARM. Edits section headers of ELF32 objects in place.

The decompilation sometimes declares a function-local static with an empty stand-in type (1 byte, alignment 1) while
another unit constructs the real object in it (a vtable pointer and fields: 8+ bytes, written with STM). On x86 that
only overwrote neighbours; on ARM the store faults on an odd address. So, for allocated data sections:
  * alignment below 4 is raised to 4 (PROGBITS and NOBITS; code, mergeable strings, TLS and EH tables untouched)
  * a zero-initialised writable section (NOBITS) of 8 bytes or less becomes 16 bytes, aligned 8;
  * a section holding a 1-byte static object of class type (MS name ...@4U...@A / @4V...@A: the decompilation's empty
    stand-in types, e.g. GetStaticSlot's s_obj, whose real constructor writes 0x54+ bytes) becomes 512 bytes, aligned 16.
Usage: python3 fix_sections.py @objs.txt   (or object paths)"""
import re, struct, sys

CLASS_STATIC = re.compile(rb'@4[UV].*@A$')

SHT_PROGBITS, SHT_NOBITS = 1, 8
SHF_WRITE, SHF_ALLOC, SHF_EXEC, SHF_MERGE, SHF_LINK_ORDER, SHF_TLS = 0x1, 0x2, 0x4, 0x10, 0x80, 0x400


def fix(path):
    with open(path, 'r+b') as f:
        d = bytearray(f.read())
        if d[:4] != b'\x7fELF' or d[4] != 1:
            return 0, 0
        shoff, = struct.unpack_from('<I', d, 0x20)
        shentsize, shnum = struct.unpack_from('<HH', d, 0x2e)
        shdrs = [struct.unpack_from('<10I', d, shoff + i * shentsize) for i in range(shnum)]
        big = set()
        for sh in shdrs:
            if sh[1] == 2:   # SHT_SYMTAB
                stro = shdrs[sh[6]][4]
                for k in range(sh[5] // 16):
                    nm, val, sz, info, oth, ndx = struct.unpack_from('<IIIBBH', d, sh[4] + 16 * k)
                    if sz == 1 and info & 0xf == 1 and 0 < ndx < shnum:
                        name = bytes(d[stro + nm: d.index(b'\0', stro + nm)])
                        if CLASS_STATIC.search(name):
                            big.add(ndx)
        aligned = grown = 0
        for i in range(shnum):
            o = shoff + i * shentsize
            name, typ, flags, addr, off, size, link, info, align, ent = struct.unpack_from('<10I', d, o)
            if typ not in (SHT_PROGBITS, SHT_NOBITS) or not flags & SHF_ALLOC:
                continue
            if flags & (SHF_EXEC | SHF_MERGE | SHF_LINK_ORDER | SHF_TLS):
                continue
            na, ns = align, size
            if typ == SHT_NOBITS and flags & SHF_WRITE and 0 < size <= 8:
                ns, na = 16, max(align, 8)
            if typ == SHT_NOBITS and i in big and size < 512:
                ns, na = 512, max(align, 16)
            if na < 4:
                na = 4
            if (na, ns) != (align, size):
                aligned += na != align
                grown += ns != size
                struct.pack_into('<I', d, o + 20, ns)
                struct.pack_into('<I', d, o + 32, na)
        if aligned or grown:
            f.seek(0)
            f.write(d)
        return aligned, grown


def main():
    files = []
    for a in sys.argv[1:]:
        files += open(a[1:]).read().split() if a.startswith('@') else [a]
    ta = tg = 0
    for p in files:
        a, g = fix(p)
        ta += a
        tg += g
    print('fix_sections: %d objects, %d sections aligned to 4+, %d small zeroed sections grown to 16 bytes' % (len(files), ta, tg))


if __name__ == '__main__':
    main()
