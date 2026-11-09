/* file.c: files on the SD card (CreateFileA, ReadFile, ...), directory search, INI files. */
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "plat.h"

#ifndef O_BINARY
#define O_BINARY 0
#endif

#ifdef FNV_EMU
/* Emulator-only progress counters: the loader can be silent for minutes while it reads the ESM. */
volatile unsigned long long fnv_io_read;
volatile unsigned long long fnv_io_written;
#endif

#define GENERIC_READ  0x80000000u
#define GENERIC_WRITE 0x40000000u
#define CREATE_NEW 1
#define CREATE_ALWAYS 2
#define OPEN_EXISTING 3
#define OPEN_ALWAYS 4
#define TRUNCATE_EXISTING 5
#define FILE_ATTRIBUTE_READONLY  0x01
#define FILE_ATTRIBUTE_DIRECTORY 0x10
#define FILE_ATTRIBUTE_ARCHIVE   0x20
#define FILE_ATTRIBUTE_NORMAL    0x80
#define INVALID_FILE_ATTRIBUTES  0xFFFFFFFFu
#define INVALID_SET_FILE_POINTER 0xFFFFFFFFu

/* the folder the game believes it runs in; plat_map_path maps it back to the game root */
#define FAKE_CWD "C:\\FNV"

static DWORD errno_to_win32(int e)
{
    switch (e)
    {
    case ENOENT: return ERROR_FILE_NOT_FOUND;
    case ENOTDIR: return ERROR_PATH_NOT_FOUND;
    case EACCES: case EPERM: case EROFS: return ERROR_ACCESS_DENIED;
    case EEXIST: return ERROR_FILE_EXISTS;
    case ENOMEM: return ERROR_NOT_ENOUGH_MEMORY;
    default: return ERROR_INVALID_PARAMETER;
    }
}

typedef struct { plat_obj o; int fd; os_lock lock; char path[256]; } File;

static void destroy_file(plat_obj* o) { close(((File*)o)->fd); os_lock_destroy(&((File*)o)->lock); }

HANDLE CreateFileA(const char* name, DWORD access, DWORD share, void* sa, DWORD disp, DWORD flags, HANDLE tmpl)
{
    (void)share; (void)sa; (void)flags; (void)tmpl;
    char path[512];
    if (!plat_map_path(name, path, sizeof path)) return INVALID_HANDLE_VALUE;
    int rw = (access & GENERIC_WRITE) ? ((access & GENERIC_READ) ? O_RDWR : O_WRONLY) : O_RDONLY;
    int of = 0;
    switch (disp)
    {
    case CREATE_NEW: of = O_CREAT | O_EXCL; break;
    case CREATE_ALWAYS: of = O_CREAT | O_TRUNC; break;
    case OPEN_EXISTING: of = 0; break;
    case OPEN_ALWAYS: of = O_CREAT; break;
    case TRUNCATE_EXISTING: of = O_TRUNC; break;
    default: plat_set_error(ERROR_INVALID_PARAMETER); return INVALID_HANDLE_VALUE;
    }
    struct stat st;
    int existed = stat(path, &st) == 0;
    if (existed && S_ISDIR(st.st_mode)) { plat_set_error(ERROR_ACCESS_DENIED); return INVALID_HANDLE_VALUE; }
#ifdef FNV_EMU
    if (existed && S_ISREG(st.st_mode) && st.st_size >= (1 << 20))
        plat_log("IO: open %s (%llu MB)\n", path, (unsigned long long)(st.st_size >> 20));
#endif
    int fd = open(path, rw | of | O_BINARY, 0666);
    if (fd < 0)
    {
        plat_set_error(errno_to_win32(errno));
        return INVALID_HANDLE_VALUE;
    }
    File* f = (File*)plat_obj_new(H_FILE, sizeof(File), destroy_file);
    if (!f) { close(fd); return INVALID_HANDLE_VALUE; }
    f->fd = fd;
    os_lock_init(&f->lock);
    snprintf(f->path, sizeof f->path, "%.250s", path);
    /* CREATE_ALWAYS / OPEN_ALWAYS on an existing file succeed with ERROR_ALREADY_EXISTS */
    plat_set_error(existed && (disp == CREATE_ALWAYS || disp == OPEN_ALWAYS) ? ERROR_ALREADY_EXISTS : 0);
    return f;
}

