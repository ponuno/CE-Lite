// fnvload: the first run of the game's start-up code on the 3DS.
// Stage 1: the exe's C++ static initializers (the table the CRT walks before main).
// Everything goes to the screen and to sdmc:/3ds/fnv/fnvplat.log; the last line before a crash names the culprit
// (a pointer: look it up in fnvload.map, or as __fnv_F_<address> in the log of the function that follows).
#include <3ds.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <sys/stat.h>

#include "render_test.h"
#include "game.h"
#include "world.h"
#include "event_log.h"

extern "C" {
extern const char fnvload_build_id[];
void plat_log(const char* fmt, ...);void os_clear_top_lcd(void);
int plat_run_static_init(int first, int last);
int plat_run_unit_ctors(int first, int last);
int plat_run_c_init(void);
void plat_run_boot(void);
unsigned long long os_mem_free(void);
unsigned long long os_mem_used(void);
unsigned long long os_mem_peak(void);
unsigned long long os_mem_heap_left(void);
unsigned long long os_ticks(void);
unsigned long long os_tick_freq(void);
const char* os_game_root(void);
void os_log_open(void);
void os_log_flush(void);
int os_thread_start(void (*fn)(void*), void* arg, unsigned stack, int priority_delta, int core);
void os_sleep_ns(long long ns);
void fnv_hkshim_init(void);
// game functions / data used by stage 3 (linked from the stitched objects and fnv_data.o)
void* __fnv_F_0044fb20(void* self, const char* dataDir, void* cb, void* owner, void* extra, void* user);  // the TES constructor
void* __fnv_F_00462f40(void* dh, const char* name);   // TESDataHandler::LookupTESFile
void  __fnv_F_00471d00(void* file, int enable);        // enable a TESFile
int   __fnv_F_00463070(void* dataHandler, int downloadedOnly);                                  // TESDataHandler::LoadDataFiles
extern void* __fnv_D_011c3f2c;                                                                   // TESDataHandler*
extern void* __fnv_D_011dea10;                                                                   // TES*

// Havok is being replaced by Jolt: until then the pieces of the start-up code that build a Havok world are skipped.
void  __fnv_F_00541b80(void) {}                  // creates the debris/particle system of the world
void* __fnv_F_00c95a80(void* self) { return self; }   // hkpWorld constructor (left as raw memory)
void  __fnv_F_00624bf0(void) {}                  // Havok start-up (stream handlers, world set-up)
void  __fnv_F_00c68230(void) {}                  // InitHavokPhysics: hkBaseSystem + memory system (fnv_hkshim_init stands in)
void  __fnv_F_00a89cc0(void);                    // Gamebryo NiMain start-up: string table, NiStream loaders, ...
void  __fnv_F_00aa7eb0(void);                    // NiFile IO subsystem: semaphores, lock, queues, "Serialized IO Thread"

// Diagnostics (link with -Wl,--wrap=free,--wrap=realloc): the game frees objects that were not allocated by malloc
// (a pointer outside the heap).  Log the caller and ignore it instead of corrupting the heap.
void __real_free(void*);
void* __real_realloc(void*, size_t);
static int bad_ptr(void* p) { return p && ((unsigned)p < 0x08000000u || (unsigned)p >= 0x30000000u || ((unsigned)p & 3)); }
void __wrap_free(void* p)
{
    if (bad_ptr(p)) { plat_log("BAD free(%p) from %p\n", p, __builtin_return_address(0)); return; }
    __real_free(p);
}
void* __wrap_realloc(void* p, size_t n)
{
    if (bad_ptr(p)) { plat_log("BAD realloc(%p, %u) from %p\n", p, (unsigned)n, __builtin_return_address(0)); return malloc(n ? n : 1); }
    return __real_realloc(p, n);
}
}

#define SAY(...) do { printf(__VA_ARGS__); fflush(stdout); plat_log(__VA_ARGS__); } while (0)

static int is_dir(const char* p) { struct stat st; return stat(p, &st) == 0 && S_ISDIR(st.st_mode); }
static unsigned long long file_size(const char* p) { struct stat st; return stat(p, &st) == 0 ? (unsigned long long)st.st_size : 0; }
static void root_path(char* out, size_t n, const char* tail) { snprintf(out, n, "%s%s", os_game_root(), tail); }
static int data_dir_present(void) { char p[512]; root_path(p, sizeof p, "Data/"); return is_dir(p); }

