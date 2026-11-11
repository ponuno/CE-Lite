/* os_posix.c: the os_* backend on a POSIX host, for tests of the Win32 layer. */
#define _GNU_SOURCE
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <malloc.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <sys/syscall.h>
#include "os.h"

void* os_vm_reserve(size_t size, size_t align)
{
    size_t total = size + align;
    char* p = (char*)mmap(NULL, total, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_NORESERVE, -1, 0);
    if (p == MAP_FAILED) return NULL;
    char* a = (char*)(((uintptr_t)p + align - 1) & ~(uintptr_t)(align - 1));
    if (a > p) munmap(p, a - p);
    if (p + total > a + size) munmap(a + size, p + total - (a + size));
    return a;
}
/* committed-by-the-game footprint: newlib/glibc heap in use plus pages committed through VirtualAlloc
 * (the 3DS backend reports the same pair; os_mem_free here is a fixed test value) */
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
    if (now > peak) __atomic_store_n(&s_peak, now, __ATOMIC_SEQ_CST);
}

int os_vm_commit(void* addr, size_t size)
{
    if (mprotect(addr, size, PROT_READ | PROT_WRITE)) return -1;
    mem_committed_add(size);
    return 0;
}
int os_vm_decommit(void* addr, size_t size)
{
    madvise(addr, size, MADV_DONTNEED);  /* the next commit sees zeroes again */
    if (mprotect(addr, size, PROT_NONE)) return -1;
    __atomic_sub_fetch(&s_committed, size, __ATOMIC_SEQ_CST);
    return 0;
}
void os_vm_release(void* base, size_t size) { munmap(base, size); }
uint64_t os_mem_total(void) { return 256ull << 20; }
uint64_t os_mem_free(void) { return 128ull << 20; }

_Static_assert(sizeof(void*) <= sizeof(os_lock), "os_lock");
void os_lock_init(os_lock* l)
{
    pthread_mutex_t* m = (pthread_mutex_t*)malloc(sizeof *m);
    pthread_mutex_init(m, NULL);
    memcpy(l, &m, sizeof m);
}
static pthread_mutex_t* M(os_lock* l) { pthread_mutex_t* m; memcpy(&m, l, sizeof m); return m; }
void os_lock_acquire(os_lock* l) { pthread_mutex_lock(M(l)); }
int os_lock_try(os_lock* l) { return pthread_mutex_trylock(M(l)) == 0; }
void os_lock_release(os_lock* l) { pthread_mutex_unlock(M(l)); }
void os_lock_destroy(os_lock* l) { pthread_mutex_t* m = M(l); if (m) { pthread_mutex_destroy(m); free(m); } memset(l, 0, sizeof *l); }
void os_cond_init(os_cond* c)
{
    pthread_cond_t* v = (pthread_cond_t*)malloc(sizeof *v);
    pthread_condattr_t a;
    pthread_condattr_init(&a);
    pthread_condattr_setclock(&a, CLOCK_MONOTONIC);
    pthread_cond_init(v, &a);
    memcpy(c, &v, sizeof v);
}
static pthread_cond_t* C(os_cond* c) { pthread_cond_t* v; memcpy(&v, c, sizeof v); return v; }
int os_cond_wait(os_cond* c, os_lock* l, int64_t timeout_ns)
{
    if (timeout_ns < 0) { pthread_cond_wait(C(c), M(l)); return 0; }
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    int64_t ns = ts.tv_nsec + timeout_ns;
    ts.tv_sec += ns / 1000000000;
    ts.tv_nsec = ns % 1000000000;
    return pthread_cond_timedwait(C(c), M(l), &ts) ? 1 : 0;
}
void os_cond_broadcast(os_cond* c) { pthread_cond_broadcast(C(c)); }

typedef struct { os_thread_fn fn; void* arg; } Start;
static void* entry(void* p)
{
    Start st = *(Start*)p;
    free(p);
    st.fn(st.arg);
    return NULL;
}
int os_thread_start(os_thread_fn fn, void* arg, size_t stack, int priority_delta, int core)
{
    (void)priority_delta; (void)core;
    Start* st = (Start*)malloc(sizeof *st);
    if (!st) return -1;
    st->fn = fn;
    st->arg = arg;
    pthread_attr_t a;
    pthread_attr_init(&a);
    pthread_attr_setdetachstate(&a, PTHREAD_CREATE_DETACHED);
    if (stack) pthread_attr_setstacksize(&a, stack < 65536 ? 65536 : stack);
    pthread_t t;
    int rc = pthread_create(&t, &a, entry, st);
    pthread_attr_destroy(&a);
    if (rc) { free(st); return -1; }
    return 0;
}
uint32_t os_thread_id(void) { return (uint32_t)syscall(SYS_gettid); }
void os_thread_yield(void) { sched_yield(); }
void os_sleep_ns(int64_t ns)
{
    struct timespec ts = { (time_t)(ns / 1000000000), (long)(ns % 1000000000) };
    if (ns <= 0) sched_yield(); else nanosleep(&ts, NULL);
}
int os_cpu_count(void) { return 2; }

uint64_t os_ticks(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + ts.tv_nsec;
}
uint64_t os_tick_freq(void) { return 1000000000ull; }
uint64_t os_unix_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    return (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static const char* s_root;
const char* os_game_root(void)
{
    const char* r = s_root ? s_root : getenv("FNV_ROOT");
    return r ? r : "./";
}
void os_set_game_root(const char* root) { s_root = root; }
void os_log_write(const char* text, size_t len) { fwrite(text, 1, len, stderr); }
void os_log_open(void) {}
void os_log_flush(void) { fflush(stderr); }
void os_log_console(int enabled) { (void)enabled; }
void os_clear_top_lcd(void) {}
void os_fatal_hook(void) {}