BOOL SetEvent(HANDLE h);
typedef struct { uintptr_t Internal, InternalHigh; DWORD Offset, OffsetHigh; HANDLE hEvent; } OVERLAPPED;

static BOOL rw_file(HANDLE h, void* buf, DWORD n, DWORD* done, OVERLAPPED* ov, int is_write)
{
    File* f = (File*)plat_obj_get(h, H_FILE);
    if (done) *done = 0;
    if (!f) return 0;
    os_lock_acquire(&f->lock);
    if (ov && lseek(f->fd, (off_t)(((uint64_t)ov->OffsetHigh << 32) | ov->Offset), SEEK_SET) < 0)
    {
        os_lock_release(&f->lock);
        plat_set_error(errno_to_win32(errno));
        return 0;
    }
    size_t total = 0;
    while (total < n)
    {
        ssize_t k = is_write ? write(f->fd, (const char*)buf + total, n - total) : read(f->fd, (char*)buf + total, n - total);
        if (k < 0)
        {
            if (errno == EINTR) continue;
            os_lock_release(&f->lock);
            plat_set_error(errno_to_win32(errno));
            return 0;
        }
        if (k == 0) break;   /* end of file: ReadFile succeeds with fewer bytes */
        total += (size_t)k;
    }
    os_lock_release(&f->lock);
#ifdef FNV_EMU
    if (total)
    {
        unsigned long long old = __sync_fetch_and_add(is_write ? &fnv_io_written : &fnv_io_read, total);
        if ((old >> 24) != ((old + total) >> 24))
            plat_log("IO: %s %llu MB total (%s)\n", is_write ? "wrote" : "read",
                     (unsigned long long)((old + total) >> 20), f->path);
    }
#endif
    if (done) *done = (DWORD)total;
    if (ov)
    {
        ov->Internal = 0;
        ov->InternalHigh = total;
        if (ov->hEvent) SetEvent(ov->hEvent);   /* completed synchronously */
    }
    return 1;
}

BOOL ReadFile(HANDLE h, void* buf, DWORD n, DWORD* done, OVERLAPPED* ov) { return rw_file(h, buf, n, done, ov, 0); }
BOOL WriteFile(HANDLE h, const void* buf, DWORD n, DWORD* done, OVERLAPPED* ov) { return rw_file(h, (void*)buf, n, done, ov, 1); }
BOOL GetOverlappedResult(HANDLE h, OVERLAPPED* ov, DWORD* done, BOOL wait)
{
    (void)h; (void)wait;
    if (done) *done = (DWORD)ov->InternalHigh;
    return 1;
}
BOOL FlushFileBuffers(HANDLE h) { File* f = (File*)plat_obj_get(h, H_FILE); if (f) fsync(f->fd); return f != NULL; }

typedef union { struct { uint32_t lo; int32_t hi; } u; int64_t q; } LARGE_INTEGER;

static int64_t seek(HANDLE h, int64_t dist, DWORD method)
{
    File* f = (File*)plat_obj_get(h, H_FILE);
    if (!f) return -1;
    if (method > 2) { plat_set_error(ERROR_INVALID_PARAMETER); return -1; }
    os_lock_acquire(&f->lock);
    off_t r = lseek(f->fd, (off_t)dist, (int)method);   /* FILE_BEGIN/CURRENT/END = SEEK_SET/CUR/END */
    os_lock_release(&f->lock);
    if (r < 0) { plat_set_error(errno == EINVAL ? 131 /* ERROR_NEGATIVE_SEEK */ : errno_to_win32(errno)); return -1; }
    plat_set_error(0);
    return (int64_t)r;
}

