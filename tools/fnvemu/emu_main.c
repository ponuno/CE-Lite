/* fnvemu: the same start-up as fnvload on the 3DS (stages 0..3), run under qemu-arm on the PC.
 * Keep stage 3 in step with fnvload/main.cpp. */
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <unistd.h>
#include <signal.h>
#include <unwind.h>
#include <string.h>
#include "os.h"
#if defined(__linux__) && defined(__arm__)
#include <ucontext.h>
#include <sys/time.h>
#include <pthread.h>
#endif
void plat_log(const char* fmt, ...);
int plat_run_c_init(void);
int plat_run_static_init(int, int);
int plat_run_unit_ctors(int, int);
void plat_run_boot(void);
void fnv_hkshim_init(void);
void* __fnv_F_0044fb20(void* self, const char* dataDir, void* cb, void* owner, void* extra, void* user);  /* TES constructor */
int   __fnv_F_00463070(void* dataHandler, int downloadedOnly);                                  /* LoadDataFiles */
void  __fnv_F_00a89cc0(void);                                                                    /* NiMain start-up */
void  __fnv_F_00aa7eb0(void);                                                                    /* NiFile IO subsystem: semaphores, queue, "Serialized IO Thread" */
void* __fnv_F_00462f40(void* dh, const char* name);   /* TESDataHandler::LookupTESFile */
void  __fnv_F_00471d00(void* file, int enable);        /* TESFile enable */
extern void* __fnv_D_011c3f2c;   /* TESDataHandler* */
extern void* __fnv_D_011dea10;   /* TES* */

/* On abort() (glibc heap corruption, assert...) print the call chain from the ARM unwind tables:
 * gdb cannot unwind through libc here.  report.py symbolises the "abort bt:" line. */
struct bt { void* a[48]; int n; };
static _Unwind_Reason_Code bt_cb(struct _Unwind_Context* c, void* arg)
{
    struct bt* t = (struct bt*)arg;
    if (t->n < 48) t->a[t->n++] = (void*)_Unwind_GetIP(c);
    return _URC_NO_REASON;
}
static void on_abort(int sig)
{
    struct bt t; t.n = 0;
    _Unwind_Backtrace(bt_cb, &t);
    char line[48 * 12 + 400]; int len = 0, i;
    len += snprintf(line + len, sizeof line - len, "abort bt:");
    for (i = 0; i < t.n; ++i) len += snprintf(line + len, sizeof line - len, " %p", t.a[i]);
    plat_log("%s\n", line);
    /* glibc has no unwind info for raise/abort, so the unwinder stops there: also scan the stack for words that look like
     * return addresses (the preceding instruction is a BL/BLX). */
    {
        extern char __executable_start, etext;
        unsigned* p = (unsigned*)__builtin_frame_address(0);
        len = 0; len += snprintf(line + len, sizeof line - len, "abort stack:");
        int cnt = 0;
        for (i = 0; i < 1500 && cnt < 40; ++i)
        {
            unsigned w = p[i];
            if ((w & 3) || w < (unsigned)&__executable_start + 4 || w >= (unsigned)&etext) continue;
            unsigned ins = ((unsigned*)w)[-1];
            if ((ins & 0x0F000000) == 0x0B000000 || (ins & 0x0FFFFFF0) == 0x012FFF30)
                { len += snprintf(line + len, sizeof line - len, " %x", w); ++cnt; }
        }
        plat_log("%s\n", line);
    }
    signal(sig, SIG_DFL);
    raise(sig);
}

/* Hang diagnosis: SIGALRM samples the guest PC into a ring; a thread prints a small histogram every 2 s.
 * Set FNVEMU_PC=1 to enable. This is emulator-only (the 3DS does not run this file). */
#if defined(__linux__) && defined(__arm__)
static volatile unsigned int g_pc_ring[256];
static volatile unsigned int g_sc_ring[256];
static volatile unsigned int g_a0_ring[256];
static volatile unsigned int g_a1_ring[256];
static volatile unsigned int g_a2_ring[256];
static volatile unsigned int g_pc_idx;
static volatile unsigned int g_pc_seen;

static void pc_sample(int sig, siginfo_t* si, void* ucv)
{
    (void)sig; (void)si;
    ucontext_t* uc = (ucontext_t*)ucv;
    unsigned idx = g_pc_idx;
    g_pc_ring[idx & 255] = (unsigned)uc->uc_mcontext.arm_pc;
    g_sc_ring[idx & 255] = (unsigned)uc->uc_mcontext.arm_r7;   /* ARM EABI syscall number */
    g_a0_ring[idx & 255] = (unsigned)uc->uc_mcontext.arm_r0;
    g_a1_ring[idx & 255] = (unsigned)uc->uc_mcontext.arm_r1;
    g_a2_ring[idx & 255] = (unsigned)uc->uc_mcontext.arm_r2;
    g_pc_idx = idx + 1;
}

