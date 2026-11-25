# Architecture

Status: **audited baseline**, 2026-11-11, commit `78318ca`.
This document describes what exists today and the target boundaries we will
migrate toward. It does not describe features that are only planned.

Related documents:

- `docs/PHYSICS.md` — dynamic-object physics: modules, step order, converter
  rules and game-loop wiring.
- `docs/NPC.md` — placed actors: converter policy, runtime module, behaviour,
  interaction and the `NPCS` save section.
- `docs/REPOSITORY-MAP.md` — where every current file lives.
- `docs/BUILD-AND-TEST.md` — how to build and test the current baseline.
- Historical/handoff notes: `docs/CONTEXT.md`, `docs/NIFLOD.md`,
  `docs/NIFLOD-NEXT.md`, `docs/PLAN-stage5.md`,
  `docs/PLAN-optimization.md`, `docs/AGENT_PROMPT.md`.

The historical documents are useful context, but they are not the canonical
architecture contract. When they disagree with this document or with the
format documents added in Phase 1, this document and the format documents win.

---

## 1. What this repository is

CE-Lite is a host/runtime project for running Bethesda Gamebryo content on
Nintendo 3DS / New Nintendo 3DS, with Fallout: New Vegas as the first target.

It combines four very different kinds of code:

1. **Decompiled game code** built with an MSVC-compatible ARM ABI. The
   decompilation source and the user's game executables are external inputs;
   they are not committed.
2. **A Win32/CRT compatibility layer** (`platform/src`) that lets the
   decompiled game code link and run on the 3DS and on a POSIX host.
3. **A 3DS runtime** (`platform/fnvload`) with a citro3d/PICA200 renderer,
   streaming, collision and a stage-5 playable slice.
4. **Offline asset tooling** (`tools/assets`, `tools/niflod`) that converts
   ESM/NIF/DDS data into deterministic runtime formats and optimization
   recipes.

The AI agent is deliberately **outside** the deterministic tooling. It may
classify assets, choose profiles and parameters, protect regions, choose among
candidates and write recipes. It may not edit binary NIF/DDS files.

---

## 2. Non-negotiable invariants

These rules apply to every phase.

### 2.1 Decompiled game code and ABI

- Do not rewrite decompiled game functions.
- Do not change compiler ABI assumptions: `armv6k-unknown-windows-msvc`
  targeting ARM ELF, hard-float, MSVC C++ ABI, `__thiscall` conventions,
  structure return conventions, vtable layout.
- Do not change linker layout (`runtime.ld`, `fnv_data.ld`, alias files)
  without a specific, measured reason.
- `tools/decompcc/cc1_target.json` currently has an unrelated local
  modification. Do not commit it, revert it or build policy around it.
- The untracked file named `", x[source], f[size])\nEOF"` at the repository
  root is junk. Do not add it, and do not delete it without the owner's
  approval.

### 2.2 Game data

- Never modify original game assets: `FalloutNV.exe`, ESM/ESP, BSA/BA2,
  original NIF/DDS, music, movies.
- Never commit ROMs, ESM, EXE, BSA, DDS, NIF or other proprietary assets.
- Never edit a NIF or DDS in place. All tooling writes derived copies.
- Never commit `fnv_data.o`, stitched object files, `units.json` from a real
  game install, or user-specific paths.

### 2.3 Rendering and hardware behavior

- Do not change rendering behavior without an A/B measurement on Azahar and,
  where possible, New 3DS hardware.
- Do not silently change coordinate systems, texture V convention, depth
  convention, cull winding or TEV semantics.
- Every PICA vertex shader output must be written completely (`xyzw` where the
  output is a vector). A partially written texture output can hang PICA200 on
  hardware even when Azahar tolerates it.
- Keep New 3DS hardware diagnostics and debug switches. They are diagnostic
  contracts, not dead code.

### 2.4 Determinism

- Every asset operation must be deterministic and reproducible.
- Recipes must identify the source by hash and record the tool version,
  operations, parameters, validation limits and output hash.
