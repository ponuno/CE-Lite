# Repository map

Status: **audited baseline**, 2026-11-11, commit `78318ca`.

This map is intentionally exhaustive at the directory level and selective at
the file level. It answers four questions:

1. Where does a responsibility live today?
2. What is an entry point?
3. What is generated, external or forbidden to touch?
4. Where will each file move during the incremental restructuring?

See `docs/ARCHITECTURE.md` for contracts and `docs/BUILD-AND-TEST.md` for
commands.

---

## 1. Repository root

| Path | Kind | Purpose |
|---|---|---|
| `.github/workflows/ci.yml` | CI | Python 3.13 tests, whitespace check, line-ending check |
| `.github/workflows/opencode.yml` | CI | `/oc` comment-triggered OpenCode action |
| `.gitattributes` | Git | LF for text; binary for assets |
| `.gitignore` | Git | `__pycache__`, `.tmp`, generated niflod outputs/variants |
| `docs/` | Docs | Architecture, plans, handoffs, format notes |
| `platform/` | Code | 3DS runtime, Win32 layer, viewer, tests |
| `tools/` | Code | Asset conversion, LOD tooling, decompilation, stitching, emulators |
| `.tmp/` | Generated | Local scratch; ignored |
| `__pycache__/` | Generated | Ignored |

There is no root `README.md`. The closest user-facing entry points are
`platform/fnvload/README.md`, `tools/assets/README.md` and
`tools/niflod/README.md`.

---

## 2. `docs/`

| File | Status | Content |
|---|---|---|
| `ARCHITECTURE.md` | **Canonical** | Current and target architecture, invariants, subsystem boundaries |
| `REPOSITORY-MAP.md` | **Canonical** | This file |
| `BUILD-AND-TEST.md` | **Canonical** | Build, test, emulator, CI and debug-switch commands |
| `ASSET-PIPELINE.md` | **Canonical** | Deterministic pipeline, AI boundary, status/hash rules |
| `AUTHOR.md` | **Canonical** | `ce-author` contracts, evidence, candidates, providers, sessions, review, packs |
| `STUDIO.md` | **Canonical** | Studio application layer: project/run/task contracts, M1 scope, security |
| `PROMPT-fnv-full-conversion.md` | **Operational prompt** | End-to-end base-game conversion runbook and gates |
| `CONVERTER.md` | **Canonical** | Converter CLI, VFS, recipe packs, fallback profiles, overlay |
| `formats/F3M.md` | **Canonical** | F3M1/F3M2 binary contract |
| `formats/G5M.md` | **Canonical** | G5M1 game-data contract |
| `formats/I5M.md` | **Canonical** | I5M1 item-catalog contract |
| `formats/W5M.md` | **Canonical** | W5M1 world-index contract |
| `formats/T3X.md` | **Canonical** | Runtime texture container usage |
| `formats/RECIPE.md` | **Canonical** | Unified recipe envelope and statuses |
| `formats/TEXTURE-RECIPE.md` | **Canonical** | Texture recipe fields and operations |
| `CONTEXT.md` | Historical (Russian) | Project context, decompilation chain, stage-3 state |
| `NIFLOD.md` | Historical (Russian) | NIF/texture tool status |
| `NIFLOD-NEXT.md` | Historical (Russian) | niflod handoff and milestones |
| `NIFLOD-VERSIONS.md` | Historical | Version migration notes |
| `PLAN-stage5.md` | Historical (Russian) | Stage-5 playable slice and M5 world plan |
| `TOP-UI.md` | **Canonical** | Top-screen gameplay HUD: layout, modules, input, pause, tests |
| `NPC.md` | **Canonical** | Placed actors: converter policy, runtime module, behaviour, save section, tests |
| `GAMEPLAY.md` | **Canonical** | Gameplay slice: loot, effects, quests, combat, death/respawn, actor billboards |
| `CHARACTER-CONTROLS.md` | **Canonical** | Character controls, item catalog, gunplay, ammo model, pickup persistence |
| `PLAN-optimization.md` | Historical (Russian) | Render/streaming optimization measurements and plan |
| `PLAN-next.md` | **Canonical** | Plan for Jolt physics, animated textures, OpenDSP audio and the ARM11 core layout |
| `AUDIO.md` | **Canonical** | OpenDSP audio: voice policy, spatialisation, sound bank, wiring, emulator limits |
| `RENDERING.md` | **Canonical** | Shader manifest, material key, state cache, texture budget, LOD policy, variant plan |
| `OPTIMIZATION-REPORT.md` | **Canonical** | PICA200 optimization pass 1: changes, verification, open items, acceptance gates |
| `AGENT_PROMPT.md` | **Contract input** | External agent role, rules and JSON API usage |
| `HANDOFF.md` | Historical | Large handoff log |
| `continue.md` | Historical | Session log |
| `missing-triage.md` | Historical | Missing-symbol triage |

