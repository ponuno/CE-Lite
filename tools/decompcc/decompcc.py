#!/usr/bin/env python3
"""Compile fnv_decomp units for the 3DS (ARMv6K, MSVC-like ABI) with Clang.

  decompcc.py [--syntax] [--out obj.o] [--decomp DIR] unit.cpp [unit2.cpp ...]
  decompcc.py --batch list.txt --jobs N [--objdir DIR] [--report res.tsv] [--errors errs.txt]

Per unit it works out which Win32 functions the unit (or the project headers it includes) declares itself
and hides our generic declaration of those (-DFNV_OWN_<name>): the decompilation declares Win32 functions
with varying signatures, and C linkage allows only one per name.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import srcfilter  # noqa: E402
import errfix  # noqa: E402
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
INC = os.path.join(HERE, 'include')
CLANG = os.environ.get('CLANGXX', 'clang++')
SIMDE = os.environ.get('SIMDE', os.path.join(HERE, '..', '..', 'ext', 'simde', 'simde'))
# Front end: Clang parses with the Microsoft C++ ABI (the target is Windows on ARM), so classes, vtables, RTTI
# and symbol names are exactly MSVC's. The back end then emits ordinary ARMv6K ELF code for the 3DS from the IR.
# (Itanium places derived members in a base's tail padding: BSFile would be 340 bytes instead of 344.)
FRONT_TRIPLE = 'armv6k-unknown-windows-msvc'
BASE = ['-O2', '-fms-extensions', '-fms-compatibility', '-fms-compatibility-version=14.00',
        '-fno-threadsafe-statics', '-fsized-deallocation', '-Wno-non-pod-varargs',  # VS2005: function-local statics are not thread-safe (no _Init_thread_* runtime)
        '-w', '-ferror-limit', '0', '-Wno-address-of-temporary', '-Wno-c++11-narrowing', '-Wno-enum-constexpr-conversion']
BACK = ['--target=armv6k-none-eabihf', '-mcpu=mpcore', '-mfpu=vfp2', '-mfloat-abi=hard', '-O2',
        '-ffunction-sections', '-fdata-sections', '-Wno-override-module']


def cc1_target():
    """-target-cpu/-target-feature/-mfloat-abi/-resource-dir/builtin-include arguments for ARMv6K hard-float,
    taken once from the Clang driver."""
    p = os.path.join(HERE, 'cc1_target.json')
    cached = None
    if os.path.isfile(p):
        import json
        try:
            cached = json.load(open(p))
        except ValueError:
            cached = None
    # The cached resource dir is absolute and specific to the machine that generated it (Windows
    # LLVM vs the Linux one used before). Regenerate instead of compiling against missing headers.
    stale = cached is None
    if cached and '-resource-dir' in cached:
        stale = not os.path.isdir(cached[cached.index('-resource-dir') + 1])
    if stale:
        import json
        import shlex
        r = subprocess.run([CLANG, '--target=armv6k-none-eabihf', '-mcpu=mpcore', '-mfpu=vfp2', '-mfloat-abi=hard',
                            '-c', '-x', 'c++', os.devnull, '-o', os.devnull, '-###'], capture_output=True, text=True)
        c = shlex.split([l for l in r.stderr.splitlines() if '"-cc1"' in l][0])
        keep, i = [], 0
        while i < len(c):
            if c[i] in ('-target-cpu', '-target-feature', '-mfloat-abi', '-resource-dir') or \
                    (c[i] == '-internal-isystem' and 'lib/clang' in c[i + 1].replace('\\', '/')):
                keep += [c[i], c[i + 1]]
                i += 2
            else:
                i += 1
        json.dump(keep, open(p, 'w'))
        return keep
    return cached

W32 = None


W32_RET = None


def win32_ret(name):
    global W32_RET
    if W32_RET is None:
        W32_RET = dict((n, r) for r, n in re.findall(r'extern "C" (.*?) (\w+)\(', open(os.path.join(INC, 'win32_decls.h')).read()))
    return W32_RET.get(name, 'long __stdcall')


TY = {'DWORD': 'unsigned long', 'HANDLE': 'void*', 'LPVOID': 'void*', 'BOOL': 'int', 'LONG': 'long', 'UINT': 'unsigned int',
      'WORD': 'unsigned short', 'BYTE': 'unsigned char', 'HWND': 'void*', 'HMODULE': 'void*', 'HINSTANCE': 'void*', 'HRESULT': 'long',
      'ULONG': 'unsigned long', 'SIZE_T': 'unsigned long', 'LRESULT': 'long', 'HKEY': 'void*', 'HDC': 'void*', 'ATOM': 'unsigned short',
      'HGLOBAL': 'void*', 'HLOCAL': 'void*', 'FARPROC': 'void*', 'PVOID': 'void*', 'INT': 'int', 'LPSTR': 'char*', 'LPCSTR': 'const char*',
      'LCID': 'unsigned long', 'HCURSOR': 'void*', 'HICON': 'void*', 'HMENU': 'void*', 'MMRESULT': 'unsigned int', 'HMONITOR': 'void*'}
PRIM = set('void char short int long unsigned signed float double bool const volatile __int64 wchar_t * & __stdcall __cdecl'.split())


def ret_of(name, decl):
    """Return type (and calling convention) of the unit's declaration, in primitive types."""
    d = re.sub(r'extern\s+"C"|__declspec\s*\([^)]*\)|\bextern\b|\bstatic\b|\binline\b|WINAPI', ' ', decl)
    head = d[:d.find(name)] if name in d else ''
    toks = re.findall(r'[A-Za-z_]\w*|\*|&', head)
    out = []
    for t in toks:
        if t in TY:
            out.append(TY[t])
        elif t in PRIM:
            out.append(t)
        else:
            out = None
            break
    if out and any(t not in ('__stdcall', '__cdecl') for t in out):
        r = ' '.join(out)
        return r if ('__stdcall' in r or '__cdecl' in r) else r + ' __stdcall'
    return win32_ret(name)


