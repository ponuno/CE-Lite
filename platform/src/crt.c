/* crt.c: the exe's own C runtime (statically linked MSVC 2005 CRT), by its addresses.
 * stitch maps the CRT names the units call (malloc, sprintf, fopen, ...) to the exe's addresses,
 * and the exe's data points at them too; the CRT is not decompiled, so it is provided here as
 * __fnv_F_<address> on top of newlib, with MSVC behaviour where it differs (printf formats, rand,
 * _snprintf, 16-bit wchar_t, Windows paths in fopen). */
#include <ctype.h>
#include <errno.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <stdint.h>
#include "plat.h"

/* ---------------- printf formats ----------------
 * MSVC: %I64d (64-bit), %I32d, %I (pointer size). newlib: %lld. Other MSVC specifics (%S, %Z) are
 * not used by the game's formats we know of; they are logged once. */
static const char* msvc_fmt(const char* f, char* buf, size_t n)
{
    if (!strchr(f, 'I') && !strchr(f, 'S')) return f;   /* nothing MSVC-specific possible */
    size_t o = 0;
    for (const char* p = f; *p && o + 4 < n; ++p)
    {
        buf[o++] = *p;
        if (*p != '%') continue;
        ++p;
        while (*p && strchr("-+ #0123456789.*", *p) && o + 4 < n) buf[o++] = *p++;
        if (p[0] == 'I' && p[1] == '6' && p[2] == '4') { buf[o++] = 'l'; buf[o++] = 'l'; p += 3; }
        else if (p[0] == 'I' && p[1] == '3' && p[2] == '2') p += 3;
        else if (p[0] == 'I' && strchr("diouxX", p[1])) p += 1;
        if (*p == 'S') PLAT_STUB_ONCE("printf %S (wide string) printed as narrow");
        if (!*p) break;
        buf[o++] = *p == 'S' ? 's' : *p;
    }
    buf[o] = 0;
    return buf;
}

/* Guarded formatter: walks the format one conversion at a time so that a %s with a bad pointer
 * (decompilation artifacts: wrong this/offset) prints "(bad:0x..)" instead of crashing inside libc. */
static int v_sprintf(char* out, size_t size, const char* f, va_list ap)
{
    char fb[512];
    f = msvc_fmt(f, fb, sizeof fb);
    size_t o = 0;
    #define EMIT(...) do { char t_[1100]; int n_ = snprintf(t_, sizeof t_, __VA_ARGS__); if (n_ < 0) n_ = 0; if (n_ >= (int)sizeof t_) n_ = sizeof t_ - 1; \
        for (int k_ = 0; k_ < n_; ++k_) { if (o + 1 < size) out[o] = t_[k_]; ++o; } } while (0)
    while (*f)
    {
        if (*f != '%') { if (o + 1 < size) out[o] = *f; ++o; ++f; continue; }
        char spec[64]; size_t sl = 0; spec[sl++] = *f++;
        if (*f == '%') { if (o + 1 < size) out[o] = '%'; ++o; ++f; continue; }
        while (*f && strchr("-+ #0123456789.*", *f) && sl < 40)
        {
            if (*f == '*') { int w = va_arg(ap, int); sl += snprintf(spec + sl, 20, "%d", w); ++f; }
            else spec[sl++] = *f++;
        }
        int ll = 0, lng = 0;
        while (*f && strchr("hlLzjt", *f)) { if (*f == 'l' && f[1] == 'l') { ll = 1; spec[sl++] = 'l'; ++f; } if (*f == 'l') lng = 1; spec[sl++] = *f++; }
        char c = *f ? *f++ : 0;
        spec[sl++] = c; spec[sl] = 0;
        switch (c)
        {
        case 's': { const char* p = va_arg(ap, const char*);
            if (!p) { spec[sl - 1] = 's'; EMIT(spec, "(null)"); }
            else if ((uintptr_t)p < 0x10000) { char b[24]; snprintf(b, sizeof b, "(bad:%p)", (void*)p); plat_log("printf: bad %%s pointer %p, fmt '%s'\n", (void*)p, f); spec[sl - 1] = 's'; EMIT(spec, b); }
            else EMIT(spec, p);
            break; }
        case 'c': case 'd': case 'i': case 'u': case 'x': case 'X': case 'o':
            if (ll) { long long v = va_arg(ap, long long); EMIT(spec, v); }
            else if (lng) { long v = va_arg(ap, long); EMIT(spec, v); }
            else { int v = va_arg(ap, int); EMIT(spec, v); }
            break;
        case 'p': { void* v = va_arg(ap, void*); EMIT(spec, v); break; }
        case 'f': case 'F': case 'e': case 'E': case 'g': case 'G': case 'a': case 'A': { double v = va_arg(ap, double); EMIT(spec, v); break; }
        case 'n': (void)va_arg(ap, int*); break;
        default: break;
        }
    }
    if (size) out[o < size ? o : size - 1] = 0;
    return (int)o;
    #undef EMIT
}