Phase 1 will add canonical `RENDERING.md`, `STREAMING.md`,
`ASSET-PIPELINE.md`, `HARDWARE.md`, `CONTRIBUTING.md`, `decisions/` and
`formats/`. Historical files are kept as history, not deleted.

---

## 3. `platform/`

### 3.1 `platform/src/` — Win32/CRT compatibility layer

This is ABI-sensitive. Do not rename exported symbols or change structure
layouts without a specific reason.

| File | Responsibility |
|---|---|
| `core.c` | Win32 core, error state, process/thread IDs, misc APIs |
| `sync.c` | Events, semaphores, mutexes, critical sections, waits |
| `thread.c` | Thread creation/join/TLS-adjacent helpers |
| `timemem.c` | Time, timers, memory APIs, virtual memory |
| `file.c` | File handles, mapping, paths, find-first/next |
| `misc.c` | Remaining Win32 odds and ends |
| `msvcrt.c` | MSVC CRT subset |
| `crt.c` | CRT entry, allocator accounting, `FNV_EMU` diagnostics |
| `init.c` | Boot, static initializer tables, unit constructors |
| `shims.c` | Large set of game-specific and platform shims |
| `imports.c` | Import thunks / missing-function traps |
| `os.h` | OS abstraction interface |
| `os_3ds.c` | 3DS implementation: virtual memory, threads, log, game root |
| `os_posix.c` | POSIX/emulator implementation |
| `plat.h` | Internal platform declarations |

`platform/src/os_3ds.c` and `platform/fnvload/os_3ds.c` currently contain
similar 3DS OS code. Any deduplication must preserve both build paths.

### 3.2 `platform/fnvload/` — 3DS runtime and stage driver

