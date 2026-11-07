import struct, subprocess, sys
elf = open('out.elf','rb').read()
import os
X=os.environ.get('ARMGCC', 'arm-none-eabi')
sym = {l.split()[2]: int(l.split()[0],16) for l in subprocess.check_output([X+'-nm','out.elf'],text=True).splitlines() if len(l.split())==3}
# section table
shoff, = struct.unpack_from('<I', elf, 32); shnum, = struct.unpack_from('<H', elf, 48)
secs = [struct.unpack_from('<IIIIIIIIII', elf, shoff+40*i) for i in range(shnum)]
def rd(addr, tls=False):
    for s in secs:
        if s[1]==1 and s[3] <= addr < s[3]+s[5]: return struct.unpack_from('<I', elf, s[4]+addr-s[3])[0]
    raise KeyError(hex(addr))
rdata, data = sym['__fnv_D_00402000'], sym['__fnv_D_00403000']
tdata = next(s[3] for s in secs if s[2] & 0x400)
obj, traps = sym['__fnv_D_00403024'], sym['__fnv_traps']
checks = [
 ('fptrs[0] -> f1 (ARM)', rdata+0, sym['__fnv_F_00401000']),
 ('fptrs[1] -> f2 (ARM)', rdata+4, sym['__fnv_F_00401010']),
 ('fptrs[2] -> f3 not compiled -> trap 2', rdata+8, traps+8),
 ('fptrs[3] = NULL stays NULL', rdata+12, 0),
 ('cnames[0] -> "gamma" in copied .rdata', rdata+0x10, rdata+0x19),
 ('IAT GetTickCount -> unimplemented import trap 0', rdata+0x5c, traps+0),
 ('IAT Sleep -> platform __fnv_imp_Sleep', rdata+0x60, sym['__fnv_imp_Sleep']),
 ('table_data[0] value', data+0, 1),
 ('pcounter -> counter (bss tail)', data+0x10, data+0x54),
 ('pbss_end -> big_bss[999]', data+0x14, data+0x58+999*4),
 ('pmid -> table_data[2]', data+0x18, data+8),
 ('names[0] -> "alpha"', data+0x1c, rdata+0x1f),
 ('names[1] -> "beta"', data+0x20, rdata+0x14),
 ('pobj -> decomp definition +16, not the copy', data+0x48, obj+16),
 ('pmidcode -> trap 3 (f1+3)', data+0x4c, traps+12),
 ('pimp -> trap 4 (import thunk in code)', data+0x50, traps+16),
 ('tls[0] -> counter', tdata+0, data+0x54),
 ('tls[1] -> table_data[1]', tdata+4, data+4),
 ('PROVIDE __fnv_D_0040302c = decomp obj + 8', None, obj+8),
]
bad = 0
for name, at, want in checks:
    got = sym['__fnv_D_0040302c'] if at is None else rd(at)
    ok = got == want; bad += not ok
    print('%-48s %08x %s' % (name, got, 'ok' if ok else 'WANT %08x' % want))
t = struct.unpack_from('<I', elf, next(s[4]+traps-s[3] for s in secs if s[3] <= traps < s[3]+s[5]) + 8)[0]
print('trap 2 instruction %08x (udf #2 = e7f000f2)' % t)
print('FAIL' if bad else 'ALL OK')