/* sprintf: no size; MSVC trusts the buffer too */
int __fnv_F_00ec623a(char* out, const char* f, ...)
{
    va_list ap;
    va_start(ap, f);
    int r = v_sprintf(out, 0x7fffffff, f, ap);
    va_end(ap);
    return r;
}

/* vsprintf_s: on overflow MSVC calls the invalid-parameter handler; we truncate and log */
int __fnv_F_00ec6bb5(char* out, size_t size, const char* f, va_list ap)
{
    if (!out || !size) return -1;
    int r = v_sprintf(out, size, f, ap);
    if (r >= (int)size) { plat_log("vsprintf_s: output truncated to %u bytes\n", (unsigned)size); out[0] = 0; return -1; }
    return r;
}
int _sprintf_s(char* out, size_t size, const char* f, ...)
{
    va_list ap;
    va_start(ap, f);
    int r = __fnv_F_00ec6bb5(out, size, f, ap);
    va_end(ap);
    return r;
}

/* _snprintf: no terminator when the output fills the buffer; -1 when it does not fit */
int _vsnprintf(char* out, size_t n, const char* f, va_list ap)
{
    char tmp[2048];
    int r = v_sprintf(tmp, sizeof tmp, f, ap);
    if (r < 0) return -1;
    size_t len = (size_t)r < sizeof tmp ? (size_t)r : sizeof tmp - 1;
    if (len > n) { memcpy(out, tmp, n); return -1; }
    memcpy(out, tmp, len);
    if (len < n) out[len] = 0;
    return (int)len;
}
int _snprintf(char* out, size_t n, const char* f, ...)
{
    va_list ap;
    va_start(ap, f);
    int r = _vsnprintf(out, n, f, ap);
    va_end(ap);
    return r;
}

/* sscanf: %I64 as well */
int __fnv_F_00eca4a6(const char* s, const char* f, ...)
{
    char fb[512];
    va_list ap;
    va_start(ap, f);
    int r = vsscanf(s, msvc_fmt(f, fb, sizeof fb), ap);
    va_end(ap);
    return r;
}

/* ---------------- memory ---------------- */
/* The exe's own allocator (VirtualAlloc pools) hands out zeroed pages, and several decompiled
 * constructors rely on that: e.g. TESObjectCELL's RecursiveSpinLock is never initialised, so with
 * newlib/glibc malloc (recycled memory) the lock held 0x20/0x10000010 and ConstructObject spun
 * forever in BSSpinLock::Lock. Zero every block the game allocates, and zero the grown tail. */
size_t _msize(void* p);
static void* game_alloc(size_t n) { return calloc(1, n ? n : 1); }
static void* game_realloc(void* p, size_t n)
{
    if (!p) return game_alloc(n);
    size_t old = _msize(p);
    void* q = realloc(p, n ? n : 1);
    if (q && n > old) memset((char*)q + old, 0, n - old);
    return q;
}
#ifdef FNV_EMU
/* Emulator only: remember every pointer the game's malloc/realloc returned; free() of anything else (a pool pointer, an
 * interior pointer, garbage) is logged with the call chain and skipped instead of aborting inside glibc. */
