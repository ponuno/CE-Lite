import struct, sys
# FalloutNV.exe 1.4.0.525 section layout as reported by pecheck on the user's copy; contents are zeros
base = 0x400000
secs = [('.text', 0x00001000, 12440971, 0, 0x60000020), ('.rdata', 0x00bdf000, 1716300, 1716736, 0x40000040),
        ('.data', 0x00d83000, 977564, 262656, 0xC0000040), ('.tls', 0x00e72000, 709, 1024, 0xC0000040),
        ('CONST', 0x00e73000, 31, 512, 0xC0000040), ('.reloc', 0x00e74000, 12, 512, 0x42000040)]
hdr = 0x400
off = hdr; raw = []
for n, va, vs, rs, fl in secs:
    raw.append(off if rs else 0); off += rs
out = bytearray(off)
out[0:2] = b'MZ'; struct.pack_into('<I', out, 0x3C, 0x80)
out[0x80:0x84] = b'PE\0\0'
struct.pack_into('<HHIIIHH', out, 0x84, 0x14c, len(secs), 0, 0, 0, 224, 0x102)
opt = 0x98
struct.pack_into('<H', out, opt, 0x10B); struct.pack_into('<I', out, opt + 28, base)
struct.pack_into('<I', out, opt + 92, 16)
struct.pack_into('<II', out, opt + 96 + 8 * 5, 0x00e74000, 12)  # reloc dir: one block, one entry
for i, (n, va, vs, rs, fl) in enumerate(secs):
    struct.pack_into('<8sIIIIIIHHI', out, opt + 224 + 40 * i, n.encode(), vs, va, rs, raw[i], 0, 0, 0, 0, fl)
r = raw[-1]
struct.pack_into('<IIHH', out, r, 0x00d83000, 12, 0x3000, 0)  # one HIGHLOW at .data+0 (value 0)
open(sys.argv[1], 'wb').write(out)
