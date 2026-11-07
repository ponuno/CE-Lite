/* test_plat.c: host tests of the Win32 layer (os_posix backend). */
#define _GNU_SOURCE
#ifdef __3DS__
#include <3ds.h>
#endif
#include <dirent.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include "../src/plat.h"

static int g_fail, g_checks;
static FILE* g_out;   /* the summary: stdout + a file */
static void say(const char* fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    vprintf(fmt, ap);
    va_end(ap);
    if (g_out) { va_start(ap, fmt); vfprintf(g_out, fmt, ap); va_end(ap); fflush(g_out); }
}
#define CHECK(c) do { ++g_checks; if (!(c)) { ++g_fail; say("FAIL line %d: %s\n", __LINE__, #c); } } while (0)

/* the exe's TLS image: dataextract defines it in fnv_data.o */
__thread char __fnv_tls_begin[64];
/* the game's operator delete (compiled game code in the real build) */
void __fnv_F_00401030(void* p) { free(p); }

/* ---- declarations of the layer's Win32 functions (as the game declares them) ---- */
typedef union { struct { uint32_t lo; int32_t hi; } u; int64_t q; } LARGE_INTEGER;
void InitializeCriticalSection(void*); void EnterCriticalSection(void*); void LeaveCriticalSection(void*);
BOOL TryEnterCriticalSection(void*); void DeleteCriticalSection(void*);
int32_t InterlockedIncrement(volatile int32_t*); int32_t InterlockedDecrement(volatile int32_t*);
int32_t InterlockedCompareExchange(volatile int32_t*, int32_t, int32_t); int32_t InterlockedExchangeAdd(volatile int32_t*, int32_t);
HANDLE CreateEventA(void*, BOOL, BOOL, const char*); BOOL SetEvent(HANDLE); BOOL ResetEvent(HANDLE);
HANDLE CreateSemaphoreA(void*, int32_t, int32_t, const char*); BOOL ReleaseSemaphore(HANDLE, int32_t, int32_t*);
DWORD WaitForSingleObject(HANDLE, DWORD); DWORD WaitForMultipleObjects(DWORD, const HANDLE*, BOOL, DWORD);
BOOL CloseHandle(HANDLE);
HANDLE CreateThread(void*, size_t, DWORD (*)(void*), void*, DWORD, DWORD*); DWORD ResumeThread(HANDLE);
BOOL GetExitCodeThread(HANDLE, DWORD*); void ExitThread(DWORD); DWORD GetCurrentThreadId(void); void Sleep(DWORD);
DWORD TlsAlloc(void); void* TlsGetValue(DWORD); BOOL TlsSetValue(DWORD, void*);
unsigned long __fnv_readfsdword(unsigned long);
BOOL QueryPerformanceCounter(LARGE_INTEGER*); BOOL QueryPerformanceFrequency(LARGE_INTEGER*); DWORD GetTickCount(void);
typedef struct { uint16_t wYear, wMonth, wDayOfWeek, wDay, wHour, wMinute, wSecond, wMilliseconds; } SYSTEMTIME;
typedef struct { uint32_t lo, hi; } FILETIME;
BOOL FileTimeToSystemTime(const FILETIME*, SYSTEMTIME*);
void* VirtualAlloc(void*, size_t, DWORD, DWORD); BOOL VirtualFree(void*, size_t, DWORD);
HANDLE CreateFileA(const char*, DWORD, DWORD, void*, DWORD, DWORD, HANDLE);
BOOL ReadFile(HANDLE, void*, DWORD, DWORD*, void*); BOOL WriteFile(HANDLE, const void*, DWORD, DWORD*, void*);
DWORD SetFilePointer(HANDLE, int32_t, int32_t*, DWORD); BOOL SetFilePointerEx(HANDLE, LARGE_INTEGER, LARGE_INTEGER*, DWORD);
DWORD GetFileSize(HANDLE, DWORD*); DWORD GetFileAttributesA(const char*); BOOL CreateDirectoryA(const char*, void*);
BOOL DeleteFileA(const char*); DWORD GetLastError(void); DWORD GetCurrentDirectoryA(DWORD, char*);
typedef struct { DWORD a; FILETIME c, x, w; DWORD sh, sl, r0, r1; char name[260]; char alt[14]; } FINDDATA;
HANDLE FindFirstFileA(const char*, FINDDATA*); BOOL FindNextFileA(HANDLE, FINDDATA*); BOOL FindClose(HANDLE);
DWORD GetPrivateProfileStringA(const char*, const char*, const char*, char*, DWORD, const char*);
unsigned int GetPrivateProfileIntA(const char*, const char*, int, const char*);
BOOL WritePrivateProfileStringA(const char*, const char*, const char*, const char*);
void* __RTDynamicCast(void*, int32_t, void*, void*, BOOL);
int _snprintf(char*, size_t, const char*, ...); int __fnv_F_00ec623a(char*, const char*, ...);
void __fnv_F_00ecada6(unsigned); int __fnv_F_00ecadb8(void); int __fnv_F_00ec65a6(char*, size_t, const char*);
int _sprintf_s(char*, size_t, const char*, ...);
int _splitpath_s(const char*, char*, size_t, char*, size_t, char*, size_t, char*, size_t);
int _makepath_s(char*, size_t, const char*, const char*, const char*, const char*);