#define MT_BITS 22
static uintptr_t mt_tab[1u << MT_BITS];       /* 0 = empty, 1 = deleted */
static volatile int mt_lock;
static unsigned mt_hash(uintptr_t p) { return (unsigned)((p >> 3) * 2654435761u) >> (32 - MT_BITS); }
static void mt_lk(void) { while (__sync_lock_test_and_set(&mt_lock, 1)) { } }
static void mt_ul(void) { __sync_lock_release(&mt_lock); }
static void mt_add(void* p)
{
    if (!p) return;
    mt_lk();
    unsigned i = mt_hash((uintptr_t)p);
    while (mt_tab[i] > 1 && mt_tab[i] != (uintptr_t)p) i = (i + 1) & ((1u << MT_BITS) - 1);
    mt_tab[i] = (uintptr_t)p;
    mt_ul();
}
static int mt_del(void* p)   /* 1 = was tracked */
{
    int found = 0;
    mt_lk();
    unsigned i = mt_hash((uintptr_t)p);
    while (mt_tab[i]) {
        if (mt_tab[i] == (uintptr_t)p) { mt_tab[i] = 1; found = 1; break; }
        i = (i + 1) & ((1u << MT_BITS) - 1);
    }
    mt_ul();
    return found;
}
static void mt_report(void* p, const char* who)
{
    extern char __executable_start, etext;
    static int n;
    if (++n > 20) return;
    uintptr_t* sp = (uintptr_t*)__builtin_frame_address(0);
    char line[600]; int len = snprintf(line, sizeof line, "BAD FREE (%s) of %p; callers:", who, p), cnt = 0;
    for (int i = 0; i < 1500 && cnt < 12; ++i) {
        uintptr_t w = sp[i];
        if ((w & 3) || w < (uintptr_t)&__executable_start + 4 || w >= (uintptr_t)&etext) continue;
        unsigned ins = ((unsigned*)w)[-1];
        if ((ins & 0x0F000000) == 0x0B000000 || (ins & 0x0FFFFFF0) == 0x012FFF30) { len += snprintf(line + len, sizeof line - len, " %x", (unsigned)w); ++cnt; }
    }
    plat_log("%s\n", line);
}
void* __fnv_F_00ecd1c7(size_t n) { void* p = game_alloc(n); mt_add(p); return p; }
void  __fnv_F_00ecd291(void* p) { if (!p) return; if (!mt_del(p)) { mt_report(p, "free"); return; } free(p); }
void* __fnv_F_00eccf5d(void* p, size_t n)
{
    if (p && !mt_del(p)) { mt_report(p, "realloc"); p = NULL; }
    void* q = game_realloc(p, n); mt_add(q); return q;
}
void* _malloc(size_t n) { void* p = game_alloc(n); mt_add(p); return p; }
void  _free(void* p) { if (!p) return; if (!mt_del(p)) { mt_report(p, "_free"); return; } free(p); }
#else
void* __fnv_F_00ecd1c7(size_t n) { return game_alloc(n); }
void  __fnv_F_00ecd291(void* p) { free(p); }
void* __fnv_F_00eccf5d(void* p, size_t n) { return game_realloc(p, n); }
void* _malloc(size_t n) { return game_alloc(n); }
void  _free(void* p) { free(p); }
#endif

/* MSVC's memcpy is the same code as memmove (overlap-safe); some callers rely on that */
void* __fnv_F_00401460(void* d, const void* s, size_t n) { return memmove(d, s, n); }
void* __fnv_F_00ec44d0(void* d, const void* s, size_t n) { return memmove(d, s, n); }
void* __fnv_F_00ec7230(void* d, const void* s, size_t n) { return memmove(d, s, n); }
int   __fnv_F_00ec4835(const void* a, const void* b, size_t n) { return memcmp(a, b, n); }
void* __fnv_F_00ec61c0(void* d, int c, size_t n) { return memset(d, c, n); }
void* _memcpy(void* d, const void* s, size_t n) { return memmove(d, s, n); }
void* _memmove(void* d, const void* s, size_t n) { return memmove(d, s, n); }
int   _memcmp(const void* a, const void* b, size_t n) { return memcmp(a, b, n); }
void* _fnv_zlib_memcpy(void* d, const void* s, unsigned int n) { return memmove(d, s, n); }
void* _fnv_zlib_memset(void* d, int c, int n) { return memset(d, c, (size_t)n); }

static int range_check(void* d, size_t dsz, size_t n)
{
    if (!d || n > dsz) { plat_log("CRT: buffer too small (%u > %u)\n", (unsigned)n, (unsigned)dsz); return ERANGE; }
    return 0;
}
int __fnv_F_004b7580(void* d, size_t dsz, const void* s, size_t n)   /* memcpy_s */
{
    if (!n) return 0;
    int e = range_check(d, dsz, n);
    if (e) { if (d) memset(d, 0, dsz); return e; }
    memcpy(d, s, n);
    return 0;
}

