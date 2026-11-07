"""Error-driven rewrites: Clang reports an MSVC extension at line:column, and only that spot is rewritten.

Used by decompcc after a failed compile; the unit is recompiled with the fixes (a few rounds at most).
Every fix keeps the line count and turns the extension into standard C++ with the same meaning:

  reinterpret_cast<T&>(rvalue)  -> __fnv_rcast<T&>(rvalue)     MSVC binds the cast to the temporary
  (T&)rvalue                    -> __fnv_rcast<T&>(rvalue)
  f(Temp(...)) to a T& param    -> f(__fnv_lv(Temp(...)))      MSVC binds a temporary to a non-const T&
  return void_call();  in a non-void function (only for our variadic Win32 declarations) -> return (call, 0);

__fnv_rcast/__fnv_lv (in _msvc.h) return references to the temporary, which lives to the end of the full
expression, as in MSVC.
"""
import re

ERR = re.compile(r'^(?P<file>[^:]+):(?P<line>\d+):(?P<col>\d+): error: (?P<msg>.*)$')


def _expr_end(s, i):
    """End index of the expression starting at s[i] (stops at a top-level ',' ';' or unmatched ')')."""
    depth = 0
    j = i
    while j < len(s):
        c = s[j]
        if c in '([{':
            depth += 1
        elif c in ')]}':
            if depth == 0:
                return j
            depth -= 1
        elif c in ',;' and depth == 0:
            return j
        elif c == '"' or c == "'":
            q = c
            j += 1
            while j < len(s) and s[j] != q:
                j += 2 if s[j] == '\\' else 1
        j += 1
    return j


def _match(s, k):
    """Index of the bracket closing s[k]."""
    depth = 0
    j = k
    while j < len(s):
        c = s[j]
        if c in '([{':
            depth += 1
        elif c in ')]}':
            depth -= 1
            if depth == 0:
                return j
        elif c in '"\'':
            q = c
            j += 1
            while j < len(s) and s[j] != q:
                j += 2 if s[j] == '\\' else 1
        j += 1
    return -1  # not closed on this line


def _postfix_end(s, i):
    """End of a postfix expression (name, ::name, calls, [], ., ->) starting at s[i], skipping spaces."""
    j = i
    while j < len(s) and s[j] in ' \t\n':
        j += 1
    m = re.compile(r'[A-Za-z_~][\w:]*|\(').match(s, j)
    if not m:
        return None
    if m.group(0) == '(':
        j = _match(s, j)
        if j < 0:
            return None
        j += 1
    else:
        j = m.end()
    while j < len(s):
        k = j
        while k < len(s) and s[k] in ' \t\n':
            k += 1
        if k < len(s) and s[k] in '([':
            j = _match(s, k)
            if j < 0:
                return None
            j += 1
        elif s.startswith('->', k) or (k < len(s) and s[k] == '.'):
            m = re.compile(r'(->|\.)\s*(?:operator\s*(?:\(\)|\[\]|[^\w\s(]+)|[A-Za-z_~][\w]*)').match(s, k)
            if not m:
                break
            j = m.end()
        else:
            break
    return j