/* ---------------- sync ---------------- */
static char g_cs[24];
static volatile int32_t g_counter;
static int g_plain;

static DWORD cs_worker(void* p)
{
    (void)p;
    for (int i = 0; i < 20000; ++i)
    {
        EnterCriticalSection(g_cs);
        EnterCriticalSection(g_cs);   /* recursive */
        ++g_plain;
        LeaveCriticalSection(g_cs);
        LeaveCriticalSection(g_cs);
        InterlockedIncrement(&g_counter);
    }
    return 7;
}

static void test_sync(void)
{
    InitializeCriticalSection(g_cs);
    HANDLE t[4];
    for (int i = 0; i < 4; ++i) t[i] = CreateThread(NULL, 0, cs_worker, NULL, 0, NULL);
    CHECK(WaitForMultipleObjects(4, t, 1, INFINITE) == WAIT_OBJECT_0);
    CHECK(g_plain == 80000);
    CHECK(g_counter == 80000);
    DWORD code = 0;
    CHECK(GetExitCodeThread(t[0], &code) && code == 7);
    for (int i = 0; i < 4; ++i) CloseHandle(t[i]);
    CHECK(TryEnterCriticalSection(g_cs));
    CHECK(*(int32_t*)(g_cs + 8) == 1);                       /* RecursionCount */
    CHECK(*(uint32_t*)(g_cs + 12) == GetCurrentThreadId());  /* OwningThread */
    LeaveCriticalSection(g_cs);
    CHECK(*(uint32_t*)(g_cs + 12) == 0);
    CHECK(*(int32_t*)(g_cs + 4) == -1);                      /* LockCount: free */

    volatile int32_t v = 5;
    CHECK(InterlockedCompareExchange(&v, 9, 5) == 5 && v == 9);
    CHECK(InterlockedCompareExchange(&v, 1, 5) == 9 && v == 9);
    CHECK(InterlockedExchangeAdd(&v, 3) == 9 && v == 12);
    CHECK(InterlockedDecrement(&v) == 11);

    HANDLE ea = CreateEventA(NULL, 0, 0, NULL), em = CreateEventA(NULL, 1, 1, NULL);
    CHECK(WaitForSingleObject(ea, 0) == WAIT_TIMEOUT);
    CHECK(WaitForSingleObject(ea, 20) == WAIT_TIMEOUT);
    SetEvent(ea);
    CHECK(WaitForSingleObject(ea, 0) == WAIT_OBJECT_0);
    CHECK(WaitForSingleObject(ea, 0) == WAIT_TIMEOUT);   /* auto reset */
    CHECK(WaitForSingleObject(em, 0) == WAIT_OBJECT_0);
    CHECK(WaitForSingleObject(em, 0) == WAIT_OBJECT_0);   /* manual stays set */
    ResetEvent(em);
    CHECK(WaitForSingleObject(em, 0) == WAIT_TIMEOUT);
    HANDLE pair[2] = { ea, em };
    SetEvent(em);
    CHECK(WaitForMultipleObjects(2, pair, 0, 0) == WAIT_OBJECT_0 + 1);
    CHECK(WaitForMultipleObjects(2, pair, 1, 0) == WAIT_TIMEOUT);
    SetEvent(ea);
    CHECK(WaitForMultipleObjects(2, pair, 1, 0) == WAIT_OBJECT_0);
    CHECK(WaitForSingleObject(ea, 0) == WAIT_TIMEOUT);   /* consumed by wait-all */

    HANDLE s = CreateSemaphoreA(NULL, 2, 3, NULL);
    CHECK(WaitForSingleObject(s, 0) == WAIT_OBJECT_0);
    CHECK(WaitForSingleObject(s, 0) == WAIT_OBJECT_0);
    CHECK(WaitForSingleObject(s, 0) == WAIT_TIMEOUT);
    int32_t prev = -1;
    CHECK(ReleaseSemaphore(s, 3, &prev) && prev == 0);
    CHECK(!ReleaseSemaphore(s, 1, NULL));   /* over max */
    CloseHandle(ea); CloseHandle(em); CloseHandle(s);
}