/* Another memcpy_s entry point used by the header units (0x00ec7c66 is the CRT's _memcpy_s). */
int __fnv_F_00ec7c66(void* d, size_t dsz, const void* s, size_t n)
{
    return __fnv_F_004b7580(d, dsz, s, n);
}
int __fnv_F_00ec7ce3(void* d, size_t dsz, const void* s, size_t n)   /* memmove_s */
{
    if (!n) return 0;
    int e = range_check(d, dsz, n);
    if (e) return e;
    memmove(d, s, n);
    return 0;
}

/* ---------------- strings ---------------- */
size_t __fnv_F_00ec6130(const char* s) { return s ? strlen(s) : 0; }
char*  __fnv_F_00ec6370(char* d, const char* s) { return strcpy(d, s); }
char*  __fnv_F_00ec6380(char* d, const char* s) { return strcat(d, s); }
int    __fnv_F_00ec6da0(const char* a, const char* b) { if (!a || !b) return a ? 1 : b ? -1 : 0; return strcmp(a, b); }
char*  __fnv_F_00ec6e30(const char* s, int c) { return s ? strrchr(s, c) : 0; }
char*  __fnv_F_00ec7690(const char* s, int c) { return s ? strchr(s, c) : 0; }
char*  __fnv_F_00ec7750(const char* s, const char* t) { return s && t ? strstr(s, t) : 0; }
int    __fnv_F_00ec8a19(const char* a, const char* b, size_t n) { if (!a || !b) return a ? 1 : b ? -1 : 0; return strncmp(a, b, n); }
long   __fnv_F_00ec8d08(const char* s, char** e, int base) { return strtol(s, e, base); }
char*  __fnv_F_00ecbf20(const char* s, const char* set) { return strpbrk(s, set); }
char*  __fnv_F_00ecc6e6(char* s, const char* d) { return strtok(s, d); }
char*  __fnv_F_00ecc5f8(char* s, const char* d, char** ctx) { return strtok_r(s, d, ctx); }
char*  __fnv_F_00ecc7b0(char* d, const char* s, size_t n) { return strncpy(d, s, n); }
size_t _strlen(const char* s) { return strlen(s); }
char*  _strchr(const char* s, int c) { return strchr(s, c); }
int    _stricmp(const char* a, const char* b) { return strcasecmp(a, b); }
int    _strnicmp(const char* a, const char* b, size_t n) { return strncasecmp(a, b, n); }
int    _mbsicmp(const unsigned char* a, const unsigned char* b) { return strcasecmp((const char*)a, (const char*)b); }
int    _mbsnicmp(const unsigned char* a, const unsigned char* b, size_t n) { return strncasecmp((const char*)a, (const char*)b, n); }
int    __fnv_F_004564f0(const unsigned char* a, const unsigned char* b, size_t n) { return _mbsnicmp(a, b, n); }

/* MSVC tolower/toupper: the "C" locale */
int __fnv_F_00ec67aa(int c) { return (c >= 'A' && c <= 'Z') ? c + 32 : c; }
int __fnv_F_00eca7f4(int c) { return (c >= 'a' && c <= 'z') ? c - 32 : c; }
#undef _tolower
int _tolower(int c) { return c + 32; }   /* MSVC _tolower: no check */
int __fnv_F_00ec86e1(int c) { return (unsigned)c < 256 && isalpha(c); }
int __fnv_F_00ec89e9(int c) { return (unsigned)c < 256 && isalnum(c); }

/* the _s functions return an errno value; on failure MSVC empties the destination.
 * A caller that computed a bad destination (e.g. strrchr returned null and the code passed match+1 = 0x1)
 * must not take the process down inside memcpy: treat pointers below the null page as EINVAL, like the
 * guarded printf above. Stack/heap addresses in the emulator are far above this threshold. */