| File | Role | Target home |
|---|---|---|
| `main.cpp` | Process entry, stage selection, watchdog, wrapped allocators | `runtime/` or root entry |
| `Makefile` | devkitARM build, data extraction, shader, traps, link | unchanged + new source list |
| `README.md` | User instructions for build, SD layout, debug switches | `docs/` cross-link |
| `runtime.ld` | Linker layout | Do not change casually |
| `fnvload.gdb` | GDB script | `diagnostics/` |
| `render_f3m.c/.h` | F3M parse, renderer, texture cache, culling, sky, debug | `render/` split |
| `meshview.v.pica` | Single heavy PICA vertex shader | `render/shader/` later |
| `render_test.c/.h` | Stage-4 debug viewer | `diagnostics/` |
| `stream.c/.h` | Monolithic F3M2 cell ring | `streaming/` |
| `world.c/.h` | W5M1 catalog, resident cells, LOD slots, world draw | `streaming/` |
| `world_run.c` | Free-fly M5 viewer, autoplay, profiling log | `runtime/` + `diagnostics/` |
| `game.c/.h` | Stage-5 game loop, transitions, fade | `runtime/` |
| `game_data.c/.h` | G5M1 reader and scene structures | `runtime/` or `streaming/` |
| `collision.c/.h` | Terrain height, capsule vs static shapes, `collision_physics_query()` static-world adapter | `collision/` |
| `physics_shapes.c/.h` | Dynamic shapes, quaternions, narrowphase | `physics/` |
| `physics_events.c/.h` | Bounded physics event ring | `physics/` |
| `physics_objects.c/.h` | Body pool and object state machine | `physics/` |
| `physics_broadphase.c/.h` | AABB bucket grid and large-body list | `physics/` |
| `physics_solver.c/.h` | Sequential-impulse contact solver | `physics/` |
| `physics.c/.h` | Physics world, config, metrics, fixed step | `physics/` |
| `physics_interaction.c/.h` | Probe, pickup, drop, throw, push, activate, damage, hold | `physics/` |
| `physics_projectiles.c/.h` | Swept-sphere projectiles | `physics/` |
| `physics_save.c/.h` | `PHS1` v1 persistent state | `physics/` |
| `physics_debug.c/.h` | Debug draw callback, metrics formatting | `physics/` |
| `player.c/.h` | Player capsule and movement | `player/` |
| `item.c/.h` | Runtime item catalog: names, categories, weapon/ammo stats | `gameplay/` |
| `combat.c/.h` | Equipped weapon state, fire/reload/melee, deterministic spread | `gameplay/` |
| `inventory_runtime.c/.h` | GameState inventory <-> catalog <-> combat <-> Pip-Boy provider | `gameplay/` |
| `interact.c/.h` | Door ray, prompt | `player/` or `runtime/` |
| `hud.c/.h` | Compatibility shim: feeds the Pip-Boy debug overlay | `hud/` |
| `game_pause.c/.h` | Explicit pause-reason stack (inventory/settings/dialogue/dead) | `runtime/` |
| `game_state.c/.h` | Authoritative gameplay state, events, player/inventory/world/quest/time, Pip-Boy snapshot | `runtime/` |
| `save_format.c/.h` | `CES1` header, bounded writer/reader, CRC, section parser | `persistence/` |
| `save_player.c/.h` | Player transform/vitals/status-effect section | `persistence/` |
| `save_inventory.c/.h` | Inventory section with stable FormIDs and flags | `persistence/` |
| `save_world.c/.h` | Persistent reference state by FormID and cell | `persistence/` |
| `save_quests.c/.h` | Quest and game-time sections | `persistence/` |
| `save_physics.c/.h` | Dynamic-object logical state section | `persistence/` |
| `save_npc.c/.h` | `NPCS` section: placed-actor flags, health, position, yaw | `persistence/` |
| `save_metadata.c/.h` | Slot-list summary section | `persistence/` |
| `save_game.c/.h` | Slot API, atomic replace, verification, load bridge | `persistence/` |
| `save_debug.c/.h` | Save diagnostics, section summaries | `persistence/` |
| `save_physics_bridge.c/.h` | Physics world <-> GameState dynamic registry adapter | `persistence/` + `physics/` |
| `npc.c/.h` | Placed-actor pool: spawn, idle wander, capsule ray, damage, talk, save bridge | `actors/` |
| `pipboy.c/.h` | Live lower-screen device, input routing, notifications, metrics | `hud/pipboy/` |
| `pipboy_state.c/.h` | Tabs, modal stack, pause push/pop | `hud/pipboy/` |
| `pipboy_input.c/.h` | Hit testing, focus movement, layout rects, bindings | `hud/pipboy/` |
| `pipboy_draw.c/.h` | Software 2D primitives into the BGR8 framebuffer | `hud/pipboy/` |
| `pipboy_text.c/.h`, `pipboy_font_data.h` | Procedural 3x5 pixel font | `hud/pipboy/` |
| `pipboy_theme.c/.h` | Palette object (green/amber/blue) | `hud/pipboy/` |
| `pipboy_assets.c/.h` | Procedural status icons | `hud/pipboy/` |
| `pipboy_notify.c/.h` | Bounded notification queue | `hud/pipboy/` |
| `pipboy_settings.c/.h` | Settings screen + versioned `pipboy.cfg` persistence | `hud/pipboy/` |
| `pipboy_inventory.c/.h` | Inventory provider vtable + placeholder items | `hud/pipboy/` |
| `pipboy_items.c/.h` | ITEMS modal | `hud/pipboy/` |
| `pipboy_stat.c/.h` | STAT tab | `hud/pipboy/` |
| `pipboy_data.c/.h` | DATA tab (quests, log, locations, stats) | `hud/pipboy/` |
| `pipboy_map.c/.h` | MAP tab (world/screen conversion, pan, zoom) | `hud/pipboy/` |
| `top_ui.c/.h` | Top-screen HUD orchestration, snapshot copy, metrics | `hud/top/` |
| `top_ui_theme.c/.h` | Top HUD palette derived from the Pip-Boy theme | `hud/top/` |
| `top_ui_draw.c/.h` | Screen-space quad/triangle batch into the F3M shader pass | `hud/top/` |
| `top_ui_text.c/.h` | Bitmap text, wrapping and clipping | `hud/top/` |
| `top_ui_crosshair.c/.h` | Crosshair states and debounce | `hud/top/` |
| `top_ui_prompt.c/.h` | Interaction prompt from `TopInteraction` | `hud/top/` |
| `top_ui_feedback.c/.h` | Damage indicators and bounded notifications | `hud/top/` |
| `top_ui_status.c/.h` | Compact HP/AP/ammo/radiation/effect status | `hud/top/` |
| `top_ui_markers.c/.h` | World marker projection, edge clamping and drawing | `hud/top/` |
| `top_ui_dialogue.c/.h` | Dialogue overlay and shared pause reason | `hud/top/` |
| `top_ui_fps.c/.h` | Smoothed frame-rate readout in the top-left corner | `hud/top/` |
| `dialogue.c/.h` | NPC conversation tree, input and lower-screen renderer | `runtime/` |
| `top_ui_assets.c/.h`, `top_ui_assets.manifest` | Procedural HUD icons + converted-atlas contract | `hud/top/` |
| `tests/` | Host unit tests for the platform-neutral UI logic | `tests/` |
| `tools/gen_pipboy_font.py` | Generates `pipboy_font_data.h` | `tools/` |
| `read_delay.c/.h` | Deterministic SD read delay | `diagnostics/` |
| `os_3ds.c` | 3DS OS support used by this build | `runtime/` |
| `shims.c` | Local shims for this build | `runtime/` |
| `tools/` | Build-time data extraction, traps, section fixes, verification | `tools/` |