/* ---------------- threads, TLS ---------------- */
static DWORD g_slot;
static HANDLE g_go;
static DWORD tls_worker(void* p)
{
    TlsSetValue(g_slot, p);
    __fnv_tls_begin[0] = (char)(uintptr_t)p;
    char** arr = (char**)__fnv_readfsdword(0x2c);
    if (arr[0] != __fnv_tls_begin) return 100;
    WaitForSingleObject(g_go, INFINITE);
    if (TlsGetValue(g_slot) != p || __fnv_tls_begin[0] != (char)(uintptr_t)p) return 101;
    if ((uintptr_t)p == 3) ExitThread(55);
    return (DWORD)(uintptr_t)p;
}

static void test_threads(void)
{
    g_slot = TlsAlloc();
    CHECK(g_slot != 0xFFFFFFFFu);
    g_go = CreateEventA(NULL, 1, 0, NULL);
    DWORD tid = 0;
    HANDLE a = CreateThread(NULL, 0, tls_worker, (void*)1, 0, NULL);
    HANDLE b = CreateThread(NULL, 0, tls_worker, (void*)2, 4 /* CREATE_SUSPENDED */, &tid);
    HANDLE c = CreateThread(NULL, 0, tls_worker, (void*)3, 0, NULL);
    CHECK(tid != 0);
    Sleep(30);
    DWORD code = 0;
    CHECK(GetExitCodeThread(b, &code) && code == 259);   /* still active (not started) */
    CHECK(ResumeThread(b) == 1);
    TlsSetValue(g_slot, (void*)9);
    SetEvent(g_go);
    HANDLE all[3] = { a, b, c };
    CHECK(WaitForMultipleObjects(3, all, 1, 5000) == WAIT_OBJECT_0);
    GetExitCodeThread(a, &code); CHECK(code == 1);
    GetExitCodeThread(b, &code); CHECK(code == 2);
    GetExitCodeThread(c, &code); CHECK(code == 55);
    CHECK(TlsGetValue(g_slot) == (void*)9);
    CloseHandle(a); CloseHandle(b); CloseHandle(c); CloseHandle(g_go);
}