- A recipe must refuse to apply to a non-matching source. Hash mismatch is a
  hard error, not a warning.
- No optimization may mutate the source file.

### 2.5 Migration style

- Prefer extraction and compatibility wrappers over rewrites.
- Keep old paths working while callers migrate.
- No stylistic rewrite of a working subsystem.
- No unrelated formatting changes.
- Small commits with a reason, test result and rollback note.

---

## 3. Current system map

### 3.1 Layers

| Layer | Location | Language | Responsibility | Change policy |
|---|---|---|---|---|
| Decompiled game | external `ext/fnv_decomp/src`, stitched `obj/*.o` | C++ (MSVC ABI) | Original game logic and data layout | Read-only |
| Decompiler/toolchain | `tools/decompcc`, `tools/stitch`, `tools/dataextract` | Python + patches | Compile, stitch symbols, extract readonly data from the user's EXE | ABI-sensitive; change only with a specific need |
| Platform compatibility | `platform/src` | C | Win32 subset, CRT, threads, virtual memory, file mapping, shims | ABI-sensitive; keep 3DS/POSIX parity |
| 3DS boot/runtime | `platform/fnvload` | C + one C++ entry file | Stages 0–5, citro3d renderer, world streaming, collision, player, HUD | Split incrementally, preserve behavior |
| Debug viewer | `platform/3dsviewer` | C | Standalone citro3d/F3M viewer | Independent |
| Asset conversion | `tools/assets` | Python | ESM/BSA/NIF/DDS → F3M/G5M/W5M/`.t3x` | Preserve formats and output |
| NIF LOD tooling | `tools/niflod` | Python | Deterministic simplify/render/metrics/validate/recipe pipeline | Keep deterministic core separate from AI |
| Emulator diagnostics | `tools/fnvemu`, `tools/emu` | Python + shell | qemu-arm run of the same code with report generation | Preserve |
| Agent | external model | — | Classify, plan, choose candidates, write recipes | May only use documented APIs |

### 3.2 Boot/runtime flow

`platform/fnvload/main.cpp` is the process entry point. It chooses a mode from
opt-in files on `sdmc:/3ds/fnv/` and otherwise runs the full stage sequence.

```
main()
  ├─ renderonly.txt ──────────────► stage4()  render_test_run()
  ├─ gameonly.txt ────────────────► stage5()  game_run()
  ├─ worldonly.txt ───────────────► stage5_world()  world_run()
  └─ normal boot
       stage 0  plat_run_boot()             allocator holder
       stage 1a plat_run_c_init()           C initializers
       stage 1b plat_run_static_init()      exe static initializers
       stage 2  fnv_hkshim_init(), NiMain, NiFile, unit ctors
       stage 3  TES constructor + TESDataHandler::LoadDataFiles
       stage 4  render_test_run()           debug scene viewer
       stage 5  game_run() / world_run()    playable slice / M5 world
```

Stage selection files are part of the user-facing workflow. They must keep
working: `renderonly.txt`, `gameonly.txt`, `worldonly.txt`, `play.txt`,
`auto.txt`, `autoplay.txt`, `spawn.txt`, `master.txt`, `maxframes.txt`.

### 3.3 Runtime module responsibilities (current)

