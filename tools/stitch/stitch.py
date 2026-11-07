#!/usr/bin/env python3
"""Symbol stitching for a function-matching decompilation (fnv_decomp layout).

The decompilation is verified function by function: a unit refers to other functions and to
global data under whatever names it declares, and build/units.json records, per unit, the
address every referenced name resolves to in the original executable. A normal linker only
joins identical names, so the objects do not link.

This tool moves every unit into one address-keyed namespace:
  * each function defined by a unit whose name matches a units.json entry is renamed to
    __fnv_F_<address>[_<ctor/dtor variant>] and weakened (inline copies in many units collapse);
  * each undefined reference whose name units.json resolves for that unit is renamed to the
    canonical name of its address: a function (__fnv_F_...) or data (__fnv_D_<address>);
  * a linker script provides the original names of unique definitions as aliases, and
    variant fallbacks (C1 <-> C2 constructors, D1 <-> D2 destructors).

Matching MSVC-mangled names (units.json) to Itanium-mangled names (ARM objects) goes through
both demanglers into one normalised key: qualified name + normalised parameter list.

Usage:
  stitch.py --decomp <fnv_decomp> --objmap <tsv: source path \\t object path> --out <dir> [--apply]
Outputs: report.txt, symbols.tsv (per reference decision), redefine/<obj>.syms, weaken/<obj>.syms,
aliases.ld, data_refs.tsv (data addresses the data extractor must provide), missing_funcs.tsv,
data_defs.tsv and func_defs.tsv (what the decompilation defines itself, for dataextract.py).
With --apply, renamed copies of the objects are written to <out>/obj/ with llvm-objcopy.
"""
import argparse
import collections
import json
import os
import re
import subprocess
import sys

UNDNAME = os.environ.get('LLVM_UNDNAME', 'llvm-undname')
CXXFILT = os.environ.get('LLVM_CXXFILT', 'llvm-cxxfilt')
NM = os.environ.get('LLVM_NM', 'llvm-nm')
STATIC_LOCAL_RE = re.compile(r'^\?[^?$][^@]*@\?\d+\?\?')


def grow_nobits(path, want):
    """Grow NOBITS sections of an ELF32 LE object in place: want = {section name: minimum size}. Returns count."""
    import struct
    d = bytearray(open(path, 'rb').read())
    shoff = struct.unpack_from('<I', d, 0x20)[0]
    shentsize, shnum, shstrndx = struct.unpack_from('<HHH', d, 0x2e)
    def sh(i):
        return shoff + i * shentsize
    stro = struct.unpack_from('<I', d, sh(shstrndx) + 16)[0]
    n = 0
    for i in range(shnum):
        o = sh(i)
        nm_off, typ = struct.unpack_from('<II', d, o)
        if typ != 8:  # SHT_NOBITS
            continue
        e = d.index(b'\0', stro + nm_off)
        name = d[stro + nm_off:e].decode('latin1')
        if name in want:
            size, align = struct.unpack_from('<I', d, o + 20)[0], struct.unpack_from('<I', d, o + 32)[0]
            if want[name] > size:
                struct.pack_into('<I', d, o + 20, want[name])
                struct.pack_into('<I', d, o + 32, max(align, 8))
                n += 1
    if n:
        open(path, 'wb').write(d)
    return n
OBJCOPY = os.environ.get('LLVM_OBJCOPY', 'llvm-objcopy')


# ------------------------------------------------------------------ demangling
def run_undname(names):
    """MSVC names -> demangled text (None when not a C++ mangled name)."""
    out = {}
    todo = [n for n in names if n.startswith('?')]
    for i in range(0, len(todo), 20000):
        chunk = todo[i:i + 20000]
        r = subprocess.run([UNDNAME], input='\n'.join(chunk) + '\n', capture_output=True, text=True)
        blocks = r.stdout.split('\n\n')
        for b in blocks:
            lines = [l for l in b.split('\n') if l != '']
            if len(lines) == 2:
                out[lines[0]] = lines[1]
    return out


def run_cxxfilt(names):
    todo = sorted(set(n for n in names if n.startswith('_Z')))
    out = {}
    for i in range(0, len(todo), 50000):
        chunk = todo[i:i + 50000]
        r = subprocess.run([CXXFILT], input='\n'.join(chunk) + '\n', capture_output=True, text=True)
        res = r.stdout.split('\n')
        for n, d in zip(chunk, res):
            out[n] = d
    return out