def apply(text, stderr, src):
    """Returns (new_text, number of fixes)."""
    lines = text.split('\n')
    fixes = 0
    done = set()
    errs = []
    done_notes = set()
    note_msg = {}
    notes = {}  # (line, col) of an error -> location of its first note ("previous declaration is here")
    last = None
    for e in stderr.splitlines():
        m = ERR.match(e)
        if m and m.group('file').endswith(src):
            last = (int(m.group('line')) - 1, int(m.group('col')) - 1)
            errs.append(last + (m.group('msg'),))
        elif last and ': note: ' in e and last not in notes:
            notes[last] = e.split(': note: ')[0]
            note_msg[last] = e.split(': note: ', 1)[1]
        elif ' error: ' in e:
            last = None
    for ln, col, msg in sorted(set(errs), key=lambda x: (x[0], -x[1])):  # right to left within a line
        if ln < 0 or ln >= len(lines) or (ln, col) in done:
            continue
        s = lines[ln]
        new = None
        if msg.startswith('reinterpret_cast from rvalue to reference type'):
            if s.startswith('reinterpret_cast<', col):
                new = s[:col] + '__fnv_rcast<' + s[col + len('reinterpret_cast<'):]
        elif msg.startswith('C-style cast from rvalue to reference type'):
            mm = re.compile(r'\(\s*([^()]+?&)\s*\)').match(s, col)
            if mm:
                # the operand may continue on the next lines: work on a few joined lines (newlines kept)
                span = min(len(lines), ln + 10)
                big = '\n'.join(lines[ln:span])
                end = _postfix_end(big, mm.end())
                if end:
                    big = big[:col] + '__fnv_rcast<%s>(' % mm.group(1) + big[mm.end():end] + ')' + big[end:]
                    parts = big.split('\n')
                    if len(parts) == span - ln:
                        lines[ln + 1:span] = parts[1:]
                        new = parts[0]
        elif msg.startswith('non-const lvalue reference to type') and 'cannot bind to a temporary' in msg:
            end = _expr_end(s, col)
            if end > col:
                new = s[:col] + '__fnv_lv(' + s[col:end] + ')' + s[end:]
        elif msg.startswith("template specialization requires 'template<>'"):
            ind = len(s) - len(s.lstrip())
            new = s[:ind] + 'template <> ' + s[ind:]  # MSVC defines members of an implicit specialization without it
        elif re.match(r"cannot initialize a parameter of type '([^']+)' with an [lr]value of type '(void \*|const char ?\[\d+\])'", msg):
            # MSVC converts void* and string literals to the parameter's pointer type
            t = re.match(r"cannot initialize a parameter of type '([^']+)'", msg).group(1)
            new = s[:col] + '(%s)' % t + s[col:]
        elif '__if_' in s and (msg.startswith('use of undeclared identifier') or 'named in nested name specifier' in msg
                               or msg.startswith('no member named')):
            # __if_exists(T::T): MSVC asks whether T is a complete class; Clang can test that only when T is
            # declared and complete. Undeclared or incomplete means "does not exist".
            nw = re.sub(r'(__if_(?:not_)?exists\s*\(\s*)(?:::)?\w+\s*::\s*~?\w+\s*\)', r'\1__fnv_never_declared)', s)
            if nw != s:
                new = nw
        elif re.match(r"cannot initialize return object of type '([^']+)' with an [lr]value of type '(const char \*|void \*|const void \*)'", msg):
            t = re.match(r"cannot initialize return object of type '([^']+)'", msg).group(1)
            end = _expr_end(s, col)
            new = s[:col] + '(%s)(' % t + s[col:end] + ')' + s[end:]  # MSVC converts these implicitly
        elif msg.startswith('exception specifications are not allowed in typedefs'):
            nw = re.sub(r'\)\s*throw\s*\(\s*\)', ')', s[:col + 40], count=1) + s[col + 40:] if 'throw' in s else s
            if nw != s:
                new = nw
        elif msg.startswith("no matching function for call to 'operator new'") and s.startswith('new', col):
            new = s[:col] + '::' + s[col:]  # a class operator new hides the global placement new (MSVC falls back)
        elif msg.startswith('default initialization of an object of const type'):
            # `const T x;` for a game object: its contents are in the exe's data, so declare instead of define
            t = s.strip()
            if re.match(r'^(?:static\s+)?const\s+[\w:<>,\s\*]+?\b\w+::\w+\s*;', t):
                new = ''  # static member definition: the in-class declaration stays
            elif re.match(r'^(?:static\s+)?const\s', t) and t.endswith(';') and 'static' not in t:
                ind = len(s) - len(s.lstrip())
                new = s[:ind] + 'extern ' + s[ind:]
        elif re.match(r"no viable conversion from '[^']+' to 'const [^']+'", msg):
            # static_cast<const B&>(a) between unrelated types: MSVC reinterprets
            i = s.rfind('static_cast<', 0, col + 13)
            if i >= 0 and '&>' in s[i:col + 40]:
                new = s[:i] + '__fnv_rcast<' + s[i + len('static_cast<'):]
        elif msg.startswith('ordered comparison between pointer and zero'):
            mm = re.compile(r'\s*(>=|<=|>|<)\s*0\b').search(s, col)
            if mm:  # MSVC compares the address (unsigned): p > 0 is p != 0, p <= 0 is p == 0
                op = {'>': '!=', '<=': '==', '>=': '!= 0 ||', '<': '== 0 &&'}[mm.group(1)]
                if mm.group(1) in ('>', '<='):
                    new = s[:mm.start(1)] + op + s[mm.end(1):]
        elif msg.startswith("cannot take the address of an rvalue of type 'void'"):
            # &((T*)p)->T::T(): the decompiler's way of calling the function at T::T's address, which returns
            # this; MSVC treats the explicit constructor call as an lvalue of type T
            mm = re.compile(r'&\s*\(\s*\((\w+)\s*\*\)\s*((?:[^()]|\((?:[^()]|\([^()]*\))*\))*?)\)\s*->\s*\1::\1\s*\(\s*\)').search(s)
            if mm:
                new = s[:mm.start()] + '__fnv_ctorcall((%s*)(%s))' % (mm.group(1), mm.group(2)) + s[mm.end():]
        elif msg.startswith('forward declaration of class cannot have a nested name specifier'):
            nw = re.sub(r'\b(?:class|struct)\s+::\s*\w+\s*;', '', s)  # `class ::X;` names an existing class: drop it
            if nw != s:
                new = nw
        elif re.match(r"assigning to '[^']*\*' from incompatible type 'const char ?\[\d+\]'", msg):
            t = re.match(r"assigning to '([^']*\*)'", msg).group(1)
            new = s[:col] + '(%s)' % t + s[col:]
        elif msg.startswith('definition of variable with array type needs an explicit size or an initializer'):
            ind = len(s) - len(s.lstrip())
            if not s.lstrip().startswith('extern'):
                new = s[:ind] + 'extern ' + s[ind:]  # MSVC takes `T x[];` as a declaration
        elif ('has a different language linkage' in msg or 'C language linkage conflicts' in msg
              or 'conflicts with declaration with C language linkage' in msg):
            # a function-pointer variable declared extern "C": variables keep their symbol in C++ linkage
            if s.lstrip().startswith('extern "C"') and re.search(r'\(\s*(?:__\w+\s*)?\*', s):
                new = s.replace('extern "C"', 'extern    ', 1)
        elif re.match(r"member reference base type '(const )?(volatile )?(float|int|unsigned int|short|unsigned short|signed char|unsigned char|__int64|unsigned __int64|long long|unsigned long long) ?\[\d+\]' is not a structure or union", msg):
            # the unit's own __m128 had struct lanes (m128_f32.x); ours (MSVC's) has arrays
            mm = re.compile(r'\.\s*([xyzw])\b').match(s, col)
            if mm:
                new = s[:col] + '[%d]' % 'xyzw'.index(mm.group(1)) + s[mm.end():]
            else:
                mm = re.compile(r'\.\s*(lo|hi)\b').match(s, col)
                if mm:
                    new = s[:col] + '[%d]' % ('lo', 'hi').index(mm.group(1)) + s[mm.end():]
        elif msg.startswith('qualified reference to') and 'is a constructor name rather than a type' in msg:
            # X::X(); inside a member function: MSVC runs the constructor on this
            mm = re.compile(r'(?:::)?(\w+)::(\w+)\s*\(\s*\)\s*;').search(s, max(col - 40, 0))
            if mm and mm.group(1) == mm.group(2) and mm.start() <= col <= mm.end():
                new = s[:mm.start()] + '__fnv_ctorcall(this);' + s[mm.end():]
        elif msg.startswith('conflicting types for') and s.lstrip().startswith('extern "C"') and (ln, col) in notes \
                and '/decompcc/include/' not in notes[(ln, col)]:
            # the unit declares the same C function twice with different (equivalent on x86) types: drop the
            # later pure declaration, line by line up to its ';'
            j = ln
            while j < len(lines) and ';' not in lines[j] and '{' not in lines[j] and j - ln < 6:
                j += 1
            if j < len(lines) and '{' not in ''.join(lines[ln:j + 1]) and lines[j].rstrip().endswith(';'):
                for k in range(ln + 1, j + 1):
                    lines[k] = ''
                new = ''
        elif msg.startswith('functions that differ only in their return type') and (ln, col) in notes \
                and '/decompcc/include/' not in notes[(ln, col)]:
            # an extern "C" placeholder declared with another signature earlier in the unit: that declaration
            # gets C++ linkage (stitch maps it back by name), the definition keeps the C name
            mn = re.match(r'^(.*?):(\d+):\d+', notes[(ln, col)])
            if mn and mn.group(1).endswith(src):
                k = int(mn.group(2)) - 1
                pl = lines[k]
                if pl.lstrip().startswith('extern "C"') and pl.rstrip().endswith(';') and '{' not in pl and k not in done_notes:
                    lines[k] = pl.replace('extern "C"', 'extern    ', 1)
                    done_notes.add(k)
                    fixes += 1
                    done.add((ln, col))
                    continue
        elif msg.startswith('no matching function for call to') and re.match(
                r"candidate function not viable: no known conversion from '(const char ?\[\d+\]|void \*|const void \*)' to '([^']+\*)' for (\d+)\w\w argument",
                note_msg.get((ln, col), '')):
            # MSVC converts string literals and void* to any pointer parameter (old placeholder signatures)
            mm = re.match(r"candidate function not viable: no known conversion from '[^']+' to '([^']+)' for (\d+)", note_msg[(ln, col)])
            t, argn = mm.group(1), int(mm.group(2))
            k = s.find('(', col)
            if k > 0 and re.match(r'^[\w:]+\s*$', s[col:k]):
                a = k + 1
                for _ in range(argn - 1):
                    e2 = _expr_end(s, a)
                    if e2 >= len(s) or s[e2] != ',':
                        a = -1
                        break
                    a = e2 + 1
                if a > 0:
                    while a < len(s) and s[a] == ' ':
                        a += 1
                    new = s[:a] + '(%s)' % t + s[a:]
        elif 'is an incomplete type' in msg or "calling '" in msg and 'incomplete return type' in msg:
            pass
        elif 'is used but not defined in this translation unit' in msg and 'does not have linkage' in msg:
            # extern struct { ... } name;  -> give the unnamed struct a name, so the variable has linkage
            for j in range(ln, max(ln - 60, -1), -1):
                mm = re.search(r'\b(struct|union|class)(\s*)(\{|$)', lines[j])
                if mm and 'extern' in ' '.join(lines[max(j - 1, 0):j + 1]):
                    lines[j] = lines[j][:mm.end(1)] + ' __fnv_anon_%d' % j + lines[j][mm.end(1):]
                    fixes += 1
                    break
            done.add((ln, col))
            continue
        if new is None and (msg.startswith('functions that differ only in their return type') or msg.startswith('conflicting types for')
                            or 'has a different language linkage' in msg) and notes.get((ln, col), '').find('/decompcc/include/') >= 0:
            t = s.strip()
            if t.endswith(';') and '{' not in t and '(' in t:
                new = ''  # our CRT/Win32 header has it; the unit's own (MSVC-variant) declaration goes
        if new is not None and len(new.split('\n')) == 1:
            lines[ln] = new
            done.add((ln, col))
            fixes += 1
    return '\n'.join(lines), fixes