**External build inputs, not in this repository:**

- `obj/*.o` — stitched decompiled objects.
- `inputs/*.tsv`, `inputs/*.ld`, `inputs/*.txt` — symbol/data maps and
  linker aliases produced by the offline pipeline.
- `fnv_data.o`, `data_defs.local.tsv`, `data_refs.local.tsv`,
  `data_alias.ld`, `named_traps.s`, `tls_own.s`, `main.o` — generated.
- `FalloutNV.exe`, `units.json` — supplied by the user on the build machine.

Consequence: a clean clone cannot build `fnvload.3dsx` by itself. The build
requires a prepared workspace. This is a documented baseline limitation, not a
bug introduced by restructuring.

### 3.3 `platform/fnvload/tools/`

| File | Role |
|---|---|
| `dataextract.py` | Build-time `fnv_data.o` extraction from the user's EXE |
| `gen_data_aliases.py` | Data alias generation |
| `gen_named_traps.py` | Named trap generation for unresolved symbols |
| `gen_build_id.py` | Build identifier object |
| `gen_tls_stubs.py` | TLS stubs |
| `fix_sections.py` | Section alignment and stand-in static sizing |
| `verify_boot.py` | Link-time boot verification |
| `audit_vslots.py` | Vtable slot audit |
| `test_gen_named_traps.py` | Host test |
| `test_verify_boot.py` | Host test |

### 3.4 `platform/3ds/`

| File | Role |
|---|---|
| `Makefile` | Builds `libfnvplat.a` and the on-console `plattest.3dsx` |
| `README.md` | Platform build notes (if present) |

### 3.5 `platform/3dsviewer/`

| File | Role |
|---|---|
| `Makefile` | Standalone citro3d F3M viewer |
| `source/main.c` | Viewer entry |
| `source/vshader.v.pica` | Viewer vertex shader |
| `README.md` | Viewer instructions |
| `build/`, `fnvviewer.3dsx`, `fnvviewer.elf` | Generated and gitignored |

### 3.6 `platform/test/`

| File | Role |
|---|---|
| `Makefile` | Host build with ASan/UBSan |
| `test_plat.c` | Platform layer tests |
| `test_plat` | Generated host binary |

### 3.7 `platform/results/`

Hardware/emulator result records. Existing file:
`plattest-new3ds-2026-11-06.txt` (116 checks, 0 failed).

New performance results belong here with date, build ID, emulator/hardware,
scene, run length and CPU/GPU settings.

---

## 4. `tools/assets/` — offline asset conversion

