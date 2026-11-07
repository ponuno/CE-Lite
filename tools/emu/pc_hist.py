#!/usr/bin/env python3
"""pc_hist.py -- symbolise the PC samples written by emu_main.c's FNVEMU_PC sampler.

Run the emulator with FNVEMU_PC=1; every 2 s the sampler appends a line like

    PC sample: 0x7a8a48 x37 0x7a8a4c x2

This script aggregates those lines from a run log, maps the runtime PC through `nm emu.elf` to the
`__fnv_F_<exe>` name, and then through units.json to the function and source file.

Usage:
  python3 tools/emu/pc_hist.py ~/fnvemu/run.log
  python3 tools/emu/pc_hist.py run.log --elf work/emu.elf --units C:/fnv-tools/units.json
  python3 tools/emu/pc_hist.py run.log --top 10 --json
"""
import argparse
import bisect
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


def first_file(*cands):
    for c in cands:
        if not c:
            continue
        p = Path(os.path.expanduser(str(c)))
        if p.is_file():
            return p
    return None


def find_elf(log, explicit):
    if explicit:
        return Path(explicit)
    for p in (os.environ.get('FNV_ELF'), log.parent / 'work' / 'emu.elf', log.parent / 'emu.elf'):
        if p and Path(p).is_file():
            return Path(p)
    return None


def find_units(explicit):
    if explicit:
        return Path(explicit)
    for c in (os.environ.get('FNV_UNITS'), 'units.json', 'C:/fnv-tools/units.json',
              'C:/Users/vasya/Downloads/units.json', '/mnt/c/fnv-tools/units.json',
              '/mnt/c/Users/vasya/Downloads/units.json'):
        if c:
            p = Path(os.path.expanduser(c))
            if p.is_file():
                return p
    return None


def nm_map(elf):
    if not elf:
        return {}
    nm = shutil.which('arm-linux-gnueabihf-nm') or shutil.which('arm-none-eabi-nm') or shutil.which('nm')
    if not nm:
        return {}
    try:
        out = subprocess.run([nm, str(elf)], capture_output=True, text=True, errors='replace', timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    m = {}
    for line in out.splitlines():
        p = line.split()
        if len(p) >= 3 and p[1] in 'TtWwVv':
            mm = re.match(r'__fnv_F_([0-9a-fA-F]{8})$', p[2])
            if mm:
                try:
                    m[int(p[0], 16)] = int(mm.group(1), 16)
                except ValueError:
                    pass
    return m


class Units:
    def __init__(self, path):
        self.starts, self.entries = [], []
        if not path:
            return
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        rows = []
        for u in data.get('units', []):
            for f in u.get('functions', []):
                try:
                    a = int(f['address'], 16)
                except (KeyError, ValueError):
                    continue
                rows.append((a, a + int(f.get('size', 0)), f.get('symbol', '?'), u.get('source', '?')))
        rows.sort()
        self.entries = rows
        self.starts = [r[0] for r in rows]

    def at(self, addr):
        i = bisect.bisect_right(self.starts, addr) - 1
        if i >= 0 and self.entries[i][0] <= addr < self.entries[i][1]:
            return self.entries[i]
        return None


def pretty(name):
    if not name:
        return '?'
    name = name.replace('~', '@')
    prefix = ''
    for p, label in (('??_7', 'vtable '), ('??_E', 'vector dtor '), ('??_G', 'scalar dtor '),
                     ('??_R', 'RTTI '), ('??0', 'ctor '), ('??1', 'dtor ')):
        if name.startswith(p):
            prefix, name = label, name[len(p):]
            break
    core = name[1:] if name.startswith('?') else name
    left, _, _ = core.partition('@@')
    parts = [p for p in left.split('@') if p]
    if not parts:
        return prefix + name
    return prefix + ('::'.join(list(reversed(parts[1:])) + [parts[0]]) if len(parts) > 1 else parts[0])


SYSCALLS = {
    0: 'restart_syscall', 3: 'read', 4: 'write', 5: 'open', 6: 'close',
    114: 'wait4', 162: 'nanosleep', 168: 'poll', 174: 'rt_sigaction',
    192: 'mmap2', 240: 'futex', 252: 'epoll_wait', 265: 'clock_nanosleep',
    271: 'ppoll', 292: 'recvfrom', 322: 'openat', 384: 'getrandom',
}


def syscall_name(n):
    return SYSCALLS.get(n, '?')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('log', help='run.log with PC sample lines')
    ap.add_argument('--elf', help='emu.elf (default: next to the log)')
    ap.add_argument('--units', help='units.json (default: auto)')
    ap.add_argument('--top', type=int, default=12, help='rows to print (default 12)')
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args()

    log = Path(args.log)
    if not log.is_file():
        sys.exit('no log: %s' % log)
    counts = {}
    syscounts = {}
    for line in log.read_text(encoding='utf-8', errors='replace').splitlines():
        if not line.startswith('PC sample:'):
            continue
        pc_part, _, sc_part = line.partition('| syscall:')
        for m in re.finditer(r'0x([0-9a-fA-F]+)\s+x(\d+)', pc_part):
            pc = int(m.group(1), 16)
            counts[pc] = counts.get(pc, 0) + int(m.group(2))
        for m in re.finditer(r'0x([0-9a-fA-F]+)\s+x(\d+)', sc_part):
            sc = int(m.group(1), 16)
            syscounts[sc] = syscounts.get(sc, 0) + int(m.group(2))
    if not counts:
        sys.exit('no "PC sample:" lines in %s (run with FNVEMU_PC=1)' % log)

    elf = find_elf(log, args.elf)
    rmap = nm_map(elf)
    units = Units(find_units(args.units))
    rows = []
    for pc, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        exe = rmap.get(pc)
        f = units.at(exe) if exe else None
        rows.append({
            'runtime_pc': pc, 'count': n, 'exe': exe,
            'function': pretty(f[2]) if f else None,
            'source': f[3] if f else None,
        })

    if args.json:
        json.dump({'log': str(log), 'elf': str(elf) if elf else None, 'rows': rows,
                   'syscalls': [{'nr': sc, 'name': syscall_name(sc), 'count': n}
                                for sc, n in sorted(syscounts.items(), key=lambda kv: -kv[1])]},
                  sys.stdout, indent=2)
        sys.stdout.write('\n')
        return

    print('log   %s' % log)
    print('elf   %s' % elf)
    print('')
    print('%-10s %-7s %-10s %-44s %s' % ('runtime', 'count', 'exe', 'function', 'source'))
    for r in rows[:args.top]:
        print('0x%-8x %-7d %-10s %-44s %s' % (
            r['runtime_pc'], r['count'],
            ('0x%08x' % r['exe']) if r['exe'] else '?',
            r['function'] or '?', r['source'] or '?'))
    if syscounts:
        print('')
        print('%-8s %-24s %s' % ('syscall', 'name', 'count'))
        for sc, n in sorted(syscounts.items(), key=lambda kv: -kv[1]):
            print('0x%-6x %-24s %d' % (sc, syscall_name(sc), n))
    if rows and rows[0]['count'] > sum(x['count'] for x in rows[1:]) * 2:
        print('')
        print('hint: one PC dominates; the guest is probably in a tight loop at %s' % (rows[0]['function'] or '?'))


if __name__ == '__main__':
    main()