NS_OPEN = re.compile(r'^\s*namespace\s+(\w+)\s*\{')


def _namespaces_at(lines, ln):
    """Names of the namespaces open at the start of line ln, outermost first, and where each opened."""
    import srcfilter
    stack = []
    depth = 0
    in_c = False
    for k in range(ln):
        m = NS_OPEN.match(lines[k])
        d, in_c = srcfilter._braces(lines[k], in_c)
        if m:
            stack.append((depth, m.group(1), k))
        depth += d
        while stack and depth <= stack[-1][0]:
            stack.pop()
    # only namespaces directly nested in each other at the top: the specialization must be at their level
    if stack and depth == len(stack) and all(stack[i][0] == i for i in range(len(stack))):
        return [(n, k) for _, n, k in stack]
    return None


def _block_end(lines, ln):
    import srcfilter
    depth = 0
    opened = False
    in_c = False
    for k in range(ln, min(len(lines), ln + 400)):
        d, in_c = srcfilter._braces(lines[k], in_c)
        depth += d
        opened = opened or '{' in lines[k]
        if opened and depth <= 0 and ';' in lines[k][lines[k].rfind('}'):]:
            return k
        if not opened and lines[k].rstrip().endswith(';'):
            return k
    return None


def move_specializations(text, stderr, src):
    """'class template specialization of X must occur at global scope': close the namespaces before it, reopen
    them after it, and qualify the names the namespace declared (MSVC specializes the global template with
    the namespace's types)."""
    lines = text.split('\n')
    fixes = 0
    seen = set()
    todo = []
    for e in stderr.splitlines():
        m = ERR.match(e)
        if m and m.group('file').endswith(src) and 'must occur at global scope' in m.group('msg'):
            todo.append(int(m.group('line')) - 1)
    for ln in sorted(set(todo), reverse=True):
        if not re.match(r'^\s*template\s*<\s*>', lines[ln]):
            continue
        ns = _namespaces_at(lines, ln)
        end = _block_end(lines, ln)
        if not ns or end is None:
            continue
        # names declared in the innermost namespace before the specialization
        start = ns[-1][1]
        body = '\n'.join(lines[start:ln])
        names = set(re.findall(r'\b(?:class|struct|union|enum)\s+(\w+)\s*[;{:]', body))
        names |= set(re.findall(r'\btypedef\b[^;{}]*?\b(\w+)\s*;', body))
        qual = '::'.join(n for n, _ in ns)
        key = re.sub(r'\s+', '', lines[ln])
        for k in range(ln, end + 1):
            if names:
                lines[k] = re.sub(r'(?<![\w:.>])\b(%s)\b' % '|'.join(map(re.escape, sorted(names))), qual + r'::\1', lines[k])
        dup = (key, '\n'.join(lines[ln:end + 1])) in seen
        seen.add((key, '\n'.join(lines[ln:end + 1])))
        lines[ln] = '}' * len(ns) + ' ' + lines[ln]
        lines[end] = lines[end] + ' ' + ' '.join('namespace %s {' % n for n, _ in ns)
        fixes += 1
    return '\n'.join(lines), fixes


