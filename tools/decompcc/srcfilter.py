"""Line-preserving source rewrites applied to a decompilation unit before Clang sees it.

The decompilation is accepted by MSVC 2005/2008, which tolerates things Clang rejects. Each rule here turns
one such MSVC leniency into equivalent standard C++ without changing what the code does. Lines are blanked
or edited in place, never added or removed, so Clang's line numbers still match the original file.
"""
import re

PLACEHOLDER = re.compile(r'\b(?:DAT|FUN|PTR|LAB|g)_[0-9a-fA-F]{6,8}\w*')
NS_OPEN = re.compile(r'^\s*namespace\s+(\w+)\s*\{')
OPNEW_DECL = re.compile(r'^\s*(?:extern\s+"C\+\+"\s+|extern\s+"C"\s+|extern\s+)?(?:inline\s+)?void\s*\*?\s*(?:__cdecl\s+)?operator\s+(?:new|delete)\s*(?:\[\s*\])?\s*\([^;{]*\)\s*(?:throw\s*\([^)]*\)\s*)?;\s*(?://.*)?$')
SSE_TYPE_DEF = re.compile(r'^\s*(?:typedef\s+)?(?:union|struct|class)\b[^;{]*\b(__m(?:128|128i|128d|64))\b[^;]*?(\{|$)')
SSE_ANON_TYPEDEF = re.compile(r'^\s*typedef\s+(?:union|struct)\b[^;{]*\{.*\}\s*([^;{}]+);\s*(?://.*)?$')
SSE_DECL = re.compile(r'^\s*(?:extern\s+"C"\s+)?(?:extern\s+)?(?:inline\s+)?(?:const\s+)?(?:::)?(?:\w+::)*(?:__m128|__m128i|__m128d|__m64|LocalM128|void|int|float|unsigned\s+int|unsigned)\s*[\*&]?\s*(?:__cdecl\s+|__vectorcall\s+)?\(?\s*(_mm_\w+)\s*\)?\s*\([^;{()]*\)\s*;\s*(?://.*)?$')
OPNEW_DEF = re.compile(r'^\s*(?:inline\s+|__forceinline\s+)?(?:static\s+)?void\s*\*?\s*(?:__cdecl\s+)?operator\s+(?:new|delete)\s*(?:\[\s*\])?\s*\(\s*(?:unsigned\s+int|unsigned|size_t|void\s*\*)\s*\w*\s*\)\s*(?:throw\s*\([^)]*\))?\s*(\{.*)?$')
PLACEMENT = re.compile(r'^\s*(?:extern\s+)?(?:inline\s+|__forceinline\s+)?(?:static\s+)?void\s*\*?\s*(?:__cdecl\s+)?operator\s+(?:new|delete)\s*(?:\[\s*\])?\s*\(\s*(?:unsigned\s+int|unsigned|size_t|void\s*\*)\s*\w*\s*,\s*void\s*\*\s*\w*\s*\)\s*(?:throw\s*\(\s*\))?\s*(\{.*)?$')
ASM_PATTERNS = [  # x87/rdtsc inline-assembly blocks of the decompilation -> C with the same result
    (re.compile(r'^rdtsc;mov (?:dword ptr ?)?\[(\w+)\], ?eax$'), '{0} = (unsigned int)__fnv_read_ticks64();'),
    (re.compile(r'^rdtsc;mov (?:dword ptr ?)?\[(\w+)\], ?eax;mov (?:dword ptr ?)?\[(\w+) ?\+ ?4\], ?edx$'),
     '*(unsigned long long*)&{0} = __fnv_read_ticks64();'),
    (re.compile(r'^fld (?:dword ptr ?)?\[?(\w+)\]?;fistp (?:dword ptr ?)?\[?(\w+)\]?$'), '{1} = (int)__builtin_rintf({0});'),
    (re.compile(r'^fld (?:dword ptr ?)?\[?(\w+)\]?;fsincos;fstp (?:dword ptr ?)?\[?(\w+)\]?;fstp (?:dword ptr ?)?\[?(\w+)\]?$'),
     '{1} = __builtin_cosf({0}); {2} = __builtin_sinf({0});'),
]
TLS_DECL = re.compile(r'__declspec\s*\(\s*thread\s*\)\s*(?=[^;]*\b(?:DAT|g)_([0-9a-fA-F]{8})\b[^;]*;)')
PLAIN_TLS_DECL = re.compile(r'^(\s*extern\s+)(?!"C")(?![^;]*__declspec\s*\(\s*thread)(?=[^;(]*\b(?:DAT|g)_([0-9a-fA-F]{8})\b[^;(]*;)')
TLS_RANGE = (0x01272000, 0x01273000)  # FalloutNV.exe .tls; a placeholder elsewhere is not thread-local
EXTERN_C_FN = re.compile(r'^extern\s+"C"\s+(?!\{)[^;=(]*?\b([A-Za-z_]\w*)\s*\([^;{]*\)\s*(?:throw\s*\(\s*\))?\s*;')
SSE_INLINE_DECL = re.compile(r'(?<![\w:])(?:extern\s+(?:"C"\s+)?)?(?:__m128|__m128i|__m128d|__m64|LocalM128|void|int|float|unsigned\s+int)\s*\*?\s*(_mm_\w+)\s*\([^;(){}]*\)\s*;')
TLS_DEF = re.compile(r'^(\s*)__declspec\s*\(\s*thread\s*\)\s+[\w:<>,\s\*&]+?\b(\w+)\s*(?:\[[^\]]*\])?\s*(=[^;]*)?;')
C_VAR_DECL = re.compile(r'^extern\s+"C"\s+(?!\{)(?:[^;(){}=/]|__declspec\s*\(\s*\w+\s*\))*\b[A-Za-z_]\w*\s*(?:\[[^\]]*\]\s*)*;\s*(?://.*)?$')
FUNC_DECL = re.compile(r'(?<!\(\*)\b[A-Za-z_]\w*\s*\([^()]*\)\s*(?:const\s*)?(?:throw\s*\(\s*\)\s*)?;')
HANDLE_TYPEDEF = re.compile(r'^\s*typedef\s+struct\s+(H[A-Z]+)__\s*\*\s*\1\s*;\s*$')
KNOWN_TYPES = set('''void char short int long unsigned signed float double bool const volatile __int64 wchar_t extern inline
__stdcall __cdecl WINAPI APIENTRY CALLBACK DWORD HANDLE LPVOID BOOL LONG UINT WORD BYTE HWND HMODULE HINSTANCE HRESULT ULONG
SIZE_T LRESULT HKEY HDC ATOM HGLOBAL HLOCAL FARPROC PVOID INT LPSTR LPCSTR LCID HCURSOR HICON HMENU MMRESULT HMONITOR'''.split())
FUNC_PTR = re.compile(r'\(\s*(?:__\w+\s*)?\*')

