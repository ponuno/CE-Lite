/* init.c: the exe's C++ static initializers.
 * The MSVC start-up code (_cinit) calls _initterm(&__xc_a, &__xc_z), which walks a table of function
 * pointers (the .CRT$XCx sections) before main. The decompiled units have no dynamic initializers of their
 * own: settings, singletons and the data handler are all constructed from this table.
 * dataextract finds the table in the exe (the push/push/call of _initterm) and defines
 * __fnv_xc_begin/__fnv_xc_end; its pointers are relocated like any other, so an entry is either a compiled
 * function or a numbered trap (code that is not compiled yet) - traps are skipped and counted. */
#include "plat.h"
#include <stdio.h>

#ifdef __3DS__
/* The per-slot log is what makes stages 1b/2 slow on the 3DS (tens of thousands of console + SD
 * writes). Keep the initializers themselves, drop the per-slot lines: default quiet, verbose only
 * when sdmc:/3ds/fnv/verbose.txt exists (needed when a crash in stage 1 must name the slot). */
static int s_init_verbose = -1;
static int init_verbose(void)
{
    if (s_init_verbose < 0)
    {
        FILE* f = fopen("sdmc:/3ds/fnv/verbose.txt", "rb");
        s_init_verbose = f != NULL;
        if (f) fclose(f);
    }
    return s_init_verbose;
}
#else
#define init_verbose() 1
#endif

extern void (*const __fnv_xc_begin[])(void) __attribute__((weak));
extern void (*const __fnv_xc_end[])(void) __attribute__((weak));
extern char __fnv_traps[] __attribute__((weak));
extern char __fnv_traps_end[] __attribute__((weak));

extern char __fnv_imports_begin[] __attribute__((weak));
extern char __fnv_imports_end[] __attribute__((weak));

/* "not a real initializer": a numbered trap (code not compiled yet) or an import stub (__fnv_imp_*, imports.c): a table slot
 * that resolves to one is a pointer into Windows code, not something to call without arguments */
static int is_trap(const void* f)
{
    return (__fnv_traps && (const char*)f >= __fnv_traps && (const char*)f < __fnv_traps_end) ||
           (__fnv_imports_begin && (const char*)f >= __fnv_imports_begin && (const char*)f < __fnv_imports_end);
}

/* runs initializers [first, last) of the table (all if last < 0); returns how many ran */
int plat_run_static_init(int first, int last)
{
    if (!__fnv_xc_begin || !__fnv_xc_end)
    {
        plat_log("static init: no initializer table in this build\n");
        return 0;
    }
    int total = (int)(__fnv_xc_end - __fnv_xc_begin);
    if (last < 0 || last > total) last = total;
    int ran = 0, skipped_trap = 0, empty = 0;
    for (int i = first; i < last; ++i)
    {
        void (*f)(void) = __fnv_xc_begin[i];
        if (!f) { ++empty; continue; }
        if (is_trap(f))
        {
            ++skipped_trap;
            if (init_verbose()) plat_log("static init %d/%d: %p is not compiled yet (trap #%d), skipped\n", i, total, (void*)f,
                     (int)(((const char*)f - __fnv_traps) / 4));
            continue;
        }
#ifdef __3DS__
        if (init_verbose() || (i & 1023) == 0)
#endif
        plat_log("static init %d/%d: %p\n", i, total, (void*)f);   /* the last line before a crash names the culprit */
        f();
        ++ran;
    }
    plat_log("static init: %d ran, %d skipped (not compiled), %d empty, of %d slots\n", ran, skipped_trap, empty, last - first);
    return ran;
}

/* The C initializer table (__xi_a.._xi_z): int(void) functions of the CRT. Return values are logged and ignored. */
extern int (*const __fnv_xi_begin[])(void) __attribute__((weak));
extern int (*const __fnv_xi_end[])(void) __attribute__((weak));

int plat_run_c_init(void)
{
    if (!__fnv_xi_begin || !__fnv_xi_end) { plat_log("c init: no table in this build\n"); return 0; }
    int total = (int)(__fnv_xi_end - __fnv_xi_begin), ran = 0, skipped = 0;
    for (int i = 0; i < total; i++)
    {
        int (*f)(void) = __fnv_xi_begin[i];
        if (!f) continue;
        if (is_trap(f)) { skipped++; continue; }
        plat_log("c init %d/%d: %p\n", i, total, (void*)f);
        int r = f();
        if (r) plat_log("c init %d returned %d\n", i, r);
        ran++;
    }
    plat_log("c init: %d ran, %d skipped (not compiled), of %d slots\n", ran, skipped, total);
    return ran;
}

/* What the exe's own start-up code calls before the tables (found by hand, not in any table).
 * FUN_00866690 (InitializeGlobal; `this` unused): builds the CRT-level singleton DAT_011f6118, then calls InitHolder
 * (0x00aa2020: the allocator holder DAT_011f6080 that NiMalloc/NiFree read), then touches the std singleton. */
extern void __fnv_F_00866690(void* self) __attribute__((weak));
extern void __fnv_F_00aa2020(void) __attribute__((weak));

/* g_osGlobals (exe 0x011dea0c): the exe's WinMain creates the OSGlobals singleton and stores it there; that code is
 * not part of the decompiled start-up we run, so the pointer stayed null. TESFile::GetParentTESFile reads
 * OSGlobals::mainThreadID (+0x10) to tell the main thread (return its own TESFile) from a file-reader thread (make a
 * per-thread copy), and dozens of folded getters dereference fields of this object. Keep a zeroed stand-in with
 * mainThreadID set to this thread, so the main thread takes the direct path instead of crashing on null. */