CC_RE = re.compile(r'\b(__thiscall|__cdecl|__stdcall|__fastcall|__clrcall|__vectorcall|__ptr64|__ptr32)\b')
TAG_RE = re.compile(r'\b(class|struct|enum|union)\s+')
ACCESS_RE = re.compile(r'^(?:(?:public|private|protected): )?(?:(?:static|virtual) )*')


def lds(n):
    """GNU ld reads '@' in a symbol name as a version separator ('name@@ver'), so ??_7A@@6BB@@@ and ??_7A@@6BC@@@ would
    collapse into one symbol '??_7A'. Every symbol name that leaves stitch (objects, scripts, tables) goes through this."""
    return n.replace('@', '~')


def ldsym(n):
    """A symbol name for a GNU ld script: MSVC names (?, ~, $) must be quoted."""
    n = lds(n)
    return n if re.match(r'^[A-Za-z_.][\w.]*$', n) else '"%s"' % n


def norm_type(t):
    t = CC_RE.sub('', t)
    t = TAG_RE.sub('', t)
    t = t.replace('`anonymous namespace\'', 'anon').replace('(anonymous namespace)', 'anon')
    t = t.replace('__int64', 'long long')
    t = re.sub(r'\s+', '', t)
    return t


def split_func(d):
    """'ret Class::name(params) const' -> (qualified name, params, const) or None for data."""
    s = d.strip()
    is_const = False
    if s.endswith(' const'):
        s = s[:-6]
        is_const = True
    if not s.endswith(')'):
        return None
    depth = 0
    for i in range(len(s) - 1, -1, -1):
        c = s[i]
        if c == ')':
            depth += 1
        elif c == '(':
            depth -= 1
            if depth == 0:
                break
    else:
        return None
    params = s[i + 1:-1]
    prefix = s[:i].rstrip()
    # name = last token of prefix at template depth 0 (operator names may contain spaces)
    op = prefix.rfind('operator')
    if op >= 0 and (op == 0 or prefix[op - 1] in ' :*&'):
        j = op
        while j > 0 and prefix[j - 1] != ' ':
            j -= 1
        name = prefix[j:]
    else:
        depth = 0
        j = len(prefix)
        while j > 0:
            c = prefix[j - 1]
            if c == '>':
                depth += 1
            elif c == '<':
                depth -= 1
            elif c in ' *&' and depth == 0:
                break
            j -= 1
        name = prefix[j:]
    if not name:
        return None
    return name, params, is_const


def key_from_demangled(d, deleting=False):
    d = ACCESS_RE.sub('', d)
    d = d.replace("`scalar deleting dtor'", '~$del').replace("`vector deleting dtor'", '~$vdel')
    if d.startswith('vtable for '):
        return 'V:' + norm_type(d[len('vtable for '):])
    if d.startswith('typeinfo for ') or d.startswith('typeinfo name for '):
        return 'T:' + norm_type(d.split(' for ', 1)[1])
    if "`vftable'" in d:
        m = re.search(r"([\w:<>,`' *&]+)::`vftable'", d)
        return 'V:' + norm_type(m.group(1).replace('const ', '')) if m else None
    if d.startswith(('non-virtual thunk', 'virtual thunk', 'covariant return thunk', 'guard variable', 'construction vtable', 'VTT for')):
        return None
    f = split_func(d)
    if f is None:
        # data: drop the type, keep the (qualified) name
        m = re.search(r'([A-Za-z_~$][\w:<>,~$`\']*)\s*(\[[^\]]*\])?$', d.replace('`anonymous namespace\'', 'anon'))
        return 'D:' + norm_type(m.group(1)) if m else None
    name, params, is_const = f
    name = norm_type(name)
    if '~$del' in name or '~$vdel' in name:
        return 'F:' + name
    p = norm_type(params)
    if p == 'void':
        p = ''
    if deleting:
        name = re.sub(r'::~[^:]*$', '::~$del', name)
        return 'F:' + name
    return 'F:%s(%s)%s' % (name, p, 'const' if is_const else '')


def c_key(name):
    """extern "C" style names: MSVC _f, @f@N, _f@N ; ELF f"""
    n = re.sub(r'@\d+$', '', name)
    if n.startswith(('_', '@')) and not n.startswith('__'):
        n = n[1:]
    return 'C:' + n


ITANIUM_VARIANT = re.compile(r'(C[123]|D[012])E')


