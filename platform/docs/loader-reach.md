# What loading FalloutNV.esm pulls in (2026-11-06)

Root: `HandlerInit::Load(bool)` = `__fnv_F_00463070`, defined in `src/fallout_shared/tesdatahandler.cpp` (the one `Boot::FUN_0086cf20` calls after `Loading Files...`).
Tool: `platform/tools/reach.py` (call graph from the relocations of the stitched objects; vtables lead to their virtual functions).

| | symbols |
|---|---|
| reached from `Load` | 33 773 |
| compiled (a unit defines it) | 27 771 (2.7 MB of code and data) |
| platform (fnvplat, libc) | 121 |
| exe data (`__fnv_D_*`) | 2 622 |
| `__fnv_F_*` without a compiled unit | 422 |
| mangled names nobody defines | 2 783 (2 745 `unmatched_name`) |

A link rooted at `Load` (with `-Wl,--gc-sections`, named traps for everything missing) succeeds: `.text` 3.2 MB, `.rodata` 2.3 MB, `.data` 1.0 MB, 6.6 MB in all. 2 700 named traps stay in it: 2 178 undefined C++ names, 472 exe functions without a unit, 50 platform/libctru names (the last resolve in the real build).

Most of the 2 178 C++ names are **virtual-slot placeholders** of classes the decompilation declares (`v0`, `vfn_28`, `unk00`, `Dummy`), referenced only from the units' own vtables. They matter only if the game calls that slot. So the static closure is an upper bound; the real list of holes comes from running.

Limits of the method: calls through the exe's own vtables (`fnv_data.o`) are not followed; the static initializers (`.CRT$XCU`, run by the CRT before `main`) are not in the graph.

## Needed before a run

1. **Static initializers.** The exe's `_initterm` table calls hundreds of initializers (settings, singletons, `handlerInstance` construction). dataextract copies `.data` as it is on disk (before initialization). The table's address has to be taken from the exe (dataextract), and the platform must call it before `main`.
2. **`MemoryManager` set-up** (heaps on `VirtualAlloc`): how much address space it asks for.
3. **Game files on the SD card:** `Data/FalloutNV.esm`, `Fallout.ini`.
