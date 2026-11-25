/* os_3ds.c: the os_* backend on the 3DS (libctru). */
#include <sys/stat.h>
#include <3ds.h>
#include <malloc.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "os.h"

/* ---- memory layout -------------------------------------------------------------------------------
 * The heap area is 0x08000000..0x0E000000 (96 MiB of address space). libctru maps its own heap
 * (newlib malloc) at the start. We keep that small and use the rest as address space for
 * VirtualAlloc: a reservation takes address space, a commit maps pages with MEMOP_ALLOC.
 * The linear heap (GPU) is separate. */
/* Heap sizes. The game allocates every form through operator new -> MemoryManager -> _malloc, i.e. the
 * newlib heap, so this is the budget that LoadDataFiles has to fit in. libctru maps both heaps in the
 * 96 MiB heap area (0x08000000..0x0E000000); VM_BEGIN is where the VirtualAlloc address space starts. */
#define CTRU_HEAP_SIZE   (72u << 20)   /* newlib malloc: CRT, libctru, our handles, the game */
/* 20 MiB for streamed geometry: with every Goodsprings object (1.7M tris
 * region-wide) the 5-cell ring needs ~15-16 MiB at 24 bytes/vertex.  The
 * remaining 4 MiB of the 96 MiB area stay as VirtualAlloc address space. */
#define CTRU_LINEAR_SIZE (20u << 20)  /* GPU buffers: streamed cells, textures, sky, HUD */
u32 __ctru_heap_size = CTRU_HEAP_SIZE;
u32 __ctru_linear_heap_size = CTRU_LINEAR_SIZE;

#define VM_BEGIN (OS_HEAP_AREA_BEGIN + CTRU_HEAP_SIZE + CTRU_LINEAR_SIZE)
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

/* The game allocates through its MemoryManager, and with the heaps it initialises here that path ends in
 * newlib malloc (`_malloc`); svcControlMemory is counted too, in case a later path uses VirtualAlloc.
 * mallinfo().uordblks is the live heap, so the log shows the real footprint even though osGetMemRegionFree
 * stays flat once libctru has carved the heap out of the application region. */
static uint64_t s_committed, s_peak;
static uint64_t mem_now(void) { return (uint64_t)mallinfo().uordblks + __atomic_load_n(&s_committed, __ATOMIC_SEQ_CST); }
uint64_t os_mem_used(void) { return mem_now(); }
uint64_t os_mem_heap_left(void) { return (uint64_t)mallinfo().fordblks; }
uint64_t os_mem_peak(void)
{
    uint64_t now = mem_now();
    uint64_t peak = __atomic_load_n(&s_peak, __ATOMIC_SEQ_CST);
    while (now > peak && !__atomic_compare_exchange_n(&s_peak, &peak, now, 0, __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST))
        ;
    return __atomic_load_n(&s_peak, __ATOMIC_SEQ_CST);
}
void os_mem_reset_peak(void) { __atomic_store_n(&s_peak, mem_now(), __ATOMIC_SEQ_CST); }
static void mem_committed_add(size_t size)
{
    uint64_t now = __atomic_add_fetch(&s_committed, size, __ATOMIC_SEQ_CST);
    uint64_t peak = __atomic_load_n(&s_peak, __ATOMIC_SEQ_CST);
    if (now > peak) __atomic_store_n(&s_peak, now, __ATOMIC_SEQ_CST);   /* sampling also refreshes the peak */
}

int os_vm_commit(void* addr, size_t size)
{
    u32 out = 0;
    Result rc = svcControlMemory(&out, (u32)addr, 0, (u32)size, MEMOP_ALLOC, MEMPERM_READ | MEMPERM_WRITE);
    if (R_FAILED(rc)) return -1;
    memset(addr, 0, size);  /* Win32 guarantees zeroed pages */
    mem_committed_add(size);
    return 0;
}

int os_vm_decommit(void* addr, size_t size)
{
    u32 out = 0;
    if (R_FAILED(svcControlMemory(&out, (u32)addr, 0, (u32)size, MEMOP_FREE, 0))) return -1;
    __atomic_sub_fetch(&s_committed, size, __ATOMIC_SEQ_CST);
    return 0;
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
    /* Applications get core 0 on both models and cores 2 and 3 on a New 3DS.
     * Core 1 is the system core and is never available. */
    return n3ds ? 3 : 1;
}