RAW_ADDR = re.compile(r'\b0[xX](0[0-9a-fA-F]{7})\b')
RAW_LO, RAW_HI = 0x00fdf000, 0x01272000     # FalloutNV.exe .rdata .. .data (virtual); .tls and above are not data we address


def _is_raw_data_addr(v):
    """A literal that the decompilation uses as the address of exe data (a vtable, a table), not a mask or a colour."""
    if not (RAW_LO <= v < RAW_HI):
        return False
    b = [(v >> k) & 0xff for k in (0, 8, 16, 24)]
    if all(x in (0x00, 0x01, 0xff) for x in b):      # 0x01000000, 0x01010101, 0x00ffffff, 0x00ff0000 ...
        return False
    return (v & 0xffff) not in (0x0000, 0xffff) and v != 0x01000193    # FNV hash prime


def _raw_addresses(lines, stats):
    """R12: `*(void**)(0x011f3d20 + i) = ...`, `this->vtbl = (void*)0x010a2304;` -> __fnv_RA(011f3d20): the address of
    the exe's data, as the linker resolves it (__fnv_D_<address>). A literal address does not exist on the 3DS: the exe's
    data is not mapped at its Win32 address, and a store through it faults or lands in unrelated memory."""
    in_block = False
    for k, line in enumerate(lines):
        st = line.lstrip()
        if in_block:
            if '*/' in line:
                in_block = False
            continue
        if st.startswith('/*') and '*/' not in line:
            in_block = True
            continue
        if st.startswith(('//', '#', '/*')) or '0x0' not in line.replace('0X0', '0x0'):
            continue
        cut = line.find('//')
        code, tail = (line, '') if cut < 0 else (line[:cut], line[cut:])
        if '"' in code:   # string literal on the line: leave it alone
            continue
        def sub(m):
            v = int(m.group(1), 16)
            if not _is_raw_data_addr(v):
                return m.group(0)
            stats['raw_addr'] = stats.get('raw_addr', 0) + 1
            return '__fnv_RA(%08x)' % v
        new = RAW_ADDR.sub(sub, code)
        if new != code:
            lines[k] = new + tail


# R13: Ghidra shows the first dwords of a vtable as a string literal when their bytes look like text: `m_p = "@K@"` is
# `this->vtbl = 0x00404b40` (the address of the first virtual function, bytes 40 4b 40 00). On the 3DS that is a pointer to
# the literal, so the first virtual call jumps into whatever string follows it. __fnv_VT_<function> is the exe's table that
# starts with that function (tools/dataextract.py --vtables).
VT_ASSIGN = re.compile(r'(?P<lhs>(?:\*\s*\(?[^=;]*\)?\s*)?(?:\bthis\b|\b_this\b|\bm_p\b|\bvtbl\b|\bm_vtbl\b|\bvftable\b|\bm_vft\w*|\bvtable\b|\bm_pVftable\b|\bm_vftable\b)[^=;]*)=\s*(?P<cast>(?:\([\w\s\*]+\)\s*)*)"(?P<lit>(?:[^"\\]|\\.)*)"\s*;')
_ESC = {'n': 10, 'r': 13, 't': 9, 'a': 7, 'b': 8, 'f': 12, 'v': 11, '\\': 92, '"': 34, "'": 39, '?': 63}
_FUNC_STARTS = None


def _func_starts():
    global _FUNC_STARTS
    if _FUNC_STARTS is None:
        import json, os
        _FUNC_STARTS = set()
        for p in (os.environ.get('FNV_UNITS'), os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'ext', 'fnv_decomp', 'build', 'units.json')):
            if p and os.path.exists(p):
                for u in json.load(open(p))['units']:
                    for f in u['functions']:
                        _FUNC_STARTS.add(int(f['address'], 16))
                break
    return _FUNC_STARTS