/* ---------------- time ---------------- */
static void test_time(void)
{
    LARGE_INTEGER f, c1, c2;
    CHECK(QueryPerformanceFrequency(&f) && f.q > 0);
    QueryPerformanceCounter(&c1);
    DWORD t1 = GetTickCount();
    Sleep(50);
    QueryPerformanceCounter(&c2);
    DWORD dt = GetTickCount() - t1;
    CHECK(c2.q > c1.q);
    CHECK(dt >= 45 && dt < 500);
    /* 2026-11-06 12:34:56.789 UTC (a Friday) */
    uint64_t unix_ms = 1793968496789ull;
    uint64_t ft = unix_ms * 10000ull + 116444736000000000ull;
    FILETIME x = { (uint32_t)ft, (uint32_t)(ft >> 32) };
    SYSTEMTIME st;
    FileTimeToSystemTime(&x, &st);
    CHECK(st.wYear == 2026 && st.wMonth == 11 && st.wDay == 6);
    CHECK(st.wHour == 12 && st.wMinute == 34 && st.wSecond == 56 && st.wMilliseconds == 789);
    CHECK(st.wDayOfWeek == 5);
}

/* ---------------- virtual memory ---------------- */
static void test_vm(void)
{
    char* r = (char*)VirtualAlloc(NULL, 1 << 20, 0x2000 /* RESERVE */, 4);
    CHECK(r && ((uintptr_t)r & 0xFFFF) == 0);
    CHECK(VirtualAlloc(r + 8192, 100, 0x1000, 4) == r + 8192);
    r[8192] = 42;
    CHECK(VirtualAlloc(r + 4096, 3 * 4096, 0x1000, 4) == r + 4096);   /* overlaps committed pages */
    CHECK(r[8192] == 42 && r[4096] == 0 && r[4 * 4096 - 1] == 0);
    CHECK(VirtualFree(r + 8192, 4096, 0x4000 /* DECOMMIT */));
    CHECK(VirtualAlloc(r + 8192, 4096, 0x1000, 4) == r + 8192);
    CHECK(r[8192] == 0);   /* fresh page */
    CHECK(!VirtualFree(r + 4096, 0, 0x8000));   /* release must name the base */
    CHECK(VirtualFree(r, 0, 0x8000));
    char* q = (char*)VirtualAlloc(NULL, 10000, 0x3000, 4);
    CHECK(q && q[9999] == 0);
    q[9999] = 1;
    CHECK(VirtualFree(q, 0, 0x8000));
}

/* ---------------- files, INI ---------------- */
static char g_root[256];
static void put(const char* rel, const char* text)
{
    char p[512];
    snprintf(p, sizeof p, "%s%s", g_root, rel);
    FILE* f = fopen(p, "wb");
    fputs(text, f);
    fclose(f);
}