int __fnv_F_00ec65a6(char* d, size_t dsz, const char* s)   /* strcpy_s */
{
    if ((uintptr_t)d < 0x00010000 || (uintptr_t)s < 0x00010000 || !d || !dsz)
    {
        static int logged;
        if (logged++ < 8) plat_log("strcpy_s: bad pointer d=%p s=%p size=%u\n", (void*)d, (void*)s, (unsigned)dsz);
        return EINVAL;
    }
    size_t l = strlen(s);
    if (l >= dsz) { d[0] = 0; plat_log("strcpy_s: \"%.40s\" does not fit in %u\n", s, (unsigned)dsz); return ERANGE; }
    memcpy(d, s, l + 1);
    return 0;
}
int _strcpy_s(char* d, unsigned int dsz, const char* s) { return __fnv_F_00ec65a6(d, dsz, s); }
int __fnv_F_00ec6bd2(char* d, size_t dsz, const char* s)   /* strcat_s */
{
    if ((uintptr_t)d < 0x00010000 || (uintptr_t)s < 0x00010000 || !d || !dsz)
    {
        static int logged;
        if (logged++ < 8) plat_log("strcat_s: bad pointer d=%p s=%p size=%u\n", (void*)d, (void*)s, (unsigned)dsz);
        return EINVAL;
    }
    size_t dl = strnlen(d, dsz), l = strlen(s);
    if (dl == dsz || dl + l >= dsz) { d[0] = 0; plat_log("strcat_s: does not fit in %u\n", (unsigned)dsz); return ERANGE; }
    memcpy(d + dl, s, l + 1);
    return 0;
}
void _strcat_s(char* d, unsigned dsz, const char* s) { __fnv_F_00ec6bd2(d, dsz, s); }
#define _TRUNCATE ((size_t)-1)
int __fnv_F_00ec8d5f(char* d, size_t dsz, const char* s, size_t n)   /* strncpy_s */
{
    if ((uintptr_t)d < 0x00010000 || (uintptr_t)s < 0x00010000 || !d || !dsz) return EINVAL;
    size_t l = strnlen(s, n == _TRUNCATE ? dsz : n);
    if (n == _TRUNCATE && l >= dsz) { memcpy(d, s, dsz - 1); d[dsz - 1] = 0; return 80; /* STRUNCATE */ }
    if (l >= dsz) { d[0] = 0; return ERANGE; }
    memcpy(d, s, l);
    d[l] = 0;
    return 0;
}
int _strlwr_s(char* s, unsigned int n) { for (unsigned i = 0; i < n && s[i]; ++i) s[i] = (char)__fnv_F_00ec67aa((unsigned char)s[i]); return 0; }

size_t __fnv_F_00ecdb00(const uint16_t* s) { size_t n = 0; while (s[n]) ++n; return n; }   /* wcslen: wchar_t is 16-bit */

/* ---------------- numbers ---------------- */
int    __fnv_F_00eca6d3(const char* s) { return atoi(s); }
long   __fnv_F_00eca6bd(const char* s) { return atol(s); }
double __fnv_F_00eca573(const char* s) { return atof(s); }
double _atof(const char* s) { return atof(s); }
int    __fnv_F_00ec7595(double d) { return isfinite(d); }   /* _finite */
int    __fnv_F_00ec75b1(double d) { return isnan(d); }      /* _isnan */
int    _finite(double d) { return isfinite(d); }
int    _isnan(double d) { return isnan(d); }
int    _FNV_Finite(double d) { return isfinite(d); }

/* MSVC rand: per thread, 15 bits */
static __thread uint32_t t_seed = 1;
void __fnv_F_00ecada6(unsigned s) { t_seed = s; }
int  __fnv_F_00ecadb8(void) { t_seed = t_seed * 214013u + 2531011u; return (int)((t_seed >> 16) & 0x7fff); }

void __fnv_F_00ec6f20(void* b, size_t n, size_t sz, int (*cmp)(const void*, const void*)) { qsort(b, n, sz, cmp); }
void* __fnv_F_00ec716d(const void* k, const void* b, size_t n, size_t sz, int (*cmp)(const void*, const void*)) { return bsearch(k, b, n, sz, cmp); }

