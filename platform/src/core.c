/* core.c: log, kernel object handles, path mapping, start-up. */
#include <ctype.h>
#include <dirent.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include "plat.h"

/* ---------------- log ---------------- */
static os_lock s_log_lock;
static int s_log_ready;
/* One line buffer, protected by s_log_lock.  The unified perf line is longer
 * than 512 bytes, and a stack buffer that large is not affordable on the
 * runtime's main thread, so the buffer lives in BSS and the lock is taken
 * before formatting rather than after. */
static char s_log_buf[1024];

void plat_vlog(const char* fmt, va_list ap)
{
    if (s_log_ready) os_lock_acquire(&s_log_lock);
    int n = vsnprintf(s_log_buf, sizeof s_log_buf, fmt, ap);
    if (n < 0)
    {
        if (s_log_ready) os_lock_release(&s_log_lock);
        return;
    }
    if (n >= (int)sizeof s_log_buf) n = sizeof s_log_buf - 1;
    os_log_write(s_log_buf, (size_t)n);
    if (s_log_ready) os_lock_release(&s_log_lock);
}

void plat_log(const char* fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    plat_vlog(fmt, ap);
    va_end(ap);
}

void plat_fatal(const char* fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    plat_log("FATAL: ");
    plat_vlog(fmt, ap);
    va_end(ap);
    plat_log("\n");
    os_log_flush();
    os_fatal_hook();
    abort();
}

/* ---------------- handles ----------------
 * A handle is the object's address. Pseudo handles: GetCurrentProcess() = -1, GetCurrentThread() = -2. */
plat_obj* plat_obj_new(uint32_t kind, size_t size, void (*destroy)(plat_obj*))
{
    plat_obj* o = (plat_obj*)calloc(1, size);
    if (!o) { plat_set_error(ERROR_NOT_ENOUGH_MEMORY); return NULL; }
    o->kind = kind;
    o->refs = 1;
    o->destroy = destroy;
    return o;
}

plat_obj* plat_obj_get(HANDLE h, uint32_t kind)
{
    plat_obj* o = (plat_obj*)h;
    if (!h || h == INVALID_HANDLE_VALUE || ((uintptr_t)h & 3) || (uintptr_t)h < 0x1000
        || (kind ? o->kind != kind
                 : (o->kind != H_FILE && o->kind != H_EVENT && o->kind != H_SEM && o->kind != H_THREAD && o->kind != H_FIND)))
    {
        plat_set_error(ERROR_INVALID_HANDLE);
        return NULL;
    }
    return o;
}

void plat_obj_ref(plat_obj* o) { __atomic_add_fetch(&o->refs, 1, __ATOMIC_ACQ_REL); }

void plat_obj_unref(plat_obj* o)
{
    if (__atomic_sub_fetch(&o->refs, 1, __ATOMIC_ACQ_REL) == 0)
    {
        if (o->destroy) o->destroy(o);
        o->kind = 0;
        free(o);
    }
}

BOOL CloseHandle(HANDLE h)
{
    if ((intptr_t)h == -1 || (intptr_t)h == -2) return 1;  /* pseudo handles */
    plat_obj* o = plat_obj_get(h, 0);
    if (!o) return 0;
    plat_obj_unref(o);
    return 1;
}

/* ---------------- paths ----------------
 * The game uses Windows paths: relative to its folder ("Data\\Textures\\x.dds"), or absolute ones it
 * built from GetCurrentDirectory/GetModuleFileName ("C:\\Games\\FNV\\Data\\x"). Both map under the
 * game root. Separators become '/'. The SD card (FAT) ignores case; on a host each component is
 * matched without case when the exact name does not exist. */

static void fix_case(char* path, size_t rootlen)
{
#ifdef __3DS__
    (void)path; (void)rootlen;   /* FAT: case-insensitive already */
#else
    struct stat st;
    if (stat(path, &st) == 0) return;
    char* p = path + rootlen;
    while (*p)
    {
        char* slash = strchr(p, '/');
        if (slash) *slash = 0;
        if (stat(path, &st) != 0)
        {
            char dir[1024];
            size_t dl = (size_t)(p - path);
            memcpy(dir, path, dl);
            dir[dl] = 0;
            DIR* d = opendir(dl ? dir : ".");
            if (d)
            {
                struct dirent* e;
                while ((e = readdir(d)))
                    if (strlen(e->d_name) == strlen(p) && !strcasecmp(e->d_name, p)) { memcpy(p, e->d_name, strlen(p)); break; }
                closedir(d);
            }
        }
        if (!slash) break;
        *slash = '/';
        p = slash + 1;
    }
#endif
}