static void test_files(void)
{
    char p[512];
    snprintf(p, sizeof p, "%sData", g_root); mkdir(p, 0777);
    snprintf(p, sizeof p, "%sData/Meshes", g_root); mkdir(p, 0777);
    put("Data/FalloutNV.esm", "TES4 header bytes");
    put("Data/Meshes/Box.nif", "nif");

    char path[512];
    CHECK(plat_map_path("Data\\Meshes\\box.NIF", path, sizeof path));
#ifndef __3DS__
    snprintf(p, sizeof p, "%sData/Meshes/Box.nif", g_root);
    CHECK(!strcmp(path, p));   /* case fixed per component (the SD card ignores case anyway) */
#endif
    HANDLE hc = CreateFileA("DATA\\meshes\\BOX.nif", 0x80000000u, 1, NULL, 3, 0, NULL);
    CHECK(hc != INVALID_HANDLE_VALUE);
    CloseHandle(hc);
    CHECK(plat_map_path("C:\\FNV\\Data\\FalloutNV.esm", path, sizeof path));
    snprintf(p, sizeof p, "%sData/FalloutNV.esm", g_root);
    CHECK(!strcmp(path, p));
    CHECK(plat_map_path("D:\\Steam\\Fallout New Vegas\\Data\\FalloutNV.esm", path, sizeof path) && !strcmp(path, p));
    char cwd[64];
    CHECK(GetCurrentDirectoryA(sizeof cwd, cwd) == 6 && !strcmp(cwd, "C:\\FNV"));

    HANDLE h = CreateFileA("data\\falloutnv.esm", 0x80000000u, 1, NULL, 3, 0x80, NULL);
    CHECK(h != INVALID_HANDLE_VALUE);
    char buf[64] = { 0 };
    DWORD n = 0;
    CHECK(ReadFile(h, buf, 4, &n, NULL) && n == 4 && !memcmp(buf, "TES4", 4));
    CHECK(GetFileSize(h, NULL) == 17);
    CHECK(SetFilePointer(h, -5, NULL, 2 /* END */) == 12);
    CHECK(ReadFile(h, buf, 64, &n, NULL) && n == 5 && !memcmp(buf, "bytes", 5));
    CHECK(ReadFile(h, buf, 64, &n, NULL) && n == 0);   /* EOF: success, 0 bytes */
    struct { uintptr_t i, ih; DWORD off, offh; HANDLE ev; } ov = { 0, 0, 5, 0, NULL };
    CHECK(ReadFile(h, buf, 6, &n, &ov) && !memcmp(buf, "header", 6));
    LARGE_INTEGER d, pos; d.q = 0;
    CHECK(SetFilePointerEx(h, d, &pos, 1) && pos.q == 11);
    CloseHandle(h);

    CHECK(CreateFileA("Data\\nothere.esp", 0x80000000u, 1, NULL, 3, 0, NULL) == INVALID_HANDLE_VALUE);
    CHECK(GetLastError() == ERROR_FILE_NOT_FOUND);
    h = CreateFileA("Data\\new.txt", 0xC0000000u, 0, NULL, 2 /* CREATE_ALWAYS */, 0, NULL);
    CHECK(h != INVALID_HANDLE_VALUE && WriteFile(h, "abc", 3, &n, NULL) && n == 3);
    CloseHandle(h);
    CHECK(GetFileAttributesA("Data\\new.txt") == 0x20);
    CHECK(GetFileAttributesA("Data\\Meshes") == 0x10);
    CHECK(GetFileAttributesA("Data\\none") == 0xFFFFFFFFu);
    CHECK(DeleteFileA("Data\\new.txt") && GetFileAttributesA("Data\\new.txt") == 0xFFFFFFFFu);
    CHECK(CreateDirectoryA("Data\\Sub", NULL) && !CreateDirectoryA("Data\\Sub", NULL) && GetLastError() == ERROR_ALREADY_EXISTS);

    FINDDATA fd;
    h = FindFirstFileA("Data\\*.es?", &fd);
    CHECK(h != INVALID_HANDLE_VALUE && !strcmp(fd.name, "FalloutNV.esm") && fd.sl == 17);
    CHECK(!FindNextFileA(h, &fd) && GetLastError() == ERROR_NO_MORE_FILES);
    FindClose(h);
    CHECK(FindFirstFileA("Data\\*.bsa", &fd) == INVALID_HANDLE_VALUE);
    CHECK(plat_wildcard("*.*", "x") && plat_wildcard("Fallout*.ini", "FALLOUT_default.ini") && !plat_wildcard("*.esp", "a.esm"));
    CHECK(plat_wildcard("name.*", "name") && plat_wildcard("?.txt", "a.txt") && !plat_wildcard("?.txt", "ab.txt"));

    put("Fallout.ini", "; comment\r\n[General]\r\nsLanguage=ENGLISH\r\niNumHWThreads = 2 \r\nsQuoted=\"a b\"\r\n"
                       "[Display]\r\niSize W=400\r\nfGamma=1.0000\r\n[General]\r\nsLanguage=DUP\r\n");
    char v[64];
    CHECK(GetPrivateProfileStringA("General", "sLanguage", "x", v, sizeof v, ".\\Fallout.ini") == 7 && !strcmp(v, "ENGLISH"));
    CHECK(GetPrivateProfileStringA("general", "SQUOTED", "", v, sizeof v, ".\\Fallout.ini") && !strcmp(v, "a b"));
    CHECK(GetPrivateProfileStringA("General", "missing", "def  ", v, sizeof v, ".\\Fallout.ini") == 3 && !strcmp(v, "def"));
    CHECK(GetPrivateProfileStringA("General", "sLanguage", "", v, 4, ".\\Fallout.ini") == 3 && !strcmp(v, "ENG"));
    CHECK(GetPrivateProfileIntA("General", "iNumHWThreads", 9, ".\\Fallout.ini") == 2);
    CHECK(GetPrivateProfileIntA("Display", "iSize W", 0, "Fallout.ini") == 400);
    CHECK(GetPrivateProfileIntA("Display", "nope", -3, "Fallout.ini") == (unsigned)-3);
    DWORD k = GetPrivateProfileStringA(NULL, NULL, "", v, sizeof v, "Fallout.ini");
    CHECK(k == 24 && !strcmp(v, "General") && !strcmp(v + 8, "Display") && !strcmp(v + 16, "General"));
    CHECK(GetPrivateProfileStringA("x", "y", "d", v, sizeof v, "nofile.ini") == 1 && !strcmp(v, "d"));
    CHECK(WritePrivateProfileStringA("Display", "fGamma", "1.5", "Fallout.ini"));
    CHECK(WritePrivateProfileStringA("Audio", "fVol", "0.8", "Fallout.ini"));
    CHECK(GetPrivateProfileStringA("Display", "fGamma", "", v, sizeof v, "Fallout.ini") && !strcmp(v, "1.5"));
    CHECK(GetPrivateProfileStringA("Audio", "fVol", "", v, sizeof v, "Fallout.ini") && !strcmp(v, "0.8"));
    CHECK(GetPrivateProfileIntA("Display", "iSize W", 0, "Fallout.ini") == 400);
    CHECK(GetPrivateProfileStringA("General", "sLanguage", "x", v, sizeof v, "Fallout.ini") && !strcmp(v, "ENGLISH"));
    /* My Games path */
    snprintf(p, sizeof p, "%sMy Games", g_root); mkdir(p, 0777);
    snprintf(p, sizeof p, "%sMy Games/FalloutNV", g_root); mkdir(p, 0777);
    put("My Games/FalloutNV/FalloutPrefs.ini", "[Controls]\nfMouseSensitivity=0.0025\n");
    CHECK(GetPrivateProfileStringA("Controls", "fMouseSensitivity", "", v, sizeof v,
                                   "C:\\Users\\vasya\\Documents\\My Games\\FalloutNV\\FalloutPrefs.ini") && !strcmp(v, "0.0025"));
}

