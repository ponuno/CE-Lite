/* thread.c: CreateThread and friends, TLS slots, last error, fs:[0x2c]. */
#include <setjmp.h>
#include <stdlib.h>
#include <string.h>
#include "plat.h"

typedef DWORD (*ThreadProc)(void*);  /* __stdcall on x86; plain AAPCS here */

typedef struct {
    plat_obj o;
    int finished;        /* must follow the header: plat_signaled_locked reads it */
    DWORD exit_code;
    ThreadProc fn;
    void* param;
    size_t stack;
    int priority;        /* Win32 THREAD_PRIORITY_* */
    int suspended;       /* created with CREATE_SUSPENDED, not resumed yet */
    jmp_buf exit_jmp;    /* ExitThread returns here */
} Thread;

#define CREATE_SUSPENDED 0x4
#define STILL_ACTIVE 259

static __thread Thread* t_self;
static __thread DWORD t_last_error;

void plat_set_error(DWORD e) { t_last_error = e; }
DWORD plat_get_error(void) { return t_last_error; }
DWORD GetLastError(void) { return t_last_error; }
void SetLastError(DWORD e) { t_last_error = e; }


static void thread_main(void* p)
{
    Thread* t = (Thread*)p;
    t_self = t;
    DWORD rc;
    if (setjmp(t->exit_jmp) == 0)
        rc = t->fn(t->param);
    else
        rc = t->exit_code;
    os_lock_acquire(&g_wait_lock);
    t->exit_code = rc;
    t->finished = 1;
    os_cond_broadcast(&g_wait_cond);
    os_lock_release(&g_wait_lock);
    plat_obj_unref(&t->o);   /* the running thread's own reference */
}

static int start(Thread* t)
{
    plat_obj_ref(&t->o);
    /* Win32 priority +n = more important; on the 3DS a lower number is more important */
    if (os_thread_start(thread_main, t, t->stack ? t->stack : 256 * 1024, -t->priority, -2))
    {
        plat_obj_unref(&t->o);
        return 0;
    }
    return 1;
}

HANDLE CreateThread(void* sa, size_t stack, ThreadProc fn, void* param, DWORD flags, DWORD* tid)
{
    (void)sa;
    Thread* t = (Thread*)plat_obj_new(H_THREAD, sizeof(Thread), NULL);
    if (!t) return NULL;
    t->fn = fn;
    t->param = param;
    t->stack = stack;
    t->exit_code = STILL_ACTIVE;
    if (flags & CREATE_SUSPENDED) t->suspended = 1;
    else if (!start(t)) { plat_obj_unref(&t->o); plat_set_error(ERROR_NOT_ENOUGH_MEMORY); return NULL; }
    if (tid) *tid = (DWORD)(uintptr_t)t;  /* = plat_thread_id() inside the thread */
    return t;
}

DWORD ResumeThread(HANDLE h)
{
    Thread* t = (Thread*)plat_obj_get(h, H_THREAD);
    if (!t) return (DWORD)-1;
    if (!t->suspended) return 0;
    t->suspended = 0;
    return start(t) ? 1 : (DWORD)-1;
}

DWORD SuspendThread(HANDLE h)
{
    (void)h;
    PLAT_STUB_ONCE("SuspendThread (cannot suspend a running thread; ignored)");
    return 0;
}

void ExitThread(DWORD code)
{
    Thread* t = t_self;
    if (!t) plat_fatal("ExitThread(%u) on the main thread", (unsigned)code);
    t->exit_code = code;
    longjmp(t->exit_jmp, 1);
}

BOOL GetExitCodeThread(HANDLE h, DWORD* code)
{
    Thread* t = (Thread*)plat_obj_get(h, H_THREAD);
    if (!t) return 0;
    os_lock_acquire(&g_wait_lock);
    *code = t->finished ? t->exit_code : STILL_ACTIVE;
    os_lock_release(&g_wait_lock);
    return 1;
}