int plat_map_path(const char* in, char* out, size_t outsz)
{
    const char* root = os_game_root();
    size_t rl = strlen(root);
    if (!in || rl + strlen(in) + 1 > outsz) { plat_set_error(ERROR_PATH_NOT_FOUND); return 0; }
    const char* s = in;
    /* an absolute path: drop the drive and keep what follows the game folder, if we can tell */
    if (isalpha((unsigned char)s[0]) && s[1] == ':')
    {
        s += 2;
        const char* fake = "\\FNV\\";   /* the folder GetCurrentDirectoryA reports, see file.c */
        const char* m = s;
        size_t fl = strlen(fake);
        while (*m && strncasecmp(m, fake, fl)) ++m;
        if (*m) s = m + fl;
        else
        {
            const char* d = s;  /* else take the part from "Data\\" on */
            while (*d && strncasecmp(d, "\\Data\\", 6) && strncasecmp(d, "/Data/", 6)) ++d;
            s = *d ? d + 1 : s;
        }
    }
    while (*s == '\\' || *s == '/') ++s;
    while (s[0] == '.' && (s[1] == '\\' || s[1] == '/')) s += 2;
    memcpy(out, root, rl);
    size_t o = rl;
    for (; *s; ++s)
    {
        char c = *s == '\\' ? '/' : *s;
        if (c == '/' && o > 0 && out[o - 1] == '/') continue;
        out[o++] = c;
    }
    out[o] = 0;
    fix_case(out, rl);
    return 1;
}

int plat_wildcard(const char* p, const char* n)
{
    if (!strcmp(p, "*.*") || !strcmp(p, "*")) return 1;
    while (*p)
    {
        if (*p == '*')
        {
            while (*p == '*') ++p;
            if (!*p) return 1;
            for (; *n; ++n)
                if (plat_wildcard(p, n)) return 1;
            return 0;
        }
        if (!*n) return p[0] == '.' && p[1] == '*' && !p[2];  /* "name.*" also matches "name" */
        if (*p != '?' && tolower((unsigned char)*p) != tolower((unsigned char)*n)) return 0;
        ++p;
        ++n;
    }
    return !*n;
}

/* ---------------- start-up ---------------- */
void plat_init(void)
{
    static int done;
    if (done) return;
    done = 1;
    os_lock_init(&s_log_lock);
    s_log_ready = 1;
    plat_sync_init();
    plat_log("fnvplat: root %s, %u MiB, %d cores\n", os_game_root(), (unsigned)(os_mem_total() >> 20), os_cpu_count());
}

/* before the game's own static initializers (they allocate and take locks) */
__attribute__((constructor(101))) static void plat_ctor(void) { plat_init(); }

/* a function the game calls that nobody implements yet (tools/gen_named_traps.py) */
/* Soft by default so that one run lists many holes: log the call, return 0 and go on. After 96 DIFFERENT functions it is fatal,
 * because what follows a wrong 0 is anyone's guess. Strict mode (first missing call is fatal): os_set_strict_missing(1). */
static int s_missing_strict;
void plat_set_strict_missing(int on) { s_missing_strict = on; }
#ifdef __arm__
/* What the named traps branch to (name in ip, the call's own r0-r3 and lr untouched): log, then return to the caller with
 * r0 as it was. A missing constructor therefore returns `this`, which is what MSVC constructors return. */
__asm__(".text\n.arm\n.global plat_missing_tramp\n.type plat_missing_tramp,%function\nplat_missing_tramp:\n"
        "  push {r0-r3, ip, lr}\n  mov r0, ip\n  bl plat_missing\n  pop {r0-r3, ip, lr}\n  bx lr\n");
#endif
/* distinct missing functions seen so far: each is logged on its first call only (static ctors call one many times) */
#define MISSING_MAX_NAMES 96
static const char* s_missing_names[MISSING_MAX_NAMES];
static int s_missing_n;
static unsigned s_missing_calls;
uintptr_t plat_missing(const char* name)
{
    s_missing_calls++;
    for (int i = 0; i < s_missing_n; i++)
        if (s_missing_names[i] == name) return 0;
    if (s_missing_strict || s_missing_n >= MISSING_MAX_NAMES) plat_fatal("missing: %s", name);
    s_missing_names[s_missing_n++] = name;
    plat_log("MISSING (#%d, call %u, returns 0): %s\n", s_missing_n, s_missing_calls, name);
    return 0;
}
