/* sync.c: critical sections, Interlocked*, events, semaphores, waits. */
#include <string.h>
#include "plat.h"

/* ---------------- CRITICAL_SECTION (24 bytes, Win32 field layout kept) ----------------
 *   +0 DebugInfo  +4 LockCount  +8 RecursionCount  +12 OwningThread  +16 LockSemaphore  +20 SpinCount
 * Game code only passes it to these functions (and some read OwningThread / RecursionCount).
 * The real lock is an os_lock in the last 8 bytes; LockCount follows Win32 (-1 = free). */
typedef struct {
    uint32_t DebugInfo;   /* a pointer on Win32; never followed */
    volatile int32_t LockCount;
    volatile int32_t RecursionCount;
    volatile uint32_t OwningThread;
    os_lock lock;
} CS;
_Static_assert(sizeof(CS) == 24, "CRITICAL_SECTION is 24 bytes");

void InitializeCriticalSection(void* p)
{
    CS* cs = (CS*)p;
    memset(cs, 0, sizeof *cs);
    cs->LockCount = -1;
    os_lock_init(&cs->lock);
}
BOOL InitializeCriticalSectionAndSpinCount(void* p, DWORD spin) { (void)spin; InitializeCriticalSection(p); return 1; }

/* A CRITICAL_SECTION the game never initialised (zero bytes: e.g. its init ran in a skipped/uncompiled
 * constructor) is initialised on first use. */
static volatile char cs_lazy_guard;
static void cs_lazy(CS* cs)
{
    static const os_lock zero;
    if (memcmp(&cs->lock, &zero, sizeof zero) != 0) return;
    while (__atomic_test_and_set(&cs_lazy_guard, __ATOMIC_ACQUIRE)) {}
    if (memcmp(&cs->lock, &zero, sizeof zero) == 0) { cs->LockCount = -1; os_lock_init(&cs->lock); }
    __atomic_clear(&cs_lazy_guard, __ATOMIC_RELEASE);
}

void EnterCriticalSection(void* p)
{
    CS* cs = (CS*)p;
    cs_lazy(cs);
    uint32_t me = plat_thread_id();
    if (__atomic_load_n(&cs->OwningThread, __ATOMIC_ACQUIRE) == me) { cs->RecursionCount++; return; }
    os_lock_acquire(&cs->lock);
    __atomic_add_fetch(&cs->LockCount, 1, __ATOMIC_ACQ_REL);
    __atomic_store_n(&cs->OwningThread, me, __ATOMIC_RELEASE);
    cs->RecursionCount = 1;
}

BOOL TryEnterCriticalSection(void* p)
{
    CS* cs = (CS*)p;
    cs_lazy(cs);
    uint32_t me = plat_thread_id();
    if (__atomic_load_n(&cs->OwningThread, __ATOMIC_ACQUIRE) == me) { cs->RecursionCount++; return 1; }
    if (!os_lock_try(&cs->lock)) return 0;
    __atomic_add_fetch(&cs->LockCount, 1, __ATOMIC_ACQ_REL);
    __atomic_store_n(&cs->OwningThread, me, __ATOMIC_RELEASE);
    cs->RecursionCount = 1;
    return 1;
}

void LeaveCriticalSection(void* p)
{
    CS* cs = (CS*)p;
    if (cs->OwningThread != plat_thread_id()) { plat_log("LeaveCriticalSection(%p): not the owner\n", p); return; }
    if (--cs->RecursionCount > 0) return;
    __atomic_store_n(&cs->OwningThread, 0, __ATOMIC_RELEASE);
    __atomic_sub_fetch(&cs->LockCount, 1, __ATOMIC_ACQ_REL);
    os_lock_release(&cs->lock);
}

void DeleteCriticalSection(void* p) { os_lock_destroy(&((CS*)p)->lock); }

