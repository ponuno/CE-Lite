/* timemem.c: time (QueryPerformanceCounter, GetTickCount, rdtsc, system time) and virtual memory. */
#include <string.h>
#include <stdlib.h>
#include "plat.h"

/* ---------------- time ---------------- */
typedef union { struct { uint32_t lo; int32_t hi; } u; int64_t q; } LARGE_INTEGER;

BOOL QueryPerformanceCounter(LARGE_INTEGER* c) { c->q = (int64_t)os_ticks(); return 1; }
BOOL QueryPerformanceFrequency(LARGE_INTEGER* f) { f->q = (int64_t)os_tick_freq(); return 1; }
unsigned long long __fnv_read_ticks64(void) { return os_ticks(); }   /* __rdtsc */

static uint64_t ms_now(void) { return os_ticks() / (os_tick_freq() / 1000); }
DWORD GetTickCount(void) { return (DWORD)ms_now(); }
DWORD timeGetTime(void) { return (DWORD)ms_now(); }
unsigned int timeBeginPeriod(unsigned int p) { (void)p; return 0; }
unsigned int timeEndPeriod(unsigned int p) { (void)p; return 0; }

typedef struct { uint16_t wYear, wMonth, wDayOfWeek, wDay, wHour, wMinute, wSecond, wMilliseconds; } SYSTEMTIME;
typedef struct { uint32_t lo, hi; } FILETIME;   /* 100 ns since 1601-01-01 */
#define EPOCH_DIFF_100NS 116444736000000000ull   /* 1601 -> 1970 */

static void unix_ms_to_systime(uint64_t ms, SYSTEMTIME* st)
{
    uint64_t days = ms / 86400000ull, rem = ms % 86400000ull;
    st->wMilliseconds = (uint16_t)(rem % 1000);
    rem /= 1000;
    st->wSecond = (uint16_t)(rem % 60);
    st->wMinute = (uint16_t)(rem / 60 % 60);
    st->wHour = (uint16_t)(rem / 3600);
    st->wDayOfWeek = (uint16_t)((days + 4) % 7);   /* 1970-01-01 was a Thursday */
    /* civil from days (H. Hinnant) */
    int64_t z = (int64_t)days + 719468, era = z / 146097;
    uint64_t doe = (uint64_t)(z - era * 146097);
    uint64_t yoe = (doe - doe / 1460 + doe / 36524 - doe / 146096) / 365;
    int64_t y = (int64_t)yoe + era * 400;
    uint64_t doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    uint64_t mp = (5 * doy + 2) / 153;
    st->wDay = (uint16_t)(doy - (153 * mp + 2) / 5 + 1);
    st->wMonth = (uint16_t)(mp < 10 ? mp + 3 : mp - 9);
    st->wYear = (uint16_t)(y + (st->wMonth <= 2));
}

void GetSystemTime(SYSTEMTIME* st) { unix_ms_to_systime(os_unix_ms(), st); }
void GetLocalTime(SYSTEMTIME* st) { unix_ms_to_systime(os_unix_ms(), st); }   /* the 3DS clock is local time */
void GetSystemTimeAsFileTime(FILETIME* ft)
{
    uint64_t t = os_unix_ms() * 10000ull + EPOCH_DIFF_100NS;
    ft->lo = (uint32_t)t;
    ft->hi = (uint32_t)(t >> 32);
}
BOOL FileTimeToSystemTime(const FILETIME* ft, SYSTEMTIME* st)
{
    uint64_t t = ((uint64_t)ft->hi << 32) | ft->lo;
    if (t < EPOCH_DIFF_100NS) { memset(st, 0, sizeof *st); st->wYear = 1601; st->wMonth = st->wDay = 1; return 1; }
    unix_ms_to_systime((t - EPOCH_DIFF_100NS) / 10000ull, st);
    return 1;
}
BOOL SystemTimeToTzSpecificLocalTime(const void* tz, const SYSTEMTIME* u, SYSTEMTIME* l) { (void)tz; *l = *u; return 1; }
int32_t CompareFileTime(const FILETIME* a, const FILETIME* b)
{
    uint64_t x = ((uint64_t)a->hi << 32) | a->lo, y = ((uint64_t)b->hi << 32) | b->lo;
    return x < y ? -1 : x > y;
}

/* ---------------- virtual memory ----------------
 * Win32 semantics the game's MemoryManager relies on: reserve address space (64 KiB aligned), commit
 * pages inside it (zeroed; committing committed pages keeps them), decommit, release the whole thing.
 * Each reservation keeps one bit per 4 KiB page for "committed". */
#define MEM_COMMIT    0x1000
#define MEM_RESERVE   0x2000
#define MEM_DECOMMIT  0x4000
#define MEM_RELEASE   0x8000
#define MEM_RESET     0x80000
#define GRANULARITY   0x10000

typedef struct Region {
    struct Region* next;
    char* base;
    size_t size;
    uint32_t* committed;   /* bit per page */
} Region;

static Region* s_regions;
static os_lock s_vm_lock;
static int s_vm_ready;
static size_t s_committed;   /* bytes, for GlobalMemoryStatus */

