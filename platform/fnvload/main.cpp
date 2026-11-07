// fnvload: the first run of the game's start-up code on the 3DS.
// Stage 1: the exe's C++ static initializers (the table the CRT walks before main).
// Everything goes to the screen and to sdmc:/3ds/fnv/fnvplat.log; the last line before a crash names the culprit
// (a pointer: look it up in fnvload.map, or as __fnv_F_<address> in the log of the function that follows).
#include <3ds.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>

extern "C" {
void plat_log(const char* fmt, ...);
int plat_run_static_init(int first, int last);
int plat_run_unit_ctors(int first, int last);
int plat_run_c_init(void);
void plat_run_boot(void);
unsigned long long os_mem_free(void);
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

// returns 1 when B was pressed (run stage 3), 0 on START
static int wait_start(const char* msg)
{
    printf("\n%s\nPress B for stage 3 (TES + LoadDataFiles),\nSTART to exit.\n", msg);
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

static void stage3()
{
    SAY("-- stage 3: TES constructor + TESDataHandler::LoadDataFiles\n");
    SAY("memory free: %u KiB\n", (unsigned)(os_mem_free() >> 10));
    fnv_hkshim_init();                         // Havok memory system / base-system state stand-ins
    __fnv_F_00a89cc0();
    SAY("NiMain initialised\n");
    __fnv_F_00aa7eb0();
    SAY("IO subsystem initialised\n");
    void* tes = calloc(1, 0x400);
    __fnv_F_0044fb20(tes, "Data\\", 0, 0, 0, 0);
    __fnv_D_011dea10 = tes;                    // what the caller of the constructor does with the result
    SAY("TES constructed; data handler = %p; memory free: %u KiB\n", __fnv_D_011c3f2c, (unsigned)(os_mem_free() >> 10));
    { void* mf = __fnv_F_00462f40(__fnv_D_011c3f2c, "FalloutNV.esm"); plat_log("master file FalloutNV.esm: %p\n", mf); if (mf) __fnv_F_00471d00(mf, 1); }
    int r = __fnv_F_00463070(__fnv_D_011c3f2c, 0);
    SAY("LoadDataFiles returned %d; memory free: %u KiB\n", r, (unsigned)(os_mem_free() >> 10));
}

int main()
{
    gfxInitDefault();
    consoleInit(GFX_TOP, NULL);
    gfxSetDoubleBuffering(GFX_TOP, false);   // the console draws straight to the visible buffer
    SAY("fnvload build %s %s\n", __DATE__, __TIME__);
    SAY("memory free: %u KiB\n", (unsigned)(os_mem_free() >> 10));

    // a moment to attach the debugger (Luma3DS Rosalina GDB server, see README): game code has not run yet
    printf("\nAttach GDB now if you want (see README),\nthen press A to start.\n");
    while (aptMainLoop())
    {
        hidScanInput();
        if (hidKeysDown() & KEY_A) break;
        gfxFlushBuffers();
        gfxSwapBuffers();
        gspWaitForVBlank();
    }
    SAY("-- stage 0: boot (allocator holder)\n");
    plat_run_boot();
    SAY("-- stage 1a: C initializers\n");
    plat_run_c_init();
    SAY("-- stage 1b: C++ initializers (exe table)\n");
    int ran = plat_run_static_init(0, -1);
    SAY("memory free: %u KiB; %d initializers ran\n", (unsigned)(os_mem_free() >> 10), ran);

    SAY("-- stage 2: the units' own global constructors\n");
    int ctors = plat_run_unit_ctors(0, -1);
    SAY("memory free: %u KiB; %d unit constructors ran\n", (unsigned)(os_mem_free() >> 10), ctors);

    SAY("-- done\n");
    if (wait_start("Done. Log: sdmc:/3ds/fnv/fnvplat.log"))
    {
        stage3();
        wait_start("Stage 3 finished. Log: sdmc:/3ds/fnv/fnvplat.log");
    }
    gfxExit();
    return 0;
}