DWORD SetFilePointer(HANDLE h, int32_t lo, int32_t* hi, DWORD method)
{
    int64_t d = hi ? (int64_t)(((uint64_t)(uint32_t)*hi << 32) | (uint32_t)lo) : (int64_t)lo;
    int64_t r = seek(h, d, method);
    if (r < 0) return INVALID_SET_FILE_POINTER;
    if (hi) *hi = (int32_t)(r >> 32);
    return (DWORD)r;
}

BOOL SetFilePointerEx(HANDLE h, LARGE_INTEGER dist, LARGE_INTEGER* out, DWORD method)
{
    int64_t r = seek(h, dist.q, method);
    if (r < 0) return 0;
    if (out) out->q = r;
    return 1;
}

static int64_t file_size(HANDLE h)
{
    File* f = (File*)plat_obj_get(h, H_FILE);
    if (!f) return -1;
    struct stat st;
    if (fstat(f->fd, &st)) { plat_set_error(errno_to_win32(errno)); return -1; }
    return (int64_t)st.st_size;
}
DWORD GetFileSize(HANDLE h, DWORD* hi)
{
    int64_t s = file_size(h);
    if (s < 0) return 0xFFFFFFFFu;
    if (hi) *hi = (DWORD)(s >> 32);
    return (DWORD)s;
}
BOOL GetFileSizeEx(HANDLE h, LARGE_INTEGER* out)
{
    int64_t s = file_size(h);
    if (s < 0) return 0;
    out->q = s;
    return 1;
}
BOOL SetEndOfFile(HANDLE h)
{
    File* f = (File*)plat_obj_get(h, H_FILE);
    if (!f) return 0;
    off_t pos = lseek(f->fd, 0, SEEK_CUR);
    return ftruncate(f->fd, pos) == 0;
}

typedef struct { uint32_t lo, hi; } FILETIME;
static void unix_to_filetime(time_t t, FILETIME* ft)
{
    uint64_t v = (uint64_t)t * 10000000ull + 116444736000000000ull;
    ft->lo = (uint32_t)v;
    ft->hi = (uint32_t)(v >> 32);
}
BOOL GetFileTime(HANDLE h, FILETIME* c, FILETIME* a, FILETIME* w)
{
    File* f = (File*)plat_obj_get(h, H_FILE);
    struct stat st;
    if (!f || fstat(f->fd, &st)) return 0;
    if (c) unix_to_filetime(st.st_mtime, c);
    if (a) unix_to_filetime(st.st_mtime, a);
    if (w) unix_to_filetime(st.st_mtime, w);
    return 1;
}

/* ---------------- names ---------------- */
static DWORD attrs_of(const struct stat* st)
{
    if (S_ISDIR(st->st_mode)) return FILE_ATTRIBUTE_DIRECTORY;
    return (st->st_mode & 0200) ? FILE_ATTRIBUTE_ARCHIVE : FILE_ATTRIBUTE_READONLY | FILE_ATTRIBUTE_ARCHIVE;
}

DWORD GetFileAttributesA(const char* name)
{
    char path[512];
    struct stat st;
    if (!plat_map_path(name, path, sizeof path)) return INVALID_FILE_ATTRIBUTES;
    size_t l = strlen(path);
    if (l > 1 && path[l - 1] == '/') path[l - 1] = 0;
    if (stat(path, &st)) { plat_set_error(errno_to_win32(errno)); return INVALID_FILE_ATTRIBUTES; }
    return attrs_of(&st);
}

int _access(const char* name, int mode)
{
    (void)mode;
    return GetFileAttributesA(name) == INVALID_FILE_ATTRIBUTES ? -1 : 0;
}

BOOL CreateDirectoryA(const char* name, void* sa)
{
    (void)sa;
    char path[512];
    if (!plat_map_path(name, path, sizeof path)) return 0;
    if (mkdir(path, 0777)) { plat_set_error(errno == EEXIST ? ERROR_ALREADY_EXISTS : errno_to_win32(errno)); return 0; }
    return 1;
}