def drop_redefinitions(text, stderr, src):
    """'redefinition of X' for a class specialization we moved out of a namespace: the same specialization
    written again in another namespace; the first one stays."""
    lines = text.split('\n')
    fixes = 0
    for e in stderr.splitlines():
        m = ERR.match(e)
        if not (m and m.group('file').endswith(src) and m.group('msg').startswith("redefinition of '")):
            continue
        ln = int(m.group('line')) - 1
        s = lines[ln]
        mm = re.match(r'^(\}+ )(template\s*<\s*>.*)$', s)
        if not mm:
            continue
        end = _block_end(lines, ln)
        if end is None:
            continue
        tail = re.search(r'((?:namespace \w+ \{ ?)+)$', lines[end])
        for k in range(ln + 1, end):
            lines[k] = ''
        lines[ln] = mm.group(1).rstrip()
        lines[end] = tail.group(1) if tail else ''
        fixes += 1
    return '\n'.join(lines), fixes


def spec_pairs(stderr, want):
    """(file, spec_line0, use_line0) for 'explicit specialization after instantiation' errors; want(file) filters."""
    pairs, cur = [], None
    for e in stderr.splitlines():
        m = ERR.match(e)
        if m and 'explicit specialization of' in m.group('msg') and 'after instantiation' in m.group('msg'):
            cur = (m.group('file'), int(m.group('line')) - 1) if want(m.group('file')) else None
            continue
        mn = re.match(r'^([^:]+):(\d+):(\d+): note: implicit instantiation first required here', e)
        if cur is not None and mn and mn.group(1) == cur[0]:
            pairs.append((cur[0], cur[1], int(mn.group(2)) - 1))
            cur = None
        elif ' error: ' in e:
            cur = None
    return pairs


