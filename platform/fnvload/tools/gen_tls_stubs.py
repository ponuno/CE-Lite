#!/usr/bin/env python3
"""gen_tls_stubs.py: storage for the units' own thread-locals (stitch's tls_own.txt): zeroed .tbss, 1 KiB each."""
import sys
names = open(sys.argv[1]).read().split()
out = ['.syntax unified']
for i, n in enumerate(names):
    out += ['.section .tbss.own_%d,"awT",%%nobits' % i, '.weak "%s"' % n, '.type "%s",%%object' % n, '"%s":' % n, '.space 1024']
out.append('.section .note.GNU-stack,"",%progbits')
open(sys.argv[2], 'w').write('\n'.join(out) + '\n')
print('tls stubs: %d' % len(names))