def itanium_variant(mangled):
    """Constructor/destructor variant of an Itanium symbol ('' if none)."""
    if not mangled.startswith('_Z'):
        return ''
    # the variant marker follows the last source name of the nested name: ...5ActorC1Ev
    m = re.search(r'\d+[A-Za-z_][\w]*?(C[123]|D[012])E', mangled)
    return m.group(1) if m else ''


ADDR_IN_NAME = re.compile(r'^(?:FUN|DAT|LAB|PTR|thunk_FUN|sub|fnv|g|_data)_([0-9a-fA-F]{8})$')


FUN_ADDR_RE = re.compile(r'^\?FUN_([0-9a-f]{8})@')


def addr_from_name(name, valid):
    if name.startswith('?'):
        # MSVC global variable ?DAT_0126fd98@@3IA -> DAT_0126fd98. Only variables: a function named after an address in
        # another unit (a stand-in class) is not the exe function; the unit that owns the address is.
        mv = re.match(r'^\?([A-Za-z_]\w*)@@3', name)
        if not mv:
            return None
        name = mv.group(1)
    m = ADDR_IN_NAME.match(name)
    if not m:
        return None
    addr = int(m.group(1), 16)
    if valid is not None and addr not in valid:
        return None
    return {addr}


RUNTIME_RE = re.compile(r'^(__aeabi_|__gxx_|__cxa_|_Unwind_|__dynamic_cast$|_ZSt|_ZNSt|_ZTVN10__cxxabiv|_ZTIN10__cxxabiv|_ZTI[A-Za-z]$|_ZTIP|_Znw|_Zna|_Zdl|_Zda|__stack_chk|__assert)')
LIBC = set("""memcpy memmove memset memcmp strlen strcmp strncmp strcpy strncpy strcat strchr strrchr strstr strtol strtoul strtod atoi atof
sprintf snprintf vsprintf vsnprintf sscanf printf fprintf fopen fclose fread fwrite fseek ftell fflush malloc free calloc realloc qsort bsearch
abs labs rand srand toupper tolower isspace isdigit isalpha isalnum isupper islower _stricmp _strnicmp stricmp strnicmp _snprintf _vsnprintf
sqrt sqrtf sin sinf cos cosf tan tanf asin asinf acos acosf atan atanf atan2 atan2f exp expf log logf log10 log10f pow powf floor floorf ceil ceilf
fabs fabsf fmod fmodf modf ldexp frexp _ftol _ftol2 _ftol2_sse _CIpow _CIsqrt _alloca __chkstk _purecall _CxxThrowException""".split())
PLATFORM_API = set("""InterlockedIncrement InterlockedDecrement InterlockedExchange InterlockedCompareExchange InterlockedExchangeAdd
EnterCriticalSection LeaveCriticalSection InitializeCriticalSection InitializeCriticalSectionAndSpinCount DeleteCriticalSection TryEnterCriticalSection
Sleep GetTickCount QueryPerformanceCounter QueryPerformanceFrequency GetCurrentThreadId GetCurrentThread SetEvent ResetEvent WaitForSingleObject
WaitForMultipleObjects CloseHandle TlsAlloc TlsGetValue TlsSetValue TlsFree OutputDebugStringA CreateEventA CreateSemaphoreA ReleaseSemaphore CreateThread
ExitThread SetThreadPriority ResumeThread SuspendThread CreateFileA ReadFile WriteFile SetFilePointer SetFilePointerEx GetFileSize FindFirstFileA FindNextFileA
FindClose GetFileAttributesA DeleteFileA CopyFileA CreateDirectoryA timeGetTime GetSystemTime GetLocalTime VirtualAlloc VirtualFree GlobalMemoryStatus
GlobalMemoryStatusEx LocalFree RegOpenKeyExA RegQueryValueExA RegCloseKey RegCreateKeyExA RegSetValueExA MessageBoxA GetAsyncKeyState lstrcpyA lstrcatA lstrcpy""".split())


PLACEHOLDER_RE = re.compile(r'(FUN|DAT|LAB|fnv|Base|Sub|Node|cls|shell|_sub|helper|unk|Unk)_?[0-9a-fA-F]{5,8}|\bSub[A-Z]?\d|\bBase\d|\bNode\d')


def is_placeholder_key(k):
    """Names invented by the decompilers are local to a unit: never resolve them globally."""
    return bool(PLACEHOLDER_RE.search(k))