| File | Current responsibility | Target module(s) |
|---|---|---|
| `main.cpp` | Stage selection, decompiled game entry, watchdog, wrapped `free`/`realloc` diagnostics | `runtime/` or stable root entry |
| `render_f3m.c/.h` | F3M1/F3M2 parsing, texture cache, GPU init, shader, TEV state, sky, fog, crosshair, culling, draw passes, stats | `render/` split + compatibility header |
| `world.c/.h` | W5M1 index, per-cell ring, incremental load, prefetch, LOD slots, world draw order | `streaming/` |
| `stream.c/.h` | Camera ring for monolithic F3M2 areas: full bubble, mid ring, terrain carpet | `streaming/` |
| `cell_tier.c/.h` | Manhattan full radius, Chebyshev mid radius, slack, mid/full exclusivity | `streaming/` |
| `game_data.c/.h` | G5M1 reader, terrain, doors, static shapes | `runtime/` or `streaming/` |
| `collision.c/.h` | Terrain height, capsule vs static shapes, floor resolution, `collision_physics_query()` static-world adapter | `collision/` |
| `physics*.c/.h` | Dynamic-object physics: shapes, events, body pool, broadphase, solver, world step, interaction, projectiles, save, debug draw | `physics/` |
| `npc.c/.h` | Placed-actor pool: spawn from G5M v5, idle wander, capsule ray, damage/death, talk lines, save bridge | `actors/` |
| `character.c/.h` | C3M1 loader, topological bone order, bind-pose resolution, procedural pose (idle/walk), CPU skinning into `CharacterOutVertex` | `actors/` |
| `character_set.c/.h` | `characters.idx` (CHR1) FormID → asset key map, LRU cache of loaded bodies | `actors/` |
| `item_catalog.c/.h` | I5M1 item catalog: name/value/weight/category per base object, applied over the hand-written item table | `items/` |
| `loot.c/.h` | Container loot: authored contents from the G5M provider, random table otherwise | `items/` |
| `player.c/.h` | Capsule player, input, gravity, fixed-step motion | `player/` |
| `interact.c/.h` | Door ray/AABB, prompt selection | `player/` or `runtime/` |
| `hud.c/.h` | Bottom-screen debug HUD | `hud/` |
| `game.c/.h` | Stage-5 loop, exterior/interior transition, fade | `runtime/` |
| `world_run.c` | Free-fly M5 viewer, autoplay, profiling log | `runtime/` / `diagnostics/` |
| `perf_report.c/.h` | Unified per-frame record, 256-frame ring, average/worst/1% low, memory trend, `perf:` and `perf_summary:` lines | `diagnostics/` |
| `render_sort.c/.h` | Material key, stable submission order, opaque vs transparent policy, state-transition counting | `render/` |
| `tex_budget.c/.h` | VRAM/linear byte accounting, priority + LRU eviction, pinning, over-budget reporting | `render/` |
| `lod_select.c/.h` | Projected pixel size, five levels with dead band, sub-pixel cull | `render/` |
| `occlusion.c/.h` | 64x36 software depth buffer, occluder rasteriser, max pyramid, conservative box test | `render/` |
| `render_test.c/.h` | Stage-4 debug viewer | `diagnostics/` or stable debug entry |
| `read_delay.c/.h` | Reproducible SD read delay injection | `diagnostics/` |
| `os_3ds.c` | 3DS virtual memory, threads, game root, log | `runtime/` |

### 3.4 Renderer responsibilities today

`render_f3m.c` is a 3,192-line module that currently owns all of the following.
The four helper modules above are called from it; none of them calls back into
the renderer.

1. **F3M parsing and lifetime** — F3M1 scenes, F3M2 containers, v1–v5 vertex
   decoding, packed/quantized vertex fix-up, mesh bounds.
2. **Texture cache** — path-keyed table, refcounts, collect/flush, `.t3x`
   import, VRAM/linear fallback, texture lifetime deferred to a safe frame
   point, byte accounting and priority/LRU eviction through `tex_budget.c`.
3. **GPU setup** — citro3d init, render target, shader program, attribute
   layout, fixed-function light environment, LUT, fog LUT.
4. **Camera and projection** — look-at, 55° vertical FOV, 5:3 aspect,
   world-space frustum capture, sun direction in view space.
5. **Culling** — whole-cell conservative frustum test, per-mesh AABB/sphere
   test, distance rejection for small props, sub-pixel rejection through
   `lod_select.c`.  Which cells exist at all is decided by `cell_tier.c`:
   a Manhattan radius-1 full bubble, a Chebyshev radius-2 ring of `.mid`
   entries, and the always-resident terrain carpet.
6. **Sky** — procedural gradient dome, optional WastelandNV cloud plane.
7. **TEV/material state** — lit/unlit, textured/untextured, alpha test,
   blend, two-sided cull, detail-map stage, bump mode.