/* Opt-in master override: sdmc:/3ds/fnv/master.txt contains one file name.
 * It lets the same SD card switch between the full ESM and a trimmed test ESM
 * without renaming 245 MiB files. */
static const char* master_name(void)
{
    static char name[128];
    static int loaded;
    if (!loaded)
    {
        loaded = 1;
        snprintf(name, sizeof name, "FalloutNV.esm");
        FILE* f = fopen("sdmc:/3ds/fnv/master.txt", "rb");
        if (f)
        {
            if (fgets(name, sizeof name, f))
            {
                size_t n = strlen(name);
                while (n && (name[n - 1] == '\n' || name[n - 1] == '\r' ||
                             name[n - 1] == ' ' || name[n - 1] == '\t'))
                    name[--n] = 0;
                if (!n) snprintf(name, sizeof name, "FalloutNV.esm");
            }
            fclose(f);
        }
    }
    return name;
}

static unsigned long long master_size(void)
{
    char p[512], tail[160];
    snprintf(tail, sizeof tail, "Data/%s", master_name());
    root_path(p, sizeof p, tail);
    return file_size(p);
}

/* live memory the game holds: newlib heap in use plus committed VirtualAlloc pages; os_mem_free on the
 * 3DS does not move when the game takes memory, so this is the number that shows the footprint */
static void say_mem(const char* what)
{
    SAY("memory %s: free %u KiB, heap+vm %u KiB, heap left %u KiB, peak %u KiB\n", what,
        (unsigned)(os_mem_free() >> 10), (unsigned)(os_mem_used() >> 10),
        (unsigned)(os_mem_heap_left() >> 10), (unsigned)(os_mem_peak() >> 10));
}

/* Opt-in unattended run: sdmc:/3ds/fnv/auto.txt skips the A/B prompts and runs stage 3 once.
 * Useful for Azahar and for a long hardware run that should start without a person at the console. */
static int auto_run(void)
{
    static int v = -1;
    if (v < 0)
    {
        FILE* f = fopen("sdmc:/3ds/fnv/auto.txt", "rb");
        v = f != NULL;
        if (f) fclose(f);
    }
    return v;
}

/* Opt-in fast path: sdmc:/3ds/fnv/renderonly.txt skips stages 0-3 and goes
 * straight to the citro3d scene.  Useful while iterating on cell.f3m/camera/
 * textures: seconds instead of the full ESM load.  Remove the file for a
 * normal start-up run. */
static int render_only(void)
{
    static int v = -1;
    if (v < 0)
    {
        FILE* f = fopen("sdmc:/3ds/fnv/renderonly.txt", "rb");
        v = f != NULL;
        if (f) fclose(f);
    }
    return v;
}

/* Stage 5 opt-ins.  play.txt runs the game after stage 3; gameonly.txt skips
 * stages 0-3 and loads the converted area directly, like renderonly.txt. */
static int play_mode(void)
{
    static int v = -1;
    if (v < 0)
    {
        FILE* f = fopen("sdmc:/3ds/fnv/play.txt", "rb");
        v = f != NULL;
        if (f) fclose(f);
    }
    return v;
}

static int game_only(void)
{
    static int v = -1;
    if (v < 0)
    {
        FILE* f = fopen("sdmc:/3ds/fnv/gameonly.txt", "rb");
        v = f != NULL;
        if (f) fclose(f);
    }
    return v;
}

/* M5 world viewer: worldonly.txt loads the per-cell catalog directly. */
static int world_only(void)
{
    static int v = -1;
    if (v < 0)
    {
        FILE* f = fopen("sdmc:/3ds/fnv/worldonly.txt", "rb");
        v = f != NULL;
        if (f) fclose(f);
    }
    return v;
}

// returns 1 on B / auto.txt, 0 on START
static int wait_start(const char* msg)
{
    if (auto_run()) { SAY("%s (auto.txt)\n", msg); return 1; }
    SAY("\n%s\nPress B to continue, START to exit.\n", msg);
    while (aptMainLoop())
    {
        hidScanInput();
        if (hidKeysDown() & KEY_B) return 1;
        if (hidKeysDown() & KEY_START) break;
        gfxFlushBuffers();
        gfxSwapBuffers();
        gspWaitForVBlank();
    }
    return 0;
}