BOOL DeleteFileA(const char* name)
{
    char path[512];
    if (!plat_map_path(name, path, sizeof path)) return 0;
    if (unlink(path)) { plat_set_error(errno_to_win32(errno)); return 0; }
    return 1;
}

BOOL MoveFileA(const char* from, const char* to)
{
    char a[512], b[512];
    if (!plat_map_path(from, a, sizeof a) || !plat_map_path(to, b, sizeof b)) return 0;
    if (rename(a, b)) { plat_set_error(errno_to_win32(errno)); return 0; }
    return 1;
}

BOOL CopyFileA(const char* from, const char* to, BOOL fail_if_exists)
{
    char a[512], b[512];
    if (!plat_map_path(from, a, sizeof a) || !plat_map_path(to, b, sizeof b)) return 0;
    int in = open(a, O_RDONLY | O_BINARY);
    if (in < 0) { plat_set_error(errno_to_win32(errno)); return 0; }
    int out = open(b, O_WRONLY | O_CREAT | O_BINARY | (fail_if_exists ? O_EXCL : O_TRUNC), 0666);
    if (out < 0) { plat_set_error(errno_to_win32(errno)); close(in); return 0; }
    static char buf[64 * 1024];   /* game code copies saves from one thread */
    ssize_t k;
    int ok = 1;
    while ((k = read(in, buf, sizeof buf)) > 0)
        if (write(out, buf, (size_t)k) != k) { ok = 0; break; }
    close(in);
    close(out);
    return ok && k == 0;
}

DWORD GetCurrentDirectoryA(DWORD n, char* buf)
{
    size_t l = strlen(FAKE_CWD);
    if (!buf || n <= l) return (DWORD)(l + 1);
    memcpy(buf, FAKE_CWD, l + 1);
    return (DWORD)l;
}
BOOL SetCurrentDirectoryA(const char* p) { plat_log("SetCurrentDirectoryA(%s): ignored\n", p ? p : "(null)"); return 1; }

DWORD GetModuleFileNameA(void* module, char* buf, DWORD n)
{
    (void)module;
    const char* exe = FAKE_CWD "\\FalloutNV.exe";
    size_t l = strlen(exe);
    if (!n) return 0;
    if (n <= l) { memcpy(buf, exe, n - 1); buf[n - 1] = 0; plat_set_error(122); return n; }
    memcpy(buf, exe, l + 1);
    return (DWORD)l;
}

/* ---------------- FindFirstFileA ---------------- */
typedef struct {
    DWORD dwFileAttributes;
    FILETIME ftCreationTime, ftLastAccessTime, ftLastWriteTime;
    DWORD nFileSizeHigh, nFileSizeLow, dwReserved0, dwReserved1;
    char cFileName[260];
    char cAlternateFileName[14];
} WIN32_FIND_DATAA;
_Static_assert(sizeof(WIN32_FIND_DATAA) == 320, "WIN32_FIND_DATAA");

typedef struct { plat_obj o; DIR* dir; char dirpath[512]; char pattern[260]; } Find;
static void destroy_find(plat_obj* o) { if (((Find*)o)->dir) closedir(((Find*)o)->dir); }

static int next_match(Find* f, WIN32_FIND_DATAA* fd)
{
    struct dirent* e;
    while ((e = readdir(f->dir)))
    {
        if (!plat_wildcard(f->pattern, e->d_name)) continue;
        char full[1600];
        struct stat st;
        snprintf(full, sizeof full, "%s/%s", f->dirpath, e->d_name);
        memset(fd, 0, sizeof *fd);
        if (stat(full, &st) == 0)
        {
            fd->dwFileAttributes = attrs_of(&st);
            fd->nFileSizeLow = (DWORD)st.st_size;
            fd->nFileSizeHigh = (DWORD)((uint64_t)st.st_size >> 32);
            unix_to_filetime(st.st_mtime, &fd->ftLastWriteTime);
            fd->ftCreationTime = fd->ftLastAccessTime = fd->ftLastWriteTime;
        }
        else
            fd->dwFileAttributes = FILE_ATTRIBUTE_NORMAL;
        snprintf(fd->cFileName, sizeof fd->cFileName, "%.259s", e->d_name);
        return 1;
    }
    return 0;
}