/* ---------------- RTTI ----------------
 * Hand-built MSVC RTTI for: struct A {virtual}; struct B : A; struct C {virtual}; struct D : B, C */
typedef struct { void* vft; void* spare; char name[32]; } TD;
typedef struct { TD* td; DWORD contained; int32_t m, p, v; DWORD attr; } BCD;
typedef struct { DWORD sig, attr, n; BCD** arr; } CHD;
typedef struct { DWORD sig, off, cd; TD* td; CHD* chd; } COL;

static TD tA = { 0, 0, ".?AUA@@" }, tB = { 0, 0, ".?AUB@@" }, tC = { 0, 0, ".?AUC@@" }, tD = { 0, 0, ".?AUD@@" }, tX = { 0, 0, ".?AUX@@" };
static TD tA2 = { 0, 0, ".?AUA@@" };   /* the same class, another copy of its descriptor */

static void test_rtti(void)
{
    /* B : A (single) */
    BCD bB = { &tB, 1, 0, -1, 0, 0 }, bA = { &tA, 0, 0, -1, 0, 0 };
    BCD* arrB[] = { &bB, &bA };
    CHD chdB = { 0, 0, 2, arrB };
    COL colB = { 0, 0, 0, &tB, &chdB };
    void* vtB[2] = { &colB, NULL };
    struct { void** vfp; int x; } objB = { &vtB[1], 1 };
    CHECK(__RTDynamicCast(&objB, 0, &tA, &tB, 0) == &objB);
    CHECK(__RTDynamicCast(&objB, 0, &tB, &tA2, 0) == &objB);   /* by name */
    CHECK(__RTDynamicCast(&objB, 0, &tA, &tX, 0) == NULL);
    CHECK(__RTDynamicCast(NULL, 0, &tA, &tB, 0) == NULL);

    /* D : B, C  layout: [B-vfp][b][C-vfp][c][d]; C at offset 2*ptr */
    size_t off_c = 2 * sizeof(void*);
    BCD dD = { &tD, 3, 0, -1, 0, 0 }, dB = { &tB, 1, 0, -1, 0, 0 }, dA = { &tA, 0, 0, -1, 0, 0 }, dC = { &tC, 0, (int32_t)off_c, -1, 0, 0 };
    BCD* arrD[] = { &dD, &dB, &dA, &dC };
    CHD chdD = { 0, 1 /* multiple inheritance */, 4, arrD };
    COL colD0 = { 0, 0, 0, &tD, &chdD }, colD1 = { 0, (DWORD)off_c, 0, &tD, &chdD };
    void* vtD0[2] = { &colD0, NULL }, *vtD1[2] = { &colD1, NULL };
    struct { void** vfp_b; intptr_t b; void** vfp_c; intptr_t c; intptr_t d; } objD = { &vtD0[1], 0, &vtD1[1], 0, 0 };
    void* asC = &objD.vfp_c;
    CHECK(__RTDynamicCast(asC, 0, &tC, &tD, 0) == &objD);                 /* down-cast */
    CHECK(__RTDynamicCast(asC, 0, &tC, &tA, 0) == &objD);                 /* cross-cast to A (inside B) */
    CHECK(__RTDynamicCast(&objD, 0, &tB, &tC, 0) == asC);                 /* cross-cast B -> C */
    CHECK(__RTDynamicCast(asC, 0, &tC, &tX, 0) == NULL);
}

