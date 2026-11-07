/* os_3ds.c: the os_* backend on the 3DS (libctru). */
#include <sys/stat.h>
#include <3ds.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "os.h"

/* ---- memory layout -------------------------------------------------------------------------------
 * The heap area is 0x08000000..0x0E000000 (96 MiB of address space). libctru maps its own heap
 * (newlib malloc) at the start. We keep that small and use the rest as address space for
 * VirtualAlloc: a reservation takes address space, a commit maps pages with MEMOP_ALLOC.
 * The linear heap (GPU) is separate. */
u32 __ctru_heap_size = 16u << 20;          /* newlib malloc: CRT, libctru, our handles */
u32 __ctru_linear_heap_size = 24u << 20;   /* GPU buffers (later: textures) */

#define VM_BEGIN (OS_HEAP_AREA_BEGIN + (16u << 20))
#define VM_END   OS_HEAP_AREA_END
#define VM_PAGES ((VM_END - VM_BEGIN) / OS_PAGE)

/* address space: one bit per 4 KiB page (taken by a reservation) */
static uint32_t s_vm_used[VM_PAGES / 32];
static LightLock s_vm_lock;
static int s_vm_init;

static void vm_init(void)
{
    if (!s_vm_init) { LightLock_Init(&s_vm_lock); s_vm_init = 1; }
}
static int page_used(u32 p) { return (s_vm_used[p >> 5] >> (p & 31)) & 1; }
static void page_set(u32 p, int v)
{
    if (v) s_vm_used[p >> 5] |= 1u << (p & 31); else s_vm_used[p >> 5] &= ~(1u << (p & 31));
}

void* os_vm_reserve(size_t size, size_t align)
{
    vm_init();
    u32 n = (u32)((size + OS_PAGE - 1) / OS_PAGE), step = (u32)(align / OS_PAGE);
    if (!n) return NULL;
    if (step < 1) step = 1;
    void* r = NULL;
    LightLock_Lock(&s_vm_lock);
    for (u32 p = 0; p + n <= VM_PAGES; p += step)  /* first fit */
    {
        u32 k = 0;
        while (k < n && !page_used(p + k)) ++k;
        if (k == n)
        {
            for (k = 0; k < n; ++k) page_set(p + k, 1);
            r = (void*)(VM_BEGIN + p * OS_PAGE);
            break;
        }
        p = (p + k) / step * step;  /* skip past the used page */
    }
    LightLock_Unlock(&s_vm_lock);
    return r;
}

int os_vm_commit(void* addr, size_t size)
{
    u32 out = 0;
    Result rc = svcControlMemory(&out, (u32)addr, 0, (u32)size, MEMOP_ALLOC, MEMPERM_READ | MEMPERM_WRITE);
    if (R_FAILED(rc)) return -1;
    memset(addr, 0, size);  /* Win32 guarantees zeroed pages */
    return 0;
}

int os_vm_decommit(void* addr, size_t size)
{
    u32 out = 0;
    return R_FAILED(svcControlMemory(&out, (u32)addr, 0, (u32)size, MEMOP_FREE, 0)) ? -1 : 0;
}

void os_vm_release(void* base, size_t size)
{
    u32 p = ((u32)base - VM_BEGIN) / OS_PAGE, n = (u32)((size + OS_PAGE - 1) / OS_PAGE);
    LightLock_Lock(&s_vm_lock);
    for (u32 k = 0; k < n; ++k) page_set(p + k, 0);
    LightLock_Unlock(&s_vm_lock);
}

uint64_t os_mem_total(void) { return osGetMemRegionSize(MEMREGION_APPLICATION); }
uint64_t os_mem_free(void) { return osGetMemRegionFree(MEMREGION_APPLICATION); }