8. **Pass ordering** — opaque textured before untextured; transparent water
   first, then other transparent geometry; within a pass, opaque meshes submit
   in material-key order and transparent meshes back-to-front, both through
   `render_sort.c`.
9. **Debug geometry** — crosshair.
10. **Statistics** — meshes, draws, triangles, culled, textured, blended, TEV
    updates, texture binds, state changes (emitted and unsorted), LOD culls.
11. **Debug switches** — `nocull`, `nostate`, `nodist`, `drawtrace`,
    `batchcolors`, `notex`, `noalpha`, `notrans`, `nomip`, `nocollect`,
    `texretain`, `nosort`, `lodpx`, `texrefs`, `loadtrace`, `nodetail`,
    `nonormal`, `nocloudsky`.

This is why Phase 3 splits the file. The split must be mechanical first:
the public `render_f3m.h` interface and the emitted GPU commands stay the same.

### 3.5 Streaming and memory today

- `world.c` owns the per-cell catalog and a resident set (`WORLD_MAX_RESIDENT`
  32, near radius 1, LOD radius 2 in 4×4-cell blocks).
- One cell is loaded incrementally, at most one mesh per frame, with a
  4 ms budget and an 8-step cap.
- Cells are unloaded before new ones are loaded to avoid a heap peak.
- The ring centre has 512-unit hysteresis and prefetch aims 3 seconds ahead of
  the current motion.
- The texture cache is refcounted and path-keyed. `tex_budget.c` adds byte
  accounting (VRAM and linear pools), priority classes, pinning and LRU
  eviction; eviction only runs in retention mode (`texretain.txt`), so the
  default lifetime rule is unchanged.
- Geometry is allocated per mesh; there are no arenas yet.
- `perf_report.c` aggregates the per-frame record over a 256-frame ring and
  emits `perf:` every 300 frames plus a `perf_summary:` at the end of the run:
  FPS average/worst/1% low, resident/LOD counts, texture cache bytes, linear
  and VRAM free, draws, triangles, meshes, culled, LOD culls, TEV updates,
  texture binds, state changes, CPU update/draw time, GPU drawing/processing
  time, command-buffer usage, streaming stalls, physics step time and the
  memory trend.
- `cpu_submit_ms` is the only honest CPU draw number: it runs from the first
  draw command to `C3D_FrameEnd()`, so it excludes the
  `C3D_FrameBegin(C3D_FRAME_SYNCDRAW)` wait that makes `cpu_draw_ms` track
  `gpu_ms`. It is split into `cpu_world_ms` (`stream_draw()`),
  `cpu_actors_ms` (`draw_characters()`) and `cpu_hud_ms` (`top_ui_draw()`).
  `drawsplit.txt` splits every mesh into N index-range draws with identical
  geometry and state, which is how the per-draw cost is measured rather than
  inferred. See `docs/OPTIMIZATION-REPORT.md` §6.6.

### 3.6 Collision and player today

- Terrain height from G5M1 33×33 grids.
- Static shapes from `bhkBoxShape`, `bhkSphereShape`, `bhkCapsuleShape`,
  `bhkConvexVerticesShape`, packed triangle mesh.
- Capsule radius 28, standing height 128, crouched 72, eye 108/64.
- Fixed 60 Hz step; gravity and slide; door bboxes excluded from collision.
- Door interaction: 128-unit ray, AABB test, prompt, fade, scene switch.
- Dynamic bodies (`physics*.c`) run on the same 60 Hz step. They are
  platform-neutral and reach static collision only through
  `collision_physics_query()`. See `docs/PHYSICS.md`.
- Placed actors (`npc.c`) spawn from the G5M v5 cell, wander inside a home
  radius, face or approach the player, and share the view ray with doors and
  bodies. They are platform-neutral and reach the terrain through an
  `NpcGroundFn` callback. Their display name is the record's `FULL` string,
  so the dialogue box reads "Doc Mitchell", not "DocMitchell". See
  `docs/NPC.md`.