/* names some units declare for the same imports */
void ArenaEnterCriticalSection(void* p) { EnterCriticalSection(p); }
void ArenaLeaveCriticalSection(void* p) { LeaveCriticalSection(p); }
void fnv_Import_LeaveCriticalSection(void* p) { LeaveCriticalSection(p); }
BOOL fnv_Import_TryEnterCriticalSection(void* p) { return TryEnterCriticalSection(p); }

/* ---------------- Interlocked* (ARMv6K: ldrex/strex through the builtins) ---------------- */
int32_t InterlockedIncrement(volatile int32_t* p) { return __atomic_add_fetch(p, 1, __ATOMIC_SEQ_CST); }
int32_t InterlockedDecrement(volatile int32_t* p) { return __atomic_sub_fetch(p, 1, __ATOMIC_SEQ_CST); }
int32_t fnv_InterlockedDecrement(volatile int32_t* p) { return InterlockedDecrement(p); }
int32_t InterlockedExchange(volatile int32_t* p, int32_t v) { return __atomic_exchange_n(p, v, __ATOMIC_SEQ_CST); }
int32_t InterlockedExchangeAdd(volatile int32_t* p, int32_t v) { return __atomic_fetch_add(p, v, __ATOMIC_SEQ_CST); }
int32_t InterlockedCompareExchange(volatile int32_t* p, int32_t xchg, int32_t cmp)
{
    __atomic_compare_exchange_n(p, &cmp, xchg, 0, __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST);
    return cmp;  /* the old value */
}
/* x86 needs only a compiler barrier; the 3DS (ARMv6K) is weakly ordered, so the lock-free code
 * that calls these (shaders, object refs, render queues) needs a real DMB or it can spin on stale data. */
void _ReadBarrier(void) { __atomic_thread_fence(__ATOMIC_SEQ_CST); }
void _ReadWriteBarrier(void) { __atomic_thread_fence(__ATOMIC_SEQ_CST); }
void _WriteBarrier(void) { __atomic_thread_fence(__ATOMIC_SEQ_CST); }

/* ---------------- waitable objects ----------------
 * One global lock and condition variable: a signal broadcasts, every waiter re-checks its objects.
 * Simple and right for WaitForMultipleObjects; the game has a handful of waiting threads. */
os_lock g_wait_lock;
os_cond g_wait_cond;
void plat_sync_init(void) { os_lock_init(&g_wait_lock); os_cond_init(&g_wait_cond); }

typedef struct { plat_obj o; int manual; int state; } Event;
typedef struct { plat_obj o; int32_t count, max; } Sem;
/* threads (thread.c) start with this header */
typedef struct { plat_obj o; int finished; } ThreadHead;

int plat_signaled_locked(plat_obj* o)
{
    switch (o->kind)
    {
    case H_EVENT: return ((Event*)o)->state;
    case H_SEM: return ((Sem*)o)->count > 0;
    case H_THREAD: return ((ThreadHead*)o)->finished;
    default: return 1;
    }
}

void plat_consume_locked(plat_obj* o)
{
    if (o->kind == H_EVENT && !((Event*)o)->manual) ((Event*)o)->state = 0;
    else if (o->kind == H_SEM) ((Sem*)o)->count--;
}

HANDLE CreateEventA(void* sa, BOOL manual, BOOL initial, const char* name)
{
    (void)sa;
    if (name) plat_log("CreateEventA: named event \"%s\" is not shared\n", name);
    Event* e = (Event*)plat_obj_new(H_EVENT, sizeof(Event), NULL);
    if (!e) return NULL;
    e->manual = manual != 0;
    e->state = initial != 0;
    return e;
}

static BOOL set_event(HANDLE h, int state)
{
    Event* e = (Event*)plat_obj_get(h, H_EVENT);
    if (!e) return 0;
    os_lock_acquire(&g_wait_lock);
    e->state = state;
    if (state) os_cond_broadcast(&g_wait_cond);
    os_lock_release(&g_wait_lock);
    return 1;
}
BOOL SetEvent(HANDLE h) { return set_event(h, 1); }
BOOL ResetEvent(HANDLE h) { return set_event(h, 0); }

