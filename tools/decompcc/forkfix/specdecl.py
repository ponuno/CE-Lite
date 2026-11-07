"""Fork patch for headers: 'explicit specialization after instantiation' in a header (.h/.inl) cannot be fixed in the
unit's temporary copy, so the declaration is added to the fork header, under !MSVC."""
import sys, os, subprocess
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import errfix
DECOMP = '/home/claude/ext/fnv_decomp/'
for unit in sys.argv[1:]:
    r = subprocess.run([sys.executable, os.path.dirname(os.path.dirname(os.path.abspath(__file__))) + '/decompcc.py', '--syntax', unit],
                       cwd=DECOMP, env=dict(os.environ, DECOMPCC_VERBOSE='1'), capture_output=True, text=True)
    pairs = errfix.spec_pairs(r.stdout + r.stderr, lambda f: not f.endswith(unit) and f.startswith(DECOMP))
    byfile = {}
    for f, s, u in pairs:
        byfile.setdefault(f, []).append((s, u))
    for f, su in byfile.items():
        lines = open(f, encoding='latin1').read().split('\n')
        ins = errfix.spec_inserts(lines, su)
        for at, decl in sorted(ins, reverse=True):
            lines[at:at] = ['#if !defined(_MSC_VER) || defined(__clang__)', decl, '#endif']
        open(f, 'w', encoding='latin1').write('\n'.join(lines))
        print(f, len(ins), 'declarations')