static void vm_ready(void)
{
    if (!s_vm_ready) { os_lock_init(&s_vm_lock); s_vm_ready = 1; }   /* first use is single-threaded: start-up */
}

static Region* find_region(const void* p)
{
    for (Region* r = s_regions; r; r = r->next)
        if ((const char*)p >= r->base && (const char*)p < r->base + r->size) return r;
    return NULL;
}

static int bit(Region* r, size_t pg) { return (r->committed[pg >> 5] >> (pg & 31)) & 1; }
static void setbit(Region* r, size_t pg, int v)
{
    if (v) r->committed[pg >> 5] |= 1u << (pg & 31); else r->committed[pg >> 5] &= ~(1u << (pg & 31));
}

/* commit [first, first+n) pages of r: only the runs not committed yet */
static int commit_pages(Region* r, size_t first, size_t n)
{
    size_t i = first, end = first + n;
    while (i < end)
    {
        if (bit(r, i)) { ++i; continue; }
        size_t j = i;
        while (j < end && !bit(r, j)) ++j;
        if (os_vm_commit(r->base + i * OS_PAGE, (j - i) * OS_PAGE)) return 0;
        for (size_t k = i; k < j; ++k) setbit(r, k, 1);
        s_committed += (j - i) * OS_PAGE;
        i = j;
    }
    return 1;
}

static void decommit_pages(Region* r, size_t first, size_t n)
{
    size_t i = first, end = first + n;
    while (i < end)
    {
        if (!bit(r, i)) { ++i; continue; }
        size_t j = i;
        while (j < end && bit(r, j)) ++j;
        os_vm_decommit(r->base + i * OS_PAGE, (j - i) * OS_PAGE);
        for (size_t k = i; k < j; ++k) setbit(r, k, 0);
        s_committed -= (j - i) * OS_PAGE;
        i = j;
    }
}

void* VirtualAlloc(void* addr, size_t size, DWORD type, DWORD protect)
{
    (void)protect;
    vm_ready();
    if (!size) { plat_set_error(ERROR_INVALID_PARAMETER); return NULL; }
    if (type & MEM_RESET) return addr;   /* "contents no longer needed": keep them */
    os_lock_acquire(&s_vm_lock);
    void* result = NULL;
    Region* r;
    if (!addr || (type & MEM_RESERVE))
    {
        if (addr) plat_log("VirtualAlloc: reserving at a fixed address %p is not supported, any address used\n", addr);
        size_t rs = (size + GRANULARITY - 1) & ~(size_t)(GRANULARITY - 1);
        size_t pages = rs / OS_PAGE;
        r = (Region*)calloc(1, sizeof *r);
        uint32_t* bits = r ? (uint32_t*)calloc((pages + 31) / 32, 4) : NULL;
        char* base = bits ? (char*)os_vm_reserve(rs, GRANULARITY) : NULL;
        if (!base)
        {
            free(bits);
            free(r);
            plat_log("VirtualAlloc: cannot reserve %u KiB (committed now %u KiB)\n", (unsigned)(rs >> 10), (unsigned)(s_committed >> 10));
            plat_set_error(ERROR_NOT_ENOUGH_MEMORY);
            goto out;
        }
        r->base = base;
        r->size = rs;
        r->committed = bits;
        r->next = s_regions;
        s_regions = r;
        if ((type & MEM_COMMIT) && !commit_pages(r, 0, (size + OS_PAGE - 1) / OS_PAGE))
        {
            plat_log("VirtualAlloc: cannot commit %u KiB (committed now %u KiB)\n", (unsigned)(size >> 10), (unsigned)(s_committed >> 10));
            decommit_pages(r, 0, pages);
            s_regions = r->next;
            os_vm_release(base, rs);
            free(bits);
            free(r);
            plat_set_error(ERROR_NOT_ENOUGH_MEMORY);
            goto out;
        }
        result = base;
        goto out;
    }
    /* commit inside an existing reservation */
    r = find_region(addr);
    if (!r || (char*)addr + size > r->base + r->size) { plat_set_error(ERROR_INVALID_ADDRESS); goto out; }
    {
        size_t first = (size_t)((char*)addr - r->base) / OS_PAGE;
        size_t last = (size_t)((char*)addr + size - 1 - r->base) / OS_PAGE;
        if (!commit_pages(r, first, last - first + 1))
        {
            plat_log("VirtualAlloc: cannot commit %u KiB at %p (committed now %u KiB)\n", (unsigned)(size >> 10), addr, (unsigned)(s_committed >> 10));
            plat_set_error(ERROR_NOT_ENOUGH_MEMORY);
            goto out;
        }
        result = r->base + first * OS_PAGE;
    }
out:
    os_lock_release(&s_vm_lock);
    return result;
}