/* A low-priority heartbeat: if the console stops while LoadDataFiles runs, the next watchdog line
 * separates "the whole process/scheduler is stuck" from "the main thread is blocked in one place". */
static volatile int g_watchdog_stop;
extern volatile unsigned fnv_loadform_calls, fnv_loadform_type;
extern volatile unsigned fnv_wait_calls, fnv_wait_last;
extern volatile unsigned fnv_read_calls;
extern volatile unsigned long long fnv_read_bytes;
extern volatile unsigned fnv_read_small, fnv_read_mid, fnv_read_big;
static void watchdog(void*)
{
    unsigned n = 0, last = 0, last_wait = 0, last_read = 0;
    unsigned long long last_bytes = 0;
    while (!g_watchdog_stop)
    {
        os_sleep_ns(5000000000LL);
        if (g_watchdog_stop) break;
        unsigned calls = fnv_loadform_calls, waits = fnv_wait_calls, reads = fnv_read_calls;
        unsigned long long bytes = fnv_read_bytes;
        unsigned long long delta = bytes - last_bytes;
        plat_log("watchdog: alive %u, LoadForm %u (+%u), waits %u (+%u), reads %u (+%u) %u MiB, %u KiB/s, "
                 "size <4K %u / <64K %u / big %u, last type %u\n",
                 ++n, calls, calls - last, waits, waits - last_wait, reads, reads - last_read,
                 (unsigned)(bytes >> 20), (unsigned)(delta / 5 >> 10),
                 (unsigned)fnv_read_small, (unsigned)fnv_read_mid, (unsigned)fnv_read_big,
                 (unsigned)fnv_loadform_type);
        last = calls;
        last_wait = waits;
        last_read = reads;
        last_bytes = bytes;
    }
}

static void stage3()
{
    SAY("-- stage 3: TES constructor + TESDataHandler::LoadDataFiles\n");
    SAY("game root: %s (Data/ %s)\n", os_game_root(), data_dir_present() ? "found" : "MISSING");
    SAY("master: %s\n", master_name());
    if (data_dir_present()) SAY("master file on disk: %llu bytes\n", master_size());
    say_mem("before stage 3");
    /* TESDataHandler grew past 0x400: TESRegion::Load reads pRegionDataManager at +0x624. A short calloc
     * let that field land in the adjacent heap block and the virtual ApplyEntry call jumped into data. */
    void* tes = calloc(1, 0x2000);
    __fnv_F_0044fb20(tes, "Data\\", 0, 0, 0, 0);
    __fnv_D_011dea10 = tes;                    // what the caller of the constructor does with the result
    SAY("TES constructed; data handler = %p\n", __fnv_D_011c3f2c);
    say_mem("after TES ctor");
    { void* mf = __fnv_F_00462f40(__fnv_D_011c3f2c, master_name()); plat_log("master file %s: %p\n", master_name(), mf); if (mf) __fnv_F_00471d00(mf, 1);
      if (!mf)
      {
          SAY("master file NOT FOUND - check %sData/%s (or put the game folder in sdmc:/3ds/fnv/root.txt)\n", os_game_root(), master_name());
          SAY("skipping LoadDataFiles: without a master file it runs on an empty file list\n");
          return;
      } }
    g_watchdog_stop = 0;
    os_thread_start(watchdog, 0, 64 * 1024, 6, -2);   // lower priority than the main thread
    int r = __fnv_F_00463070(__fnv_D_011c3f2c, 0);
    g_watchdog_stop = 1;
    SAY("LoadDataFiles returned %d\n", r);
    say_mem("after LoadDataFiles");
}

/* Stage 4: hand the top screen to citro3d and draw cell.f3m (or scene.f3m).
 * Kept independent of stages 0-3 so renderonly.txt can call it directly. */