HANDLE FindFirstFileA(const char* spec, WIN32_FIND_DATAA* fd)
{
    char path[512];
    if (!plat_map_path(spec, path, sizeof path)) return INVALID_HANDLE_VALUE;
    Find* f = (Find*)plat_obj_new(H_FIND, sizeof(Find), destroy_find);
    if (!f) return INVALID_HANDLE_VALUE;
    char* slash = strrchr(path, '/');
    if (slash) { *slash = 0; snprintf(f->dirpath, sizeof f->dirpath, "%s", path); snprintf(f->pattern, sizeof f->pattern, "%s", slash + 1); }
    else { snprintf(f->dirpath, sizeof f->dirpath, "."); snprintf(f->pattern, sizeof f->pattern, "%.250s", path); }
    f->dir = opendir(f->dirpath);
    {   /* low-volume diagnostic: which directories the game scans and whether they open */
        static int logged;
        if (logged++ < 20)
            plat_log("find: %s (mapped %s) dir=%s\n", spec, path, f->dir ? "ok" : "FAILED");
    }
    if (!f->dir || !next_match(f, fd))
    {
        plat_obj_unref(&f->o);
        plat_set_error(ERROR_FILE_NOT_FOUND);
        return INVALID_HANDLE_VALUE;
    }
    return f;
}

BOOL FindNextFileA(HANDLE h, WIN32_FIND_DATAA* fd)
{
    Find* f = (Find*)plat_obj_get(h, H_FIND);
    if (!f) return 0;
    if (!next_match(f, fd)) { plat_set_error(ERROR_NO_MORE_FILES); return 0; }
    return 1;
}

BOOL FindClose(HANDLE h)
{
    Find* f = (Find*)plat_obj_get(h, H_FIND);
    if (!f) return 0;
    plat_obj_unref(&f->o);
    return 1;
}

/* ---------------- INI files (GetPrivateProfile*) ----------------
 * The game reads thousands of settings at start-up, so each file is parsed once and kept until it
 * changes (size + mtime) or we write it. */
typedef struct { char* section; char* key; char* value; } IniEntry;   /* key NULL: a section line */
typedef struct Ini { struct Ini* next; char path[512]; off_t size; time_t mtime; IniEntry* e; int n; } Ini;
static Ini* s_inis;
static os_lock s_ini_lock;
static int s_ini_ready;

static char* trim(char* s)
{
    while (*s == ' ' || *s == '\t') ++s;
    char* e = s + strlen(s);
    while (e > s && (e[-1] == ' ' || e[-1] == '\t' || e[-1] == '\r' || e[-1] == '\n')) *--e = 0;
    return s;
}

static void ini_free(Ini* f)
{
    for (int i = 0; i < f->n; ++i) { free(f->e[i].section); free(f->e[i].key); free(f->e[i].value); }
    free(f->e);
    f->e = NULL;
    f->n = 0;
}

static void ini_add(Ini* f, const char* sec, const char* key, const char* val)
{
    if (!(f->n & 63)) f->e = (IniEntry*)realloc(f->e, (f->n + 64) * sizeof(IniEntry));
    IniEntry* e = &f->e[f->n++];
    e->section = strdup(sec);
    e->key = key ? strdup(key) : NULL;
    e->value = val ? strdup(val) : NULL;
}