/* ---------------- math (the exe's x87 versions; double in, double out) ---------------- */
double __fnv_F_00406cc0(double x) { return floor(x); }
double __fnv_F_00ec9010(double x) { return atan(x); }
double __fnv_F_00ec9130(double x, double y) { return fmod(x, y); }
double __fnv_F_00ec9760(double y, double x) { return atan2(y, x); }
double __fnv_F_00ec9ac0(double x, double y) { return pow(x, y); }
double __fnv_F_00ec9f30(double x) { return cos(x); }
double __fnv_F_00eca060(double x) { return sin(x); }
double __fnv_F_00ecae30(double x) { return exp(x); }
double _exp(double x) { return exp(x); }
double _fabs(double x) { return fabs(x); }
float  _logf(float x) { return logf(x); }

/* ---------------- stdio: game paths ---------------- */
/* The game reads the ESM in small chunks and newlib's default buffer is tiny (BUFSIZ), so every chunk
 * became several SD transactions; the 3DS FS layer is the bottleneck (a few hundred KB/s for small
 * reads). Give big read-only files a large buffer; newlib discards it on fseek, so seeking stays
 * correct. Small files keep a modest buffer so a run does not waste memory on them. */
#define GAME_FILE_BUFFER_BIG  (128 * 1024)
#define GAME_FILE_BUFFER_SMALL (8 * 1024)
static FILE* game_fopen(const char* name, const char* mode)
{
    char path[512], m[8];
    size_t o = 0;
    for (const char* p = mode; *p && o < sizeof m - 1; ++p)
        if (*p != 't' && *p != 'c' && *p != 'n' && *p != 'S' && *p != 'R' && *p != 'T' && *p != 'D') m[o++] = *p;   /* MSVC-only flags */
    m[o] = 0;
    if (!plat_map_path(name, path, sizeof path)) return NULL;
    FILE* f = fopen(path, m);
    if (!f && (m[0] == 'w' || m[0] == 'a')) plat_log("fopen(%s, %s) failed: %d\n", path, mode, errno);
    if (f && m[0] == 'r' && !strchr(m, '+'))
    {
        struct stat st;
        size_t want = (stat(path, &st) == 0 && st.st_size >= (1024 * 1024)) ? GAME_FILE_BUFFER_BIG : GAME_FILE_BUFFER_SMALL;
        void* buf = malloc(want);
        if (buf && setvbuf(f, (char*)buf, _IOFBF, want) != 0) free(buf);
    }
    return f;
}
FILE* __fnv_F_00ec9a47(const char* name, const char* mode) { return game_fopen(name, mode); }
int __fnv_F_00ec9a5e(FILE** out, const char* name, const char* mode)   /* fopen_s */
{
    if (!out) return EINVAL;
    *out = game_fopen(name, mode);
    return *out ? 0 : (errno ? errno : ENOENT);
}
int    __fnv_F_00ec9907(FILE* f) { return f ? fclose(f) : EOF; }
size_t __fnv_F_00ecb086(const void* p, size_t sz, size_t n, FILE* f) { return fwrite(p, sz, n, f); }
size_t __fnv_F_00ecb3a8(void* p, size_t sz, size_t n, FILE* f) { return fread(p, sz, n, f); }
long   __fnv_F_00ecb562(FILE* f) { return ftell(f); }
int    __fnv_F_00ecb65a(FILE* f, long off, int whence) { return fseek(f, off, whence); }
char*  __fnv_F_00ecc104(char* s, int n, FILE* f) { return fgets(s, n, f); }
int    __fnv_F_00ecd3c2(int c, FILE* f) { return fputc(c, f); }
int    __fnv_F_00ecd5bf(int c, FILE* f) { return ungetc(c, f); }
int    __fnv_F_00ecd631(FILE* f) { return fgetc(f); }
int    __fnv_F_00ecdacc(FILE* f) { return feof(f); }
int    _fseek(void* f, long off, int whence) { return fseek((FILE*)f, off, whence); }
int    _fclose_nolock(void* f) { return fclose((FILE*)f); }

/* ---------------- process ---------------- */
int  __fnv_F_00ec658f(void (*fn)(void)) { return atexit(fn); }
void __fnv_F_00eccec5(int code) { plat_log("exit(%d)\n", code); exit(code); }

/* ---------------- paths ---------------- */
static int put_part(char* d, size_t dsz, const char* s, size_t n)
{
    if (!d) return 0;
    if (n >= dsz) { if (dsz) d[0] = 0; return ERANGE; }
    memcpy(d, s, n);
    d[n] = 0;
    return 0;
}

