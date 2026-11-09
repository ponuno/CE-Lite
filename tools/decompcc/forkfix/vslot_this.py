#!/usr/bin/env python3
"""Restore the allocator-vslot ABI fix that upstream rewrites dropped.

The exe allocates through virtual allocator slots: on x86 the implicit `this` is ecx and the
decompiled free-function signatures ignore it.  On ARM `this` is the first argument register, so
a body compiled from the unchanged signature reads the first real argument one register late
(for AllocateZeroedMemory the size became the vtable pointer).  The fork used to add an explicit
`FNV_VSLOT_THIS` parameter to these slots; the 2026-11-09 upstream import (renamed allocator
functions) no longer has it.  Re-apply it for the current names.

Usage: python vslot_this.py --decomp /path/to/fnv_decomp [--check]
"""
import argparse
import os
import sys

MACROS = '''// Virtual allocator slots: the exe passes `this` in ecx, while the decompiled free-function
// signatures leave it out. On ARM the first real argument then arrives one register late
// (AllocateZeroedMemory read its size from the vtable pointer). Keep MSVC unchanged.
#if defined(__clang__)
#define FNV_VSLOT_THIS void* fnv_unused_this,
#define FNV_VSLOT_SYM(n) __asm__("\\01" n)
#else
#define FNV_VSLOT_THIS
#define FNV_VSLOT_SYM(n)
#endif
'''

# (old signature line(s), decorated name from units.json). The explicit parameter is inserted
# after the opening parenthesis; the Clang-only declaration pins the original decorated name.
BSNIALLOCATOR = [
    ('''void __stdcall BSNiAllocator_DeallocateExternal(void* pvMemory, int aiAllocationType, unsigned int stSizeInBytes)''',
     '?BSNiAllocator_DeallocateExternal@fnv_00aa23e0@@YGXPAXHI@Z'),
    ('''char* __stdcall ResizeHeapBlock(char* pBlock, int* pSize, unsigned char* pAdjust, int eType, int a5, int a6, int a7,
                                int a8, int a9)''',
     '?ResizeHeapBlock@@YGPADPADPAHPAEHHHHHH@Z'),
    ('''unsigned int __stdcall AllocateAlignedBuffer(unsigned int* puiSize, unsigned char* pucAlignByte, int aiAlignMode,
                                             int aiUnused, int a5, int a6, int a7)''',
     '?AllocateAlignedBuffer@@YGIPAIPAEHHHHH@Z'),
    ('''void* __stdcall AllocateZeroedMemory(unsigned int& stSizeInBytes, unsigned int& stAlignment,
                                     NiMemEventTypeAA2 eMemEventType, bool bProvideAccurateSizeOnDeallocate,
                                     const char* pcFile, int iLine, const char* pcFunction)''',
     '?AllocateZeroedMemory@@YGPAXAAI0W4NiMemEventTypeAA2@@_NPBDH3@Z'),
    ('''void* __stdcall BSNiAllocator_ReallocateExternal(void* pvMem, unsigned int& uiSize, unsigned char& ucAlignment, int aiAllocationType,
                             bool bProvideSize, unsigned int uiCurrentSize, const char* pcFile, int iLine,
                             const char* pcFunction)''',
     '?BSNiAllocator_ReallocateExternal@@YGPAXPAXAAIAAEH_NIPBDH4@Z'),
]

NISTANDARDALLOCATOR = [
    ('''void __stdcall NiStandardAllocator_DeallocateExternal(void* apBlock, int e, unsigned int s)''',
     '?NiStandardAllocator_DeallocateExternal@@YGXPAXHI@Z'),
    ('''void __stdcall NiStandardAllocator_Deallocate(void* pvMemory, int aiAllocationType, unsigned int stSizeInBytes)''',
     '?NiStandardAllocator_Deallocate@@YGXPAXHI@Z'),
    ('''unsigned char* __stdcall NiStandardAllocator_Allocate(unsigned int* pCount, int* pType, int eType, unsigned char bFlag, int a4, int a5,
                                      int a6)''',
     '?NiStandardAllocator_Allocate@@YGPAEPAIPAHHEHHH@Z'),
    ('''void* __stdcall NiStandardAllocator_ReallocateExternal(void* pvMem, unsigned int* puiSize, unsigned char* pucAlign, int iType, int iUnk,
                             int iUnkCur, int iUnkValue, int iNewUnk, int iTmpUnk)''',
     '?NiStandardAllocator_ReallocateExternal@@YGPAXPAXPAIPAEHHHHHH@Z'),
    ('''void* __stdcall NiStandardAllocator_AllocateExternal(unsigned int puiSize, unsigned char* pucAlign, int iType, int iUnk, int iUnkCur,
                             int iUnkValue, int iNewUnk)''',
     '?NiStandardAllocator_AllocateExternal@@YGPAXIPAEHHHHH@Z'),
]

FILES = {
    'src/gamebryo2.2/corelibs/nisystem/bsniallocator.cpp': BSNIALLOCATOR,
    'src/gamebryo2.2/corelibs/nisystem/nistandardallocator.cpp': NISTANDARDALLOCATOR,
}


def add_this(sig):
    """Put FNV_VSLOT_THIS after the opening parenthesis of the function name."""
    i = sig.index('(') + 1
    return sig[:i] + 'FNV_VSLOT_THIS ' + sig[i:]


def patch_file(path, entries, check):
    s = open(path, encoding='latin1').read()
    changed = 0
    if 'FNV_VSLOT_THIS' not in s:
        # after the leading comment block and any includes, before the first declaration
        anchor = '\n\n'
        i = s.find(anchor)
        s = s[:i + len(anchor)] + MACROS + s[i + len(anchor):]
        changed += 1
    for sig, sym in entries:
        new_sig = add_this(sig)
        proto = '#if defined(__clang__)\n%s FNV_VSLOT_SYM("%s");\n#endif\n%s' % (new_sig, sym, new_sig)
        if proto in s:
            continue
        if sig not in s:
            print('  not found: %s' % sig.split('\n')[0], file=sys.stderr)
            continue
        s = s.replace(sig, proto, 1)
        changed += 1
    if changed and not check:
        open(path, 'w', encoding='latin1').write(s)
    return changed


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--decomp', required=True)
    ap.add_argument('--check', action='store_true', help='report what would change')
    a = ap.parse_args()
    total = 0
    for rel, entries in FILES.items():
        p = os.path.join(a.decomp, rel)
        if not os.path.isfile(p):
            print('missing %s' % p, file=sys.stderr)
            continue
        n = patch_file(p, entries, a.check)
        total += n
        print('%s: %d change(s)%s' % (rel, n, ' (check only)' if a.check else ''))
    return 0 if total else 0


if __name__ == '__main__':
    sys.exit(main())