def _c_bytes(lit):
    out, i = [], 0
    while i < len(lit):
        c = lit[i]
        if c != '\\':
            out.append(ord(c) & 0xff)
            i += 1
            continue
        i += 1
        if i >= len(lit):
            return None
        e = lit[i]
        if e in _ESC:
            out.append(_ESC[e]); i += 1
        elif e == 'x':
            j = i + 1
            while j < len(lit) and lit[j] in '0123456789abcdefABCDEF':
                j += 1
            out.append(int(lit[i + 1:j] or '0', 16) & 0xff); i = j
        elif e in '01234567':
            j = i
            while j < len(lit) and j < i + 3 and lit[j] in '01234567':
                j += 1
            out.append(int(lit[i:j], 8) & 0xff); i = j
        else:
            return None
    return out


def _vtable_strings(lines, stats, src=''):
    tag = re.sub(r'[^0-9A-Za-z_]', '_', src) or 'unit'
    starts = _func_starts()
    if not starts:
        return
    for k, line in enumerate(lines):
        if '"' not in line or line.lstrip().startswith(('//', '#')):
            continue
        m = VT_ASSIGN.search(line)
        if not m:
            continue
        b = _c_bytes(m.group('lit'))
        if not b or len(b) != 3:
            continue
        v = b[0] | (b[1] << 8) | (b[2] << 16)
        if v not in starts:
            continue
        stats['vtable_string'] = stats.get('vtable_string', 0) + 1
        new = '= %s__fnv_VT(%08x, %s);' % (m.group('cast'), v, tag)
        lines[k] = line[:m.start('lhs') + len(m.group('lhs'))] + new + line[m.end():]


def _crt_names():
    import os
    inc = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'include')
    names = set()
    for f in os.listdir(inc):
        if f != 'win32_decls.h' and os.path.isfile(os.path.join(inc, f)):
            names |= set(re.findall(r'\b([A-Za-z_]\w*)\s*\(', open(os.path.join(inc, f), encoding='latin1').read()))
    return names


CRT_NAMES = _crt_names()
CLASS_DEF = re.compile(r'\b(?:class|struct|union)\s+(?:__declspec\s*\([^)]*\)\s*)*(\w+)\s*(?::[^;{]*)?\{')
STR_OR_COMMENT = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|//.*$')


def _braces(line, in_block_comment):
    """Net brace count of a line, ignoring strings and comments. Returns (delta, in_block_comment)."""
    out = []
    i = 0
    while i < len(line):
        if in_block_comment:
            j = line.find('*/', i)
            if j < 0:
                return sum(1 if c == '{' else -1 for c in ''.join(out) if c in '{}'), True
            i = j + 2
            in_block_comment = False
            continue
        if line.startswith('/*', i):
            in_block_comment = True
            i += 2
            continue
        m = STR_OR_COMMENT.match(line, i)
        if m:
            if m.group(0).startswith('//'):
                break
            i = m.end()
            continue
        out.append(line[i])
        i += 1
    s = ''.join(out)
    return s.count('{') - s.count('}'), in_block_comment


PARAM_NAME = re.compile(r'\s*\b(?!(?:int|long|char|short|unsigned|signed|void|float|double|bool|const|volatile|__int64|wchar_t)\b)[A-Za-z_]\w*\s*$')


def _sig(decl):
    """Declaration reduced to its types: no extern/dllimport, no parameter names, no spaces."""
    d = re.sub(r'extern\s+"C"|__declspec\s*\(\s*dllimport\s*\)|throw\s*\(\s*\)|\bextern\b', '', decl)
    m = re.match(r'(.*?\()(.*)(\).*)$', d)
    if m:
        ps = []
        for p in m.group(2).split(','):
            p = p.strip()
            if len(re.findall(r'\w+', p)) > 1 and not p.endswith(('*', '&')):
                p = PARAM_NAME.sub('', p)
            ps.append(p)
        d = m.group(1) + ','.join(ps) + m.group(3)
    return re.sub(r'\s+', '', d)


ENUM_FIXED_FORWARD = re.compile(r'^(\s*)enum\s+([A-Za-z_]\w*)\s*:\s*[A-Za-z_][\w\s]*;\s*(//.*)?$')
GLOBAL_FORWARD = re.compile(r'^(\s*)(struct|class|union)\s+::\s*([A-Za-z_]\w*)\s*;\s*(//.*)?$')


def _plain_enum_forwards(lines, stats):
    """`enum X : int;` (a decompiler forward declaration of a fixed enum) -> `enum X;`.

    MSVC accepts the two spellings interchangeably; Clang rejects the fixed one when the shared header declares
    the enum without an underlying type (or the reverse). The underlying type of an unscoped enum defaults to int,
    which is what the declarations say, so dropping the type changes nothing."""
    for k, line in enumerate(lines):
        if re.match(r'^\s*enum\s+[\w:]*::[\w:]+\s*;\s*(//.*)?$', line):
            # MSVC allows a nested enum to be forward-declared with a qualified name; a shared header already
            # declares it, and C++ does not allow the qualified forward declaration.
            lines[k] = ''
            stats['enum_nested_forward'] = stats.get('enum_nested_forward', 0) + 1
            continue
        m = ENUM_FIXED_FORWARD.match(line)
        if not m:
            m = GLOBAL_FORWARD.match(line)
            if m:
                tail = (' ' + m.group(4)) if m.group(4) else ''
                lines[k] = '%s%s %s;%s' % (m.group(1), m.group(2), m.group(3), tail)
                stats['global_forward'] = stats.get('global_forward', 0) + 1
            continue
        tail = (' ' + m.group(3)) if m.group(3) else ''
        lines[k] = '%senum %s;%s' % (m.group(1), m.group(2), tail)
        stats['enum_fixed_forward'] = stats.get('enum_fixed_forward', 0) + 1


