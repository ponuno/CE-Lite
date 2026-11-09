# fnvplat — the Win32 layer under the game code

The compiled units (decompcc, MS ABI) call Windows, the MSVC C++ runtime and the exe's own statically linked CRT. `fnvplat` provides these on the 3DS, in C, on top of a small OS backend:
- `src/os_3ds.c` (libctru) on the console;
- `src/os_posix.c` on a PC, for tests.

```
src/os.h          backend: memory reserve/commit, lock + condition, threads, ticks, log
src/core.c        log, fatal, handles, CloseHandle, Windows path -> SD path, start-up
src/sync.c        CRITICAL_SECTION, Interlocked*, events, semaphores, WaitFor*Object(s)
src/thread.c      CreateThread & co., Tls*, Get/SetLastError, __readfsdword(0x2c)
src/timemem.c     QueryPerformanceCounter, GetTickCount, rdtsc, SYSTEMTIME; VirtualAlloc/Free/Query, GlobalMemoryStatus
src/file.c        CreateFileA, ReadFile, ..., FindFirstFileA, GetPrivateProfile*/WritePrivateProfileStringA
src/misc.c        modules, registry, COM, message boxes, debugger, system information
src/msvcrt.c      __RTDynamicCast/__RTCastToVoid/__RTtypeid, _CxxThrowException, _purecall, RaiseException
src/crt.c         the exe's CRT by address (__fnv_F_00ecd1c7 = malloc, ...), with MSVC behaviour
tools/gen_named_traps.py   a named trap for every symbol still missing at link time
test/             host tests (make -C test run: ASan + UBSan)
3ds/Makefile      libfnvplat.a, and plattest.3dsx: the same tests on the console
```

## Decisions

- **Memory.** The 3DS heap area is 96 MiB of address space (`0x08000000..0x0E000000`).
  - libctru's own heap (newlib `malloc`) is set to **72 MiB** with `__ctru_heap_size`; the linear (GPU) heap to **8 MiB** (`CTRU_HEAP_SIZE`/`CTRU_LINEAR_SIZE` in `src/os_3ds.c`).
  - This is the budget `LoadDataFiles` has to fit in: the game's `operator new`/`FormHeap_Allocate` ends in newlib `malloc` because its `VirtualAlloc` arenas are not initialised by this start-up. After stage 3 it holds about 36 MiB; Azahar reported `heap+vm 19896 KiB` on the current build.
  - The rest of the area is address space for `VirtualAlloc`:
    - a reservation takes address space (64 KiB aligned, one bit per page);
    - a commit maps pages with `svcControlMemory(MEMOP_ALLOC)` and zeroes them;
    - committing pages that are already committed keeps them. Each reservation has a bit per page, and only the missing runs are mapped.
  - The game's `operator new` is its own (`0x00401000` → `MemoryManager`), compiled. Its heaps sit on `VirtualAlloc`.
  - **Not solved yet:** how large the game's reservations are. A reservation that does not fit fails with a log line, and the game must then use smaller heap settings.
- **CRITICAL_SECTION** keeps the 24-byte Win32 layout:
  - `LockCount`, `RecursionCount` and `OwningThread` are kept as Win32 has them;
  - the real lock (`LightLock`) is in the last 8 bytes.
- **Thread ids.** One id per thread everywhere: `CreateThread`'s `*lpThreadId`, `GetCurrentThreadId`, `OwningThread`.
  - Our threads use the thread object's address; the main thread uses the kernel id.
- **Threads** are detached; waiting goes through the object's `finished` flag.
  - `CREATE_SUSPENDED` delays the start until `ResumeThread`. `SuspendThread` on a running thread is ignored and logged.
  - The priority applies at start. Win32 +1 means one step more important (a lower 3DS number).
- **Waits.** One global lock and condition variable for all events, semaphores and threads. A signal wakes every waiter, and each re-checks its own objects. This is simple, and correct for `WaitForMultipleObjects` (any or all).
- **TLS.**
  - `__declspec(thread)` data is native ELF TLS. libctru allocates it per thread; dataextract puts the exe's TLS image in `.tdata.fnv`.
  - Code that reads `fs:[0x2c]` gets a per-thread array whose element 0 is this thread's `__fnv_tls_begin`. `_tls_index` is 0.
  - `Tls*` slots: 128 per thread.
- **Paths.**
  - `"Data\\Meshes\\x.nif"`, `"C:\\FNV\\Data\\x"` and `"D:\\...\\Fallout New Vegas\\Data\\x"` all map under the game root, `sdmc:/3ds/fnv/`.
  - `...\\My Games\\FalloutNV\\Fallout.ini` → `sdmc:/3ds/fnv/My Games/FalloutNV/Fallout.ini`.
  - `GetCurrentDirectoryA` reports `C:\FNV`.
  - The SD card ignores case; on a PC each path component is matched without case.