- Loose items and container contents travel in the same G5M v5 cell. A
  container's authored contents are authoritative: `loot.c` asks the game
  layer first and only rolls its own table when the record is absent. Names,
  values and weights come from `items.idx` (`item_catalog.c`), written once
  per world. See `docs/formats/I5M.md`.
- This is a vertical slice, not a complete game.

---

## 4. Asset pipeline

### 4.1 Two tool families

**`tools/assets` is the format/runtime-mesh producer.** It reads the game
data and writes the files the 3DS runtime consumes.

**`tools/niflod` is the deterministic optimizer.** It reads NIF/DDS files,
produces candidates and recipes, exports optimized NIF/DDS copies, and writes
validation/metrics reports. It reuses `tools/assets/nif.py` for NIF parsing.

**`tools/converter` is the build frontend.** It resolves the virtual file
system (Data plus ordered mods, or an MO2 profile), selects portable recipes by
content hash, applies safe fallbacks, validates replacements and writes a
transactional overlay. It never edits the source install. Contract:
`docs/CONVERTER.md`.

### 4.2 Deterministic core vs AI layer

The deterministic core must provide:

```text
scan
profile
generate-candidates
simplify
apply-recipe
verify-recipe
export-lods
validate
report
```

The AI layer may only:

- classify assets;
- select a profile;
- choose parameters;
- protect regions;
- choose among candidates;
- write recipes;
- request validation.

The AI layer must never directly edit a binary NIF or texture.

### 4.3 Current asset flow

```
ESM/ESP ──esm.py──┐
BSA ──────bsa.py──┤
NIF ──────nif.py──┼─ convert_cell.py ──► F3M1 + .t3x + camera.txt + report
DDS ──────dds.py──┘
                   ├─ convert_cells.py ─► F3M2
                   ├─ convert_area.py ──► area.f3m / area.game / interior.*
                   └─ convert_world.py ─► world.idx + cells/*.f3m/.game
                                          + lod/*.f3m + textures/ + report

NIF ──niflod importer──► Model ──optimizer──► Model ──exporter──► NIF copy
                             │                    │
                             ├─ renderer/viewer   ├─ metrics
                             ├─ validator         └─ recipes
                             └─ lod / hlod / impostor / collision / skinning
```

### 4.4 Determinism rules

- Source files are identified by SHA-256.
- Normalized geometry has a separate normalized hash.
- Candidate output has an output hash.
- Recipe application checks source hash and normalized hash before doing work.
- Batch operations support `--dry-run` and `--backup`.
- Candidate and review status values must be explicit: `candidate`,
  `approved`, `needs_review`, `failed`.
- A failed validation must never be reported as "no warnings". Failed checks
  are errors; warnings are additional non-fatal details.

---

## 5. Current binary format contracts

All formats are little-endian. Field-by-field contracts live in
`docs/formats/`; this is the audit summary.

| Format | Magic | Version | Role | Compatibility |
|---|---|---|---|---|
| F3M1 | `F3M1` | 5 written; 1–5 read | One static cell/scene of meshes | v1 has 8-float vertices; v3 adds alpha-blend flag; v4 packs normals/tangents; v5 quantizes positions to int16 |
| F3M2 | `F3M2` | 5 | Container of named cells for streaming/debug viewer | Same mesh encoding; per-cell header |
| G5M1 | `G5M1` | 3 written; 2–3 read | Terrain, spawn, doors, static collision, dynamic objects | v2 adds world AABB per static shape; v3 adds the per-cell dynamic-object section |
| W5M1 | `W5M1` | 1 | World grid, cell/LOD bounds, spawn, texture/cell/LOD roots | File names derived from grid; no offsets |
| C3M1 | `C3M1` | 1 | One actor body: skeleton, bind-pose skinned mesh, outfit texture | No animation data; the pose is procedural |
| CHR1 | `CHR1` | 1 | `characters.idx`: base FormID → C3M asset key | Missing file is not an error; actors keep their billboards |
| `.t3x` | tex3ds | — | ETC1/ETC1A4 diffuse, RGB8 normal maps | VRAM strongly preferred; compressed sampling from linear is not a supported hardware path |
| DDS output | DDS | — | BC1/BC2/BC3/BC5 or uncompressed RGBA | Format defaults to source unless a recipe/profile allows otherwise |
| NIF | `NetImmerse File Format` | 20.2.0.7 / BSVER 34 | Input; output is a byte-copy with mesh blocks replaced | Only static FNV/FO3 supported; Oblivion 20.0.0.5 unsupported |