static Ini* ini_load(const char* path)   /* with s_ini_lock held; NULL if the file is missing */
{
    struct stat st;
    Ini* f;
    for (f = s_inis; f; f = f->next)
        if (!strcmp(f->path, path)) break;
    if (stat(path, &st)) { if (f) ini_free(f); return NULL; }
    if (f && f->size == st.st_size && f->mtime == st.st_mtime && f->e) return f;
    if (!f)
    {
        f = (Ini*)calloc(1, sizeof *f);
        snprintf(f->path, sizeof f->path, "%.250s", path);
        f->next = s_inis;
        s_inis = f;
    }
    ini_free(f);
    f->size = st.st_size;
    f->mtime = st.st_mtime;
    FILE* fp = fopen(path, "rb");
    if (!fp) return NULL;
    char line[2048], section[256] = "";
    while (fgets(line, sizeof line, fp))
    {
        char* s = trim(line);
        if (!*s || *s == ';' || *s == '#') continue;
        if (*s == '[')
        {
            char* e = strchr(s, ']');
            if (e) *e = 0;
            snprintf(section, sizeof section, "%s", trim(s + 1));
            ini_add(f, section, NULL, NULL);
            continue;
        }
        char* eq = strchr(s, '=');
        if (!eq) continue;
        *eq = 0;
        char* v = trim(eq + 1);
        size_t vl = strlen(v);
        if (vl >= 2 && (v[0] == '"' || v[0] == '\'') && v[vl - 1] == v[0]) { v[vl - 1] = 0; ++v; }
        ini_add(f, section, trim(s), v);
    }
    fclose(fp);
    if (!f->e) f->e = (IniEntry*)calloc(1, sizeof(IniEntry));   /* parsed, empty */
    return f;
}

static int map_ini(const char* file, char* path, size_t n)
{
    if (!file) return 0;
    const char* mg = file;   /* "...\\My Games\\FalloutNV\\Fallout.ini" -> "<root>/My Games/FalloutNV/Fallout.ini" */
    while (*mg && strncasecmp(mg, "\\My Games\\", 10)) ++mg;
    if (*mg) file = mg + 1;
    else if (!strchr(file, '\\') && !strchr(file, '/')) { /* bare name: Windows looks in the Windows folder */ }
    return plat_map_path(file, path, n);
}

/* copies a double-NUL-terminated list; returns Win32's count */
static DWORD put_list(char* out, DWORD size, const char** items, int n)
{
    if (size < 2) { if (size) out[0] = 0; return 0; }
    DWORD o = 0;
    for (int i = 0; i < n; ++i)
    {
        size_t l = strlen(items[i]);
        if (o + l + 2 > size)   /* truncated: Win32 returns size - 2 */
        {
            size_t k = size - 2 - o;
            memcpy(out + o, items[i], k);
            o += (DWORD)k;
            out[o] = 0;
            out[o + 1] = 0;
            return size - 2;
        }
        memcpy(out + o, items[i], l + 1);
        o += (DWORD)l + 1;
    }
    out[o] = 0;
    return o;
}

static DWORD put_str(char* out, DWORD size, const char* s)
{
    if (!size) return 0;
    size_t l = strlen(s);
    if (l >= size) l = size - 1;
    memcpy(out, s, l);
    out[l] = 0;
    return (DWORD)l;
}

