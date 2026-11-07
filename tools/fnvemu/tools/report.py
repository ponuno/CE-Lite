#!/usr/bin/env python3
# report.py emu.elf run.log gdb.out seconds  -> a compact report: how far the run got, the fault, the call chain
import re, subprocess, sys, bisect
elf, log, gdbout, secs = sys.argv[1:5]
syms = []
for line in subprocess.run(['arm-linux-gnueabihf-nm', '-n', '-S', '--defined-only', elf], capture_output=True, text=True).stdout.splitlines():
    p = line.split()
    if len(p) == 4 and p[2] in 'TtWw':
        a, sz, name = int(p[0], 16), int(p[1], 16), p[3]
        if sz and not name.startswith('$'): syms.append((a, sz, name))
syms.sort(); addrs = [s[0] for s in syms]
def sym(v):
    i = bisect.bisect_right(addrs, v) - 1
    if i >= 0:
        a, sz, n = syms[i]
        if a <= v < a + sz: return '%s+%#x' % (n, v - a)
    return None
L = open(log, errors='replace').read().splitlines()
G = open(gdbout, errors='replace').read()
out = []
blocks = {}
out.append('fnvemu report  (%s s)' % secs)
stages = [l for l in L if l.startswith('-- ') or l.startswith('NiMain') or l.startswith('TES ') or l.startswith('LoadDataFiles') or l.startswith('fnvemu:') or l.startswith('TIMEOUT')]
out.append('progress: ' + ' | '.join(stages[-6:]))
m = re.search(r'received signal (\S+)', G) or re.search(r'Program terminated with signal (\S+)', G)
ex = re.search(r'exited (normally|with code \S+)', G)
out.append('result: ' + (('signal ' + m.group(1)) if m else ('exited ' + ex.group(1)) if ex else 'see gdb section'))
miss = [l for l in L if l.startswith('MISSING')]
out.append('\n=== MISSING (%d) ===' % len(miss)); out += miss[-40:]
out.append('\n=== last log lines ===')
tail = []
for l in [l for l in L if not l.startswith('MISSING') and 'is not compiled yet' not in l and not l.startswith('static init ')][-400:]:
    if tail and tail[-1][0] == l: tail[-1][1] += 1
    else: tail.append([l, 1])
out += [l if n == 1 else '%s   (x%d)' % (l, n) for l, n in tail[-40:]]
regs = dict(re.findall(r'^(r\d+|sp|lr|pc)\s+(0x[0-9a-f]+)', G, re.M))
if regs:
    out.append('\n=== fault ===')
    for r in ('pc', 'lr'):
        v = int(regs[r], 16); out.append('%s = %#x  %s' % (r, v, sym(v) or '?'))
    out.append(' '.join('%s=%s' % (r, regs[r]) for r in ['r%d' % i for i in range(13)] + ['sp'] if r in regs))
ab = [l for l in L if 'abort bt:' in l]
if ab:
    out.append('\n=== abort backtrace (ARM unwind tables, innermost first) ===')
    for w in ab[-1].split('abort bt:')[1].split():
        try: v = int(w, 16)
        except ValueError: continue
        out.append('  %#x  %s' % (v, sym(v - 1) or sym(v) or '?'))
ab2 = [l for l in L if 'abort stack:' in l]
if ab2:
    out.append('\n=== abort stack scan (return addresses after a BL, innermost first) ===')
    for w in ab2[-1].split('abort stack:')[1].split():
        v = int(w, 16); out.append('  %#x  %s' % (v, sym(v - 4) or sym(v) or '?'))
sec = lambda name: (G.split('=== %s ===' % name, 1)[1].split('\n=== ', 1)[0].strip() if '=== %s ===' % name in G else '')
for name in ('backtrace', 'all threads', 'code at pc', 'memory behind registers', 'strings with % near sp'):
    s = sec(name)
    if s: out.append('\n=== %s ===\n%s' % (name, s))
st = sec('stack')
if st:
    out.append('\n=== stack words that are code addresses (likely return addresses, innermost first) ===')
    seen = 0
    for m2 in re.finditer(r'^(0x[0-9a-f]+)[^:]*:\s*(.*)$', st, re.M):
        base = int(m2.group(1), 16)
        for k, w in enumerate(m2.group(2).split()):
            try: v = int(w, 16)
            except ValueError: continue        # "(cannot read stack: ...)" and other gdb prose
            s2 = sym(v)
            if s2 and v & 3 == 0:
                out.append('  sp+%#05x: %#x  %s' % (base + 4 * k - int(regs.get('sp', '0'), 16), v, s2)); seen += 1
        if seen > 40: break
if 'TIMEOUT' in open(log, errors='replace').read():
    out.append('\n(the run was interrupted after the timeout: the backtraces show where it was waiting)')
text = '\n'.join(out)
parts = re.split(r'(?m)^(?==== )', text)
head = parts[0]; secs_ = {}
for p_ in parts[1:]:
    secs_[p_.split(' ===')[0][4:]] = p_
order = ['fault', 'abort backtrace', 'abort stack scan', 'backtrace', 'memory behind registers', 'strings with % near sp', 'stack words that are code addresses (likely return addresses, innermost first)', 'MISSING', 'last log lines', 'code at pc', 'all threads']
res = [head]
for k in order:
    for kk in list(secs_):
        if kk.startswith(k): res.append(secs_.pop(kk))
res += list(secs_.values())
print('\n'.join(x.rstrip('\n') + '\n' for x in res))