def spec_inserts(lines, spec_use):
    """[(line0, declaration)] that declare each specialization at global scope before its first use."""
    import srcfilter
    out, done = [], set()
    for spec, use in spec_use:
        if spec in done or use >= spec:
            continue
        sig = []
        for k in range(spec, min(spec + 8, len(lines))):
            sig.append(lines[k].split('{')[0].strip())
            if '{' in lines[k] or ';' in lines[k]:
                break
        sig = ' '.join(x for x in sig if x and not x.startswith('//')).rstrip(';').strip()
        if not sig.startswith('template'):
            sig = 'template <> ' + sig
        depth, in_c, starts = 0, False, []
        for k in range(0, use + 1):
            starts.append(depth)
            d, in_c = srcfilter._braces(lines[k], in_c)
            depth += d
        at = None
        for k in range(use, -1, -1):
            if starts[k] == 0 and (k == 0 or lines[k - 1].rstrip().endswith((';', '}')) or not lines[k - 1].strip()
                                   or lines[k - 1].lstrip().startswith('//')):
                at = k
                break
        if at is None:
            continue
        # skip back over a leading 'template <>' / comment block so the declaration lands before the whole definition
        while at > 0 and starts[at - 1] == 0 and (lines[at - 1].strip().startswith('template') or lines[at - 1].lstrip().startswith('//')):
            at -= 1
        # typedefs declared between the insertion point and the specialization are not visible yet: expand them
        for k in range(spec - 1, at - 1, -1):
            mt = re.match(r'^\s*typedef\s+(.+?)\s+(\w+)\s*;\s*$', lines[k])
            if mt and re.search(r'\b%s\b' % mt.group(2), sig):
                sig = re.sub(r'\b%s\b' % mt.group(2), mt.group(1).replace('\\', '\\\\'), sig)
        out.append((at, sig + ';'))
        done.add(spec)
    return out