DWORD GetPrivateProfileStringA(const char* sec, const char* key, const char* def, char* out, DWORD size, const char* file)
{
    char path[512], dbuf[1024];
    snprintf(dbuf, sizeof dbuf, "%s", def ? def : "");
    char* d = dbuf + strlen(dbuf);
    while (d > dbuf && d[-1] == ' ') *--d = 0;   /* Win32 drops trailing blanks of the default */
    if (!s_ini_ready) { os_lock_init(&s_ini_lock); s_ini_ready = 1; }
    if (!map_ini(file, path, sizeof path)) return put_str(out, size, dbuf);
    os_lock_acquire(&s_ini_lock);
    Ini* f = ini_load(path);
    DWORD r;
    if (!f) { os_lock_release(&s_ini_lock); return put_str(out, size, dbuf); }
    const char* list[1024];
    int n = 0;
    if (!sec)   /* all section names */
    {
        for (int i = 0; i < f->n && n < 1024; ++i)
            if (!f->e[i].key && f->e[i].section) list[n++] = f->e[i].section;
        r = put_list(out, size, list, n);
    }
    else if (!key)   /* all keys of a section */
    {
        for (int i = 0; i < f->n && n < 1024; ++i)
            if (f->e[i].key && !strcasecmp(f->e[i].section, sec)) list[n++] = f->e[i].key;
        r = put_list(out, size, list, n);
    }
    else
    {
        const char* v = dbuf;
        for (int i = 0; i < f->n; ++i)   /* the first one wins, as in Win32 */
            if (f->e[i].key && !strcasecmp(f->e[i].key, key) && !strcasecmp(f->e[i].section, sec)) { v = f->e[i].value; break; }
        r = put_str(out, size, v);
    }
    os_lock_release(&s_ini_lock);
    return r;
}

unsigned int GetPrivateProfileIntA(const char* sec, const char* key, int def, const char* file)
{
    char buf[64];
    if (!GetPrivateProfileStringA(sec, key, "", buf, sizeof buf, file)) return (unsigned int)def;
    char* s = buf;
    int neg = 0;
    if (*s == '-') { neg = 1; ++s; } else if (*s == '+') ++s;
    if (*s < '0' || *s > '9') return 0;   /* Win32: a non-number value gives 0 */
    unsigned long v = (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) ? strtoul(s + 2, NULL, 16) : strtoul(s, NULL, 10);
    return (unsigned int)(neg ? -(long)v : (long)v);
}

BOOL WritePrivateProfileStringA(const char* sec, const char* key, const char* val, const char* file)
{
    char path[512];
    if (!sec || !map_ini(file, path, sizeof path)) return 0;
    if (!s_ini_ready) { os_lock_init(&s_ini_lock); s_ini_ready = 1; }
    os_lock_acquire(&s_ini_lock);
    Ini* f = ini_load(path);
    /* rewrite the file from the parsed entries (comments are lost, as in a fresh FalloutPrefs.ini) */
    Ini tmp = { 0 };
    int found = 0, in_sec = 0, sec_seen = 0;
    for (int i = 0; f && i < f->n; ++i)
    {
        IniEntry* e = &f->e[i];
        if (!e->section) continue;
        int this_sec = !strcasecmp(e->section, sec);
        if (!e->key)
        {
            if (in_sec && !found && key && val) { ini_add(&tmp, sec, key, val); found = 1; }
            in_sec = this_sec;
            if (this_sec) sec_seen = 1;
            if (this_sec && !key) continue;   /* delete the section */
            ini_add(&tmp, e->section, NULL, NULL);
            continue;
        }
        if (this_sec && !key) continue;
        if (this_sec && !strcasecmp(e->key, key))
        {
            if (!found && val) ini_add(&tmp, e->section, e->key, val);
            found = 1;
            continue;
        }
        ini_add(&tmp, e->section, e->key, e->value);
    }
    if (!found && key && val)
    {
        if (!sec_seen || !in_sec) ini_add(&tmp, sec, NULL, NULL);
        ini_add(&tmp, sec, key, val);
    }
    FILE* fp = fopen(path, "wb");
    BOOL ok = fp != NULL;
    for (int i = 0; fp && i < tmp.n; ++i)
    {
        if (!tmp.e[i].key) fprintf(fp, "%s[%s]\r\n", i ? "\r\n" : "", tmp.e[i].section);
        else fprintf(fp, "%s=%s\r\n", tmp.e[i].key, tmp.e[i].value);
    }
    if (fp) fclose(fp);
    ini_free(&tmp);
    if (f) ini_free(f);   /* reparsed on the next read */
    os_lock_release(&s_ini_lock);
    if (!ok) plat_set_error(ERROR_ACCESS_DENIED);
    return ok;
}