HANDLE CreateSemaphoreA(void* sa, int32_t initial, int32_t max, const char* name)
{
    (void)sa;
    if (name) plat_log("CreateSemaphoreA: named semaphore \"%s\" is not shared\n", name);
    if (initial < 0 || max <= 0 || initial > max) { plat_set_error(ERROR_INVALID_PARAMETER); return NULL; }
    Sem* s = (Sem*)plat_obj_new(H_SEM, sizeof(Sem), NULL);
    if (!s) return NULL;
    s->count = initial;
    s->max = max;
    return s;
}

BOOL ReleaseSemaphore(HANDLE h, int32_t n, int32_t* prev)
{
    Sem* s = (Sem*)plat_obj_get(h, H_SEM);
    if (!s) return 0;
    os_lock_acquire(&g_wait_lock);
    if (n <= 0 || s->count + n > s->max)
    {
        os_lock_release(&g_wait_lock);
        plat_set_error(ERROR_INVALID_PARAMETER);  /* Win32: ERROR_TOO_MANY_POSTS */
        return 0;
    }
    if (prev) *prev = s->count;
    s->count += n;
    os_cond_broadcast(&g_wait_cond);
    os_lock_release(&g_wait_lock);
    return 1;
}

/* Counters the watchdog in main.cpp prints: they separate "the main thread is waiting on an object"
 * from "it is spinning in game code" without a debugger. */
volatile unsigned fnv_wait_calls;
volatile unsigned fnv_wait_last;

DWORD WaitForMultipleObjects(DWORD n, const HANDLE* hs, BOOL all, DWORD ms)
{
    if (!n || n > 64) { plat_set_error(ERROR_INVALID_PARAMETER); return WAIT_FAILED; }
    ++fnv_wait_calls;
    fnv_wait_last = (unsigned)(uintptr_t)hs[0];
#ifdef __3DS__
    /* A hang after the last game log line is either an I/O read or one of these waits; trace the
     * first few so the last log line tells which. */
    static int s_waits;
    int trace = ms == INFINITE && s_waits < 24;
    if (trace) { ++s_waits; plat_log("wait begin: n=%u hs=%p,%p all=%u\n", (unsigned)n, (void*)hs[0], n > 1 ? (void*)hs[1] : 0, (unsigned)all); }
#endif
    plat_obj* o[64];
    for (DWORD i = 0; i < n; ++i)
        if (!(o[i] = plat_obj_get(hs[i], 0))) return WAIT_FAILED;
    uint64_t start = os_ticks(), freq = os_tick_freq();
    DWORD r = WAIT_TIMEOUT;
    os_lock_acquire(&g_wait_lock);
    for (;;)
    {
        if (all)
        {
            DWORD k = 0;
            while (k < n && plat_signaled_locked(o[k])) ++k;
            if (k == n)
            {
                for (k = 0; k < n; ++k) plat_consume_locked(o[k]);
                r = WAIT_OBJECT_0;
                break;
            }
        }
        else
        {
            DWORD k = 0;
            while (k < n && !plat_signaled_locked(o[k])) ++k;
            if (k < n)
            {
                plat_consume_locked(o[k]);
                r = WAIT_OBJECT_0 + k;
                break;
            }
        }
        if (ms == 0) break;
        int64_t left = -1;
        if (ms != INFINITE)
        {
            uint64_t el_ns = (os_ticks() - start) * 1000000000ull / freq;
            left = (int64_t)ms * 1000000 - (int64_t)el_ns;
            if (left <= 0) break;
        }
        os_cond_wait(&g_wait_cond, &g_wait_lock, left);
    }
    os_lock_release(&g_wait_lock);
#ifdef __3DS__
    if (trace) plat_log("wait end: r=%u\n", (unsigned)r);
#endif
    return r;
}

DWORD WaitForSingleObject(HANDLE h, DWORD ms) { return WaitForMultipleObjects(1, &h, 0, ms); }
DWORD WaitForSingleObjectEx(HANDLE h, DWORD ms, BOOL alertable) { (void)alertable; return WaitForSingleObject(h, ms); }