/* ---- time ---- */
uint64_t os_ticks(void) { return svcGetSystemTick(); }
uint64_t os_tick_freq(void) { return SYSCLOCK_ARM11; }
/* osGetTime: ms since 1900-01-01; 70 years incl. 17 leap days = 2208988800 s */
uint64_t os_unix_ms(void) { return osGetTime() - 2208988800000ull; }

/* ---- paths, log ---- */
/* The game folder. Default sdmc:/3ds/fnv/; sdmc:/3ds/fnv/root.txt (one line, a folder ending with '/')
 * points it at any other copy without rebuilding. If the default has no Data/ but the platform-test
 * fixture does, use the fixture and say so: that makes a pass over the loader possible on a small SD card. */
static const char* s_root = "sdmc:/3ds/fnv/";
static char s_root_line[512];
static int s_root_picked;
static int s_root_probe_allowed;   /* probe once main has explicitly enabled file/console logging */

static int dir_present(const char* p)
{
    struct stat st;
    return stat(p, &st) == 0 && S_ISDIR(st.st_mode);
}

static void pick_root(void)
{
    s_root_picked = 1;
    FILE* f = fopen("sdmc:/3ds/fnv/root.txt", "rb");
    if (f)
    {
        if (fgets(s_root_line, sizeof s_root_line, f))
        {
            size_t n = strlen(s_root_line);
            while (n && strchr("\r\n \t", s_root_line[n - 1])) s_root_line[--n] = 0;
            if (n && s_root_line[n - 1] != '/') { s_root_line[n++] = '/'; s_root_line[n] = 0; }
            if (n) { s_root = s_root_line; fclose(f); return; }
        }
        fclose(f);
    }
    if (!dir_present("sdmc:/3ds/fnv/Data") && dir_present("sdmc:/3ds/fnvplat_test/Data"))
    {
        static const char fallback[] =
            "fnvload: sdmc:/3ds/fnv/Data not found, using the test fixture sdmc:/3ds/fnvplat_test/\n";
        s_root = "sdmc:/3ds/fnvplat_test/";
        os_log_write(fallback, sizeof fallback - 1);
    }
}

const char* os_game_root(void)
{
    /* Keep constructor logging independent of path probing; resolve the root in os_log_open. */
    if (!s_root_picked && s_root_probe_allowed) pick_root();
    return s_root;
}
void os_set_game_root(const char* root) { s_root = root; s_root_picked = 1; }

/* Buffer constructor output until main has initialised the console and explicitly opened the log.
 * Dump 32 reached mkdir without sdmc: because initSystem was replaced by a generated trap, NOT
 * because normal libctru initialisation registers devices after constructors. Buffering alone
 * cannot repair a missing runtime; the build's boot audit checks that separately. */
static FILE* s_log;
static int s_log_tried;
static int s_console_ready;        /* consoleInit has run: stdout is a real device */
static char s_log_buf[64 * 1024];
static size_t s_log_n;
/* Open-file writes are buffered.  The old code issued fwrite()+fflush() for
 * every line — on hardware that is one SD transaction per mesh, per texture
 * and per frame.  The measured "tex 75 ms" in the hardware log was almost
 * entirely that flush.  Flush at most every 200 ms, on a short buffer, or as
 * soon as a line looks like a failure. */
#define OS_LOG_OUT_BUF 16384
#define OS_LOG_FLUSH_MS 200ULL
static char s_out_buf[OS_LOG_OUT_BUF];
static size_t s_out_n;
static unsigned long long s_out_last_ms;
static int s_out_have_last;

static unsigned long long log_now_ms(void)
{
    return (unsigned long long)svcGetSystemTick() * 1000ULL / SYSCLOCK_ARM11;
}

static void log_flush_file(void)
{
    if (!s_log) return;
    if (s_out_n)
    {
        fwrite(s_out_buf, 1, s_out_n, s_log);
        s_out_n = 0;
    }
    fflush(s_log);
    s_out_last_ms = log_now_ms();
    s_out_have_last = 1;
}