static void* pc_sampler(void* arg)
{
    (void)arg;
    for (;;)
    {
        sleep(2);
        unsigned end = g_pc_idx, begin = g_pc_seen;
        if (end == begin) continue;
        if (end - begin > 128) begin = end - 128;
        unsigned pcs[16], cnt[16], used = 0;
        unsigned scs[8], scnt[8], sused = 0;
        unsigned rfds[8], rcounts[8], rnums[8], rused = 0;
        for (unsigned i = begin; i < end; ++i)
        {
            unsigned pc = g_pc_ring[i & 255], k;
            for (k = 0; k < used; ++k) if (pcs[k] == pc) { cnt[k]++; break; }
            if (k == used && used < 16) { pcs[used] = pc; cnt[used] = 1; used++; }
            unsigned sc = g_sc_ring[i & 255];
            for (k = 0; k < sused; ++k) if (scs[k] == sc) { scnt[k]++; break; }
            if (k == sused && sused < 8) { scs[sused] = sc; scnt[sused] = 1; sused++; }
            if (sc == 3) /* read(fd, buf, count); no pointer dereference in the sampler */
            {
                unsigned fd = g_a0_ring[i & 255], n = g_a2_ring[i & 255];
                for (k = 0; k < rused; ++k) if (rfds[k] == fd && rcounts[k] == n) { rnums[k]++; break; }
                if (k == rused && rused < 8) { rfds[rused] = fd; rcounts[rused] = n; rnums[rused] = 1; rused++; }
            }
        }
        g_pc_seen = end;
        char line[500]; int len = 0;
        len += snprintf(line + len, sizeof line - len, "PC sample:");
        for (unsigned k = 0; k < used; ++k)
            if (cnt[k] >= 2)
                len += snprintf(line + len, sizeof line - len, " 0x%x x%u", pcs[k], cnt[k]);
        len += snprintf(line + len, sizeof line - len, " | syscall:");
        for (unsigned k = 0; k < sused; ++k)
            if (scnt[k] >= 2)
                len += snprintf(line + len, sizeof line - len, " 0x%x x%u", scs[k], scnt[k]);
        if (rused)
        {
            len += snprintf(line + len, sizeof line - len, " | read:");
            for (unsigned k = 0; k < rused; ++k)
                if (rnums[k] >= 2)
                    len += snprintf(line + len, sizeof line - len, " fd=%u/0x%x x%u", rfds[k], rcounts[k], rnums[k]);
        }
        if (len > 0) write(2, line, (size_t)len);
    }
    return 0;
}

static void start_pc_sampler(void)
{
    if (!getenv("FNVEMU_PC")) return;
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_sigaction = pc_sample;
    sa.sa_flags = SA_SIGINFO | SA_RESTART;
    sigemptyset(&sa.sa_mask);
    sigaction(SIGALRM, &sa, 0);
    struct itimerval it;
    it.it_interval.tv_sec = 0; it.it_interval.tv_usec = 20000;
    it.it_value = it.it_interval;
    setitimer(ITIMER_REAL, &it, 0);
    pthread_t th;
    pthread_create(&th, 0, pc_sampler, 0);
}
#else
static void start_pc_sampler(void) {}
#endif

int main(void)
{
    signal(SIGABRT, on_abort);
    setvbuf(stderr, NULL, _IOLBF, 0);
    start_pc_sampler();
    int stop = getenv("FNVEMU_STAGE") ? atoi(getenv("FNVEMU_STAGE")) : 3;
#define MEM(what) plat_log("memory %s: free %u KiB, heap+vm %u KiB, heap left %u KiB, peak %u KiB\n", what, \
                           (unsigned)(os_mem_free() >> 10), (unsigned)(os_mem_used() >> 10), \
                           (unsigned)(os_mem_heap_left() >> 10), (unsigned)(os_mem_peak() >> 10))
    MEM("at start");
    plat_log("-- stage 0: boot\n");                      plat_run_boot();
    plat_log("-- stage 1a: C initializers\n");           plat_run_c_init();
    plat_log("-- stage 1b: C++ initializers\n");         plat_run_static_init(0, -1);
    /* The units' global constructors build Gamebryo objects (shaders, string tables) that need the Havok
     * memory stand-ins, NiMain (its static string table) and the NiFile subsystem. The original game does this
     * before it creates any of those objects; stage 2 runs before stage 3, so initialise them here. */
    plat_log("-- shared subsystems: Havok stand-ins, NiMain, NiFile\n");
    fnv_hkshim_init();
    __fnv_F_00a89cc0();
    plat_log("NiMain initialised\n");
    __fnv_F_00aa7eb0();
    plat_log("IO subsystem initialised\n");
    plat_log("-- stage 2: unit constructors\n");         plat_run_unit_ctors(0, -1);
    MEM("after unit constructors");
    plat_log("-- done\n");
    if (stop >= 3)
    {
        plat_log("-- stage 3: TES constructor + TESDataHandler::LoadDataFiles\n");
        MEM("before stage 3");
        /* TESDataHandler grew past 0x400: TESRegion::Load reads pRegionDataManager at +0x624. A short
         * calloc let that field land in the adjacent heap block (a string pointer) and the virtual
         * ApplyEntry call jumped into data. Keep the object zeroed and large enough for the whole class. */
        void* tes = calloc(1, 0x2000);
        __fnv_F_0044fb20(tes, "Data\\", 0, 0, 0, 0);
        __fnv_D_011dea10 = tes;
        plat_log("TES constructed; data handler = %p\n", __fnv_D_011c3f2c);
        MEM("after TES ctor");
        { void* mf = __fnv_F_00462f40(__fnv_D_011c3f2c, "FalloutNV.esm"); plat_log("master file FalloutNV.esm: %p\n", mf); if (mf) __fnv_F_00471d00(mf, 1);
          if (!mf) { plat_log("master file NOT FOUND: skipping LoadDataFiles\n"); goto finished; } }
        int r = __fnv_F_00463070(__fnv_D_011c3f2c, 0);
        plat_log("LoadDataFiles returned %d\n", r);
        MEM("after LoadDataFiles");
    }
finished:
    plat_log("fnvemu: finished\n");
    _exit(0);
}