/* ---------------- static initializers ---------------- */
static int g_init_log[8], g_init_n;
static void ini_a(void) { g_init_log[g_init_n++] = 1; }
static void ini_b(void) { g_init_log[g_init_n++] = 2; }
static void ini_trap(void) { g_init_log[g_init_n++] = 99; }
/* a "trap area" of two words; one table entry points into it */
char __fnv_traps[8];
__asm__(".globl __fnv_traps_end\n.set __fnv_traps_end, __fnv_traps + 8");
void (*const xc_all[5])(void) = { 0, ini_a, (void (*)(void))(__fnv_traps + 4), ini_b, 0 };
#define XS2(x) #x
#define XS(x) XS2(x)
__asm__(".globl __fnv_xc_begin\n.set __fnv_xc_begin, xc_all\n.globl __fnv_xc_end\n.set __fnv_xc_end, xc_all + 5*" XS(__SIZEOF_POINTER__));
static void test_init(void)
{
    (void)ini_trap;
    /* __fnv_xc_end must follow the table: use the address one past it */
    CHECK(plat_run_static_init(0, 5) == 2);
    CHECK(g_init_n == 2 && g_init_log[0] == 1 && g_init_log[1] == 2);
    CHECK(plat_run_static_init(3, 4) == 1 && g_init_log[2] == 2);
}