_UNITS = None
_TLS_ALL = None


def tls_names(src, decomp):
    """Identifiers that units.json places in the exe's .tls section for this unit."""
    global _UNITS
    if _UNITS is None:
        import json
        _UNITS = {u['source']: u for u in json.load(open(os.path.join(decomp, 'build', 'units.json')))['units']}
    global _TLS_ALL
    if _TLS_ALL is None:  # names placed in .tls by any unit (stitch also resolves names across units)
        _TLS_ALL = set()
        for uu in _UNITS.values():
            for name, addr in uu.get('symbols', {}).items():
                if srcfilter.TLS_RANGE[0] <= int(addr, 16) < srcfilter.TLS_RANGE[1]:
                    m = re.match(r'\?(\w+)@', name)
                    if m and re.search(r'@@[23]', name) and not re.match(r'(DAT|FUN)_[0-9a-fA-F]{8}$', m.group(1)):
                        _TLS_ALL.add(m.group(1))
    u = _UNITS.get(src)
    out = set(_TLS_ALL)
    if u:
        for name, addr in u.get('symbols', {}).items():
            if srcfilter.TLS_RANGE[0] <= int(addr, 16) < srcfilter.TLS_RANGE[1]:
                m = re.match(r'\?(\w+)@', name)
                if m and re.search(r'@@[23]', name):  # a variable (?name@scope@@3... or a static member @@2...)
                    out.add(m.group(1))
    return out


def win32_names():
    global W32
    if W32 is None:
        W32 = re.findall(r'#ifndef FNV_OWN_(\w+)', open(os.path.join(INC, 'win32_decls.h')).read())
    return W32


_hdr_cache = {}


def local_text(path, decomp, seen):
    """Text of a file plus the project headers it includes with quotes (transitively)."""
    path = os.path.normpath(path)
    if path in seen or not os.path.isfile(path):
        return ''
    seen.add(path)
    try:
        t = open(path, encoding='latin1').read()
    except OSError:
        return ''
    parts = [t]
    for inc in re.findall(r'#\s*include\s*"([^"]+)"', t):
        for base in (os.path.dirname(path), os.path.join(decomp, 'include')):
            p = os.path.join(base, inc)
            if os.path.isfile(p):
                parts.append(_hdr_cache.setdefault(os.path.normpath(p), local_text(p, decomp, set(seen))))
                break
    return '\n'.join(parts)


