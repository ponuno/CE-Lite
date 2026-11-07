"""Fork patch helper: replace one exact snippet in a unit with
#ifdef _MSC_VER <original> #else <clang version> #endif  (MSVC builds stay byte-identical)."""
import sys
DECOMP = '/home/claude/ext/fnv_decomp/'


def patch(path, old, new, count=1):
    p = DECOMP + path
    s = open(p, encoding='latin1').read()
    n = s.count(old)
    if ('#else\n' + new) in s:
        print('already patched', path)
        return
    if n != count:
        raise SystemExit('%s: expected %d occurrence(s), found %d:\n%s' % (path, count, n, old[:200]))
    if old.endswith('\n'):
        rep = '#if defined(_MSC_VER) && !defined(__clang__)\n' + old + '#else\n' + new + ('' if new.endswith('\n') else '\n') + '#endif\n'
    else:
        rep = '\n#if defined(_MSC_VER) && !defined(__clang__)\n' + old + '\n#else\n' + new + '\n#endif\n'
    s = s.replace(old, rep)
    open(p, 'w', encoding='latin1').write(s)
    print('patched', path)


def insert_after(path, anchor, new, count=1):
    """Add lines after the first line of anchor (exact, unique), for non-MSVC builds only."""
    p = DECOMP + path
    s = open(p, encoding='latin1').read()
    n = s.count(anchor)
    if new.rstrip('\n') + '\n#endif\n' in s:
        print('already patched', path)
        return
    if n != count:
        raise SystemExit('%s: expected %d occurrence(s) of the anchor, found %d:\n%s' % (path, count, n, anchor[:200]))
    j = s.index('\n', s.index(anchor)) + 1
    s = s[:j] + '#if !defined(_MSC_VER) || defined(__clang__)\n' + new.rstrip('\n') + '\n#endif\n' + s[j:]
    open(p, 'w', encoding='latin1').write(s)
    print('patched', path)