| File | Responsibility | Entry point |
|---|---|---|
| `esm.py` | TES4/ESM reader: cells, REFR, MODL, XTEL, LAND, BTXT/ATXT/VTXT | library |
| `bsa.py` | BSA v104/v105 reader | library |
| `gamefs.py` | Loose/BSA game data access | library |
| `nif.py` | NIF 20.2.0.7 reader, meshes, materials, bhk collision | library |
| `dds.py` | DDS decode/encode | library |
| `f3m.py` | F3M1/F3M2 reader/writer (v1–v5) | library |
| `game_data.py` | G5M1 reader/writer (v5 written, v2–v5 read) | library |
| `dynamic_objects.py` | REFR + base form → G5M dynamic-object records | library |
| `npc_objects.py` | ACHR + base form → G5M NPC records, `FULL` display names | library |
| `item_objects.py` | REFR + base form → G5M item/container records, `LVLI` expansion | library |
| `item_index.py` | I5M1 item catalog reader/writer | library |
| `c3m.py` | C3M1 skinned character mesh reader/writer, decimation | library |
| `character.py` | Actor body resolution (outfit / `NIFZ`), skeleton hierarchy, batch build | library |
| `character_index.py` | `characters.idx` (CHR1) reader/writer | library |
| `world_index.py` | W5M1 reader/writer (v1) | library |
| `terrain_bake.py` | Terrain layer compositing | library |
| `cell_probe.py` | Inspect candidate cells | CLI |
| `trim_esm.py` | Build a small test ESM | CLI |
| `convert_cell.py` | One interior cell → F3M1, textures, camera, report | CLI |
| `convert_cells.py` | Several cells → F3M2 | CLI |
| `convert_area.py` | Exterior area → `area.f3m`, `area.game`, interior variants | CLI |
| `convert_world.py` | Per-cell world → `world.idx`, cells, LOD, textures, reports | CLI |
| `convert_textures.py` | DDS → resized DDS/TGA → `.t3x` | CLI |
| `convert_model.py` | One NIF/model → F3M/model assets | CLI |
| `README.md` | Detailed format and usage documentation (Russian) | docs |
| `test_*.py` | Asset tests (`test_game_data.py`, `test_dynamic_objects.py`, ...) | unittest |

Output naming is a contract. The current names are:

```text
cell.f3m, cells.f3m, area.f3m, interior.f3m
area.game, interior.game
world/world.idx
world/cells/<gx>_<gy>.f3m
world/cells/<gx>_<gy>.game
world/lod/<bx>_<by>.f3m
world/textures/...
world/textures/sky/...
world/world_report.json
world/_world_cache.json
world/_textures.json
characters.idx
characters/<key>.c3m
camera.txt
cell.json
```

---

## 5. `tools/niflod/` — deterministic NIF LOD tooling

### 5.1 Entry points

| File | Role |
|---|---|
| `converter.py` | Model CLI shim |
| `texture_tool.py` | Texture CLI shim |
| `asset_tool_entry.py` | Batch asset-tool CLI shim |
| `asset-tool.cmd`, `converter.cmd`, `texture-tool.cmd` | Windows shims |
| `__main__.py` | `python -m tools.niflod` |

### 5.2 Deterministic core

| File | Responsibility |
|---|---|
| `importer.py` | NIF → `Model` |
| `exporter.py` | `Model` → NIF copy |
| `model.py` | In-memory model, hashes |
| `optimizer.py` | Attribute-aware QEM, vertex-cache reorder |
| `metrics.py` | Triangle/vertex/material/silhouette/normal/UV/bbox/draw metrics |
| `validator.py` | Health, re-import, material/UV/bbox/texture/collision checks |
| `recipes.py` | Recipe creation, apply, verify, LOD export |
| `lod.py` | Screen-space LOD policy |
| `runtime_lod.py` | JSON/C header runtime LOD state machine |
| `atlas_uv.py` | UV rewrite and material merge |
| `collision.py`, `collision_write.py` | Collision analysis and write |
| `skinning.py` | Read-only skin analysis |
| `visibility.py` | Hidden-geometry camera sampling |
| `hlod.py`, `impostor.py`, `impostor_atlas.py`, `particles.py` | HLOD/impostors/particles |
| `renderer.py`, `viewer.py` | OpenGL-free preview renderer and HTML viewers |
| `asset_graph.py`, `profiling.py`, `planner.py`, `material_analysis.py` | Scan/profile/plan |
| `pipeline.py`, `asset_tool.py` | Batch pipeline |
| `orchestrator.py`, `agent_api.py` | Deterministic orchestration and JSON API |
| `character_lod.py`, `material_rules.py`, `nifpatch.py`, `nifwriter.py` | Supporting modules |
| `ingame_log.py` | In-game CSV/JSONL analysis |