BOOL SetThreadPriority(HANDLE h, int prio)
{
    if ((intptr_t)h == -2) { PLAT_STUB_ONCE("SetThreadPriority(current thread)"); return 1; }
    Thread* t = (Thread*)plat_obj_get(h, H_THREAD);
    if (!t) return 0;
    if (prio > 2 && prio != 15) prio = 2;   /* THREAD_PRIORITY_TIME_CRITICAL = 15 */
    if (prio < -2 && prio != -15) prio = -2;
    if (prio == 15) prio = 3;
    if (prio == -15) prio = -3;
    t->priority = prio;
    if (!t->suspended) PLAT_STUB_ONCE("SetThreadPriority on a running thread (applies at start only)");
    return 1;
}
BOOL SetThreadPriorityBoost(HANDLE h, BOOL off) { (void)h; (void)off; return 1; }

/* One id for a thread everywhere: CreateThread's *tid, GetCurrentThreadId, CRITICAL_SECTION.OwningThread.
 * Our threads: the object's address (known before the thread runs); others (main): the kernel id. */
uint32_t plat_thread_id(void) { return t_self ? (uint32_t)(uintptr_t)t_self : os_thread_id(); }
DWORD GetCurrentThreadId(void) { return plat_thread_id(); }
HANDLE GetCurrentThread(void) { return (HANDLE)(intptr_t)-2; }
HANDLE GetCurrentProcess(void) { return (HANDLE)(intptr_t)-1; }
DWORD GetCurrentProcessId(void) { return 1; }

void Sleep(DWORD ms)
{
    if (ms == 0) os_thread_yield();
    else os_sleep_ns((int64_t)ms * 1000000);
}
DWORD SleepEx(DWORD ms, BOOL alertable) { (void)alertable; Sleep(ms); return 0; }
BOOL SwitchToThread(void) { os_thread_yield(); return 1; }

/* ---------------- TLS slots ---------------- */
#define TLS_SLOTS 128
#define TLS_OUT_OF_INDEXES 0xFFFFFFFFu
static __thread void* t_slots[TLS_SLOTS];
static uint32_t s_slot_used[TLS_SLOTS / 32];

DWORD TlsAlloc(void)
{
    os_lock_acquire(&g_wait_lock);
    for (DWORD i = 0; i < TLS_SLOTS; ++i)
        if (!(s_slot_used[i >> 5] & (1u << (i & 31))))
        {
            s_slot_used[i >> 5] |= 1u << (i & 31);
            os_lock_release(&g_wait_lock);
            t_slots[i] = NULL;
            return i;
        }
    os_lock_release(&g_wait_lock);
    plat_set_error(ERROR_NOT_ENOUGH_MEMORY);
    return TLS_OUT_OF_INDEXES;
}
BOOL TlsFree(DWORD i)
{
    if (i >= TLS_SLOTS) { plat_set_error(ERROR_INVALID_PARAMETER); return 0; }
    os_lock_acquire(&g_wait_lock);
    s_slot_used[i >> 5] &= ~(1u << (i & 31));
    os_lock_release(&g_wait_lock);
    return 1;
}
void* TlsGetValue(DWORD i)
{
    if (i >= TLS_SLOTS) { plat_set_error(ERROR_INVALID_PARAMETER); return NULL; }
    t_last_error = 0;
    return t_slots[i];
}
BOOL TlsSetValue(DWORD i, void* v)
{
    if (i >= TLS_SLOTS) { plat_set_error(ERROR_INVALID_PARAMETER); return 0; }
    t_slots[i] = v;
    return 1;
}

/* ---------------- fs:[0x2c]: the thread's TLS array ----------------
 * MSVC code reads its __declspec(thread) block as ((char**)fs:[0x2c])[_tls_index]. The exe's TLS
 * image is .tdata.fnv (dataextract), the start of this thread's copy is __fnv_tls_begin, and
 * _tls_index is 0 (the exe has a single TLS directory). */
extern __thread char __fnv_tls_begin[];
int _tls_index = 0;   /* units that read it by this name */
/* the same variable as the C++ global "const unsigned long _tls_index" (MS-mangled, '@' -> '~' by the stitcher) */
const unsigned long fnv_tls_index_cxx __asm__("\"?_tls_index~~3KC\"") = 0;
static __thread void* t_tls_array[1];

unsigned long __fnv_readfsdword(unsigned long offset)
{
    if (offset == 0x2c)
    {
        if (!t_tls_array[0]) t_tls_array[0] = __fnv_tls_begin;
        return (unsigned long)(uintptr_t)t_tls_array;
    }
    plat_fatal("__readfsdword(%#lx): only 0x2c (TLS array) is supported", offset);
}