SSE_ANON_OPEN = re.compile(r'^\s*typedef\s+(?:union|struct)\b[^;{}]*\{\s*(?://.*)?$')
SSE_ANON_CLOSE = re.compile(r'\}\s*([^;{}]+);')


def _sse_anonymous_typedefs(lines, stats):
    """`typedef struct __declspec(align(16)) { float x,y,z,w; } __m128, LocalM128;` written over several lines.

    The unit's own type is replaced by an alias of the shared __m128: MSVC treated the two as the same type for the
    intrinsics, while Clang sees a distinct struct that never converts. Returns True when one was rewritten."""
    found = False
    k = 0
    while k < len(lines):
        if not SSE_ANON_OPEN.match(lines[k]):
            k += 1
            continue
        depth = lines[k].count('{') - lines[k].count('}')
        j = k
        while j + 1 < len(lines) and depth > 0:
            j += 1
            depth += lines[j].count('{') - lines[j].count('}')
        m = SSE_ANON_CLOSE.search(lines[j]) if depth <= 0 else None
        if m:
            names = [n.strip() for n in m.group(1).split(',')]
            sse = next((n for n in names if n in ('__m128', '__m128i', '__m128d', '__m64')), None)
            if sse:
                keep = [n for n in names if n not in ('__m128', '__m128i', '__m128d', '__m64')]
                lines[k] = ('typedef ::%s %s;' % (sse, ', '.join(keep))) if keep else ''
                for t in range(k + 1, j + 1):
                    lines[t] = ''
                stats['sse_anon_typedef'] = stats.get('sse_anon_typedef', 0) + 1
                found = True
                k = j + 1
                continue
        k += 1
    return found


NS_OPERATOR_CALL = re.compile(r'\b([A-Za-z_]\w*)::(operator\s+(?:new|delete)(?:\[\])?)\s*\(')
CLASS_OPERATOR_DEF = re.compile(r'^\s*(?:__forceinline\s+|inline\s+|static\s+)*[\w:<>\*&\s,]+::operator\s+(?:new|delete)(?:\[\])?\s*\([^;{}]*\)\s*(?:\{|$)')


def _class_operator_defs(lines, stats):
    """`hkaBone::operator new(...) { ... }` re-defines an allocation function the shared class (or <new>) already
    defines; MSVC accepted it, Clang reports a redefinition. The class header's/platform's version is equivalent."""
    k = 0
    n = 0
    while k < len(lines):
        if not CLASS_OPERATOR_DEF.match(lines[k]):
            k += 1
            continue
        end = k
        if '{' not in lines[k]:
            j = k + 1
            while j < len(lines) and not lines[j].strip():
                j += 1
            if j >= len(lines) or not lines[j].lstrip().startswith('{'):
                k += 1
                continue
            end = j
        depth = sum(lines[t].count('{') - lines[t].count('}') for t in range(k, end + 1))
        while depth > 0 and end + 1 < len(lines):
            end += 1
            depth += lines[end].count('{') - lines[end].count('}')
        for t in range(k, end + 1):
            lines[t] = ''
        n += 1
        k = end + 1
    if n:
        stats['class_operator_def'] = n


SSE_QUALIFIED = re.compile(r'(?<!:)\b[A-Za-z_]\w*::(__m128|__m128i|__m128d|__m64)\b')


def _sse_qualified_refs(lines, stats):
    """`N::__m128` for a namespace whose local definition was replaced: SSE types are the global ones now."""
    n = 0
    for k, line in enumerate(lines):
        new = SSE_QUALIFIED.sub(r'::\1', line)
        if new != line:
            lines[k] = new
            n += 1
    if n:
        stats['sse_qualified_ref'] = n


XG_WIN32 = {'xg_FindFirstFileA': 'FindFirstFileA', 'xg_FindNextFileA': 'FindNextFileA',
            'xg_FindClose': 'FindClose', 'xg_lstrcpyA': 'lstrcpyA', 'xg_lstrcatA': 'lstrcatA',
            'xg_CompareFileTime': 'CompareFileTime'}
XG_CALL = re.compile(r'\b(' + '|'.join(XG_WIN32) + r')\s*\(')


def _win32_xg_calls(lines, stats):
    """`xg_FindFirstFileA(...)` calls the Win32 function through an IAT pointer copied from the exe image, which on
    the 3DS/emulator does not point at our platform function. Call the function directly instead."""
    n = 0
    for k, line in enumerate(lines):
        new = XG_CALL.sub(lambda m: XG_WIN32[m.group(1)] + '(', line)
        if new != line:
            lines[k] = new
            n += 1
    if n:
        stats['xg_win32_call'] = n


def _ns_operator_calls(lines, stats):
    """`fnv_00692950::operator new(n)`: MSVC resolves the namespace-scoped operator to the global one (R1 removes
    the unit's own definition), so the call must name the global operator explicitly."""
    n = 0
    for k, line in enumerate(lines):
        new = NS_OPERATOR_CALL.sub(lambda m: '::' + m.group(2) + '(', line)
        if new != line:
            lines[k] = new
            n += 1
    if n:
        stats['ns_operator_call'] = n