BOOL VirtualFree(void* addr, size_t size, DWORD type)
{
    vm_ready();
    os_lock_acquire(&s_vm_lock);
    BOOL ok = 0;
    Region* r = find_region(addr);
    if (!r) { plat_set_error(ERROR_INVALID_ADDRESS); goto out; }
    if (type & MEM_RELEASE)
    {
        if ((char*)addr != r->base || size) { plat_set_error(ERROR_INVALID_PARAMETER); goto out; }
        decommit_pages(r, 0, r->size / OS_PAGE);
        Region** pp = &s_regions;
        while (*pp != r) pp = &(*pp)->next;
        *pp = r->next;
        os_vm_release(r->base, r->size);
        free(r->committed);
        free(r);
        ok = 1;
    }
    else if (type & MEM_DECOMMIT)
    {
        if (!size) size = r->size - (size_t)((char*)addr - r->base);
        size_t first = (size_t)((char*)addr - r->base) / OS_PAGE;
        size_t last = (size_t)((char*)addr + size - 1 - r->base) / OS_PAGE;
        decommit_pages(r, first, last - first + 1);
        ok = 1;
    }
    else plat_set_error(ERROR_INVALID_PARAMETER);
out:
    os_lock_release(&s_vm_lock);
    return ok;
}

typedef struct {
    void* BaseAddress; void* AllocationBase; DWORD AllocationProtect; size_t RegionSize;
    DWORD State; DWORD Protect; DWORD Type;
} MEMORY_BASIC_INFORMATION;
size_t VirtualQuery(const void* addr, MEMORY_BASIC_INFORMATION* mbi, size_t len)
{
    vm_ready();
    if (len < sizeof *mbi) return 0;
    memset(mbi, 0, sizeof *mbi);
    os_lock_acquire(&s_vm_lock);
    Region* r = find_region(addr);
    if (r)
    {
        size_t pg = (size_t)((const char*)addr - r->base) / OS_PAGE, n = r->size / OS_PAGE, j = pg;
        int c = bit(r, pg);
        while (j < n && bit(r, j) == c) ++j;
        mbi->BaseAddress = r->base + pg * OS_PAGE;
        mbi->AllocationBase = r->base;
        mbi->AllocationProtect = 4;
        mbi->RegionSize = (j - pg) * OS_PAGE;
        mbi->State = c ? MEM_COMMIT : MEM_RESERVE;
        mbi->Protect = c ? 4 : 0;
        mbi->Type = 0x20000;   /* MEM_PRIVATE */
    }
    else
        mbi->State = 0x10000;  /* MEM_FREE */
    os_lock_release(&s_vm_lock);
    return sizeof *mbi;
}

typedef struct {
    DWORD dwLength, dwMemoryLoad;
    uint64_t ullTotalPhys, ullAvailPhys, ullTotalPageFile, ullAvailPageFile, ullTotalVirtual, ullAvailVirtual, ullAvailExtendedVirtual;
} MEMORYSTATUSEX;
typedef struct {
    DWORD dwLength, dwMemoryLoad;
    size_t dwTotalPhys, dwAvailPhys, dwTotalPageFile, dwAvailPageFile, dwTotalVirtual, dwAvailVirtual;
} MEMORYSTATUS;

BOOL GlobalMemoryStatusEx(MEMORYSTATUSEX* m)
{
    uint64_t total = os_mem_total(), avail = os_mem_free();
    m->dwMemoryLoad = total ? (DWORD)(100 - avail * 100 / total) : 0;
    m->ullTotalPhys = m->ullTotalPageFile = m->ullTotalVirtual = total;
    m->ullAvailPhys = m->ullAvailPageFile = m->ullAvailVirtual = avail;
    m->ullAvailExtendedVirtual = 0;
    return 1;
}
void GlobalMemoryStatus(MEMORYSTATUS* m)
{
    MEMORYSTATUSEX x;
    GlobalMemoryStatusEx(&x);
    m->dwMemoryLoad = x.dwMemoryLoad;
    m->dwTotalPhys = m->dwTotalPageFile = m->dwTotalVirtual = (size_t)x.ullTotalPhys;
    m->dwAvailPhys = m->dwAvailPageFile = m->dwAvailVirtual = (size_t)x.ullAvailPhys;
}

typedef struct {
    uint16_t wProcessorArchitecture, wReserved; DWORD dwPageSize; void* lpMinimumApplicationAddress;
    void* lpMaximumApplicationAddress; size_t dwActiveProcessorMask; DWORD dwNumberOfProcessors, dwProcessorType,
    dwAllocationGranularity; uint16_t wProcessorLevel, wProcessorRevision;
} SYSTEM_INFO;
void GetSystemInfo(SYSTEM_INFO* si)
{
    memset(si, 0, sizeof *si);
    si->dwPageSize = OS_PAGE;
    si->lpMinimumApplicationAddress = (void*)0x10000;
    si->lpMaximumApplicationAddress = (void*)0x7FFEFFFF;
    si->dwNumberOfProcessors = (DWORD)os_cpu_count();
    si->dwActiveProcessorMask = (1u << si->dwNumberOfProcessors) - 1;
    si->dwProcessorType = 586;
    si->dwAllocationGranularity = GRANULARITY;
}

/* LocalFree / CoTaskMem*: the game frees FormatMessage buffers and COM strings */
void* LocalFree(void* p) { free(p); return NULL; }
void* CoTaskMemAlloc(size_t n) { return malloc(n); }
void CoTaskMemFree(void* p) { free(p); }