static void stage4(void)
{
    SAY("-- stage 4: citro3d render test\n");
    // Keep console writes away from the GPU's top-screen output, as in fnvviewer.
    consoleInit(GFX_BOTTOM, NULL);
    // consoleInit(GFX_TOP) selected RGB565 during startup. The render
    // target transfers RGB8, so restore the matching LCD format too.
    unsigned old_top_format = (unsigned)gfxGetScreenFormat(GFX_TOP);
    gfxSetScreenFormat(GFX_TOP, GSP_BGR8_OES);
    gfxSetDoubleBuffering(GFX_TOP, true);
    gfxScreenSwapBuffers(GFX_TOP, false);
    gspWaitForVBlank();
    os_clear_top_lcd();
    SAY("stage 4: top framebuffer format %u -> %u (BGR8), transfer RGB8\n",
        old_top_format, (unsigned)gfxGetScreenFormat(GFX_TOP));
    const char* scenes[4] = {
        "sdmc:/3ds/fnvviewer/area.f3m",
        "sdmc:/3ds/fnvviewer/cells.f3m",
        "sdmc:/3ds/fnvviewer/cell.f3m",
        "sdmc:/3ds/fnvviewer/scene.f3m"
    };
    int first = 0;
    while (first < 4 && file_size(scenes[first]) == 0)
        ++first;
    bool fallback = first > 1;
    if (first >= 4)
        first = 3;
    SAY("stage 4: scene %s%s\n", scenes[first],
        fallback ? " (fallback: area.f3m/cells.f3m/cell.f3m missing)" : "");
    int frames = -1;
    for (int i = first; i < 4; ++i)
    {
        frames = render_test_run(scenes[i], "sdmc:/3ds/fnvviewer/",
                                 auto_run() ? 600 : 0);
        if (frames >= 0) break;
        if (i + 1 < 4)
            SAY("stage 4: %s failed, falling back to %s\n", scenes[i],
                scenes[i + 1]);
    }
    if (frames < 0)
        SAY("stage 4: no valid scene, skipped\n");
    else
        SAY("stage 4: rendered %d frames\n", frames);
}

/* Stage 5: playable slice.  The same process that loaded the ESM now streams
 * area.f3m around a player capsule and uses area.game for terrain/spawn. */
static void stage5()
{
    SAY("-- stage 5: playable slice (terrain, player, streaming)\n");
    int frames = game_run("sdmc:/3ds/fnvviewer/area.f3m",
                          "sdmc:/3ds/fnvviewer/area.game",
                          "sdmc:/3ds/fnvviewer/", 0);
    if (frames < 0)
        SAY("stage 5: could not start (need area.f3m + area.game)\n");
    else
        SAY("stage 5: played %d frames\n", frames);
}

static void stage5_world()
{
    SAY("-- stage 5 M5: per-cell world streaming\n");
    int frames = world_run(NULL, 0);
    if (frames < 0)
        SAY("world: could not start (need world/world.idx + cells/)\n");
    else
        SAY("world: flew %d frames\n", frames);
}

/* A crash that happens outside a debugger leaves nothing useful in the log:
 * the last line can be seconds old.  This handler runs on a dedicated stack,
 * writes the fault registers to sdmc:/3ds/fnv/crash.txt and stops.  It is a
 * diagnostic, not a recovery path. */
static u8 s_crash_stack[16 * 1024] __attribute__((aligned(8)));
static ERRF_ExceptionData s_crash_data;

static void crash_handler(ERRF_ExceptionInfo* ex, CpuRegisters* regs)
{
    FILE* f = fopen("sdmc:/3ds/fnv/crash.txt", "wb");
    if (f)
    {
        fprintf(f, "type=%u fsr=%08lX far=%08lX fpexc=%08lX\n",
                (unsigned)ex->type, (unsigned long)ex->fsr,
                (unsigned long)ex->far, (unsigned long)ex->fpexc);
        for (int i = 0; i < 13; ++i)
            fprintf(f, "r%d=%08lX%s", i, (unsigned long)regs->r[i],
                    (i % 4 == 3) ? "\n" : " ");
        fprintf(f, "sp=%08lX lr=%08lX pc=%08lX cpsr=%08lX\n",
                (unsigned long)regs->sp, (unsigned long)regs->lr,
                (unsigned long)regs->pc, (unsigned long)regs->cpsr);
        const volatile unsigned* sp = (const volatile unsigned*)regs->sp;
        for (int i = 0; i < 32; ++i)
            fprintf(f, "[%08lX]=%08lX\n",
                    (unsigned long)(regs->sp + (unsigned)i * 4),
                    (unsigned long)sp[i]);
        fflush(f);
        fclose(f);
    }
    svcBreak(USERBREAK_PANIC);
    for (;;) { svcSleepThread(1000000000LL); }
}