/* Bounded, case-insensitive search for a diagnostic marker. */
static int contains_ci(const char* text, size_t len, const char* needle)
{
    size_t n = 0;
    while (needle[n]) ++n;
    if (n == 0 || len < n) return 0;
    for (size_t i = 0; i + n <= len; ++i)
    {
        size_t k = 0;
        while (k < n)
        {
            char a = text[i + k], b = needle[k];
            if (a >= 'A' && a <= 'Z') a = (char)(a - 'A' + 'a');
            if (b >= 'A' && b <= 'Z') b = (char)(b - 'A' + 'a');
            if (a != b) break;
            ++k;
        }
        if (k == n) return 1;
    }
    return 0;
}

static int log_line_is_critical(const char* text, size_t len)
{
    return contains_ci(text, len, "fatal") ||
           contains_ci(text, len, "error") ||
           contains_ci(text, len, "failed") ||
           contains_ci(text, len, "crash") ||
           contains_ci(text, len, "dump");
}

void os_log_open(void)
{
    if (s_log_tried) return;
    s_log_tried = 1;
    s_console_ready = 1;
    if (s_log_n) { fwrite(s_log_buf, 1, s_log_n, stdout); fflush(stdout); }   /* lines from before main */
    s_root_probe_allowed = 1;          /* from here on the file system may be touched */
    mkdir("sdmc:/3ds", 0777);
    mkdir("sdmc:/3ds/fnv", 0777);
    /* The save slots live in their own directory; without it every write fails
     * with ENOENT and the Pip-Boy reports "SAVE FAILED: i/o error". */
    mkdir("sdmc:/3ds/fnv/saves", 0777);
    s_log = fopen("sdmc:/3ds/fnv/fnvplat.log", "w");
    if (s_log && s_log_n) { fwrite(s_log_buf, 1, s_log_n, s_log); fflush(s_log); s_log_n = 0; }
    if (s_log) log_flush_file();
    if (!s_root_picked) pick_root();
}

void os_log_write(const char* text, size_t len)
{
    if (!text || len == 0) return;
    if (s_console_ready) fwrite(text, 1, len, stdout);
    if (!s_log)
    {
        if (s_log_tried) return;                   /* the file could not be opened: console only */
        size_t room = sizeof s_log_buf - s_log_n;
        if (len > room) len = room;
        memcpy(s_log_buf + s_log_n, text, len);
        s_log_n += len;
        return;
    }
    unsigned long long now = log_now_ms();
    int due = 0;
    if (!s_out_have_last)
    {
        s_out_last_ms = now;
        s_out_have_last = 1;
    }
    else if (now - s_out_last_ms >= OS_LOG_FLUSH_MS)
        due = 1;
    if (len >= sizeof s_out_buf || s_out_n + len >= sizeof s_out_buf ||
        due || log_line_is_critical(text, len))
    {
        log_flush_file();
        if (len >= sizeof s_out_buf)
        {
            fwrite(text, 1, len, s_log);
            fflush(s_log);
            s_out_last_ms = now;
            return;
        }
    }
    memcpy(s_out_buf + s_out_n, text, len);
    s_out_n += len;
}

void os_log_console(int enabled)
{
    s_console_ready = enabled != 0;
}

void os_log_flush(void)
{
    /* core.c calls this before shutdown.  os_posix.c defines it for the host,
     * but the 3DS build links os_3ds.c instead; without this the call became a
     * named trap and the runtime printed "MISSING os_log_flush" on exit. */
    if (s_console_ready) fflush(stdout);
    if (s_log) log_flush_file();
}

void os_clear_top_lcd(void)
{
    /* Clear the visible and the back buffer; a single pass would leave the
     * previous console frame visible until the first C3D clear. */
    for (int pass = 0; pass < 2; ++pass)
    {
        u8* fb = gfxGetFramebuffer(GFX_TOP, GFX_LEFT, NULL, NULL);
        if (fb)
            memset(fb, 0, 400u * 240u * 3u);
        gfxFlushBuffers();
        gfxScreenSwapBuffers(GFX_TOP, false);
        gspWaitForVBlank();
    }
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