static unsigned char s_os_globals[0x28] __attribute__((aligned(8)));
extern unsigned char __fnv_D_011dea0c[];

/* BSAudio (exe 0x011f6d98): created by the engine's audio start-up, which we do not run. Dead-actor
 * initialization (TESObjectREFR_InitItem -> Actor::SetActorLifeState(2) -> BSAudioManager_StopMovingSounds ->
 * ComposeMessage 0x00ADB1A0) starts with Ready(), i.e. `((BSAudio*)DAT_011f6d98)->bInitialized` at +5, and
 * dereferenced the null global (SIGSEGV at 0x00ADB1A0+0x24). A zeroed stand-in makes every Ready() false, so
 * audio messages are dropped instead of crashing; bInitialized stays 0 unless the real audio init runs. */
static unsigned char s_bs_audio[0x80] __attribute__((aligned(8)));
extern unsigned char __fnv_D_011f6d98[];

void plat_run_boot(void)
{
    if (__fnv_F_00866690 && !is_trap((const void*)__fnv_F_00866690))
    {
        plat_log("boot: InitializeGlobal (0x00866690)\n");
        __fnv_F_00866690(0);
    }
    else if (__fnv_F_00aa2020 && !is_trap((const void*)__fnv_F_00aa2020))
    {
        plat_log("boot: InitHolder only (0x00aa2020): InitializeGlobal is not compiled\n");
        __fnv_F_00aa2020();
    }
    else
        plat_log("boot: nothing to run\n");
    *(void**)__fnv_D_011dea0c = s_os_globals;
    *(uint32_t*)(s_os_globals + 0x10) = plat_thread_id();
    plat_log("boot: g_osGlobals stand-in %p, main thread 0x%x\n", (void*)s_os_globals, (unsigned)plat_thread_id());
    if (!*(void**)__fnv_D_011f6d98)
    {
        *(void**)__fnv_D_011f6d98 = s_bs_audio;             /* bInitialized (+5) stays 0 */
        plat_log("boot: BSAudio stand-in %p (not initialized; audio messages are dropped)\n", (void*)s_bs_audio);
    }
    plat_log("boot: done\n");
}

/* ---------------- pointers the 3dsx loader cannot relocate ----------------
 * Some pointers sit at unaligned offsets in the exe's data (packed MSVC structs). The 3dsx format only
 * relocates aligned words, so dataextract lists them as (site, value) pairs; they are written here,
 * before any other constructor (priority 102 runs after plat_init's 101). */
#include <string.h>
extern const unsigned __fnv_fixups[] __attribute__((weak));

__attribute__((constructor(102))) static void plat_apply_fixups(void)
{
    if (!__fnv_fixups) return;
    unsigned n = __fnv_fixups[0];
    const unsigned* p = __fnv_fixups + 1;
    for (unsigned i = 0; i < n; ++i)
        memcpy((void*)(uintptr_t)p[2 * i], &p[2 * i + 1], 4);
}

/* MXCSR as the x87/SSE shims of the units see it */
unsigned int __fnv_mxcsr = 0x1F80;

#ifdef __3DS__
/* libctru's start-up (stack_adjust.s) calls __libc_init_array before main. We run the same table, but say which
 * constructor is about to run: the last "init_array i/N" line of the log names the culprit of a crash (look up the address
 * with addr2line). Both functions are defined here so that newlib's init.o (which defines them too) is not pulled in. */
extern void (*__preinit_array_start[])(void) __attribute__((weak));
extern void (*__preinit_array_end[])(void) __attribute__((weak));
extern void (*__init_array_start[])(void) __attribute__((weak));
extern void (*__init_array_end[])(void) __attribute__((weak));
extern void (*__fini_array_start[])(void) __attribute__((weak));
extern void (*__fini_array_end[])(void) __attribute__((weak));

void __libc_init_array(void)
{
    for (void (**p)(void) = __preinit_array_start; p < __preinit_array_end; p++) (*p)();
    int total = (int)(__init_array_end - __init_array_start), i = 0;
    for (void (**p)(void) = __init_array_start; p < __init_array_end; p++, i++)
    {
        if (i >= 2) plat_log("init_array %d/%d: %p\n", i, total, (void*)*p);   /* 0 and 1 are our own, before the log exists */
        (*p)();
    }
}

void __libc_fini_array(void)
{
    for (void (**p)(void) = __fini_array_end; p > __fini_array_start;) (*--p)();
}
#endif

#if defined(__3DS__) || defined(FNV_EMU)
/* The units' own global constructors (Clang's _GLOBAL__sub_I_*) are moved out of .init_array by the Makefile (objcopy renames
 * the section to fnv_unit_init): they must not run before the exe's start-up code has made the allocator, the settings
 * and the rest. plat_run_unit_ctors runs them, named in the log, from main. Returns the number run. */
extern void (*__start_fnv_unit_init[])(void) __attribute__((weak));
extern void (*__stop_fnv_unit_init[])(void) __attribute__((weak));

int plat_run_unit_ctors(int first, int last)
{
    int total = (int)(__stop_fnv_unit_init - __start_fnv_unit_init), n = 0;
    if (last < 0 || last > total) last = total;
    for (int i = first; i < last; i++, n++)
    {
        plat_log("unit ctor %d/%d: %p\n", i, total, (void*)__start_fnv_unit_init[i]);
        __start_fnv_unit_init[i]();
    }
    return n;
}
#endif