Compatibility rules that must not change silently:

- F3M readers accept older versions; writers write the current version.
- Unknown F3M flags must be preserved or explicitly rejected, not guessed.
- G5M/W5M readers must reject truncated files with a clear error.
- Texture V is flipped by default (`v' = 1 - v`) because tex3ds/PICA is
  bottom-left while Gamebryo is top-left. `--no-flip-v` is debug-only.
- Normal maps use texture unit 1; terrain detail maps reuse unit 1 with
  `FLAG_DETAIL`.
- Alpha-test-only materials are not transparent. Only `FLAG_ALPHA_BLEND`
  materials enter the blended pass.

---

## 6. Hardware model

The runtime explicitly targets New 3DS and must degrade on the original 3DS.

| Constraint | Current assumption |
|---|---|
| CPU | ARM11 MPCore, `armv6k`, hard-float VFP |
| Clock | New 3DS: `osSetSpeedupEnable(true)` → 804 MHz + L2; old 3DS 268 MHz |
| Top screen | 400×240, RGB8 output, 5:3 aspect, 55° vertical FOV |
| GPU | PICA200 via citro3d; no hardware vertex clipper |
| Vertex attributes | byte/short attributes are not normalized by PICA; shaders must normalize |
| Shader outputs | must write complete outputs; partial texture output can hang hardware |
| Textures | ETC1/ETC1A4 for diffuse; RGB8 for normal maps; VRAM preferred |
| Command buffer | `C3D_Init(0x80000)` = 512 KiB |
| Heap | 72 MiB newlib heap for the ESM stage; ~20 MiB linear heap for runtime assets |
| Resident budget | Target ≥1.5 MiB linear free; 5 resident cells + LOD ring |
| Frame target | 30+ FPS in Goodsprings, 20+ FPS in dense areas on New 3DS |
| SD I/O | One-shot reads preferred; large cells can take 50–350 ms; incremental mesh load budget 4 ms/frame |
| Synchronization | Do not block VBlank with loading; defer texture free to a safe frame point |
| Emulator | Azahar is useful but does not prove hardware timing or PICA edge cases |

---

## 7. Target repository structure

This is the destination. Migration is incremental.

```text
docs/
  ARCHITECTURE.md
  REPOSITORY-MAP.md
  BUILD-AND-TEST.md
  RENDERING.md
  STREAMING.md
  ASSET-PIPELINE.md
  HARDWARE.md
  CONTRIBUTING.md
  decisions/
  formats/

platform/
  3ds/
  3dsviewer/
  fnvload/
    render/
    streaming/
    player/
    collision/
    hud/
    runtime/
    diagnostics/
  src/
  results/

tools/
  assets/
  niflod/
  dataextract/
  decompcc/
  stitch/
  emu/
  fnvemu/

recipes/
profiles/
tests/
examples/
```

Compatibility rules for the move:

- `platform/fnvload/render_f3m.h` remains the public renderer interface until
  every caller migrates.
- `platform/fnvload/render_f3m.c` remains as a thin forwarding unit while
  modules are extracted.
- Old Makefile source lists keep working. New modules are added to the list;
  old files are not removed in the same commit.
- `tools/niflod/profiles` remains authoritative until a top-level `profiles/`
  loader exists and is tested.
- Existing test discovery paths stay valid:
  `tools/assets`, `tools/niflod/tests`, `tools/niflod/texture/tests`.