/* "C:\\dir\\sub\\name.ext" -> "C:", "\\dir\\sub\\", "name", ".ext" */
int _splitpath_s(const char* path, char* drive, size_t dsz, char* dir, size_t dirsz, char* fname, size_t fsz, char* ext, size_t esz)
{
    if (!path) return EINVAL;
    const char* p = path;
    int e = 0;
    if (p[0] && p[1] == ':') { e |= put_part(drive, dsz, p, 2); p += 2; }
    else e |= put_part(drive, dsz, "", 0);
    const char* last = NULL;
    for (const char* q = p; *q; ++q)
        if (*q == '\\' || *q == '/') last = q;
    const char* name = last ? last + 1 : p;
    e |= put_part(dir, dirsz, p, (size_t)(name - p));
    const char* dot = strrchr(name, '.');
    if (!dot) dot = name + strlen(name);
    e |= put_part(fname, fsz, name, (size_t)(dot - name));
    e |= put_part(ext, esz, dot, strlen(dot));
    return e ? ERANGE : 0;
}

int _makepath_s(char* out, size_t size, const char* drive, const char* dir, const char* fname, const char* ext)
{
    char tmp[1024];
    size_t o = 0;
    tmp[0] = 0;
    if (drive && *drive) o += (size_t)snprintf(tmp + o, sizeof tmp - o, "%c:", drive[0]);
    if (dir && *dir && o < sizeof tmp)
    {
        size_t l = strlen(dir);
        o += (size_t)snprintf(tmp + o, sizeof tmp - o, "%s%s", dir, (dir[l - 1] == '\\' || dir[l - 1] == '/') ? "" : "\\");
    }
    if (fname && o < sizeof tmp) o += (size_t)snprintf(tmp + o, sizeof tmp - o, "%s", fname);
    if (ext && *ext && o < sizeof tmp) o += (size_t)snprintf(tmp + o, sizeof tmp - o, "%s%s", ext[0] == '.' ? "" : ".", ext);
    return put_part(out, size, tmp, strlen(tmp));
}

char* __insecure_strcpy(char* d, const char* s) { return strcpy(d, s); }

/* ---------------- C++ helpers the units call by these names ---------------- */
void __fnv_F_00401030(void* p);   /* the game's operator delete (MemoryManager) */
void _operator_delete_sized(void* p, unsigned int size) { (void)size; __fnv_F_00401030(p); }

/* `vector constructor iterator': construct count elements (the constructor is __thiscall on x86) */
void _vector_constructor_iterator(void* array, unsigned int size, int count, void (*ctor)(void*))
{
    for (int i = 0; i < count; ++i) ctor((char*)array + (size_t)i * size);
}

/* newlib's malloc knows the block size */
size_t malloc_usable_size(void* p);
size_t _msize(void* p) { return p ? malloc_usable_size(p) : (size_t)-1; }

/* ---------------- the game's own wrappers of CRT functions (exe addresses; units reference them as FUN_<addr>) ---------------- */
int __fnv_F_00406d50(char* d, unsigned dsz, const char* s) { return __fnv_F_00ec6bd2(d, dsz, s); }   /* strcat_s */
char* __fnv_F_0043b9d0(const char* s, int c) { return strchr(s, c); }                                 /* strchr */

/* _splitpath_s(path, drive, driveLen, dir, dirLen, fname, fnameLen, ext, extLen): "C:\a\b\name.ext" -> "C:", "\a\b\", "name", ".ext" */
static int sp_put(char* out, size_t n, const char* s, size_t len)
{
    if (!out) return 0;
    if (!n || len >= n) { if (n) out[0] = 0; return ERANGE; }
    memcpy(out, s, len); out[len] = 0;
    return 0;
}
int __fnv_F_00462d40(const char* path, char* drive, size_t drvn, char* dir, size_t dirn, char* fname, size_t fnn, char* ext, size_t extn)
{
    if (!path) return EINVAL;
    const char* p = path;
    size_t dl = 0;
    if (p[0] && p[1] == ':') { dl = 2; p += 2; }
    const char* lastsep = NULL;
    for (const char* q = p; *q; ++q) if (*q == '\\' || *q == '/') lastsep = q;
    const char* name = lastsep ? lastsep + 1 : p;
    const char* dot = NULL;
    for (const char* q = name; *q; ++q) if (*q == '.') dot = q;
    size_t dirlen = (size_t)(name - p), namelen = dot ? (size_t)(dot - name) : strlen(name);
    int r = 0, e;
    if ((e = sp_put(drive, drvn, path, dl))) r = e;
    if ((e = sp_put(dir, dirn, p, dirlen))) r = e;
    if ((e = sp_put(fname, fnn, name, namelen))) r = e;
    if ((e = sp_put(ext, extn, dot ? dot : "", dot ? strlen(dot) : 0))) r = e;
    return r;
}