### 5.3 Data and tests

| Path | Role |
|---|---|
| `profiles/*.json` | Optimization profiles |
| `examples/*.json`, `examples/*.csv` | Portable examples |
| `recipes/` | Example recipes; one local recipe file is currently untracked and zero-length |
| `tests/` | Model/tool tests |
| `texture/` | Texture pipeline package |
| `texture/tests/` | Texture tests |
| `outputs/`, `variants/` | Generated, gitignored |

The untracked zero-length file
`tools/niflod/recipes/fnv_utilitypolewsingle01.recipe.json` is not a usable
recipe. Do not treat it as canonical; rebuild it from the session log if
needed.

---

## 6. `tools/converter/` — deterministic conversion frontend

| File | Responsibility |
|---|---|
| `ce_convert.py`, `__main__.py`, `ce-convert.cmd` | CLI entry points |
| `cli.py` | `resolve`, `scan`, `profile`, `plan`, `build`, `validate`, `verify`, `package`, `report`, `rollback`, `pack` |
| `vfs.py` | Data/mod/MO2 layers, loose-over-BSA resolution, provenance |
| `graph.py` | Asset graph keyed by virtual path and source hash |
| `recipe_pack.py` | Manifest validation, index hash, approved-only selection |
| `plan.py` | Exact-hash recipe decisions, fallback eligibility, manual review |
| `profiles.py` | `safe`, `balanced`, `aggressive` fallback policies |
| `build.py` | Transactional build orchestration and content-addressed cache keys |
| `overlay.py` | Overlay writer and integrity rehash |
| `checks.py` | `validate` and deterministic recipe `verify` |
| `report.py` | Portable `conversion_report.json` and `index.html` |
| `package.py` | Per-asset F3M/T3X runtime staging and manifest |
| `cache.py` | Content-addressed output cache |
| `examples/recipe-pack/` | Empty portable pack template |
| `tests/` | Resolver, pack, planner, build, BSA, validate/verify tests |

Canonical contract: `docs/CONVERTER.md`.

---

## 6.1 `tools/author/` — AI recipe authoring frontend

| File | Responsibility |
|---|---|
| `ce_author.py`, `__main__.py`, `ce-author.cmd` | CLI entry points |
| `cli.py` | `init`, `scan`, `profile`, `candidates`, `analyze`, `review`, `approve`, `reject`, `export-recipes`, `verify`, `status`, `fixtures`, `migrate` |
| `schemas.py` | Frozen request/response/session/region/recipe-state contracts |
| `evidence.py` | Deterministic evidence package and view rendering |
| `classify.py` | Deterministic classification and policy planner |
| `candidates.py` | Bounded candidates, hard gates, documented ranking |
| `regions.py` | Semantic region normalization and optimizer constraints |
| `providers.py` | Provider-neutral `RecipeAgent`, JSONL/HTTP/static/null adapters |
| `sessions.py` | Resumable session queue, append-only decisions, content-addressed cache |
| `recipes.py` | Recipe writer, provenance, approval, migration, portable pack export |
| `engine.py` | Inspect → classify → plan → candidates → AI → recipe orchestration |
| `batch.py` | Deterministic queue, category concurrency, AI budgets, resume |
| `review.py` | Portable review HTML and `review.json` |
| `fixtures.py` | Synthetic fixture corpus and acceptance suite |
| `tests/` | Contract, evidence, candidate, provider, session, recipe, engine, CLI and fixture tests |

Canonical contract: `docs/AUTHOR.md`. The authoring tool writes recipes; the
converter applies them. Neither duplicates the other.

---

## 6.2 `tools/studio/` — application layer (M1 slice)

| Path | Responsibility |
|---|---|
| `cli.py`, `__main__.py` | `py -3.13 -m tools.studio` / `-m studio` |
| `runtime.py`, `capabilities.py`, `models.py` | open projects, release boundaries, status axes |
| `services/` | project, run, candidate/review, build/verify, events, advisory AI, usage/credentials |
| `providers/` | OpenAI Responses adapter, provider-neutral errors/contracts |
| `storage/` | SQLite migrations, artifact store, project lock, DPAPI secret store |
| `jobs/` | persistent scheduler, child-process worker, runners |
| `adapters/` | shared `niflod` imports, source snapshots |
| `api/` | local FastAPI endpoints, SSE, Host/Origin/CSRF checks |
| `ui/` | local HTML/JS/CSS dashboard (Russian by default) |
| `tests/` | synthetic end-to-end, scheduler, API/security tests |