def declare_specializations(text, stderr, src):
    """'explicit specialization of X after instantiation' (MSVC accepts it): declare the specialization at global
    scope before the first use that instantiated it, on the same line (line numbers stay)."""
    lines = text.split('\n')
    ins = spec_inserts(lines, [(s, u) for f, s, u in spec_pairs(stderr, lambda f: f.endswith(src))])
    for at, decl in ins:
        lines[at] = decl + ' ' + lines[at]
    return '\n'.join(lines), len(ins)


_FNCAST_C = re.compile(r'(\(\s*\((?:[^()]|\((?:[^()]|\([^()]*\))*\))+\)\s*)&\s*((?:::)?[A-Za-z_][\w:]*)(\s*\)\s*\()')
_FNCAST_R = re.compile(r'(reinterpret_cast\s*<[^<>;]+>\s*\(\s*)&\s*((?:::)?[A-Za-z_][\w:]*)(\s*\)\s*\()')


def opaque_fncasts(text):
    """((fn type)&f)(args) / reinterpret_cast<fn type>(&f)(args) -> through __fnv_opaque(&f), so Clang emits an
    indirect call with the cast's type instead of an invalid direct call with f's own type."""
    n = 0
    def rep(m):
        nonlocal n
        n += 1
        return m.group(1) + '__fnv_opaque(&' + m.group(2) + ')' + m.group(3)
    lines = text.split('\n')
    for i, l in enumerate(lines):
        if '&' in l and ')(' in l.replace(' ', ''):
            lines[i] = _FNCAST_R.sub(rep, _FNCAST_C.sub(rep, l))
    return '\n'.join(lines), n