def own_decls(src, decomp, headers_only=False):
    """Win32 functions that the unit or the project headers it includes declare or define themselves."""
    path = os.path.normpath(os.path.join(decomp, src))
    text = local_text(path, decomp, set())
    if headers_only:
        text = text[len(open(path, encoding='latin1').read()):]
    own = []
    for n in win32_names():
        if re.search(r'(__stdcall|WINAPI|dllimport|FNV_FORCEINLINE)[^;{()]*\b%s\s*\(' % n, text):
            own.append(n)
    return own


PRELUDE_ORDER = ['stdint.h', 'stddef.h', 'stdarg.h', 'limits.h', 'float.h', 'string.h', 'math.h', 'stdlib.h', 'stdio.h',
                 'ctype.h', 'malloc.h', 'new', 'windows.h', 'xmmintrin.h', 'emmintrin.h', 'mmintrin.h', 'intrin.h']


def prelude(src, extra=()):
    """Force-include, at global scope, the system headers the unit itself includes: some units include them
    inside a namespace further down, where they then are no-ops (#pragma once). Headers the unit does not
    include are not forced, so its own declarations of those functions stay the only ones."""
    t = open(src, encoding='latin1').read()
    used = set(re.findall(r'#\s*include\s*<([^>]+)>', t)) | set(extra)
    out = ['-include', '_msvc.h']
    for h in PRELUDE_ORDER:
        if h in used:
            out += ['-include', h]
    if 'typeid' in t and 'typeinfo' not in used and not re.search(r'\b(?:struct|class|union)\s+std\b', t):  # MSVC needs no <typeinfo> for typeid (Clang wants std::type_info)
        out += ['-include', 'typeinfo']
    if 'fnv_sse.h' in used and not used & {'xmmintrin.h', 'emmintrin.h', 'intrin.h'}:
        out += ['-include', 'fnv_sse.h']
    if 'win32_decls.h' in used and 'windows.h' not in used:
        out += ['-include', 'win32_decls.h']
    return out


def case_overlay(decomp):
    """Windows resolves #include "Actor.h" to actor.h next to the including file, before the -I path;
    a Clang VFS overlay adds those spellings (file names only, nothing is copied)."""
    out = os.path.join(decomp, 'build', '_case_overlay.yaml')
    if os.path.isfile(out):
        return out
    listing = {}
    for root, _, fs in os.walk(os.path.join(decomp, 'src')):
        listing[root] = {f.lower(): f for f in fs}
    entries = {}
    for root, fs in listing.items():
        for f in fs.values():
            if not f.endswith(('.cpp', '.h', '.inl', '.hpp')):
                continue
            for inc in re.findall(r'#\s*include\s*"([^"/\\]+)"', open(os.path.join(root, f), encoding='latin1').read()):
                if inc not in fs.values() and inc.lower() in fs:
                    entries.setdefault(root, {})[inc] = os.path.join(root, fs[inc.lower()])
    import json
    roots = [{'type': 'directory', 'name': d, 'contents': [{'type': 'file', 'name': n, 'external-contents': t}
                                                         for n, t in sorted(m.items())]} for d, m in sorted(entries.items())]
    with open(out, 'w') as f:
        json.dump({'version': 0, 'case-sensitive': 'true', 'roots': roots}, f, indent=1)  # JSON is valid YAML
    return out


def flags(src, decomp, needs=(), own=()):
    return BASE + ['-ivfsoverlay', case_overlay(decomp), '-I' + INC] + prelude(os.path.join(decomp, src), needs) + ['-I' + os.path.join(decomp, 'include')] + \
        ['-I' + os.path.join(INC, 'vc9')] + ['-DFNV_OWN_' + n for n in own]  # vc9: <vector> <string> <map>..., searched last