/* _access(path, mode): 0 if the file exists (and has the requested access), else -1 */
int __fnv_F_00ecbf05(const char* path, int mode)
{
    char host[512];
    if (!path || !plat_map_path(path, host, sizeof host)) { errno = ENOENT; return -1; }
    struct stat st;
    if (stat(host, &st) != 0) return -1;
    return 0;   /* the game only tests existence; no per-user permissions on the 3DS */
}

long long _time64(long long* t) { long long v = (long long)time(NULL); if (t) *t = v; return v; }

/* NiFile::FileRead(void* buffer, unsigned bytes): the raw read of the file the NiFile/BSFile holds (m_pFile at +0x24) */
#ifdef FNV_EMU
extern volatile unsigned long long fnv_io_read;
#endif
/* Counters the watchdog prints: growing read counters mean the loader is I/O-bound (slow SD), frozen
 * ones mean it is stuck in code. */
volatile unsigned fnv_read_calls;
volatile unsigned long long fnv_read_bytes;
volatile unsigned fnv_read_small, fnv_read_mid, fnv_read_big;
unsigned __fnv_F_00aa1750(void* self, void* buf, unsigned n)
{
    FILE* f = *(FILE**)((char*)self + 0x24);
#ifdef __3DS__
    static int s_big;
    int trace = n >= 0x100000 && s_big < 40;
    if (trace) { ++s_big; plat_log("NiFile read begin: self=%p n=%u\n", self, n); }
#endif
    unsigned got = f ? (unsigned)fread(buf, 1, n, f) : 0;
    ++fnv_read_calls;
    fnv_read_bytes += got;
    if (n < 4096) ++fnv_read_small;
    else if (n < 65536) ++fnv_read_mid;
    else ++fnv_read_big;
#ifdef __3DS__
    if (trace) plat_log("NiFile read end: got=%u\n", got);
#endif
#ifdef FNV_EMU
    if (got)
    {
        unsigned long long old = __sync_fetch_and_add(&fnv_io_read, got);
        if ((old >> 24) != ((old + got) >> 24))
            plat_log("IO: read %llu MB (NiFile)\n", (unsigned long long)((old + got) >> 20));
    }
#endif
    return got;
}
/* _byteswap_ulong / _byteswap_ushort */
unsigned __fnv_F_00ec3bad(unsigned x) { return __builtin_bswap32(x); }
unsigned short __fnv_F_00ec3bda(unsigned short x) { return __builtin_bswap16(x); }

/* ---------------- MISSING traps reported by the runtime (see docs/missing-triage.md) ----------------
 * These are CRT helpers whose exe addresses the units call directly; without a definition the trap returns the
 * incoming r0 (e.g. the string pointer instead of its length / a double instead of an int). */
double __fnv_F_00ec6cde(double x) { return x < 0.0 ? -x : x; }   /* fabs */
int    __fnv_F_00ec7d40(int x) { return x < 0 ? -x : x; }        /* abs */
double __fnv_F_00ec6940(double x) { return floor(x); }           /* floor */
double __fnv_F_00ec9e10(double x) { return ceil(x); }            /* ceil */
int    __fnv_F_00404d80(char* d, unsigned int dsz, const char* s) { return __fnv_F_00ec65a6(d, dsz, s); }
int    __fnv_F_00eca38d(char* out, size_t size, const char* f, ...)   /* sprintf_s */
{
    va_list ap;
    va_start(ap, f);
    int r = v_sprintf(out, size, f, ap);
    va_end(ap);
    return r;
}
int    __fnv_F_00ec6cc4(char* out, const char* f, va_list ap)   /* vsprintf */
{
    return v_sprintf(out, 0x7fffffff, f, ap);
}
void   _delete(void* p, unsigned int size) { (void)size; __fnv_F_00401030(p); }   /* sized operator delete */