Canonical contract: `docs/STUDIO.md`. This is a composition layer; it is not a
second optimizer and does not move other tool directories.

---

## 7. `tools/decompcc/`, `tools/stitch/`, `tools/dataextract/`

| Path | Role | Constraints |
|---|---|---|
| `tools/decompcc/decompcc.py` | Compile decompiled units with MSVC ABI | Do not change ABI |
| `tools/decompcc/errfix.py` | Error-driven source patching | Keep patch log |
| `tools/decompcc/srcfilter.py` | Source filtering | Keep deterministic |
| `tools/decompcc/fork-patches/` | Numbered upstream fork patches | Append-only history |
| `tools/decompcc/forkfix/` | Patch helpers | Preserve behavior |
| `tools/decompcc/include/` | CRT/Win32/SSE/STL headers | ABI-sensitive |
| `tools/decompcc/cc1_target.json` | Local compiler target override | **Do not touch or commit** |
| `tools/stitch/stitch.py` | Symbol naming, vtable/data stitching | Preserve rules |
| `tools/stitch/exe_vtables.tsv` | Addresses/slot counts only | No proprietary data |
| `tools/stitch/audit_symbols.py` | Symbol audit | Diagnostics |
| `tools/dataextract/dataextract.py` | Extract `.rdata`/`.data`/`.tls` from user's EXE | User runs locally |
| `tools/dataextract/*.py` | Vtable/init stores | Diagnostics |
| `tools/dataextract/test/` | Fixtures, including tracked `t.exe`, `t.obj`, `out.elf`, `k.lib` | Do not delete; binary fixtures |
| `tools/dataextract/README.md` | Usage | docs |

These tools are not part of the asset/renderer restructuring except for path
references. Treat them as frozen unless a specific build issue requires a
change.

---

## 8. `tools/emu/`, `tools/fnvemu/`

| Path | Role |
|---|---|
| `tools/emu/cycle.sh`, `rebuild.sh`, `dbg.sh`, `merge10.sh` | Local WSL/emulator cycle |
| `tools/emu/emu_main.c`, `main.cpp.fnvload`, `Makefile.fnvload` | Emulator entry/build |
| `tools/emu/triage.py`, `pc_hist.py`, `luma_dump.py`, `find_literal_vtables.py` | Crash diagnostics |
| `tools/fnvemu/build.sh`, `run.sh`, `setup.sh` | qemu-arm build/run |
| `tools/fnvemu/emu_main.c`, `stubs_emu.c` | Emulator runtime |
| `tools/fnvemu/tools/report.py` | Crash report generator |
| `tools/fnvemu/README.md` | WSL2 instructions |

Emulator support must not be removed. Emulator timing is not hardware timing.

---

## 9. Entry point index

### Runtime

| Entry point | Selected by | Result |
|---|---|---|
| `platform/fnvload/main.cpp:main` | process start | Stages 0–5 |
| `render_test_run` | `renderonly.txt`, stage 4 | Debug scene viewer |
| `game_run` | `gameonly.txt`, `play.txt`, stage 5 | Playable slice |
| `world_run` | `worldonly.txt`, stage 5 M5 | Free-fly world |
| `platform/3dsviewer/source/main.c:main` | process start | Standalone viewer |

### Asset conversion

| Entry point | Output |
|---|---|
| `cell_probe.py` | Cell report |
| `trim_esm.py` | Small test ESM |
| `convert_cell.py` | F3M1 + textures + camera + JSON |
| `convert_cells.py` | F3M2 |
| `convert_area.py` | F3M1/F3M2 + G5M + textures |
| `convert_world.py` | W5M1 + per-cell F3M/G5M + LOD + textures |
| `convert_textures.py` | `.t3x`, resized DDS/TGA |
| `convert_model.py` | Model F3M |
| `tools/converter/ce_convert.py` | Resolved VFS, plan, transactional overlay, report |
| `tools/author/ce_author.py` | Evidence, candidates, AI decisions, review, portable recipe packs |

### Optimization tooling

