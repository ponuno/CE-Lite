#!/usr/bin/env python3
"""gen_named_traps.py: a weak function for every undefined symbol that is still missing at link time.

Calling one stops the game with the symbol's name in the log ("missing: DirectInput8Create")
instead of an anonymous undefined instruction. Real implementations override them (they are weak).

  python3 gen_named_traps.py --nm arm-none-eabi-nm --out named_traps.s  @objs.txt fnv_data.o libfnvplat.a
(@file = one path per line, for command lines that would be too long)
Pass the libraries too (libctru.a, libc.a, libm.a, libgcc.a): a weak trap would otherwise stop the
linker from taking the real function out of the archive. Data (__fnv_D_*) and TLS are left alone.
"""
import re, argparse, subprocess, sys, os

RUNTIME_PREFIXES = ('__aeabi_', '__gnu_', '_Unwind_', '__cxa_', '__libc_', '__ctru_', '__tls_', '__tdata',
                    # array bounds the C runtime iterates over: the default linker script PROVIDEs them, and a weak
                    # trap would hide that definition (then __libc_start_main walks the trap thunks as an array and
                    # calls the instruction word 0xe51fc000). Let the linker script define them.
                    '__init_array', '__preinit_array', '__fini_array', '__real_')
RUNTIME = set('''acos asin atan atan2 ceil ceilf cos cosf exp expf fabs floor floorf fmod fmodf log logf pow powf
rint rintf sin sinf sqrt sqrtf strtod tan tanf memcpy memmove memset memcmp strlen malloc free realloc calloc
abort exit atexit
__bss_start__ __bss_end__ __data_start __end__ __exidx_start __exidx_end _init _fini'''.split())

def expand(files):
    out = []
    for f in files:
        out += open(f[1:]).read().split() if f.startswith('@') else [f]
    return out


def native_path(path):
    # MSYS converts command-line paths for native nm, but NOT paths inside an @response file.
    # In particular /opt/devkitpro/libctru/lib/libctru.a must become C:/devkitPro/...
    if path.startswith('/') and (os.name == 'nt' or sys.platform.startswith(('cygwin', 'msys'))):
        return subprocess.run(['cygpath', '-m', path], check=True, capture_output=True, text=True).stdout.strip()
    return path


def symbols(nm, files):
    out = ''
    # one nm process through a response file: starting a process is what costs time on Windows (1900 objects in chunks of
    # 100 took minutes); an @file also keeps the command line short
    files = [native_path(p) for p in files]
    rsp = '.named_traps_nm.rsp'     # next to the build, a relative name: a native nm does not understand MSYS paths such as /tmp/x
    try:
        with open(rsp, 'w') as f:
            f.write('\n'.join('"%s"' % p if ' ' in p else p for p in files) + '\n')
        r = subprocess.run([nm, '-P', '@' + rsp], check=True, capture_output=True, text=True)
        out = r.stdout
        if not out and files:   # an nm that does not read @files: fall back to chunks
            for i in range(0, len(files), 100):
                out += subprocess.run([nm, '-P'] + files[i:i + 100], check=True, capture_output=True, text=True).stdout
    finally:
        if os.path.exists(rsp):
            os.unlink(rsp)
    defined, undefined = set(), set()
    for line in out.splitlines():
        p = line.split()
        if len(p) < 2 or p[0].endswith(':'):
            continue
        name, kind = p[0], p[1]
        if kind == 'U':
            undefined.add(name)
        elif kind not in ('w', 'v'):  # undefined weak references are not implementations
            defined.add(name)
    return defined, undefined

def is_data_symbol(n):
    """True for a MSVC-mangled data symbol (`?name@@3<type>A`, '@' -> '~'). Functions end in Z, data ends in A;
    an undefined variable otherwise becomes a code thunk, so reads of it return instruction words."""
    return n.startswith('?') and re.search(r'~~[23].*A$', n) is not None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--nm', default='arm-none-eabi-nm')
    ap.add_argument('--out', required=True)
    ap.add_argument('--tls', default='', help='file with thread-local names (stitch tls_own.txt): skipped')
    ap.add_argument('--provided', nargs='*', default=[], help='linker scripts with PROVIDE(name = ...): those names are not trapped (a weak definition would hide the alias)')
    ap.add_argument('files', nargs='+')
    a = ap.parse_args()
    defined, undefined = symbols(a.nm, expand(a.files))
    tls = set(open(a.tls).read().split()) if a.tls else set()
    provided = set()
    for f in a.provided:
        provided.update(re.findall(r'PROVIDE\(\s*"?([^"=\s]+)"?\s*=', open(f).read()))
    names = sorted(n for n in undefined - defined - provided
                   if not n.startswith('__fnv_D_') and n not in tls and n not in RUNTIME
                   and not n.startswith(RUNTIME_PREFIXES))
    data = [n for n in names if is_data_symbol(n)]
    funcs = [n for n in names if not is_data_symbol(n)]
    s = ['.syntax unified', '.arm', '.section .rodata.named_traps,"a"']
    for i, n in enumerate(funcs):
        s.append('.Ln%d: .asciz "%s"' % (i, n.replace('\\', '\\\\').replace('"', '\\"')))
    for i, n in enumerate(funcs):
        q = '"%s"' % n
        s += ['.section .text.named_trap_%d,"ax",%%progbits' % i, '.weak %s' % q, '.type %s,%%function' % q,
              '.p2align 2', '%s:' % q, '  ldr ip, =.Ln%d' % i, '  b plat_missing_tramp', '.ltorg']
    # A missing variable needs storage, not a thunk: zero-initialised, weak so a real definition still wins.
    # The size is unknown here; 4 KiB per symbol keeps the small structs (locks, counters) and any array in one block.
    for i, n in enumerate(data):
        q = '"%s"' % n
        s += ['.section .bss.named_data_%d,"aw",%%nobits' % i, '.weak %s' % q, '.type %s,%%object' % q,
              '.balign 16', '%s:' % q, '  .space 4096']
    s.append('.section .note.GNU-stack,"",%progbits')
    open(a.out, 'w').write('\n'.join(s) + '\n')
    print('named traps: %d functions, %d data objects -> %s' % (len(funcs), len(data), a.out))

if __name__ == '__main__':
    try:
        sys.exit(main())
    except subprocess.CalledProcessError as error:
        print(error.stderr or str(error), file=sys.stderr)
        sys.exit(1)