/* ---------------- CRT ---------------- */
static void test_crt(void)
{
    char b[32];
    CHECK(__fnv_F_00ec623a(b, "%I64d|%I64x|%d", (long long)-5000000000LL, 0x1234567890ULL, 7) > 0 && !strcmp(b, "-5000000000|1234567890|7"));
    memset(b, 'z', sizeof b);
    CHECK(_snprintf(b, 4, "abcdef") == -1 && !memcmp(b, "abcdz", 5));   /* no terminator */
    CHECK(_snprintf(b, 4, "abcd") == 4 && b[4] == 'z');
    CHECK(_snprintf(b, 8, "ab") == 2 && !strcmp(b, "ab"));
    __fnv_F_00ecada6(1);
    CHECK(__fnv_F_00ecadb8() == 41 && __fnv_F_00ecadb8() == 18467 && __fnv_F_00ecadb8() == 6334);   /* MSVC rand() */
    CHECK(__fnv_F_00ec65a6(b, 4, "abc") == 0 && __fnv_F_00ec65a6(b, 3, "abc") != 0 && b[0] == 0);
    CHECK(_sprintf_s(b, sizeof b, "%s-%u", "x", 3u) == 3 && !strcmp(b, "x-3"));
    char dr[4], di[64], fn[32], ex[8];
    CHECK(_splitpath_s("C:\\FNV\\Data\\FalloutNV.esm", dr, 4, di, 64, fn, 32, ex, 8) == 0);
    CHECK(!strcmp(dr, "C:") && !strcmp(di, "\\FNV\\Data\\") && !strcmp(fn, "FalloutNV") && !strcmp(ex, ".esm"));
    char mp[64];
    CHECK(_makepath_s(mp, sizeof mp, "C", "\\FNV\\Data", "x", "esp") == 0 && !strcmp(mp, "C:\\FNV\\Data\\x.esp"));
}

static void rm_tree(const char* dir)
{
    DIR* d = opendir(dir);
    if (!d) return;
    struct dirent* e;
    char p[600];
    while ((e = readdir(d)))
    {
        if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..")) continue;
        snprintf(p, sizeof p, "%s/%s", dir, e->d_name);
        struct stat st;
        if (stat(p, &st) == 0 && S_ISDIR(st.st_mode)) { rm_tree(p); rmdir(p); }
        else unlink(p);
    }
    closedir(d);
}

int main(void)
{
#ifdef __3DS__
    gfxInitDefault();
    consoleInit(GFX_TOP, NULL);
    snprintf(g_root, sizeof g_root, "sdmc:/3ds/fnvplat_test/");
    g_out = fopen("sdmc:/3ds/plattest.txt", "w");
#else
    snprintf(g_root, sizeof g_root, "/tmp/fnvplat_test_%d/", (int)getpid());
#endif
    setvbuf(stdout, NULL, _IONBF, 0);
    say("fnvplat tests\n");
    rm_tree(g_root);
    mkdir(g_root, 0777);
    os_set_game_root(g_root);
    plat_init();
    test_sync();    say("sync: %d checks, %d failed\n", g_checks, g_fail);
    test_threads(); say("threads: %d, %d\n", g_checks, g_fail);
    test_time();    say("time: %d, %d\n", g_checks, g_fail);
    test_vm();      say("vm: %d, %d\n", g_checks, g_fail);
    test_files();   say("files: %d, %d\n", g_checks, g_fail);
    test_rtti();    say("rtti: %d, %d\n", g_checks, g_fail);
    test_init();
    test_crt();
    rm_tree(g_root);
    rmdir(g_root);
    say("%d checks, %d failed\n", g_checks, g_fail);
#ifdef __3DS__
    if (g_out) fclose(g_out);
    printf("\nResult: sdmc:/3ds/plattest.txt\nPress START to exit.\n");
    while (aptMainLoop())
    {
        hidScanInput();
        if (hidKeysDown() & KEY_START) break;
        gspWaitForVBlank();
    }
    gfxExit();
#endif
    return g_fail != 0;
}