_USUAL_DELETE = ' static void operator delete(void* __fnv_p) { ::operator delete(__fnv_p); }'


def _class_body(lines, ln):
    """Line range of the class body that starts at line ln (the 'class X' line)."""
    import srcfilter
    depth, in_c, opened = 0, False, False
    for k in range(ln, min(ln + 4000, len(lines))):
        d, in_c = srcfilter._braces(lines[k], in_c)
        if '{' in lines[k]:
            opened = True
        depth += d
        if opened and depth <= 0:
            return range(ln, k + 1)
    return range(0)


def usual_delete(text, stderr, src):
    """MSVC accepts a class with only a placement operator delete and a virtual destructor (Clang deletes the
    destructor: the class's delete hides the global usual one). Give that class a usual delete forwarding to ::."""
    lines = text.split('\n')
    fixes, done = 0, set()
    for e in stderr.splitlines():
        m = ERR.match(e)
        if not (m and m.group('file').endswith(src) and re.match(r"deleted function '~\w+' cannot override", m.group('msg'))):
            continue
        ln = int(m.group('line')) - 1
        todo, seen = [ln], set()
        while todo:
            c = todo.pop()
            if c in seen:
                continue
            seen.add(c)
            body = _class_body(lines, c)
            dels = [k for k in body if re.search(r'\boperator\s+delete\s*\(', lines[k])]
            if dels:
                usual = [k for k in dels if re.search(r'operator\s+delete\s*\(\s*void\s*\*\s*\w*\s*\)', lines[k])]
                if not usual and dels[0] not in done:
                    lines[dels[0]] += _USUAL_DELETE
                    done.add(dels[0])
                    fixes += 1
                continue
            head = ' '.join(lines[c:c + 3]).split('{')[0]
            mb = re.search(r':\s*(.*)$', re.sub(r'::', '##', head))
            if not mb:
                continue
            for b in mb.group(1).split(','):
                b = re.sub(r'\b(public|protected|private|virtual)\b', '', b).replace('##', '::').strip().split('::')[-1]
                b = re.sub(r'<.*', '', b).strip()
                # the base's definition, or a typedef to it
                for k in range(c - 1, -1, -1):
                    mt = re.match(r'^\s*typedef\s+(\w+)\s+%s\s*;' % re.escape(b), lines[k])
                    if mt:
                        b = mt.group(1)
                        continue
                    if re.match(r'^\s*(class|struct)\s+(__declspec\([^)]*\)\s*)?%s\b[^;]*$' % re.escape(b), lines[k]):
                        todo.append(k)
                        break
    return '\n'.join(lines), fixes


def drop_header_structs(text, stderr, src):
    """The unit defines a Win32/CRT struct that our headers already define (same layout): drop the unit's copy."""
    lines = text.split('\n')
    fixes, last = 0, None
    for e in stderr.splitlines():
        m = ERR.match(e)
        if m:
            last = None
            if m.group('file').endswith(src) and (m.group('msg').startswith("redefinition of '")
                                                  or re.match(r"definition of type '\w+' conflicts with typedef", m.group('msg'))):
                last = int(m.group('line')) - 1
            continue
        if last is not None and ': note: ' in e and '/decompcc/include/' in e.split(': note: ')[0]:
            ln = last
            last = None
            if not re.match(r'^\s*(typedef\s+)?(struct|union)\b', lines[ln]):
                continue
            body = _class_body(lines, ln)
            if not len(body) or not lines[body[-1]].rstrip().endswith(';'):
                continue
            tail = lines[body[-1]].rstrip()
            if not re.match(r'^\s*\}\s*;$', tail):  # } name; / } T, *PT;: keep a typedef only when it is plain
                continue
            for k in body:
                lines[k] = ''
            fixes += 1
    return '\n'.join(lines), fixes