int main()
{
    gfxInitDefault();
    /* consoleInit() must see the console pixel format explicitly.  A previous
     * run (or a crash) can leave the top LCD in BGR8, which turns every boot
     * log line into RGB565-in-BGR8 colour noise. */
    gfxSetScreenFormat(GFX_TOP, GSP_RGB565_OES);
    consoleInit(GFX_TOP, NULL);
    gfxSetDoubleBuffering(GFX_TOP, false);   // the console draws straight to the visible buffer
    os_log_open();                           // console is up and libctru has registered sdmc:
    threadOnException(crash_handler, s_crash_stack + sizeof s_crash_stack,
                      &s_crash_data);
    event_log_init(NULL);
    event_log_write(EVT_BOOT, "event=boot build=%s root=%s auto=%d",
                    fnvload_build_id, os_game_root(), auto_run());
    if (auto_run()) SAY("auto.txt found: no button prompts\n");
    bool n3ds = false;
    APT_CheckNew3DS(&n3ds);
    if (n3ds) osSetSpeedupEnable(true);       // 804 MHz + L2; no assumption about the loader's bottleneck
    SAY("fnvload build %s\n", fnvload_build_id);
    SAY("New 3DS: %s\n", n3ds ? "speedup on (804 MHz)" : "not detected (268 MHz)");
    say_mem("at start");

    if (render_only())
    {
        SAY("renderonly.txt found: skipping stages 0-3, drawing assets directly\n");
        event_log_write(EVT_BOOT, "event=mode name=renderonly");
        stage4();
        SAY("renderonly: done\n");
        event_log_shutdown();
        gfxExit();
        return 0;
    }

    if (game_only())
    {
        SAY("gameonly.txt found: skipping stages 0-3, starting stage 5\n");
        event_log_write(EVT_BOOT, "event=mode name=gameonly");
        stage5();
        SAY("gameonly: done\n");
        os_log_flush();
        event_log_shutdown();
        gfxExit();
        return 0;
    }

    if (world_only())
    {
        SAY("worldonly.txt found: skipping stages 0-3, loading world catalog\n");
        event_log_write(EVT_BOOT, "event=mode name=worldonly");
        stage5_world();
        SAY("worldonly: done\n");
        os_log_flush();
        event_log_shutdown();
        gfxExit();
        return 0;
    }

    // a moment to attach the debugger (Luma3DS Rosalina GDB server, see README): game code has not run yet
    if (!auto_run())
    {
        printf("\nAttach GDB now if you want (see README),\nthen press A to start.\n");
        while (aptMainLoop())
        {
            hidScanInput();
            if (hidKeysDown() & KEY_A) break;
            gfxFlushBuffers();
            gfxSwapBuffers();
            gspWaitForVBlank();
        }
    }
    SAY("-- stage 0: boot (allocator holder)\n");
    plat_run_boot();
    SAY("-- stage 1a: C initializers\n");
    plat_run_c_init();
    SAY("-- stage 1b: C++ initializers (exe table)\n");
    int ran = plat_run_static_init(0, -1);
    SAY("%d initializers ran\n", ran);
    say_mem("after initializers");

    /* The decompiled units' global constructors build Gamebryo objects (shaders, string tables) that need the
     * Havok memory stand-ins, NiMain (its static string table) and the NiFile subsystem. The original game does
     * this before it creates any of those objects; stage 2 runs before stage 3, so initialise them here. */
    SAY("-- shared subsystems: Havok stand-ins, NiMain, NiFile\n");
    fnv_hkshim_init();
    __fnv_F_00a89cc0();
    SAY("NiMain initialised\n");
    __fnv_F_00aa7eb0();
    SAY("IO subsystem initialised\n");

    SAY("-- stage 2: the units' own global constructors\n");
    int ctors = plat_run_unit_ctors(0, -1);
    SAY("%d unit constructors ran\n", ctors);
    say_mem("after unit constructors");

    SAY("-- done\n");
    if (wait_start("Done. Log: sdmc:/3ds/fnv/fnvplat.log"))
    {
        unsigned long long t0 = os_ticks();
        stage3();
        unsigned long long t1 = os_ticks();
        unsigned long long freq = os_tick_freq();
        SAY("Stage 3 finished (%.1f s).\n",
            freq ? (double)(t1 - t0) / (double)freq : 0.0);
        if (play_mode())
        {
            SAY("play.txt found: starting stage 5\n");
            stage5();
        }
        else
            stage4();
        wait_start("All done. Log: sdmc:/3ds/fnv/fnvplat.log");
    }
    event_log_shutdown();
    gfxExit();
    return 0;
}