def is_runtime(name):
    return bool(RUNTIME_RE.match(name)) or name in LIBC


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--decomp', required=True)
    ap.add_argument('--objmap', required=True, help='TSV: source path relative to decomp root \\t object file')
    ap.add_argument('--out', required=True)
    ap.add_argument('--focus', default='', help='only report statistics for sources with this prefix (all objects still participate)')
    ap.add_argument('--apply', action='store_true', help='write renamed objects to <out>/obj')
    ap.add_argument('--tls', default='0x01272000:0x012722c5', help='the exe .tls section [start:end) (FalloutNV.exe)')
    ap.add_argument('--code-end', default='0x00fdf000', help='first address after the code section (FalloutNV.exe: .rdata starts at 0x00fdf000)')
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    units = json.load(open(os.path.join(a.decomp, 'build', 'units.json')))['units']
    code_end = int(a.code_end, 16)
    tls_lo, tls_hi = (int(x, 16) for x in a.tls.split(':'))
    objmap = {}
    for line in open(a.objmap):
        if line.strip():
            src, obj = line.rstrip('\n').split('\t')
            objmap[src] = obj
    by_src = collections.defaultdict(list)
    for u in units:
        by_src[u['source']].append(u)

    # all function addresses known to the decompilation (compiled or not)
    all_func_addr = set()
    for u in units:
        for f in u['functions']:
            all_func_addr.add(int(f['address'], 16))

    # ---- object symbol tables
    print('reading %d objects ...' % len(objmap), file=sys.stderr)
    obj_def = {}   # obj -> [(name, type)]
    obj_size = {}  # (obj, name) -> size in bytes
    obj_undef = {}
    obj_tls = {}
    obj_local = {}   # obj -> function-local static data symbols (local ELF symbols)
    for src, obj in objmap.items():
        r = subprocess.run([NM, '-g', '-P', obj], capture_output=True, text=True)
        defs, undefs = [], []
        for line in r.stdout.split('\n'):
            p = line.split()
            if len(p) < 2:
                continue
            name, t = p[0], p[1]
            if t not in 'Uuw' and len(p) >= 4:
                try:
                    obj_size[(obj, name)] = int(p[3], 16)
                except ValueError:
                    pass
            if t == 'U':
                undefs.append(name)
            elif t in 'TWVDBRtwvdbr':
                defs.append((name, t))
        obj_def[obj] = defs
        obj_undef[obj] = undefs
        r = subprocess.run([NM, '-P', '--defined-only', obj], capture_output=True, text=True)
        obj_local[obj] = []
        for l in r.stdout.split('\n'):
            p = l.split()
            if len(p) >= 2 and p[1] == 'b' and STATIC_LOCAL_RE.match(p[0]):
                obj_local[obj].append(p[0])
                if len(p) >= 4:
                    try:
                        obj_size[(obj, p[0])] = int(p[3], 16)
                    except ValueError:
                        pass
        # thread-local references (nm does not show the symbol type)
        r = subprocess.run([NM.replace('nm', 'readelf'), '-sW', obj], capture_output=True, text=True)
        obj_tls[obj] = set(l.split()[-1] for l in r.stdout.split('\n') if ' TLS ' in l and ' UND ' in l)

    # ---- demangle both sides
    msvc_names = set()
    for u in units:  # all units: the global fallback map needs every name
        for f in u['functions']:
            msvc_names.add(f['symbol'])
        msvc_names.update(u.get('symbols', {}).keys())
    print('demangling %d MSVC names ...' % len(msvc_names), file=sys.stderr)
    und = run_undname(msvc_names)
    elf_names = set()
    for obj in objmap.values():
        elf_names.update(n for n, _ in obj_def[obj])
        elf_names.update(obj_undef[obj])
    print('demangling %d ELF names ...' % len(elf_names), file=sys.stderr)
    cxx = run_cxxfilt(set(n for n in elf_names if n.startswith('_Z')))
    # objects built with the Microsoft C++ ABI (decompcc) carry MSVC names; on ARM every calling convention is
    # spelled 'A' (__cdecl) where x86 has thiscall/stdcall/fastcall: the demangled key drops the convention
    und.update(run_undname(set(n for n in elf_names if n.startswith('?') and n not in und)))

    def mkey(name):
        if name.startswith('?'):
            d = und.get(name)
            return key_from_demangled(d) if d else None
        if name.startswith('__real@') or name.startswith('__xmm@') or name.startswith('??_C@'):
            return None
        return c_key(name)

    def ekey(name):
        if name.startswith('?'):
            return mkey(name)
        if name.startswith('_Z'):
            d = cxx.get(name)
            if not d or d == name:
                return None
            return key_from_demangled(d, deleting=itanium_variant(name) == 'D0')
        return 'C:' + name

    def ekeys(name):
        """Candidate keys for an ELF name: unmangled globals may be C functions or C++ data in MSVC terms."""
        k = ekey(name)
        if k is None:
            return []
        if k.startswith('C:'):
            return [k, 'D:' + name]
        # a declaration that was extern "C" inside a decompiler namespace (fnv_xxxxxxxx::) in MSVC and lost its
        # extern "C" for Clang (decompcc R3/R9): also try the plain C name
        m = re.match(r'([FD]):fnv_[0-9a-f]{8}::([A-Za-z_]\w*)(\(|$)', k)
        if m:
            return [k, 'C:' + m.group(2), 'D:' + m.group(2)]
        return [k]

    # ---- per unit: MSVC key -> address (defs and refs)
    unit_key_addr = {}  # src -> {key: set(addr)}
    unit_def_key_addr = {}
    unit_vt_exact = {}
    unit_sym_exact = {}   # src -> {exact mangled name -> address} (units.json symbols)
    exe_data_addrs = set()
    for src in objmap:
        ka = collections.defaultdict(set)
        dka = collections.defaultdict(set)
        for u in by_src.get(src, []):
            for f in u['functions']:
                k = mkey(f['symbol'])
                if k:
                    ka[k].add(int(f['address'], 16))
                    dka[k].add(int(f['address'], 16))
            for n, ad in u.get('symbols', {}).items():
                unit_sym_exact.setdefault(src, {})[n] = int(ad, 16)
                exe_data_addrs.add(int(ad, 16))
                k = mkey(n)
                if k:
                    ka[k].add(int(ad, 16))
        unit_key_addr[src] = ka
        unit_def_key_addr[src] = dka
        # exact MSVC vtable names (a class with several vtables has one key for all of them): ELF form has '~' for '@'
        ve = unit_vt_exact.setdefault(src, {})
        for u in by_src.get(src, []):
            for n, ad in u.get('symbols', {}).items():
                if n.startswith('??_7'):
                    ve[n] = int(ad, 16)
                    ve[n.replace('@', '~')] = int(ad, 16)

    # ---- global fallback: key -> addresses over every unit (definitions first, then references)
    global_def = collections.defaultdict(set)
    global_any = collections.defaultdict(set)
    for u in units:
        for f in u['functions']:
            k = mkey(f['symbol'])
            if k and not is_placeholder_key(k):
                global_def[k].add(int(f['address'], 16))
        for n, ad in u.get('symbols', {}).items():
            k = mkey(n)
            if k and not is_placeholder_key(k):
                global_any[k].add(int(ad, 16))

    def global_lookup(keys):
        for kk in keys:
            ad = global_def.get(kk)
            if ad and len(ad) == 1:
                return kk, ad, 'global_def'
        for kk in keys:
            ad = global_any.get(kk)
            if ad and len(ad) == 1:
                return kk, ad, 'global_ref'
        return None, None, None

    # ---- definitions: ELF defined function -> address
    def canon(addr, variant, kind='F'):
        return '__fnv_%s_%08x%s' % (kind, addr, ('_' + variant) if variant else '')

    def_at = collections.defaultdict(dict)       # addr -> {variant: canonical}
    data_def_at = {}                             # addr -> canonical data symbol defined by the decompilation
    data_def_size = {}
    exe_vt = {}   # exe vtable address -> slots (RTTI scan of the exe; only a unit vtable that is smaller than this is replaced)
    _evp = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'exe_vtables.tsv')
    if os.path.exists(_evp):
        for _l in open(_evp):
            if _l.strip() and not _l.startswith('#'):
                _p = _l.split()
                exe_vt[int(_p[0], 16)] = int(_p[1])
    vt_defs = collections.defaultdict(set)       # addr -> vtable names a unit defines for itself (the exe's copy is used)
    def_rename = collections.defaultdict(dict)   # obj -> {old: new}
    def_weaken = collections.defaultdict(set)
    name_to_canon = collections.defaultdict(set)  # original ELF def name -> canonical names
    st = collections.Counter()
    defined_names = set()
    for src, obj in objmap.items():
        dka = unit_def_key_addr[src]
        for name, t in obj_def[obj]:
            defined_names.add(name)
            if t not in 'TtWw':
                # data defined by the decompilation itself: move it to the address namespace too
                if name.startswith('_ZT') or name.startswith('_ZGV'):
                    continue  # vtables/typeinfo/guards emitted by our compiler stay as they are
                addrs = None
                if name.startswith('??_7') and name in unit_vt_exact.get(src, {}):
                    addrs = {unit_vt_exact[src][name]}
                for kk in ekeys(name):
                    if addrs:
                        break
                    addrs = unit_key_addr[src].get(kk)
                    if addrs:
                        break
                if not addrs:
                    addrs = addr_from_name(name, None)
                if not addrs:
                    _, addrs, _ = global_lookup(ekeys(name))
                if addrs and len(addrs) == 1:
                    addr = next(iter(addrs))
                    if addr >= code_end and name.startswith('??_7') and exe_vt.get(addr, 0) * 4 > obj_size.get((obj, name), 0):
                        # an MSVC vtable the unit builds for itself: the compiler cannot reproduce the exe's (a stand-in class has
                        # one slot, the real class a hundred). The exe's copy is the one used: the unit's definition is renamed
                        # to the address and weakened, but not reported as defined here, so dataextract provides the exe's
                        # bytes under the same name (a strong definition beats the weak one).
                        c = canon(addr, '', 'D')
                        def_rename[obj][name] = c
                        def_weaken[obj].add(c)
                        name_to_canon[name].add(c)
                        vt_defs[addr].add(name)
                        st['vtable_defs_exe'] += 1
                        continue
                    if addr >= code_end:
                        c = canon(addr, '', 'D')
                        def_rename[obj][name] = c
                        def_weaken[obj].add(c)
                        data_def_at[addr] = c
                        data_def_size[addr] = max(data_def_size.get(addr, 0), obj_size.get((obj, name), 0))
                        name_to_canon[name].add(c)
                        st['data_defs_mapped'] += 1
                        continue
                # a global without an exe address (scratch variables of a unit and of its variants, constants):
                # the copies in several units are the same object, so they are weak and the first one wins
                def_weaken[obj].add(name)
                continue
            st['elf_func_defs'] += 1
            addrs = None
            for k in ekeys(name):
                addrs = dka.get(k)
                if addrs:
                    break
            if not addrs:
                addrs = addr_from_name(name, all_func_addr)
            if not addrs or len(addrs) != 1:
                st['elf_func_defs_unmapped' if not addrs else 'elf_func_defs_ambiguous'] += 1
                if t in 'Tt':
                    def_weaken[obj].add(name)  # copies of the same function in several units: keep one
                continue
            addr = next(iter(addrs))
            v = itanium_variant(name)
            c = canon(addr, v)
            def_rename[obj][name] = c
            def_weaken[obj].add(c)
            def_at[addr][v] = c
            name_to_canon[name].add(c)
            st['elf_func_defs_mapped'] += 1

    # ---- function-local statics: the unit's storage has the size of the decompilation's type, and a stand-in type is
    # often empty (1 byte) while the exe's object is a whole singleton (an audio manager: 0x184 bytes): its constructor
    # then overwrites the neighbouring statics. Each static has its own .bss.<name> section; it is grown to the room the
    # exe gives it (up to the next exe symbol).
    _sorted = sorted(a_ for a_ in exe_data_addrs if a_ >= code_end)
    import bisect as _bs
    grow = collections.defaultdict(dict)
    for src, obj in objmap.items():
        ex = unit_sym_exact.get(src, {})
        for name in obj_local.get(obj, []):
            addr = ex.get(name)
            if addr is None or addr < code_end:
                continue
            j = _bs.bisect_right(_sorted, addr)
            room = (_sorted[j] - addr) if j < len(_sorted) else 0x100
            room = min(room, 0x10000)
            if room > obj_size.get((obj, name), 0):
                grow[obj]['.bss.' + name] = room
                st['static_locals_grown'] += 1

    # ---- references
    rows = []
    ref_rename = collections.defaultdict(dict)
    data_refs = collections.defaultdict(set)   # addr -> names
    missing_funcs = collections.defaultdict(set)
    needed = set()  # canonical names referenced
    for _a, _ns in vt_defs.items():
        data_refs[_a] |= _ns
        needed.add(canon(_a, '', 'D'))
    focus_st = collections.Counter()
    for src, obj in objmap.items():
        ka = unit_key_addr[src]
        infocus = src.startswith(a.focus)
        for name in obj_undef[obj]:
            k = ekey(name)
            addrs = None
            for kk in ekeys(name):
                addrs = ka.get(kk)
                if addrs:
                    k = kk
                    break
            if not addrs and name not in defined_names:
                addrs = addr_from_name(name, None)
            via_global = False
            if not addrs and name not in defined_names:
                gk, gaddrs, how = global_lookup(ekeys(name))
                if gaddrs:
                    k, addrs, via_global = gk, gaddrs, True
            fun_addr = None
            if not addrs and name not in defined_names:
                # an undefined function whose own name is FUN_<address> (Ghidra's name for the exe function at that address,
                # declared by a unit that has no definition under that name): it is the function at that address if a unit
                # compiled it (under another class/signature name, e.g. the operator new it really is)
                mf = FUN_ADDR_RE.match(name)
                if mf and int(mf.group(1), 16) in def_at:
                    addrs = {int(mf.group(1), 16)}
                    fun_addr = True
            if not addrs and is_runtime(name):
                cat, target = 'runtime', ''
            elif not addrs and name in PLATFORM_API:
                cat, target = 'platform_win32', ''
            elif not addrs:
                # same name defined elsewhere in the set -> the linker joins it (alias provided below if renamed)
                cat = 'by_name' if name in defined_names else 'unmatched_name'
                target = ''
            elif len(addrs) > 1:
                cat, target = 'ambiguous_name', ''
            else:
                addr = next(iter(addrs))
                v = itanium_variant(name)
                if addr in def_at:
                    target = canon(addr, v)
                    cat = 'stitched_func_global' if via_global else ('stitched_fun_addr' if fun_addr else 'stitched_func')
                elif addr in all_func_addr:
                    target = canon(addr, v)
                    cat = 'func_not_compiled'
                    missing_funcs[addr].add(name)
                elif addr < code_end:
                    target = canon(addr, v)
                    cat = 'code_not_decompiled'
                    missing_funcs[addr].add(name)
                elif name in obj_tls[obj] and not tls_lo <= addr < tls_hi:
                    # a __declspec(thread) the unit models outside the exe's TLS image (e.g. the TEB slot
                    # array): it stays the unit's own thread-local, defined by the platform/stubs
                    cat, target = 'tls_own', ''
                else:
                    target = canon(addr, '', 'D')
                    kind = (k or '')[:2]
                    if addr in data_def_at:
                        cat = 'data_in_decomp'
                    else:
                        cat = {'V:': 'data_vtable', 'T:': 'data_typeinfo'}.get(kind, 'data')
                        data_refs[addr].add(name)
                if target and target != name:
                    ref_rename[obj][name] = target
                    needed.add(target)
            st['ref_' + cat] += 1
            if infocus:
                focus_st[cat] += 1
            rows.append((src, name, cat, target))

    # ---- linker script: original names of unique defs, variant fallbacks
    lines = ['/* generated by stitch.py */']
    for name, cs in sorted(name_to_canon.items()):
        if len(cs) == 1:
            lines.append('PROVIDE(%s = %s);' % (ldsym(name), ldsym(next(iter(cs)))))
    fallback = {'C1': 'C2', 'C2': 'C1', 'D1': 'D2', 'D2': 'D1', 'C3': 'C1'}
    for c in sorted(needed):
        m = re.match(r'__fnv_F_([0-9a-f]{8})(?:_(\w+))?$', c)
        if not m:
            continue
        addr, v = int(m.group(1), 16), m.group(2) or ''
        vs = def_at.get(addr)
        if not vs or v in vs:
            continue
        alt = vs.get(fallback.get(v, ''), None) or vs.get('') or next(iter(vs.values()))
        lines.append('PROVIDE(%s = %s);' % (ldsym(c), ldsym(alt)))
        st['variant_fallbacks'] += 1
    open(os.path.join(a.out, 'aliases.ld'), 'w').write('\n'.join(lines) + '\n')

    # ---- per-object rename files
    os.makedirs(os.path.join(a.out, 'redefine'), exist_ok=True)
    for src, obj in objmap.items():
        m = dict(def_rename[obj])
        for old, new in ref_rename[obj].items():
            m.setdefault(old, new)
        for n in [n for n, _ in obj_def[obj]] + list(obj_undef[obj]):  # names with '@' that stay: make them ld-safe
            if '@' in n:
                m.setdefault(n, n)
        base = os.path.basename(obj)
        with open(os.path.join(a.out, 'redefine', base + '.syms'), 'w') as f:
            for old, new in m.items():
                if old != lds(new):
                    f.write('%s %s\n' % (old, lds(new)))
        with open(os.path.join(a.out, 'redefine', base + '.weak'), 'w') as f:
            for s in sorted(def_weaken[obj]):
                f.write(lds(s) + '\n')
    with open(os.path.join(a.out, 'symbols.tsv'), 'w') as f:
        f.write('source\treference\tcategory\tcanonical\n')
        for r in rows:
            f.write('\t'.join(r) + '\n')
    with open(os.path.join(a.out, 'tls_own.txt'), 'w') as f:  # thread-locals the platform must define
        all_tls = set().union(*obj_tls.values()) if obj_tls else set()
        f.write(''.join('%s\n' % lds(n) for n in sorted(set(r[1] for r in rows if r[1] in all_tls and not r[3]))))
    with open(os.path.join(a.out, 'data_refs.tsv'), 'w') as f:
        for addr in sorted(data_refs):
            f.write('%08x\t%s\t%s\n' % (addr, lds(canon(addr, '', 'D')), ' '.join(lds(x) for x in sorted(data_refs[addr]))))
    with open(os.path.join(a.out, 'func_defs.tsv'), 'w') as f:  # for dataextract: which __fnv_F_ symbols exist
        for addr in sorted(def_at):
            vs = def_at[addr]
            pref = [vs[v] for v in ('', 'C2', 'C1', 'D2', 'D1', 'D0') if v in vs] + sorted(vs.values())
            f.write('%08x\t%s\n' % (addr, lds(pref[0])))
    with open(os.path.join(a.out, 'data_defs.tsv'), 'w') as f:  # for dataextract: pointers into these go to the decompilation's copy
        for addr in sorted(data_def_at):
            f.write('%08x\t%d\t%s\n' % (addr, data_def_size.get(addr, 0), lds(data_def_at[addr])))
    with open(os.path.join(a.out, 'missing_funcs.tsv'), 'w') as f:
        for addr in sorted(missing_funcs):
            f.write('%08x\t%s\n' % (addr, ' '.join(lds(x) for x in sorted(missing_funcs[addr]))))

    if a.apply:
        od = os.path.join(a.out, 'obj')
        os.makedirs(od, exist_ok=True)
        for src, obj in objmap.items():
            base = os.path.basename(obj)
            args = [OBJCOPY, '--redefine-syms', os.path.join(a.out, 'redefine', base + '.syms'),
                    obj, os.path.join(od, base)]
            subprocess.run(args, check=True)
            weak = os.path.join(a.out, 'redefine', base + '.weak')
            if os.path.getsize(weak):
                subprocess.run([OBJCOPY, '--weaken-symbols', weak, os.path.join(od, base)], check=True)
            if grow.get(obj):
                grow_nobits(os.path.join(od, base), grow[obj])

    # ---- report
    tot = sum(v for k, v in st.items() if k.startswith('ref_'))
    rep = []
    rep.append('objects: %d   ELF function definitions: %d, mapped to an address: %d (%.1f%%), unmapped: %d, ambiguous: %d'
               % (len(objmap), st['elf_func_defs'], st['elf_func_defs_mapped'], 100.0 * st['elf_func_defs_mapped'] / max(1, st['elf_func_defs']),
                  st['elf_func_defs_unmapped'], st['elf_func_defs_ambiguous']))
    rep.append('undefined references: %d' % tot)
    rep.append('function-local statics given the exe size: %d' % st['static_locals_grown'])
    for k in ['stitched_func', 'stitched_func_global', 'stitched_fun_addr', 'by_name', 'func_not_compiled', 'code_not_decompiled', 'data_in_decomp', 'data', 'data_vtable', 'data_typeinfo', 'runtime', 'platform_win32', 'tls_own', 'unmatched_name', 'ambiguous_name']:
        v = st['ref_' + k]
        rep.append('  %-18s %7d  %5.1f%%' % (k, v, 100.0 * v / max(1, tot)))
    rep.append('data defined by the decompilation: %d   distinct data addresses still needed from the exe: %d   distinct functions not compiled: %d   variant fallbacks: %d'
               % (st['data_defs_mapped'], len(data_refs), len(missing_funcs), st['variant_fallbacks']))
    if a.focus:
        ft = sum(focus_st.values())
        rep.append('focus %s: %d references' % (a.focus, ft))
        for k, v in focus_st.most_common():
            rep.append('  %-18s %7d  %5.1f%%' % (k, v, 100.0 * v / max(1, ft)))
    text = '\n'.join(rep)
    open(os.path.join(a.out, 'report.txt'), 'w').write(text + '\n')
    print(text)


if __name__ == '__main__':
    main()
