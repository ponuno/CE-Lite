#!/usr/bin/env python3
"""audit_symbols.py -- find the address-binding bugs in fnv_decomp's units.json.

stitch binds every undefined name a unit refers to to an address from units.json.  A single address
can be listed by many units under different names (folded getters), and a name can be listed at an
address where another unit defines a completely different function.  Both cause the emulator to call
the wrong code, and one such bug can take a long time to find from a crash report.

This script groups units.json by address and reports:

  * def/ref mismatch  -- the address has a function definition and also a binding whose name is not
                         that function (0x00402d50: ~AlchemyItem defined, BaseFormComponent::Free bound);
  * incompatible      -- one class/method core has different MSVC signatures at the same address
                         (0x00629ab0: FUN_00629ab0(unsigned int) and FUN_00629ab0() -- callers of the
                         second one pass no argument and the first reads a stale register);
  * unbuilt           -- bindings but no function definition in any unit (header-unit getters such as
                         0x005d8a70 / 0x007af430 / 0x008d8520; they become weak udf traps);
  * many aliases      -- a folded getter used by many classes (candidate for one shim);
  * name multi-address-- one decorated name bound to different addresses (ambiguous).

Usage:
  python3 tools/stitch/audit_symbols.py units.json
  python3 tools/stitch/audit_symbols.py units.json --min-aliases 8 --out audit.md
  python3 tools/stitch/audit_symbols.py units.json --json > audit.json
  python3 tools/stitch/audit_symbols.py units.json --elf work/emu.elf   # also report what is defined in the link
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path


def norm_name(name):
    # GNU ld renames '@' to '~' in ELF symbol names; units.json normally has '@'.
    if '~' in name and '@' not in name:
        return name.replace('~', '@')
    return name


def core_and_sig(name):
    """`?FUN_00629ab0@FaceGenCoordinateValue@@QAEAAMI@Z` -> (core, signature)."""
    name = norm_name(name)
    core, sep, sig = name.partition('@@')
    return (core, sig) if sep else (name, '')


def is_function_name(name):
    """Filter out data symbols, vtables, RTTI, string labels and the like."""
    name = norm_name(name)
    if not name.startswith('?'):
        return False
    if name.startswith(('??_R', '??_7')):
        return False
    if re.search(r'@@[23]', name):          # data symbols (?name@@3... / ?name@@2...)
        return False
    return bool(re.search(r'@@[A-Z]', name))


def no_args(sig):
    """Crude MSVC test for a no-argument signature: QAEXXZ, QBE_NXZ, ..."""
    return sig.endswith('XZ')


BASE_VIRTUAL_RE = re.compile(r'(?:^|[?@])(Init|Free|CopyFromBase|CompareWithBase)@')
TEXT_LO, TEXT_HI = 0x00401000, 0x00bdd58b


def pretty(name):
    """Best-effort readability for MSVC decorated names."""
    name = norm_name(name)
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
    fn, scopes = parts[0], parts[1:]
    return prefix + ('::'.join(list(reversed(scopes)) + [fn]) if scopes else fn)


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


def load_defined(elf):
    """Addresses defined in the linked emulator (`__fnv_F_<addr>`)."""
    if not elf:
        return None
    elf = Path(elf)
    if not elf.is_file():
        return None
    nm = shutil.which('arm-linux-gnueabihf-nm') or shutil.which('arm-none-eabi-nm') or shutil.which('nm')
    if not nm:
        return None
    try:
        out = subprocess.run([nm, str(elf)], capture_output=True, text=True, errors='replace', timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    defined = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[1] in 'TtWwVv':
            m = re.match(r'__fnv_F_([0-9a-fA-F]{8})$', parts[2])
            if m:
                defined.add(int(m.group(1), 16))
    return defined


def load_func_defs(path):
    if not path:
        return None
    p = Path(path)
    if not p.is_file():
        return None
    out = set()
    for line in p.read_text(encoding='utf-8', errors='replace').splitlines():
        for m in re.finditer(r'__fnv_F_([0-9a-fA-F]{8})', line):
            out.add(int(m.group(1), 16))
    return out


def load_trap_names(path):
    """Names that gen_named_traps.py turned into weak udf traps."""
    if not path:
        return set()
    p = Path(path)
    if not p.is_file():
        return set()
    text = p.read_text(encoding='utf-8', errors='replace')
    return {norm_name(m.group(1)) for m in re.finditer(r'\.weak\s+"([^"]+)"', text)}


def report_addresses(path):
    """Every exe address mentioned in a report: __fnv_F_xxxxxxxx in frames, stack and MISSING."""
    if not path:
        return None
    p = Path(path)
    if not p.is_file():
        return None
    text = p.read_text(encoding='utf-8', errors='replace')
    return {int(m.group(1), 16) for m in re.finditer(r'__fnv_F_([0-9a-fA-F]{8})', text)}


def audit(units_path, min_aliases, defined, trap_names=None, only_addrs=None):
    trap_names = trap_names or set()
    data = json.loads(units_path.read_text(encoding='utf-8'))
    defs = {}      # addr -> list of dict(symbol, source, size)
    refs = {}      # addr -> list of (name, source)
    name_addrs = {}  # name -> set(addr)

    for u in data.get('units', []):
        src = u.get('source', '?')
        for f in u.get('functions', []):
            try:
                addr = int(f['address'], 16)
            except (KeyError, ValueError):
                continue
            defs.setdefault(addr, []).append({'symbol': f.get('symbol', '?'), 'source': src,
                                              'size': int(f.get('size', 0))})
        for name, a in (u.get('symbols') or {}).items():
            try:
                addr = int(a, 16)
            except (TypeError, ValueError):
                continue
            refs.setdefault(addr, []).append((name, src))
            name_addrs.setdefault(name, set()).add(addr)

    rows = []
    for addr in sorted(set(defs) | set(refs)):
        if only_addrs is not None and addr not in only_addrs:
            continue
        d = defs.get(addr, [])
        r = refs.get(addr, [])
        ref_names = []
        seen = set()
        for n, s in r:
            if n not in seen:
                seen.add(n)
                ref_names.append((n, s))
        def_names = []
        seen = set()
        for x in d:
            if x['symbol'] not in seen:
                seen.add(x['symbol'])
                def_names.append((x['symbol'], x['source'], x['size']))

        # Only code symbols matter here; units.json also binds data, vtables, RTTI and string labels.
        fn_refs = [(n, s) for n, s in ref_names if is_function_name(n)]
        fn_defs = [(n, s, size) for n, s, size in def_names if is_function_name(n)]

        # Same class/method core with different signatures at one address.  The dangerous variant is a
        # no-argument declaration next to an argument-taking one: the no-arg caller leaves r1 stale.
        sigs = {}
        for n, _ in fn_refs:
            core, sig = core_and_sig(n)
            if sig:
                sigs.setdefault(core, set()).add(sig)
        for n, _, _ in fn_defs:
            core, sig = core_and_sig(n)
            if sig:
                sigs.setdefault(core, set()).add(sig)
        incompatible = [{'core': c, 'signatures': sorted(s)} for c, s in sigs.items() if len(s) > 1]
        dangerous = [x for x in incompatible
                     if any(no_args(s) for s in x['signatures']) and any(not no_args(s) for s in x['signatures'])]

        core_defs = {core_and_sig(n)[0] for n, _, _ in fn_defs}
        core_refs = {core_and_sig(n)[0] for n, _ in fn_refs}
        base_virtual = any(BASE_VIRTUAL_RE.search(n) for n, _ in fn_refs)
        mismatch = bool(fn_defs and fn_refs and not (core_defs & core_refs))
        bad_binding = bool(mismatch and (base_virtual or dangerous))
        trap_refs = [(n, s) for n, s in fn_refs if norm_name(n) in trap_names]
        weak_trap = bool(trap_refs)
        unbuilt = bool(fn_refs and not fn_defs and TEXT_LO <= addr <= TEXT_HI)
        if defined is not None and unbuilt:
            unbuilt = addr not in defined
        unbuilt = unbuilt or weak_trap
        aliases = len(fn_refs) + len(fn_defs)

        kinds, severity = [], 0
        if bad_binding:
            kinds.append('def/ref-mismatch')
            severity = max(severity, 100)
        if dangerous:
            kinds.append('no-arg-vs-arg')
            severity = max(severity, 90)
        elif incompatible:
            kinds.append('incompatible-signatures')
            severity = max(severity, 50)
        if unbuilt:
            kinds.append('no-definition')
            severity = max(severity, 80)
        if weak_trap:
            kinds.append('weak-trap')
        if aliases >= min_aliases:
            kinds.append('many-aliases')
            severity = max(severity, 30)
        if not kinds:
            continue
        rows.append({
            'address': addr, 'kinds': kinds, 'severity': severity,
            'defs': def_names, 'refs': ref_names, 'fn_refs': fn_refs,
            'incompatible': incompatible, 'dangerous': dangerous,
            'base_virtual': base_virtual, 'weak_traps': trap_refs[:5], 'aliases': aliases,
        })

    multi = [{'name': n, 'addresses': sorted(a)} for n, a in name_addrs.items()
             if len(a) > 1 and is_function_name(n)]
    return {'units': str(units_path), 'rows': rows, 'name_multi': multi,
            'counts': {
                'addresses_with_defs': len(defs),
                'addresses_with_refs': len(refs),
                'def_ref_mismatch': sum(1 for x in rows if 'def/ref-mismatch' in x['kinds']),
                'no_arg_vs_arg': sum(1 for x in rows if 'no-arg-vs-arg' in x['kinds']),
                'incompatible_signatures': sum(1 for x in rows if 'incompatible-signatures' in x['kinds']),
                'no_definition': sum(1 for x in rows if 'no-definition' in x['kinds']),
                'weak_trap': sum(1 for x in rows if 'weak-trap' in x['kinds']),
                'many_aliases': sum(1 for x in rows if 'many-aliases' in x['kinds']),
                'names_multi_address': len(multi),
            }}


def recommendation(row):
    kinds = row['kinds']
    if 'weak-trap' in kinds:
        return ('this symbol is a named udf trap in the link: the defining unit is not built (usually a header-unit '
                'getter); implement it in platform/src/shims.c')
    if 'def/ref-mismatch' in kinds:
        return ('binding points at a different function: keep the definition and map the ref name to its real '
                'address, or add a strong shim (see 0x00402d50 BaseFormComponent::Free)')
    if 'no-arg-vs-arg' in kinds:
        return ('no-argument and argument-taking declarations share this address: callers of the no-argument form '
                'leave r1 stale and the indexed implementation reads it (see 0x00629ab0)')
    if 'no-definition' in kinds:
        return 'no unit in the link defines this address: header-unit getter/uncompiled unit, add one shim in shims.c'
    if 'incompatible-signatures' in kinds:
        return 'same family with different signatures (often const/non-const); lower priority unless it is on the crash path'
    if 'many-aliases' in kinds:
        return 'folded getter used by many classes: verify the offset once, then add one shim'
    return ''


def fmt_text(res, top):
    c = res['counts']
    out = ['units: %s' % res['units'],
           'addresses: %d with definitions, %d with bindings' % (
               c['addresses_with_defs'], c['addresses_with_refs']),
           'def/ref mismatch: %d   no-arg-vs-arg: %d   other signature differences: %d   '
           'no definition: %d (weak traps: %d)   many aliases: %d   names at >1 address: %d' % (
               c['def_ref_mismatch'], c['no_arg_vs_arg'], c['incompatible_signatures'],
               c['no_definition'], c['weak_trap'], c['many_aliases'], c['names_multi_address']),
           '']
    rows = sorted(res['rows'], key=lambda r: (-r['severity'], -r['aliases']))
    for row in rows[:top]:
        out.append('0x%08x  %s' % (row['address'], ', '.join(row['kinds'])))
        if row['defs']:
            for n, s, size in row['defs'][:3]:
                if is_function_name(n):
                    out.append('  def  %-50s %s (%d bytes)' % (pretty(n), s, size))
        for n, s in row['fn_refs'][:6]:
            out.append('  ref  %-50s %s' % (pretty(n), s))
        if len(row['fn_refs']) > 6:
            out.append('  ... %d more refs' % (len(row['fn_refs']) - 6))
        for n, s in row.get('weak_traps', [])[:3]:
            out.append('  trap %-50s %s' % (pretty(n), s))
        for bad in row['incompatible'][:3]:
            out.append('  sig  %s: %s' % (pretty(bad['core']), ' vs '.join(bad['signatures'])))
        rec = recommendation(row)
        if rec:
            out.append('  ->   %s' % rec)
        out.append('')
    if len(rows) > top:
        out.append('... %d more rows (use --out for the full list)' % (len(rows) - top))
    if res['name_multi']:
        out.append('')
        out.append('names bound to more than one address:')
        for x in res['name_multi'][:10]:
            out.append('  %s -> %s' % (pretty(x['name']), ', '.join('0x%08x' % a for a in x['addresses'])))
        if len(res['name_multi']) > 10:
            out.append('  ... %d more' % (len(res['name_multi']) - 10))
    return '\n'.join(out) + '\n'


def fmt_markdown(res):
    out = ['# units.json symbol audit', '', '`%s`' % res['units'], '',
           '| count | |', '|---|---|']
    for k, v in res['counts'].items():
        out.append('| %s | %d |' % (k, v))
    out += ['', '| address | kind | definition | examples of bindings | note |', '|---|---|---|---|---|']
    for row in sorted(res['rows'], key=lambda r: (-r['severity'], -r['aliases'])):
        d = '<br>'.join('`%s`<br>%s' % (pretty(n), s) for n, s, _ in row['defs'][:2]
                        if is_function_name(n)) or '—'
        r = '<br>'.join('`%s`<br>%s' % (pretty(n), s) for n, s in row['fn_refs'][:4])
        if len(row['fn_refs']) > 4:
            r += '<br>… %d more' % (len(row['fn_refs']) - 4)
        out.append('| 0x%08x | %s | %s | %s | %s |' % (
            row['address'], ', '.join(row['kinds']), d, r, recommendation(row)))
    return '\n'.join(out) + '\n'


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('units', nargs='?', help='units.json (default: auto)')
    ap.add_argument('--min-aliases', type=int, default=8, help='report addresses with at least N names (default 8)')
    ap.add_argument('--elf', help='linked emu.elf; also mark addresses that are not defined in the link')
    ap.add_argument('--func-defs', help='func_defs.tsv from stitch; same purpose as --elf')
    ap.add_argument('--traps', help='named_traps.s; mark symbols that became weak udf traps')
    ap.add_argument('--from-report', help='only audit addresses mentioned in this report.txt')
    ap.add_argument('--only-address', action='append', default=[], help='only audit this address (can repeat)')
    ap.add_argument('--out', help='write the full markdown report here')
    ap.add_argument('--json', action='store_true', help='machine-readable output')
    ap.add_argument('--top', type=int, default=30, help='rows to print to stdout (default 30)')
    args = ap.parse_args()

    units = find_units(args.units)
    if not units or not units.is_file():
        sys.exit('no units.json: pass the path (or set FNV_UNITS)')

    defined = load_func_defs(args.func_defs) if args.func_defs else load_defined(args.elf)
    traps = load_trap_names(args.traps)
    only = None
    if args.from_report or args.only_address:
        only = set()
        if args.from_report:
            only |= (report_addresses(args.from_report) or set())
        for a in args.only_address:
            only.add(int(a, 0))
    res = audit(units, args.min_aliases, defined, traps, only)

    if args.out:
        Path(args.out).write_text(fmt_markdown(res), encoding='utf-8')
    if args.json:
        json.dump(res, sys.stdout, indent=2)
        sys.stdout.write('\n')
    else:
        sys.stdout.write(fmt_text(res, args.top))


if __name__ == '__main__':
    main()
