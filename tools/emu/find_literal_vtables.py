#!/usr/bin/env python3
"""Find vtable/address values that the decompiler rendered as 3-character string literals.

Fallout's x86 code stores some addresses with `mov dword ptr [this], 0x00XXXXXX`.  When the
decompiler prints the immediate as a string, the source gets `m_p = "@\\r`"`: the literal's
bytes are the little-endian address, but the C compiler stores the *address of the literal*
instead.  Storing that in a vtable slot makes a later virtual call branch into text
(for example `GetAt` -> "Data").

Usage:
    python3 tools/emu/find_literal_vtables.py /tmp/fnv_decomp/src

Every hit is a candidate; check the line and decide whether it is a real string (a console
token such as "Off") or an address assignment (`vtbl`, `vptr`, `m_p`, `*this`, ...).
"""
import argparse
import ast
import os
import re
import sys

LITERAL = re.compile(r'"((?:\\.|[^"\\])*)"')
ADDRESS_LOW = 0x00400000
ADDRESS_HIGH = 0x01200000
POINTER_HINT = re.compile(
    r'(vtable|vtbl|vptr|m_p|m_vft|m_vtbl|m_ptr|pStr|pFile|struct|this\s*\)|this\s*=|\bv\s*=|\bf0\s*=)',
    re.IGNORECASE,
)


def candidates(path):
    with open(path, encoding='utf-8', errors='ignore') as f:
        for lineno, line in enumerate(f, 1):
            stripped = line.lstrip()
            if stripped.startswith('//') or stripped.startswith('#'):
                continue
            for match in LITERAL.finditer(line):
                try:
                    text = ast.literal_eval('"' + match.group(1) + '"')
                except (ValueError, SyntaxError):
                    continue
                if not isinstance(text, str):
                    continue
                raw = text.encode('latin-1', 'ignore')
                if not 1 <= len(raw) <= 3:
                    continue
                value = raw[0]
                if len(raw) > 1:
                    value |= raw[1] << 8
                if len(raw) > 2:
                    value |= raw[2] << 16
                if not ADDRESS_LOW <= value <= ADDRESS_HIGH:
                    continue
                if POINTER_HINT.search(line) or line.count('"') <= 2 and '=' in line:
                    yield lineno, value, line.strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', help='decompiled source tree (for example /tmp/fnv_decomp/src)')
    parser.add_argument('--all', action='store_true',
                        help='also print literals whose line has no pointer-like hint')
    args = parser.parse_args()

    total = 0
    for dirpath, _, files in os.walk(args.root):
        for name in sorted(files):
            if not name.endswith(('.cpp', '.h', '.inl')):
                continue
            path = os.path.join(dirpath, name)
            for lineno, value, line in candidates(path):
                if not args.all and not POINTER_HINT.search(line) and line.count('"') > 2:
                    continue
                print('%s:%d: 0x%06X  %s' % (path, lineno, value, line[:160]))
                total += 1
    print('candidates: %d' % total)
    return 0 if total else 1


if __name__ == '__main__':
    sys.exit(main())