def back_end(bc, out, decomp):
    """Optimise and emit ARM ELF from the front end's IR."""
    ir = open(bc, encoding='latin1').read()
    # MSVC COMDAT kinds (vtables use "largest") do not exist in ELF; any copy will do (all are equal here)
    ir = re.sub(r'^(\$[^\n]*= comdat) (?:largest|exactmatch|samesize|nodeduplicate)$', r'\1 any', ir, flags=re.M)
    # #pragma comment(lib, ...) -> COFF linker options, meaningless here
    ir = re.sub(r'^!llvm\.linker\.options = .*$', '', ir, flags=re.M)
    open(bc, 'w', encoding='latin1').write(ir)
    r = subprocess.run([CLANG.replace('clang++', 'clang')] + BACK + ['-c', bc, '-o', out],
                       cwd=decomp, capture_output=True, text=True, errors='replace')
    return r


def compile_one(src, decomp, out=None, syntax=False):
    path = os.path.join(decomp, src)
    orig = open(path, encoding='latin1').read()
    in_headers = set(own_decls(src, decomp, headers_only=True))
    # kept as the unit wrote them: provided by project headers, defined in the unit, or taking floats
    # (a variadic call would pass floats as doubles)
    keep = in_headers | set(n for n in win32_names() if re.search(r'\b%s\s*\([^;{)]*\)\s*\{' % n, orig)
                            or re.search(r'\b%s\s*\([^;{)]*\bfloat\b' % n, orig)
                            or (re.search(r'[=,(]\s*&?\s*(?:::)?%s\s*(?:[;,]|\)(?!\s*\())' % n, orig)  # address taken
                                and re.search(r'(?:__stdcall|WINAPI|dllimport)[^;{()]*\b%s\s*\(' % n, orig)))  # (and declared here)
    text, stats, needs = srcfilter.filter_source(orig, win32_names(), keep, tls_names(src, decomp),
                                                 handles_ours=bool(re.search(r'#\s*include\s*<windows\.h>', orig)), src=src)
    with tempfile.TemporaryDirectory() as td:
        if os.environ.get('DECOMPCC_KEEP'):  # debugging: keep the rewritten unit and the IR
            td = os.environ['DECOMPCC_KEEP']
            os.makedirs(td, exist_ok=True)
        tmp = os.path.join(td, os.path.basename(src))
        with open(tmp, 'w', encoding='latin1') as f:
            f.write('#line 1 "%s"\n' % src + text)
        extra = []
        variadic = dict(n.split(':', 2)[1:] for n in needs if n.startswith('variadic:'))
        if variadic:  # the unit's own declarations were dropped: one variadic C declaration takes their place
            vh = os.path.join(td, '_fnv_w32_variadic.h')
            with open(vh, 'w') as f:
                f.write('#pragma once\n' + ''.join('extern "C" %s %s(...);\n' % (ret_of(n, d), n) for n, d in sorted(variadic.items())))
            extra = ['-include', vh]
        own = keep | set(variadic) | set(n.split(':', 1)[1] for n in needs if n.startswith('keep:'))
        lang_c = src.endswith('.c')
        bc = os.path.join(td, 'unit.ll')
        cmd = [CLANG.replace('clang++', 'clang'), '-cc1', '-triple', FRONT_TRIPLE] + cc1_target() + \
            flags(src, decomp, needs, own) + extra + ['-iquote', os.path.dirname(path)] + \
            (['-std=gnu89', '-x', 'c'] if lang_c else ['-std=gnu++14', '-fcxx-exceptions', '-x', 'c++']) + \
            (['-fsyntax-only'] if syntax else ['-emit-llvm', '-disable-llvm-passes', '-o', bc]) + [tmp]
        r = subprocess.run(cmd, cwd=decomp, capture_output=True, text=True, errors='replace')
        if r.returncode:  # the case overlay can pick the wrong header for a unit written against include/
            i = cmd.index('-ivfsoverlay')
            r1 = subprocess.run(cmd[:i] + cmd[i + 2:], cwd=decomp, capture_output=True, text=True, errors='replace')
            if r1.returncode == 0 or r1.stderr.count(' error: ') < r.stderr.count(' error: '):
                r, cmd = r1, cmd[:i] + cmd[i + 2:]
        for _ in range(4):  # error-driven fixes of MSVC extensions at the reported spots, then recompile
            if not r.returncode:
                break
            text, n = errfix.apply(text, r.stderr, src)
            text, n2 = errfix.move_specializations(text, r.stderr, src)
            text, n3 = errfix.drop_redefinitions(text, r.stderr, src)
            text, n4 = errfix.declare_specializations(text, r.stderr, src)
            text, n6 = errfix.usual_delete(text, r.stderr, src)
            text, n7 = errfix.drop_header_structs(text, r.stderr, src)
            text, n8 = errfix.forward_declare_ambiguous(text, r.stderr, src)
            text, n9 = errfix.name_result_structs(text, r.stderr, src)
            n += n2 + n3 + n4 + n6 + n7 + n8 + n9
            if 'Broken module found' in r.stderr:  # see back end below
                text, n5 = errfix.opaque_fncasts(text)
                n += n5
            if not n:
                break
            with open(tmp, 'w', encoding='latin1') as f:
                f.write('#line 1 "%s"\n' % src + text)
            r = subprocess.run(cmd, cwd=decomp, capture_output=True, text=True, errors='replace')
        if not r.returncode and not syntax:
            r = back_end(bc, out, decomp)
            if r.returncode and 'Broken module found' in r.stderr:
                # Clang 18 emits a direct call with the callee's own type for '((variadic fn*)&f)(...)' (invalid IR);
                # calling through an opaque copy of the pointer gives a correct indirect call
                text2, n = errfix.opaque_fncasts(text)
                if n:
                    with open(tmp, 'w', encoding='latin1') as f:
                        f.write('#line 1 "%s"\n' % src + text2)
                    r = subprocess.run(cmd, cwd=decomp, capture_output=True, text=True, errors='replace')
                    if not r.returncode:
                        r = back_end(bc, out, decomp)
    if os.environ.get('DECOMPCC_VERBOSE'):
        sys.stderr.write(r.stderr)
    errs = [l for l in r.stderr.splitlines() if ' error: ' in l]
    return (len(errs) or (1 if r.returncode else 0)), '\n'.join(errs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('units', nargs='*')
    ap.add_argument('--decomp', default=os.path.join(HERE, '..', '..', 'ext', 'fnv_decomp'))
    ap.add_argument('--syntax', action='store_true')
    ap.add_argument('--out')
    ap.add_argument('--batch')
    ap.add_argument('--jobs', type=int, default=os.cpu_count() or 2)
    ap.add_argument('--objdir')
    ap.add_argument('--report')
    ap.add_argument('--errors')
    a = ap.parse_args()
    decomp = os.path.abspath(a.decomp)
    # srcfilter's vtable-literal repair (R13) needs the function addresses of this tree's units.json; the default
    # path assumes <repo>/ext/fnv_decomp, which is not where an out-of-tree build keeps the clone.
    os.environ.setdefault('FNV_UNITS', os.path.join(decomp, 'build', 'units.json'))
    units = list(a.units)
    if a.batch:
        units += [l.strip() for l in open(a.batch) if l.strip()]

    def job(u):
        out = None
        if a.objdir:
            out = os.path.join(os.path.abspath(a.objdir), u.replace('/', '_').replace(' ', '_') + '.o')
        elif a.out:
            out = os.path.abspath(a.out)
        return u, out, compile_one(u, decomp, out, a.syntax or not out)

    ok = 0
    rep = open(a.report, 'w') if a.report else None
    errf = open(a.errors, 'w') if a.errors else None
    with ThreadPoolExecutor(a.jobs) as ex:
        for u, out, (n, errs) in ex.map(job, units):
            ok += n == 0
            if rep:
                rep.write('%s\t%d\t%s\n' % (u, n, out or ''))
            if errf and errs:
                errf.write(''.join('%s\t%s\n' % (u, e) for e in errs.splitlines()))
            if not a.batch:
                print(errs or '%s: ok' % u)
    print('%d of %d units ok' % (ok, len(units)), file=sys.stderr)


if __name__ == '__main__':
    main()