def filter_source(text, win32_names, keep=(), tls_names=(), handles_ours=False, src=''):
    """Returns (new_text, stats, needs) where needs is a set of headers to force-include."""
    w32 = re.compile(r'\b(%s)\s*\(' % '|'.join(map(re.escape, win32_names))) if win32_names else None
    # names that units.json places in the exe's .tls (passed by decompcc): `extern T name;`
    tls_rx = re.compile(r'^(\s*extern\s+)(?!"C")[^;(=]*\b(?:%s)\s*(?:\[[^\]]*\]\s*)*;' % '|'.join(map(re.escape, sorted(tls_names)))) if tls_names else None
    lines = text.split('\n')
    stats = {}
    needs = set()
    if _sse_anonymous_typedefs(lines, stats):
        needs.add('fnv_sse.h')
    _win32_xg_calls(lines, stats)
    _ns_operator_calls(lines, stats)
    _sse_qualified_refs(lines, stats)
    _class_operator_defs(lines, stats)
    # R11: extern "C" { ... } blocks holding only variable declarations -> extern "C++" (same symbols for
    # variables; avoids C-linkage conflicts with the unit's other declarations of the same globals)
    k = 0
    while k < len(lines):
        if re.match(r'^\s*extern\s+"C"\s*(\{\s*)?$', lines[k]):
            j = k if '{' in lines[k] else k + 1
            if j < len(lines) and (j == k or lines[j].strip() == '{'):
                depth, end = 0, None
                for t in range(j, min(len(lines), j + 2000)):
                    depth += lines[t].count('{') - lines[t].count('}')
                    if depth == 0:
                        end = t
                        break
                if end is not None:
                    body = [x.strip() for x in lines[j + 1:end]] + [lines[end].split('}')[0].strip()]
                    body = [x for x in body if x and not x.startswith('//')]
                    if body and all(x.startswith('extern') and x.endswith(';') and not FUNC_DECL.search(x) for x in body):
                        lines[k] = lines[k].replace('extern "C"', 'extern "C++"', 1)
                        stats['extern_c_var_block'] = stats.get('extern_c_var_block', 0) + 1
                    else:  # mixed block: only its variable declarations get C++ linkage
                        for t in range(j + 1, end):
                            x = lines[t].strip()
                            if re.match(r'extern\s+(?!")', x) and x.endswith(';') and not FUNC_DECL.search(x):
                                lines[t] = re.sub(r'\bextern\s+(?!")', 'extern "C++" ', lines[t], count=1)
                                stats['extern_c_var_block'] = stats.get('extern_c_var_block', 0) + 1
                    k = end
        k += 1
    # R9 pass 1: extern "C" functions the unit declares with different signatures
    c_sigs = {}
    for line in lines:
        s = line.strip()
        m = EXTERN_C_FN.match(s)
        if m:
            c_sigs.setdefault(m.group(1), set()).add(_sig(s))
    c_conflict = set(n for n, sg in c_sigs.items() if len(sg) > 1)
    # R2 pass 1: Win32 declarations per name
    w32_drop = set()
    w32_name_at = {}
    cfn = re.compile(r'^extern\s+"C"\s+(?!\{)(?:__declspec\s*\([^)]*\)\s*)*[^(;{}=]*?\b(?!__declspec\b)([A-Za-z_]\w*)\s*\(')
    if True:
        by_name = {}
        other = set()   # extern "C" functions that are not Win32: dropped only when declared incompatibly
        for k, line in enumerate(lines):
            s = line.strip()
            span = [k]
            is_c = s.startswith('extern "C"') and bool(cfn.match(s))
            if (('__stdcall' in s or 'WINAPI' in s or 'dllimport' in s) and w32 and w32.search(s) or is_c) \
                    and not s.endswith(';') and '{' not in s and s.count('(') > s.count(')'):
                for j in range(k + 1, min(k + 6, len(lines))):  # declaration continued on the next lines
                    span.append(j)
                    s += ' ' + lines[j].strip()
                    if ';' in lines[j] or '{' in lines[j]:
                        break
            if s.endswith(';') and '{' not in s and not s.startswith(('#', '//', 'return', 'typedef')) and '=' not in s:
                m = w32.search(s) if (w32 and ('__stdcall' in s or 'WINAPI' in s or 'dllimport' in s)) else None
                if not m and is_c and not FUNC_PTR.search(s):
                    m = cfn.match(s)
                    if m:
                        other.add(m.group(1))
                if m:
                    by_name.setdefault(m.group(1), []).append((span, _sig(s)))
                    w32_name_at[span[0]] = m.group(1)
                if is_c and cfn.match(s):
                    c_sigs.setdefault(cfn.match(s).group(1), set()).add(_sig(s))
        # which lines are inside a namespace (R9 handles conflicts there; only global ones need a variadic)
        in_ns_line = []
        st_, dp_, ic_ = [], 0, False
        for line in lines:
            in_ns_line.append(bool(st_))
            m_ = NS_OPEN.match(line)
            d_, ic_ = _braces(line, ic_)
            if m_:
                st_.append(dp_)
            dp_ += d_
            while st_ and dp_ <= st_[-1]:
                st_.pop()
        conflicted = [n for n in other if len(set(sig for span, sig in by_name[n] if not in_ns_line[span[0]])) > 1
                      and not (w32 and w32.fullmatch(n + '(')) and n not in CRT_NAMES]
        for name in other - set(conflicted):  # (CRT functions: our headers declare them, leave the unit's)
            if not (w32 and w32.fullmatch(name + '(')):
                del by_name[name]  # one signature: leave as written
        if conflicted:
            text_all = '\n'.join(lines)
            alt = '|'.join(map(re.escape, conflicted))
            defined = set(re.findall(r'\b(%s)\s*\([^;{)]*\)\s*(?:const\s*)?\{' % alt, text_all))
            addr = set(re.findall(r'[=,(]\s*&?\s*(?:::)?(%s)\s*(?:[;,]|\)(?!\s*\())' % alt, text_all))
            for name in conflicted:
                sigs = set(sig for _, sig in by_name[name])
                rets = set(g.split(name + '(')[0].replace('__cdecl', '').replace('__stdcall', '') for g in sigs)
                plain = len(re.findall(r'^(?!\s*extern\s+"C")[^;{}()]*?\b%s\s*\([^;{}]*\)\s*;' % re.escape(name), text_all, re.M))
                if name in defined or name in addr or any('float' in g or 'double' in g for g in sigs) \
                        or len(rets) > 1 or plain:  # different return types or C++ overloads: a variadic would not do
                    del by_name[name]  # defined here, address taken or floats: leave as written
        c_conflict |= set(n for n, sg in c_sigs.items() if len(sg) > 1)
        for name, decls in by_name.items():
            # a return type we cannot name before the unit's own types (SteamUserInterface*): keep the unit's
            heads = [' '.join(lines[j] for j in span).split(name + '(')[0].split(name + ' (')[0] for span, _ in decls]
            if any(set(re.findall(r'[A-Za-z_]\w*', re.sub(r'extern\s+"C"|__declspec\s*\([^)]*\)', ' ', h))) - KNOWN_TYPES
                   for h in heads):
                needs.add('keep:' + name)  # the unit's declarations stay; ours must then be hidden
                continue
            if name not in keep:
                w32_drop.update(j for span, _ in decls for j in span)
                texts = [' '.join(lines[j].strip() for j in span) for span, _ in decls]
                nonvoid = [t for t in texts if not re.search(r'\bvoid\s+(?:__stdcall\s+|WINAPI\s+|__cdecl\s+)?%s\s*\(' % name, t)]
                needs.add('variadic:' + name + ':' + (nonvoid or texts)[0])  # a non-void return wins
    stack = []          # brace depth at which each open namespace started
    depth = 0
    in_c = False
    sse_skip = 0        # >0 while blanking a multi-line __m128 union definition
    sse_seen_brace = False
    ns_names = []
    defs_seen = {}      # class name -> namespace paths where a definition was seen (for R13)
    place_skip = 0      # >0 while blanking a multi-line placement new/delete definition
    asm_start = None
    for k, line in enumerate(lines):
        # R6: small inline-assembly blocks (rdtsc, fld/fistp, fsincos) -> equivalent C on the same lines
        if asm_start is None and re.match(r'^\s*__asm\s*\{?\s*(//.*)?$', line):
            asm_start = k
            continue
        if asm_start is not None:
            if '}' in line or k - asm_start > 12:
                text_ = '\n'.join(lines[asm_start:k + 1])
                body = text_.split('{', 1)[1].rsplit('}', 1)[0] if '{' in text_ else ''
                ins = [re.sub(r'\s+', ' ', re.sub(r'//.*', '', x)).strip() for x in body.split('\n')]
                norm = ';'.join(x for x in ins if x)
                for rx, fmt in ASM_PATTERNS:
                    mm = rx.match(norm)
                    if mm:
                        for j in range(asm_start, k + 1):
                            lines[j] = ''
                        lines[asm_start] = fmt.format(*mm.groups())
                        stats['asm_block'] = stats.get('asm_block', 0) + 1
                        needs.add('intrin.h')
                        break
                asm_start = None
            continue  # the block's own braces are balanced: they do not change the depth
        # R1b: the unit's own placement new/delete, and inline or namespace-scope operator new/delete: ours is
        # the one definition (<new> for placement; the platform's global new/delete, which go to the game's
        # MemoryManager as these do). MSVC accepts these where standard C++ does not.
        if not place_skip and line.rstrip().endswith(';') and PLACEMENT.match(line.rstrip()[:-1]) \
                and depth == (stack[-1] + 1 if stack else 0):  # namespace scope, not a class member
            lines[k] = ''  # a placement new/delete declaration: <new> has it
            needs.add('new')
            continue
        if place_skip or (not line.rstrip().endswith(';') and (PLACEMENT.match(line) or (
                OPNEW_DEF.match(line) and (stack or re.match(r'\s*(inline|__forceinline)\b', line))))):
            d0, _ = _braces(line, False)
            if not place_skip:
                place_skip = 1
                stats['placement_new'] = stats.get('placement_new', 0) + 1
                needs.add('new')
                seen_open = False
            seen_open = seen_open or '{' in line
            place_skip += d0
            lines[k] = ''
            if seen_open and place_skip <= 1:
                place_skip = 0
            continue
        # R4a: `typedef union __declspec(align(16)) { ... } __m128, LocalM128;` aliases the shared type, so code
        # that mixes LocalM128 with the intrinsics keeps one type (a separate union would not convert).
        m_anon = SSE_ANON_TYPEDEF.match(line)
        if m_anon:
            names = [n.strip() for n in m_anon.group(1).split(',')]
            sse = next((n for n in names if n in ('__m128', '__m128i', '__m128d', '__m64')), None)
            if sse:
                keep = [n for n in names if n not in ('__m128', '__m128i', '__m128d', '__m64')]
                lines[k] = ('typedef ::%s %s;' % (sse, ', '.join(keep))) if keep else ''
                stats['sse_anon_typedef'] = stats.get('sse_anon_typedef', 0) + 1
                needs.add('fnv_sse.h')
                continue
        # R4: the unit's own SSE types and intrinsic declarations -> ours (fnv_sse.h), one global definition
        if sse_skip or (SSE_TYPE_DEF.match(line) and ('{' in line or not line.rstrip().endswith(';'))):
            d0, _ = _braces(line, False)
            first = not sse_skip
            if first:
                sse_skip, sse_seen_brace = 1, False
                stats['sse_type'] = stats.get('sse_type', 0) + 1
                needs.add('fnv_sse.h')
            sse_skip += d0
            sse_seen_brace = sse_seen_brace or '{' in line
            # inside a namespace keep the name visible there (code may write N::__m128)
            lines[k] = ('using ::%s;' % SSE_TYPE_DEF.match(line).group(1)) if first and stack else ''
            if sse_seen_brace and sse_skip <= 1 and line.rstrip().endswith(';'):
                sse_skip = 0
            continue
        if '_mm_' in line and SSE_INLINE_DECL.search(line) and not SSE_DECL.match(line):
            lines[k] = SSE_INLINE_DECL.sub(lambda mm: ('using ::%s;' % mm.group(1)) if (stack or 'namespace' in line[:mm.start()]) else '', line)
            needs.add('fnv_sse.h')
            stats['sse_decl'] = stats.get('sse_decl', 0) + 1
            line = lines[k]
        m = SSE_DECL.match(line)
        if m:
            lines[k] = ('using ::%s;' % m.group(1)) if stack else ''
            stats['sse_decl'] = stats.get('sse_decl', 0) + 1
            needs.add('fnv_sse.h')
            continue
        in_ns = bool(stack)
        s = line.strip()
        # R1: operator new/delete declared directly in a namespace (MSVC accepts it; it means the global one)
        if ((stack and depth == stack[-1] + 1) or re.match(r'\s*extern\s+"C"', line)) and OPNEW_DECL.match(line):
            lines[k] = ''
            stats['opnew_in_namespace'] = stats.get('opnew_in_namespace', 0) + 1
            needs.add('new')
            s = ''
        # R2: the unit's own Win32 declarations (often several, with different signatures, which C linkage
        # does not allow): dropped, one variadic declaration of ours takes their place, visible from line 1
        elif k in w32_drop:
            # inside a namespace the name stays reachable as N::name (some units call it qualified)
            lines[k] = ('using ::%s;' % w32_name_at[k]) if stack and k in w32_name_at else ''
            stats['win32_decl'] = stats.get('win32_decl', 0) + 1
            s = ''
        # R3: extern "C" placeholder declarations (DAT_/FUN_...) conflict with the unit's other declarations of
        # the same address (other types, other namespaces). Without extern "C" each is an ordinary C++
        # declaration; global variables keep their plain symbol name, stitch resolves the rest by the address in it.
        elif s.startswith('extern "C"') and not s.startswith('extern "C" {') and '(' not in s and '{' not in s \
                and not s.endswith(';') and k + 1 < len(lines) and lines[k + 1].strip().endswith(';') \
                and '(' not in lines[k + 1] and '{' not in lines[k + 1]:
            lines[k] = line.replace('extern "C"', 'extern    ', 1)  # R3 for a variable list continued on the next line
            stats['extern_c_placeholder'] = stats.get('extern_c_placeholder', 0) + 1
        elif s.startswith('extern "C"') and not s.startswith('extern "C" {') and (s.endswith(';') or C_VAR_DECL.match(s)) and (
                C_VAR_DECL.match(s)  # any variable: C and C++ linkage give a global variable the same symbol
                or (in_ns and PLACEHOLDER.search(s) and '(' not in s.split(PLACEHOLDER.search(s).group(0))[0])):
            lines[k] = line.replace('extern "C"', 'extern    ', 1)
            stats['extern_c_placeholder'] = stats.get('extern_c_placeholder', 0) + 1
        # R9: an extern "C" function declared with different signatures in different namespaces of one unit
        # (MSVC tolerates it): inside a namespace it becomes a C++ declaration; stitch maps fnv_xxxxxxxx::name
        # back to the C name
        elif in_ns and c_conflict and s.startswith('extern "C"') and cfn.match(s) and cfn.match(s).group(1) in c_conflict:
            lines[k] = line.replace('extern "C"', 'extern    ', 1)
            stats['extern_c_conflict'] = stats.get('extern_c_conflict', 0) + 1
        # R3b: same, for a declaration that follows other code on the line (`typedef X Y; extern "C" char DAT_...[n];`)
        elif 'extern "C"' in lines[k] and not s.startswith('extern "C"') and PLACEHOLDER.search(lines[k]):
            nl = re.sub(r'extern\s+"C"(?=\s+(?!\{)[^;(]*\b(?:DAT|g|PTR)_[0-9a-fA-F]{6,8}\w*\s*(?:\[[^\]]*\])?\s*;)', 'extern    ', lines[k])
            if nl != lines[k]:
                lines[k] = nl
                stats['extern_c_placeholder'] = stats.get('extern_c_placeholder', 0) + 1
        # R12: the unit's own typedef of a Win32 handle (typedef struct HKEY__* HKEY;) when our windows.h,
        # which has them as void*, is included
        if handles_ours and HANDLE_TYPEDEF.match(lines[k]):
            lines[k] = ''
            stats['handle_typedef'] = stats.get('handle_typedef', 0) + 1
        # R14: `enum E;` (MSVC: a forward-declared enum is int-sized) -> `enum E : int;`
        if 'enum' in lines[k]:
            me = re.match(r'^(\s*enum\s+(\w+))\s*;', lines[k])
            if me and not re.search(r'\benum\s+%s\s*\{' % me.group(2), text):  # never defined in this unit
                lines[k] = me.group(1) + ' : int;' + lines[k][me.end():]
        # R16: `struct std { static T f(...); };` (a decompiler stand-in): in Microsoft mode Clang predeclares
        # namespace std, so make it the namespace with the same functions
        mstd = re.match(r'^struct\s+std\s*\{(.*)\}\s*;\s*$', lines[k])
        if mstd and 'static' in mstd.group(1):
            lines[k] = 'namespace std {' + re.sub(r'\bstatic\s+', '', mstd.group(1)) + '}'
            stats['struct_std'] = stats.get('struct_std', 0) + 1
        elif re.match(r'^struct\s+std\s*$', lines[k]) and k + 2 < len(lines) and lines[k + 1].strip() == '{':
            body = []
            for j in range(k + 2, min(k + 12, len(lines))):
                if lines[j].strip() == '};':
                    if all(b.strip().startswith('static') for b in body if b.strip()):
                        lines[k] = 'namespace std'
                        for t in range(k + 2, j):
                            lines[t] = re.sub(r'\bstatic\s+', '', lines[t])
                        lines[j] = '}'
                        stats['struct_std'] = stats.get('struct_std', 0) + 1
                    break
                body.append(lines[j])
        # R15: structured exception handling (__try/__except/__finally): no SEH on the 3DS; the guarded block
        # runs, handlers are dropped, __finally blocks run after it
        if '__try' in lines[k] or '__except' in lines[k] or '__finally' in lines[k] or '__leave' in lines[k]:
            ln_ = re.sub(r'\b__try\b', '', lines[k])
            ln_ = re.sub(r'\b__except\s*\((?:[^()]|\([^()]*\))*\)', 'if (0)', ln_)
            ln_ = re.sub(r'\b__finally\b', '', ln_)
            ln_ = re.sub(r'\b__leave\s*;', ';', ln_)
            lines[k] = ln_
        # R7: __declspec(thread) on a placeholder whose address is not in the exe's .tls section: a wrong guess
        # in that unit (other units declare the same address as a plain global); the plain declaration wins
        mt = TLS_DECL.search(lines[k])
        if mt and int(mt.group(1), 16) >= 0x00400000 and not TLS_RANGE[0] <= int(mt.group(1), 16) < TLS_RANGE[1] \
                and not (tls_rx and tls_rx.match(lines[k].replace(mt.group(0), ''))):  # small values are .tls offsets
            lines[k] = lines[k][:mt.start()] + ' ' * (mt.end() - mt.start()) + lines[k][mt.end():]
            stats['tls_not_tls'] = stats.get('tls_not_tls', 0) + 1
        # R10: a thread-local the unit defines at an address of the exe's .tls: the exe's TLS image (dataextract)
        # is the one definition, so every unit sees the same thread block, as in the game
        md = TLS_DEF.match(lines[k])
        if md and tls_names and md.group(2) in tls_names and in_ns is not None and not re.search(r'\bstatic\b', lines[k]):
            ln_ = lines[k]
            if md.group(3):  # the initial value is in the exe's TLS image
                ln_ = ln_[:md.start(3)] + ln_[md.end(3):]
            lines[k] = md.group(1) + 'extern ' + ln_[len(md.group(1)):]
            stats['tls_def_extern'] = stats.get('tls_def_extern', 0) + 1
        # R8: and the reverse: a plain extern declaration of an address inside .tls is thread-local
        mp = PLAIN_TLS_DECL.match(lines[k])
        mn = tls_rx.match(lines[k]) if tls_rx else None
        if (mp and TLS_RANGE[0] <= int(mp.group(2), 16) < TLS_RANGE[1]) or (mn and 'thread' not in lines[k]):
            g = (mp or mn).group(1)
            lines[k] = g + '__declspec(thread) ' + lines[k][len(g):]
            stats['tls_missing'] = stats.get('tls_missing', 0) + 1
        orig_line = lines[k]
        for dn in CLASS_DEF.findall(orig_line):
            defs_seen.setdefault(dn, set()).add(tuple(ns_names))
        m_ns = NS_OPEN.match(orig_line)
        d, in_c = _braces(orig_line, in_c)
        if m_ns:
            stack.append(depth)
            ns_names.append(m_ns.group(1))
        depth += d
        while stack and depth <= stack[-1]:
            stack.pop()
            ns_names.pop()
    _raw_addresses(lines, stats)
    _vtable_strings(lines, stats, src)
    _plain_enum_forwards(lines, stats)
    return '\n'.join(lines), stats, needs