def forward_declare_ambiguous(text, stderr, src):
    """'call to F is ambiguous' between a function template found at definition time and one declared later in
    the same namespace (found by ADL at instantiation). MSVC looks up only at instantiation, where the later,
    inner one hides the outer. Declaring the later one before the use gives Clang the same single choice."""
    import srcfilter
    lines = text.split('\n')
    fixes, cur, cands, todo = 0, None, [], []
    for e in stderr.splitlines() + ['x: error: end']:
        m = ERR.match(e)
        if m or ' error: ' in e:
            if cur is not None and cands:
                todo.append((cur, cands))
            cur, cands = None, []
            if m and m.group('file').endswith(src) and (re.match(r"call to '\w+' is ambiguous", m.group('msg')) or
                    re.match(r"call to function '\w+' that is neither visible in the template definition", m.group('msg'))):
                cur = int(m.group('line')) - 1
            continue
        mn = re.match(r"^([^:]+):(\d+):\d+: note: (candidate function|'\w+' should be declared prior to the call site)", e)
        if cur is not None and mn and mn.group(1).endswith(src):
            cands.append(int(mn.group(2)) - 1)
    depth_at, depth, in_c = [], 0, False
    for l in lines:
        depth_at.append(depth)
        d, in_c = srcfilter._braces(l, in_c)
        depth += d
    done = set()
    for use, cands in todo:
        later = [c for c in cands if c > use]
        if len(later) != 1 or later[0] in done:
            continue
        c = later[0]
        sig = []
        for k in range(c, min(c + 6, len(lines))):
            sig.append(lines[k].split('{')[0].strip())
            if '{' in lines[k]:
                break
        sig = ' '.join(sig).strip()
        # template header on the previous line
        if not sig.startswith('template') and lines[c - 1].strip().startswith('template'):
            sig = lines[c - 1].strip() + ' ' + sig
        if not sig.startswith('template') or ';' in sig:
            continue
        want = depth_at[c] if not lines[c].strip().startswith('template') else depth_at[c]
        at = None
        for k in range(use, -1, -1):
            if depth_at[k] < want:
                break
            if depth_at[k] == want and (k == 0 or depth_at[k - 1] < want or lines[k - 1].rstrip().endswith((';', '}'))
                                        or not lines[k - 1].strip() or lines[k - 1].lstrip().startswith('//')):
                at = k
                break
        if at is None:
            continue
        while at > 0 and depth_at[at - 1] == want and lines[at - 1].strip().startswith('template'):
            at -= 1
        lines[at] = sig + '; ' + lines[at]
        done.add(c)
        fixes += 1
    return '\n'.join(lines), fixes


def name_result_structs(text, stderr, src):
    """struct { ... }* F(); (MSVC allows a type defined in a result type): name the struct and declare F after it."""
    lines = text.split('\n')
    fixes, done = 0, set()
    for e in stderr.splitlines():
        m = ERR.match(e)
        if not (m and m.group('file').endswith(src) and 'cannot be defined in the result type of a function' in m.group('msg')):
            continue
        ln = int(m.group('line')) - 1
        if ln in done or not re.match(r'^\s*(struct|union|class)\s*(\{.*)?$', lines[ln]):
            continue
        body = _class_body(lines, ln)
        if not len(body):
            continue
        last = body[-1]
        mt = re.match(r'^(\s*)\}(.*)$', lines[last])
        if not mt or not mt.group(2).strip():
            continue
        name = '__fnv_rt_%d' % ln
        mk = re.match(r'^(\s*(?:struct|union|class))(.*)$', lines[ln])
        lines[ln] = mk.group(1) + ' ' + name + mk.group(2)
        lines[last] = mt.group(1) + '}; ' + name + mt.group(2)
        done.add(ln)
        fixes += 1
    return '\n'.join(lines), fixes
