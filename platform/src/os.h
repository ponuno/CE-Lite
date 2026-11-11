/* os.h: the small OS backend the Win32 layer is written against.
 * Two implementations: os_3ds.c (libctru, the target) and os_posix.c (host, for tests). */
#ifndef FNVPLAT_OS_H
#define FNVPLAT_OS_H

#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* ---- virtual memory: a reservation is address space only; commit maps zeroed RW pages ---- */
#define OS_PAGE 4096u
void* os_vm_reserve(size_t size, size_t align);      /* NULL if no address space left */
int   os_vm_commit(void* addr, size_t size);         /* pages not committed yet; 0 = ok */
int   os_vm_decommit(void* addr, size_t size);       /* committed pages; 0 = ok */
void  os_vm_release(void* base, size_t size);        /* whole reservation, after decommit */
uint64_t os_mem_total(void);                         /* memory the game may use */
uint64_t os_mem_free(void);
/* bytes the game committed through VirtualAlloc (its real live footprint: os_mem_free on the 3DS
 * does not change when committed pages are mapped) and its high-water mark */
uint64_t os_mem_used(void);
uint64_t os_mem_peak(void);
uint64_t os_mem_heap_left(void);                     /* bytes still free in the newlib heap (0: unknown) */
void     os_mem_reset_peak(void);

/* ---- a non-recursive lock and a condition variable ---- */
typedef struct { uint32_t opaque[2]; } os_lock;      /* 3DS LightLock = 4 bytes, posix: pointer */
typedef struct { uint32_t opaque[2]; } os_cond;
void os_lock_init(os_lock*);
void os_lock_acquire(os_lock*);
int  os_lock_try(os_lock*);                          /* 1 = acquired */
void os_lock_release(os_lock*);
void os_lock_destroy(os_lock*);
void os_cond_init(os_cond*);
int  os_cond_wait(os_cond*, os_lock*, int64_t timeout_ns);   /* timeout < 0: forever; 0 = signalled, 1 = timed out */
void os_cond_broadcast(os_cond*);

/* ---- threads ---- */
typedef void (*os_thread_fn)(void* arg);
/* a detached thread: it frees its own resources when fn returns; 0 = started */
int os_thread_start(os_thread_fn fn, void* arg, size_t stack, int priority_delta, int core);
uint32_t os_thread_id(void);
void os_thread_yield(void);
void os_sleep_ns(int64_t ns);
int  os_cpu_count(void);

/* ---- time ---- */
uint64_t os_ticks(void);                             /* monotonic */
uint64_t os_tick_freq(void);
uint64_t os_unix_ms(void);                           /* wall clock, ms since 1970-01-01 UTC */

/* ---- paths and log ---- */
const char* os_game_root(void);                      /* the game folder: "sdmc:/3ds/fnv/" or $FNV_ROOT */
void os_set_game_root(const char* root);             /* tests: another folder (ends with '/') */
void os_log_write(const char* text, size_t len);     /* console + log file */
void os_log_open(void);                              /* open the log file (from main, after libctru is up) */
/* Push buffered log text to the card.  os_log_write() flushes on a size and
 * time budget, so call this where the log has to be on the card already:
 * before abort, and before the process exits. */
void os_log_flush(void);
/* Fill both top-screen LCD buffers with black.  Call after switching the top
 * screen to BGR8 so old RGB565 console text cannot linger as colour noise
 * while the first scene loads. */
void os_clear_top_lcd(void);
/* Stage 5 draws into both LCD framebuffers; writing console text to them would
 * flash log lines over the 3D output and corrupt their pixel format. */
void os_log_console(int enabled);
void os_fatal_hook(void);                            /* before abort: show the console, wait for a key */

#ifdef __cplusplus
}
#endif
#endif