| Entry point | Output |
|---|---|
| `tools/niflod/converter.py` | Model analysis, candidates, recipes, NIF output, views |
| `tools/niflod/texture_tool.py` | Texture analysis, recipes, DDS output, views |
| `tools/niflod/asset_tool_entry.py` | Batch graph/profile/candidates/optimize/validate/report/pipeline |
| `converter.py api`, `texture_tool.py api` | NDJSON agent API |

---

## 10. Forbidden, generated and external paths

### Do not modify

- `ext/fnv_decomp/**` if present — external upstream decompilation.
- Original game assets: EXE, ESM/ESP, BSA/BA2, NIF/DDS, sounds, movies.
- `tools/decompcc/cc1_target.json` — unrelated local modification.
- The untracked root file `", x[source], f[size])\nEOF"` — junk; leave it.
- `platform/fnvload/runtime.ld`, `fnv_data.ld`, `inputs/aliases.ld`,
  `inputs/vt_override.txt` — linker/ABI contracts.
- `tools/stitch/exe_vtables.tsv` — address/slot metadata.
- `platform/src/os.h`, `plat.h` exported ABI without a specific reason.
- `meshview.v.pica` output layout without visual A/B.
- Tracked test fixtures under `tools/dataextract/test/`.

### Do not commit

- ROMs, CIA, 3DSX/ELF built artifacts.
- ESM/ESP, EXE, BSA/BA2, original or derived proprietary NIF/DDS/TGA.
- `fnv_data.o`, `obj/*.o`, `units.json`, logs/reports containing user paths.
- `tools/niflod/outputs/**`, `tools/niflod/variants/**`.
- `__pycache__`, `.tmp`, local emulator workspaces.

### Generated locally

```text
platform/3ds/build/, libfnvplat.a, plattest.*
platform/3dsviewer/build/, fnvviewer.3dsx, fnvviewer.elf
platform/test/test_plat
platform/fnvload/build/, fnvload.elf, fnvload.3dsx, fnvload.map, *.o
tools/niflod/outputs/, tools/niflod/variants/
build/, build-*/, .ce-convert-cache/, converter overlay/runtime trees
world build trees, candidate directories, validation reports
```

---

## 11. Planned file moves

Moves are not done in one commit. Each row gets a compatibility step.

| Current | Target | Compatibility |
|---|---|---|
| `render_f3m.c` | `render/render_world_pass.c` etc. | Keep `render_f3m.c` as forwarding unit; keep header |
| `render_f3m.h` | `render/render.h` + `render_f3m.h` | Header includes new types and re-exports |
| `world.c/.h` | `streaming/world.c/.h` | Old includes keep working via forwarding header |
| `stream.c/.h` | `streaming/stream.c/.h` | Forwarding header |
| `game_data.c/.h` | `runtime/game_data.c/.h` | Forwarding header |
| `collision.c/.h` | `collision/collision.c/.h` | Forwarding header |
| `player.c/.h` | `player/player.c/.h` | Forwarding header |
| `interact.c/.h` | `player/interact.c/.h` | Forwarding header |
| `hud.c/.h` | `hud/hud.c/.h` | Forwarding header |
| `render_test.c/.h` | `diagnostics/render_test.c/.h` | Forwarding header |
| `world_run.c` | `runtime/world_run.c` | Makefile source update |
| `read_delay.c/.h` | `diagnostics/read_delay.c/.h` | Forwarding header |
| `game.c/.h` | `runtime/game.c/.h` | Forwarding header |
| `tools/niflod/profiles/` | `profiles/` | Loader searches both; tests cover both |
| `tools/niflod/examples/` | `examples/` | Documentation and tests updated |
| `tools/niflod/recipes/` | `recipes/` | Loader accepts both; no silent path change |

The Makefile source list (`GAMESRC`) is the single source of truth for runtime
compilation. Every move updates it in the same commit as the new file and
keeps the old file compiling until the forwarding header is proven.

---

## 12. Ownership summary

| Area | Owner responsibility |
|---|---|
| Decompiled game and ABI | Decompilation/toolchain maintainer |
| Platform layer | Platform maintainer; ABI review required |
| Renderer | Graphics maintainer; requires A/B measurements |
| Streaming/memory | Runtime maintainer; requires long-run tests |
| Asset formats | Asset pipeline maintainer; requires round-trip tests |
| Recipes and AI API | Tooling maintainer; determinism review required |
| Hardware results | Whoever runs the hardware; must record build ID and scene |