---

## 8. Migration order and gates

The implementation order is fixed by the project plan:

1. Audit and documentation (this step).
2. Validation/report correctness.
3. Asset/recipe contracts.
4. Renderer state cache.
5. Shader variants.
6. Texture cache budgets and LRU.
7. Material sorting.
8. Memory arenas.
9. Runtime profiling.
10. Screen-space LOD.
11. HLOD and impostors.
12. Collision and player vertical slice.
13. Skinning and animation LOD.
14. Primitive Engine experiments.

Gates:

- Do not start shader variants before the renderer state cache exists and has
  A/B draw/TEV measurements.
- Do not start material sorting before the material key is defined and tested.
- Do not start arenas before the allocation sites are measured.
- Do not start Primitive Engine before the normal renderer has reliable
  profiling and A/B measurements.
- Every phase must report changed files, reason, tests run, build commands,
  measurements, known limitations and rollback.

---

## 9. Known unfinished systems

| Area | State | Risk |
|---|---|---|
| Shader variants | One heavy vertex shader for all mesh types; variants specified with gates in `docs/RENDERING.md` §1.1 but not shipped | GPU cost on simple meshes; each variant needs an unmeasured lighting change |
| Renderer split | Monolithic `render_f3m.c` (3,192 lines) with four extracted helpers | Hard to test, high merge risk |
| Frame state cache | Per-pass locals only | Redundant state across passes/cells |
| Material sorting | Material key + stable sort in `render_sort.c`; opaque by key, transparent back-to-front | Win not yet measured on hardware |
| Texture cache | Refcount + byte budget + priority/LRU in `tex_budget.c`; eviction only in retention mode | Default lifetime rules unchanged, so streaming stays conservative |
| Memory arenas | Per-mesh allocation | Fragmentation and peak memory |
| Streaming | Incremental one-mesh load | No per-frame byte budget, no async prefetch |
| LOD runtime | `lod_select.c` computes projected size and a sub-pixel cull; F3M stores one mesh per object so no level switching | Fixed distance heuristics still decide the rest |
| HLOD/impostors | Offline tools exist | No runtime shader/support |
| Culling | Cell + mesh frustum + distance + sub-pixel; `occlusion.c` adds a coarse software depth buffer, opt-in via `occl.txt` | Occlusion culls 1.1% because merged batches have cell-wide boxes; no portal/PVS |
| Collision | Terrain + static bhk primitives | No MOPP rebuild |
| Dynamic physics | Box/sphere/capsule bodies, 64 max, one save file, `safe`/`balanced`/`performance` budgets, broadphase timing | No ragdolls/vehicles/cloth; convex hulls approximated as boxes; one static mesh per query; hitscan gunplay does not spawn projectiles |
| Placed actors | 64 max, idle wander, capsule ray, damage/death, save state | No skeleton/animation, navmesh, factions, combat AI or enemy fire |
| Player slice | Movement, aim/sprint/crouch, doors, pickup, inventory, weapons, gunplay, HUD | No V.A.T.S., perks, critical/limb damage, weapon animation or scripts |
| Skinning | Read-only analysis + policy | No skin-aware decimation |
| Weather/water | Fixed clear-day sky + simple water | No WTHR/NNAM |
| Profiling | `perf_report.c` emits the full per-frame schema with 1% low and memory trend | No hardware run yet; `linear_largest` is not reported because libctru exposes no query |
| A/B measurement | Azahar numbers exist | Not enough New 3DS hardware runs |
| Oblivion NIF | Unsupported | Reader only handles 20.2.0.7 |

---

## 10. Decision records

Architecture decisions that change a contract, a format, a hardware
assumption or a migration boundary go in `docs/decisions/NNNN-*.md`.

Minimum fields:

- context;
- decision;
- alternatives considered;
- consequences;
- evidence (tests, measurements, hashes);
- rollback.

The first records are created when a contract, format, hardware assumption or
migration boundary changes. Format and recipe records are in
`docs/formats/`.