/* ---- locks ---- */
_Static_assert(sizeof(LightLock) <= sizeof(os_lock), "os_lock");
_Static_assert(sizeof(CondVar) <= sizeof(os_cond), "os_cond");
void os_lock_init(os_lock* l) { memset(l, 0, sizeof *l); LightLock_Init((LightLock*)l); }
void os_lock_acquire(os_lock* l) { LightLock_Lock((LightLock*)l); }
int os_lock_try(os_lock* l) { return LightLock_TryLock((LightLock*)l) == 0; }
void os_lock_release(os_lock* l) { LightLock_Unlock((LightLock*)l); }
void os_lock_destroy(os_lock* l) { (void)l; }
void os_cond_init(os_cond* c) { memset(c, 0, sizeof *c); CondVar_Init((CondVar*)c); }
int os_cond_wait(os_cond* c, os_lock* l, int64_t timeout_ns)
{
    if (timeout_ns < 0) { CondVar_Wait((CondVar*)c, (LightLock*)l); return 0; }
    return CondVar_WaitTimeout((CondVar*)c, (LightLock*)l, timeout_ns) ? 1 : 0;
}
void os_cond_broadcast(os_cond* c) { CondVar_Broadcast((CondVar*)c); }

/* ---- threads ---- */
typedef struct { os_thread_fn fn; void* arg; } Start;

static void thread_entry(void* p)
{
    Start st = *(Start*)p;
    free(p);
    st.fn(st.arg);
}

int os_thread_start(os_thread_fn fn, void* arg, size_t stack, int priority_delta, int core)
{
    Start* st = (Start*)malloc(sizeof *st);
    if (!st) return -1;
    st->fn = fn;
    st->arg = arg;
    s32 prio = 0x30;
    svcGetThreadPriority(&prio, CUR_THREAD_HANDLE);
    prio += priority_delta;          /* lower number = higher priority on the 3DS */
    if (prio < 0x18) prio = 0x18;
    if (prio > 0x3F) prio = 0x3F;
    if (stack < 64 * 1024) stack = 64 * 1024;
    /* detached: libctru frees the stack and TLS when the thread returns */
    if (!threadCreate(thread_entry, st, stack, prio, core, true)) { free(st); return -1; }
    return 0;
}

uint32_t os_thread_id(void)
{
    u32 id = 0;
    svcGetThreadId(&id, CUR_THREAD_HANDLE);
    return id;
}

void os_thread_yield(void) { svcSleepThread(0); }
void os_sleep_ns(int64_t ns) { svcSleepThread(ns < 0 ? 0 : ns); }
int os_cpu_count(void)
{
    bool n3ds = false;
    APT_CheckNew3DS(&n3ds);
    return n3ds ? 2 : 1;  /* cores 0 and 2 for applications; core 1 is the system's */
}

/* ---- time ---- */
uint64_t os_ticks(void) { return svcGetSystemTick(); }
uint64_t os_tick_freq(void) { return SYSCLOCK_ARM11; }
/* osGetTime: ms since 1900-01-01; 70 years incl. 17 leap days = 2208988800 s */
uint64_t os_unix_ms(void) { return osGetTime() - 2208988800000ull; }

/* ---- paths, log ---- */
static const char* s_root = "sdmc:/3ds/fnv/";
const char* os_game_root(void) { return s_root; }
void os_set_game_root(const char* root) { s_root = root; }

static FILE* s_log;
void os_log_write(const char* text, size_t len)
{
    fwrite(text, 1, len, stdout);
    if (!s_log) { mkdir("sdmc:/3ds", 0777); mkdir("sdmc:/3ds/fnv", 0777); s_log = fopen("sdmc:/3ds/fnv/fnvplat.log", "w"); }
    if (s_log) { fwrite(text, 1, len, s_log); fflush(s_log); }
}

void os_fatal_hook(void)
{
    printf("\nFATAL. Log: sdmc:/3ds/fnv/fnvplat.log\nPress START to exit.\n");
    while (aptMainLoop())
    {
        hidScanInput();
        if (hidKeysDown() & KEY_START) break;
        gspWaitForVBlank();
    }
}