- **INI files.** Each file is parsed once and kept until its size or mtime changes. The first matching key wins (as in Win32), and section and key lists come back double-NUL-terminated.
- **dynamic_cast.**
  - Type descriptors are compared by decorated name, because one class can have a descriptor in the exe's data and another in a compiled unit.
  - Multiple inheritance: prefer the target that contains the source subobject (a down-cast), else the single public target (a cross-cast).
- **throw.** The units have no handlers (decompcc), so `_CxxThrowException` stops with the type name. For `std::exception` it also prints `what()`.
- **The exe's CRT** (`0x00ec....`) is newlib with MSVC behaviour where the game can tell the difference:
  - `%I64d` in printf/scanf;
  - `_snprintf` does not terminate a full buffer;
  - `rand` is MSVC's 15-bit LCG, per thread;
  - the `_s` functions return error codes;
  - `wcslen` uses 16-bit `wchar_t`;
  - `fopen` takes game paths.
- **Named traps.** `gen_named_traps.py` writes a weak function for every symbol that is still undefined. Calling one stops with its name (`missing: DirectInput8Create`).
  - Give it the libraries as well (libctru.a, libc.a, libm.a, libgcc.a). Otherwise a weak trap would keep the linker from taking the real function out of the archive.

## Stage 4: cell renderer

`platform/fnvload/render_test.c` loads an `F3M1` scene and draws it with
citro3d after `LoadDataFiles` has finished:

- picks `sdmc:/3ds/fnvviewer/cells.f3m` (F3M2, several cells), then
  `cell.f3m` (F3M1), otherwise falls back to `scene.f3m`; `main.cpp` writes
  `stage 4: scene ...` to the log;
- F3M2 stores per-cell bounds and camera; L/R switch cells. Only the current
  cell's vertices/textures stay in the 8 MiB linear heap; switching frees the
  old cell before loading the next. `autocycle.txt` cycles every 240 frames;
- `sdmc:/3ds/fnvviewer/camera.txt` (`x y z yaw pitch`, degrees) fixes the
  camera for a single F3M1 scene; without it the old auto-fit/rotation path is
  used. F3M2 cells carry their own camera;
- per-mesh `color[3]` selects an opaque or transparent batch. Opaque meshes are
  drawn first with depth writes; transparent meshes follow with
  `C3D_AlphaBlend` and `GPU_WRITE_COLOR` (no depth writes). The TEV constant
  colour carries the batch alpha;
- `MAX_MESHES` is 64 per cell, `MAX_CELLS` is 8; the log prints mesh counts and
  `linearSpaceFree()` before/after loading.

The cell itself is produced offline by `tools/assets/convert_cell.py`; see
`tools/assets/README.md`. The pilot `RanchHouseInterior03` needs ~221 KiB for
`cell.f3m` and ~192 KiB of textures, leaving ~5.9 MiB of linear heap free in
Azahar after loading.

### Fast iteration

- `sdmc:/3ds/fnv/renderonly.txt` skips stages 0-3 and calls stage 4 directly,
  so a new `cell.f3m`/camera/texture can be checked in seconds.
- `sdmc:/3ds/fnv/master.txt` selects the master file in `Data/` (one line,
  default `FalloutNV.esm`). It lets the full ESM and a trimmed test master
  coexist on the SD card.
- `tools/assets/trim_esm.py --minimal --cell <EDID>` writes a ~10 MiB master
  with one interior cell; `LoadDataFiles` passes after ~6 s in native
  `fnvemu` and ~18 s in Azahar instead of 401/258 s. It is a test-only master
  (no WRLD), not for playing.

## Not here yet

Windows and messages, D3D9/D3DX, DirectInput/XInput, DirectSound, Bink, Steam, sockets. These belong to the renderer, input and audio layers and are named traps for now. SEH (`RtlUnwind`) and exceptions that must be caught are fatal.

## Tests

- **Host:** `make -C test run` — 117 checks under ASan/UBSan.
  - Covered: threads (recursion, contention, `ExitThread`, suspended start), events and semaphores, `WaitForMultipleObjects` any/all with timeouts, TLS slots and `fs:[0x2c]`, time and dates, `VirtualAlloc` reserve/commit/decommit/re-commit, files, search, INI read/write, path mapping, `dynamic_cast` (single and multiple inheritance), CRT formats.
- **Console:** `make -C 3ds plattest` → `plattest.3dsx`. It uses `sdmc:/3ds/fnvplat_test/` and removes it, and writes the summary to `sdmc:/3ds/plattest.txt`.
