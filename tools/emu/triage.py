#!/usr/bin/env python3
"""triage.py -- turn an fnvemu report.txt into a readable crash summary.

The loop "run -> read report -> find the address in units.json -> find the unit -> find the decompiled
function -> guess the bug" is the slow part of bringing up a new record type.  This script does the
mechanical part: it maps every address in the report to its function/unit/source line, pulls the
`@fnv` comment from the decompilation, classifies the fault (weak trap, null/bad pointer, BAD FREE,
destructor chain), and prints candidate next steps.

Usage:
  python3 tools/emu/triage.py ~/fnvemu/report.txt
  python3 tools/emu/triage.py report.txt --units C:/fnv-tools/units.json --decomp ext/fnv_decomp
  python3 tools/emu/triage.py report.txt --baseline old_report.txt
  python3 tools/emu/triage.py report.txt --json > triage.json

Paths are found automatically from the report location / environment:
  FNV_UNITS, FNV_DECOMP, FNV_ELF, FNV_TRAPS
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


# --------------------------------------------------------------------------------------------- paths

def first_file(*candidates):
    for c in candidates:
        if not c:
            continue
        p = Path(os.path.expanduser(os.path.expandvars(str(c))))
        if p.is_file():
            return p
    return None


def first_dir(*candidates):
    for c in candidates:
        if not c:
            continue
        p = Path(os.path.expanduser(os.path.expandvars(str(c))))
        if p.is_dir():
            return p
    return None


def find_units(report, explicit):
    if explicit:
        return Path(explicit)
    here = report.parent
    return first_file(
        os.environ.get('FNV_UNITS'),
        here / 'units.json',
        here.parent / 'units.json',
        Path.cwd() / 'units.json',
        Path.cwd() / 'ext' / 'fnv_decomp' / 'build' / 'units.json',
        here / 'ext' / 'fnv_decomp' / 'build' / 'units.json',
        'C:/fnv-tools/units.json',
        'C:/Users/vasya/Downloads/units.json',
        '/mnt/c/fnv-tools/units.json',
        '/mnt/c/Users/vasya/Downloads/units.json',
    )


def find_decomp(report, units, explicit):
    if explicit:
        return Path(explicit)
    cands = [os.environ.get('FNV_DECOMP'), report.parent / 'ext' / 'fnv_decomp',
             Path.cwd() / 'ext' / 'fnv_decomp', '/tmp/fnv_decomp']
    if units and units.name == 'units.json' and units.parent.name == 'build':
        cands.insert(0, units.parent.parent)
    return first_dir(*cands)


def find_elf(report, explicit):
    if explicit:
        return Path(explicit)
    return first_file(
        os.environ.get('FNV_ELF'),
        report.parent / 'work' / 'emu.elf',
        report.parent / 'emu.elf',
    )


def find_traps(elf, explicit):
    if explicit:
        return Path(explicit)
    if elf:
        for p in (elf.parent / 'named_traps.s', elf.parent / 'tools' / 'named_traps.s'):
            if p.is_file():
                return p
    return None


EXE_SYM_RE = re.compile(r'__fnv_F_([0-9a-fA-F]{8})')


def load_elf_symbols(elf):
    """runtime address -> exe address, from `nm emu.elf` (the names are __fnv_F_<exe address>)."""
    if not elf:
        return {}
    elf = Path(elf)
    if not elf.is_file():
        return {}
    nm = shutil.which('arm-linux-gnueabihf-nm') or shutil.which('arm-none-eabi-nm') or shutil.which('nm')
    if not nm:
        return {}
    try:
        out = subprocess.run([nm, str(elf)], capture_output=True, text=True, errors='replace', timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    mapping = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 3 or parts[1] not in 'TtWwVv':
            continue
        m = EXE_SYM_RE.fullmatch(parts[2])
        if m:
            try:
                mapping[int(parts[0], 16)] = int(m.group(1), 16)
            except ValueError:
                pass
    return mapping


def disassemble(elf, start, stop):
    """Small window around a runtime address, for the caller of the fault."""
    if not elf:
        return []
    objdump = (shutil.which('arm-linux-gnueabihf-objdump') or shutil.which('arm-none-eabi-objdump')
               or shutil.which('objdump'))
    if not objdump:
        return []
    try:
        out = subprocess.run([objdump, '-d', '--no-show-raw-insn',
                              '--start-address=%d' % max(0, start), '--stop-address=%d' % stop,
                              str(elf)], capture_output=True, text=True, errors='replace', timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    lines = []
    for line in out.splitlines():
        m = re.match(r'^\s*([0-9a-f]+):\s*(.*)$', line)
        if m:
            lines.append((int(m.group(1), 16), m.group(2).strip()))
    return lines


def exe_addr(sym, runtime, elf_map):
    m = EXE_SYM_RE.search(sym or '')
    if m:
        return int(m.group(1), 16)
    return (elf_map or {}).get(runtime)


# -------------------------------------------------------------------------------------------- symbols

class Symbols:
    def __init__(self, units_path):
        data = json.loads(units_path.read_text(encoding='utf-8'))
        self.functions = []          # (start, end, symbol, source)
        self.refs = []               # (address, name, source)
        for u in data.get('units', []):
            src = u.get('source', '?')
            for f in u.get('functions', []):
                try:
                    start = int(f['address'], 16)
                except (KeyError, ValueError):
                    continue
                self.functions.append((start, start + int(f.get('size', 0)), f.get('symbol', '?'), src))
            for name, a in (u.get('symbols') or {}).items():
                try:
                    self.refs.append((int(a, 16), name, src))
                except (TypeError, ValueError):
                    pass
        self.functions.sort()
        self._starts = [f[0] for f in self.functions]
        self._by_addr = {}
        for addr, name, src in self.refs:
            self._by_addr.setdefault(addr, []).append((name, src))

    def function_at(self, addr):
        i = bisect.bisect_right(self._starts, addr) - 1
        if i >= 0:
            start, end, name, src = self.functions[i]
            if start <= addr < end:
                return start, end, name, src
        return None

    def names_at(self, addr):
        seen, out = set(), []
        for name, src in self._by_addr.get(addr, []):
            if name not in seen:
                seen.add(name)
                out.append((name, src))
        return out

    def all_names(self, addr, limit=6):
        out = []
        fn = self.function_at(addr)
        if fn:
            out.append((fn[2], fn[3], 'definition'))
        for name, src in self.names_at(addr):
            if all(name != n for n, _, _ in out):
                out.append((name, src, 'binding'))
        return out[:limit]


SPECIAL = [('??_7', 'vtable '), ('??_E', 'vector dtor '), ('??_G', 'scalar dtor '),
           ('??_R', 'RTTI '), ('??0', 'ctor '), ('??1', 'dtor ')]


def pretty(name):
    """Best-effort readability for MSVC decorated names (not a full demangler)."""
    if not name:
        return '?'
    if '~' in name and '@' not in name:
        name = name.replace('~', '@')       # GNU ld renames '@' to '~' in ELF symbols
    prefix = ''
    for p, label in SPECIAL:
        if name.startswith(p):
            prefix = label
            name = name[len(p):]
            break
    core = name[1:] if name.startswith('?') else name
    left, sep, _ = core.partition('@@')
    parts = [p for p in left.split('@') if p]
    if not parts:
        return prefix + name
    fn, scopes = parts[0], parts[1:]
    if scopes:
        return prefix + '::'.join(list(reversed(scopes)) + [fn])
    return prefix + fn


def short_sym(name):
    if name.startswith('__fnv_F_'):
        return name[8:]
    return pretty(name)


# --------------------------------------------------------------------------------------------- report

def parse_report(path):
    text = path.read_text(encoding='utf-8', errors='replace')
    lines = text.splitlines()
    out = {'path': str(path), 'text': text, 'lines': lines}

    def section(title):
        buf, on = [], False
        for line in lines:
            if re.match(r'^=== %s ===' % re.escape(title), line):
                on = True
                continue
            if on and re.match(r'^=== ', line):
                break
            if on:
                buf.append(line)
        return buf

    out['fault'] = {}
    for line in lines:
        m = re.match(r'^pc\s*=\s*0x([0-9a-fA-F]+)\s+(\S+)', line)
        if m:
            out['fault']['pc'] = int(m.group(1), 16)
            out['fault']['pc_sym'] = m.group(2)
        m = re.match(r'^lr\s*=\s*0x([0-9a-fA-F]+)\s+(\S+)', line)
        if m:
            out['fault']['lr'] = int(m.group(1), 16)
            out['fault']['lr_sym'] = m.group(2)
        m = re.match(r'^result:\s*(.+)$', line)
        if m:
            out['result'] = m.group(1).strip()

    out['regs'] = {}
    for line in lines:
        for m in re.finditer(r'\b(r\d+|sp|lr|pc|cpsr)\s*=\s*(0x[0-9a-fA-F]+)', line):
            out['regs'][m.group(1)] = int(m.group(2), 16)

    out['backtrace'] = []
    for line in section('backtrace'):
        m = re.match(r'^#(\d+)\s+0x([0-9a-fA-F]+)\s+in\s+(\S+)', line)
        if m:
            out['backtrace'].append({'n': int(m.group(1)), 'addr': int(m.group(2), 16),
                                     'sym': m.group(3), 'exe': None})

    out['stack'] = []
    for line in section('stack words that are code addresses (likely return addresses, innermost first)'):
        m = re.match(r'^\s*sp\+0x([0-9a-fA-F]+):\s*0x([0-9a-fA-F]+)\s+(\S+)', line)
        if m:
            out['stack'].append((int(m.group(1), 16), int(m.group(2), 16), m.group(3)))

    out['missing'] = []
    for line in lines:
        m = re.match(r'^MISSING \(#(\d+), call (\d+), returns (\d+)\):\s*(.*)$', line)
        if m:
            out['missing'].append({'n': int(m.group(1)), 'calls': int(m.group(2)),
                                   'name': m.group(4).strip()})

    out['strings'] = []
    for line in section('strings with % near sp'):
        m = re.match(r'^\s*sp\+0x([0-9a-fA-F]+)\s*->\s*0x([0-9a-fA-F]+):\s*(.*)$', line)
        if m:
            out['strings'].append((int(m.group(1), 16), int(m.group(2), 16), m.group(3)))

    out['bad_free'] = [l for l in lines if l.startswith('BAD FREE')]
    out['log'] = section('last log lines')

    out['code'] = []
    for line in section('code at pc'):
        m = re.match(r'^\s*(=>\s*)?0x([0-9a-fA-F]+)\s*<([^>]+)>:\s*(.*)$', line)
        if m:
            out['code'].append({'pc': int(m.group(2), 16), 'sym': m.group(3),
                                'insn': m.group(4).strip(), 'current': bool(m.group(1))})
    return out


# --------------------------------------------------------------------------------------------- traps

def load_traps(path):
    if not path or not Path(path).is_file():
        return {}
    text = Path(path).read_text(encoding='utf-8', errors='replace')
    out = {}
    for m in re.finditer(r'\.Ln(\d+):\s*\.asciz\s*"([^"]+)"', text):
        out[int(m.group(1))] = m.group(2)
    for m in re.finditer(r'\.Ln(\d+):\s*\.asciz\s*"([^"]+)"', text):
        pass
    return out


def trap_name(traps, insn):
    m = re.search(r'\budf\s*#(0x[0-9a-fA-F]+|\d+)', insn)
    if not m:
        return None
    v = int(m.group(1), 16) if m.group(1).lower().startswith('0x') else int(m.group(1))
    return traps.get(v)


# ----------------------------------------------------------------------------------------- source ctx

class SourceReader:
    def __init__(self, root):
        self.root = root
        self.cache = {}

    def lines(self, source):
        if not self.root or not source:
            return None
        if source in self.cache:
            return self.cache[source]
        p = self.root / source
        if not p.is_file():
            self.cache[source] = None
            return None
        try:
            self.cache[source] = p.read_text(encoding='latin1').splitlines()
        except OSError:
            self.cache[source] = None
        return self.cache[source]

    def context(self, source, addr, before=4):
        lines = self.lines(source)
        if not lines:
            return []
        pats = ('@fnv 0x%08x' % addr, '@fnv 0x%X' % addr, '0x%08x' % addr, '0x%X' % addr)
        hit = None
        for i, line in enumerate(lines):
            if any(p.lower() in line.lower() for p in pats):
                hit = i
                break
        if hit is None:
            return []
        start = max(0, hit - before)
        while start > 0 and lines[start - 1].strip().startswith('//'):
            start -= 1
        block = lines[start:hit + 2]
        return [l.rstrip() for l in block if l.strip()][-8:]


# ---------------------------------------------------------------------------------------------- triage

def pointer_kind(v):
    if v == 0:
        return 'null'
    if 0x10000 <= v < 0x40000000:
        return 'game heap / low address'
    if 0x40000000 <= v < 0x41000000:
        return 'emulator stack'
    if 0x9c0000 <= v < 0xa80000:
        return 'emulator text/trap area'
    if v < 0x10000:
        return 'small integer / offset'
    if 0x41000000 <= v < 0x80000000:
        return 'not mapped by fnvemu (looks like float bits or garbage)'
    return 'not a plausible pointer'


def classify(rep, syms, traps, reader):
    fault = rep.get('fault') or {}
    pc = fault.get('pc', 0)
    pc_exe = fault.get('pc_exe') or pc
    insn = ''
    for c in rep.get('code', []):
        if c['pc'] == pc:
            insn = c['insn']
            break
    if not insn:
        for c in rep.get('code', []):
            if c.get('current'):
                insn = c['insn']
                break

    cls = {'kind': 'unknown', 'detail': '', 'base_reg': None, 'base_value': None,
           'trap': None, 'trap_name': None}

    m = re.search(r'\[(r\d+|sp|lr|pc)(?:,[^\]]*)?\]', insn)
    if m:
        cls['base_reg'] = m.group(1)
        cls['base_value'] = rep['regs'].get(m.group(1))

    if 'udf' in insn:
        cls['kind'] = 'weak trap / missing function'
        cls['trap'] = trap_name(traps, insn)
        cls['trap_name'] = cls['trap']
        cls['detail'] = ('the unit that defines this address is not built (header unit or uncompiled unit); '
                         'the weak udf trap was called')
        return cls, insn

    if cls['base_reg']:
        v = cls['base_value']
        kind = pointer_kind(v) if v is not None else 'unknown'
        if v == 0:
            cls['kind'] = 'null pointer dereference'
            cls['detail'] = 'base register is null'
        elif not (0x10000 <= v < 0x40000000):
            cls['kind'] = 'bad pointer dereference'
            cls['detail'] = 'base register %s = 0x%x (%s)' % (cls['base_reg'], v, kind)
        else:
            cls['kind'] = 'pointer dereference inside game heap'
            cls['detail'] = 'base register %s = 0x%x; the field itself is probably corrupt or the wrong offset' % (
                cls['base_reg'], v)
        return cls, insn

    low = (fault.get('pc_sym') or '').lower()
    chain = ' '.join(x['sym'] for x in rep.get('backtrace', []))
    if 'free' in low or '~' in low or 'FUN_0047a1a0' in chain or 'FUN_00402d50' in chain:
        cls['kind'] = 'Free/destructor chain'
        cls['detail'] = 'look at the symbol binding for BaseFormComponent::Free and the destructor offsets'
    elif any(m['name'] and (m['name'] in (fault.get('pc_sym') or '')) for m in rep.get('missing', [])):
        cls['kind'] = 'missing function'
        cls['detail'] = 'the function is in the MISSING list'
    return cls, insn


def suggest(rep, cls, syms, reader):
    out = []
    pc = (rep.get('fault') or {}).get('pc_exe') or (rep.get('fault') or {}).get('pc', 0)
    fn = syms.function_at(pc) if syms else None
    names = syms.all_names(pc) if syms else []
    if cls['kind'] == 'weak trap / missing function':
        out.append('implement this folded getter in platform/src/shims.c (or add the missing unit), '
                   'using the decompiled source/aliases below')
        if cls.get('trap_name'):
            out.append('trap name: %s' % pretty(cls['trap_name']))
    elif cls['kind'] in ('null pointer dereference', 'bad pointer dereference'):
        out.append('inspect the caller chain: the object is probably not initialized yet (constructor only set '
                   'the vtable) or the getter offset is wrong')
        if cls['kind'] == 'null pointer dereference':
            out.append('if the base is a global (g_thePlayer, pPlayer, ...), it may legitimately be null in '
                       'this stage; add a null guard in the caller or a small shim')
    elif cls['kind'] == 'Free/destructor chain':
        out.append('check ?Free@BaseFormComponent / ?Init@BaseFormComponent bindings in units.json; '
                   'the real default implementations are the empty 0x00483710')
    if fn:
        out.append('definition: %s in %s' % (pretty(fn[2]), fn[3]))
    if len(names) > 1:
        out.append('address has %d names (folded getter / alias): %s' % (
            len(names), ', '.join(pretty(n) for n, _, _ in names[:4])))
    return out


def load_all(args):
    report = Path(args.report)
    if not report.is_file():
        sys.exit('no report: %s' % report)
    units = find_units(report, args.units)
    if not units or not units.is_file():
        sys.exit('no units.json: pass --units (or set FNV_UNITS)')
    decomp = find_decomp(report, units, args.decomp)
    elf = find_elf(report, args.elf)
    traps_path = find_traps(elf, args.traps)
    elf_map = load_elf_symbols(elf)
    rep = parse_report(report)
    fault = rep.get('fault') or {}
    fault['pc_exe'] = exe_addr(fault.get('pc_sym'), fault.get('pc', 0), elf_map)
    fault['lr_exe'] = exe_addr(fault.get('lr_sym'), fault.get('lr', 0), elf_map)
    for frame in rep.get('backtrace', []):
        frame['exe'] = exe_addr(frame.get('sym'), frame.get('addr', 0), elf_map)
    return {
        'report': rep,
        'symbols': Symbols(units),
        'reader': SourceReader(decomp),
        'traps': load_traps(traps_path),
        'paths': {'units': units, 'decomp': decomp, 'elf': elf, 'traps': traps_path},
    }


def baseline_diff(rep, base):
    old = parse_report(Path(base))
    out = {'old_result': old.get('result'), 'new_result': rep.get('result'),
           'old_pc': old.get('fault'), 'new_pc': rep.get('fault'),
           'new_missing': [], 'gone_missing': []}
    om = {m['name'] for m in old.get('missing', [])}
    nm = {m['name'] for m in rep.get('missing', [])}
    out['new_missing'] = sorted(nm - om)
    out['gone_missing'] = sorted(om - nm)
    return out


def fmt_report(rep, syms, reader, traps, paths, base=None, show_disasm=True):
    lines = []
    fault = rep.get('fault') or {}
    pc = fault.get('pc', 0)
    pc_exe = fault.get('pc_exe') or pc
    fn = syms.function_at(pc_exe) if syms else None
    names = syms.all_names(pc_exe) if syms else []
    cls, insn = classify(rep, syms, traps, reader)

    lines.append('report   %s' % rep['path'])
    if paths.get('units'):
        lines.append('units    %s' % paths['units'])
    if paths.get('decomp'):
        lines.append('decomp   %s' % paths['decomp'])
    if paths.get('elf'):
        lines.append('elf      %s' % paths['elf'])
    lines.append('')
    lines.append('result   %s' % (rep.get('result') or '?'))
    if fn:
        lines.append('fault    exe=0x%08x  %s (+0x%x)  %s' % (
            pc_exe, pretty(fn[2]), max(0, pc_exe - fn[0]), fn[3]))
    else:
        lines.append('fault    exe=0x%08x  %s' % (pc_exe, fault.get('pc_sym', '?')))
    if pc != pc_exe:
        lines.append('runtime  pc=0x%x  lr=0x%x' % (pc, fault.get('lr', 0)))
    if insn:
        lines.append('insn     %s' % insn)
    if cls.get('base_reg'):
        v = cls.get('base_value')
        lines.append('base     %s = %s  (%s)' % (
            cls['base_reg'], ('0x%x' % v) if v is not None else '?',
            pointer_kind(v) if v is not None else 'unknown'))
    lines.append('class    %s: %s' % (cls['kind'], cls['detail']))
    if cls.get('trap_name'):
        lines.append('trap     %s' % pretty(cls['trap_name']))

    if fn:
        ctx = reader.context(fn[3], fn[0])
        if ctx:
            lines.append('')
            lines.append('source   %s' % fn[3])
            for l in ctx:
                lines.append('  ' + l)

    if len(rep.get('backtrace', [])) > 1:
        lines.append('')
        lines.append('chain')
        for frame in rep['backtrace'][:12]:
            addr, sym, exe = frame['addr'], frame['sym'], frame.get('exe')
            f = syms.function_at(exe) if (syms and exe) else None
            if f:
                lines.append('  #%-2d exe=0x%-8x %-42s %s' % (
                    frame['n'], exe, pretty(f[2]) + ('+0x%x' % (exe - f[0]) if exe != f[0] else ''), f[3]))
            else:
                lines.append('  #%-2d runtime=0x%-8x %s' % (frame['n'], addr, sym))

    if show_disasm and paths.get('elf') and len(rep.get('backtrace', [])) > 1:
        caller = rep['backtrace'][1]
        window = disassemble(paths['elf'], caller['addr'] - 0x20, caller['addr'] + 0x60)
        if window:
            lines.append('')
            lines.append('caller code (runtime 0x%x is frame #1\'s return address)' % caller['addr'])
            for a, text in window:
                mark = ' <= frame #1 return address' if a == caller['addr'] else ''
                m = re.search(r'\b(?:b|bl|blx)\s+([0-9a-f]+)\b', text)
                if m:
                    try:
                        if int(m.group(1), 16) == pc:
                            mark += '  <= jumps to the fault'
                    except ValueError:
                        pass
                lines.append('  0x%-8x %s%s' % (a, text, mark))

    miss = rep.get('missing', [])
    if miss:
        lines.append('')
        lines.append('missing  %d' % len(miss))
        for m in miss[:8]:
            lines.append('  #%-3d call %-6d %s' % (m['n'], m['calls'], pretty(m['name'])))
        if len(miss) > 8:
            lines.append('  ... %d more' % (len(miss) - 8))

    if rep.get('bad_free'):
        lines.append('')
        lines.append('bad free  %d' % len(rep['bad_free']))
        for l in rep['bad_free'][:3]:
            lines.append('  ' + l)

    if rep.get('log'):
        lines.append('')
        lines.append('last log')
        for l in rep['log'][-6:]:
            lines.append('  ' + l)

    if len(names) > 1:
        lines.append('')
        lines.append('aliases at pc')
        for n, src, kind in names:
            lines.append('  %-9s %-48s %s' % (kind, pretty(n), src))

    lines.append('')
    lines.append('suggest')
    for s in suggest(rep, cls, syms, reader):
        lines.append('  - ' + s)

    if base:
        d = baseline_diff(rep, base)
        lines.append('')
        lines.append('vs baseline  %s' % base)
        lines.append('  old: %s  pc=%s' % (d['old_result'], (d['old_pc'] or {}).get('pc_sym')))
        lines.append('  new: %s  pc=%s' % (d['new_result'], (d['new_pc'] or {}).get('pc_sym')))
        if d['new_missing']:
            lines.append('  new MISSING: %s' % ', '.join(pretty(x) for x in d['new_missing'][:10]))
        if d['gone_missing']:
            lines.append('  gone MISSING: %s' % ', '.join(pretty(x) for x in d['gone_missing'][:10]))
    return '\n'.join(lines) + '\n'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('report', help='report.txt from run.sh')
    ap.add_argument('--units', help='units.json (default: auto)')
    ap.add_argument('--decomp', help='fnv_decomp directory with src/ (default: auto)')
    ap.add_argument('--elf', help='linked emu.elf (default: <report>/../work/emu.elf)')
    ap.add_argument('--traps', help='named_traps.s (default: next to emu.elf)')
    ap.add_argument('--baseline', help='older report.txt to diff against')
    ap.add_argument('--no-disasm', action='store_true', help='do not disassemble around the caller')
    ap.add_argument('--json', action='store_true', help='machine-readable output')
    args = ap.parse_args()

    data = load_all(args)
    if args.json:
        rep = data['report']
        fault = rep.get('fault') or {}
        pc_exe = fault.get('pc_exe') or fault.get('pc', 0)
        cls, insn = classify(rep, data['symbols'], data['traps'], data['reader'])
        fn = data['symbols'].function_at(pc_exe)
        out = {
            'report': rep['path'], 'result': rep.get('result'),
            'fault': fault, 'instruction': insn, 'class': cls,
            'function': pretty(fn[2]) if fn else None,
            'source': fn[3] if fn else None,
            'aliases': [{'name': pretty(n), 'source': s, 'kind': k}
                        for n, s, k in data['symbols'].all_names(pc_exe)],
            'missing': rep.get('missing', []),
            'bad_free': rep.get('bad_free', []),
            'paths': {k: str(v) if v else None for k, v in data['paths'].items()},
        }
        if args.baseline:
            out['baseline'] = baseline_diff(rep, args.baseline)
        json.dump(out, sys.stdout, indent=2)
        sys.stdout.write('\n')
        return
    sys.stdout.write(fmt_report(data['report'], data['symbols'], data['reader'], data['traps'],
                                data['paths'], args.baseline, not args.no_disasm))


if __name__ == '__main__':
    main()
