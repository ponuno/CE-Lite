# Build and test

Status: **audited baseline**, 2026-11-11, commit `78318ca`.

This document records the commands that work today, what was actually run for
the audit, and what cannot be run from a clean clone without external inputs.
It is the reference for every later phase's "tests executed" report.

See `docs/ARCHITECTURE.md` for contracts and `docs/REPOSITORY-MAP.md` for file
locations.

---

## 1. Environment matrix

| Purpose | Required | Audit result on this machine |
|---|---|---|
| Python asset tests | Python 3.13 + numpy + Pillow | `py -3.13` = 3.13.3, numpy 2.2.6, Pillow 11.2.1 |
| 3DS build | devkitPro/devkitARM + libctru + picasso | Present at `C:\devkitPro`; devkitARM 15.2.0; libctru and picasso found |
| Host platform tests | Host C compiler with ASan/UBSan | `gcc`/`cc` not on PATH; not run |
| Emulator | WSL2 Linux + qemu-arm + gdb-multiarch | Not run in this Windows session |
| Full `fnvload` link | `obj/*.o`, `inputs/*`, `fnv_data.o`, user EXE, `units.json` | External inputs absent; not run |
| CI | GitHub Actions Ubuntu + Python 3.13 | Current workflow checked in |

The Makefiles default to `/opt/devkitpro`. On Windows, either use MSYS2 with
that mount or override:

```powershell
$env:DEVKITPRO = "C:/devkitPro"
$env:DEVKITARM = "C:/devkitPro/devkitARM"
```

`platform/3ds/Makefile` and `platform/fnvload/Makefile` use `DEVKITPRO` and
`DEVKITARM`; passing them on the command line also works.

---

## 2. Python tests (current required checks)

These are the canonical checks from the project plan and CI.

```powershell
python -B -m unittest discover -s tools/assets
py -3.13 -B -m unittest discover -s tools/niflod/tests
py -3.13 -B -m unittest discover -s tools/niflod/texture/tests
py -3.13 -B -m unittest discover -s tools/converter/tests
py -3.13 -B -m unittest discover -s tools/author/tests
py -3.13 -B -m unittest discover -s tools/locopt/tests
py -3.13 -B -m unittest discover -s tools/locopt/gui/tests
py -3.13 -B -m unittest discover -s tools/studio/tests
py -3 -B -m unittest discover -s tools/gameref
git diff --check
```

Observed in the latest run:

| Command | Result |
|---|---|
| `py -3.13 -B -m unittest discover -s tools/assets` | **223 tests, OK** |
| `py -3.13 -B -m unittest discover -s tools/niflod/tests` | **90 tests, OK** |
| `py -3.13 -B -m unittest discover -s tools/niflod/texture/tests` | **19 tests, OK** |
| `py -3.13 -B -m unittest discover -s tools/converter/tests` | **31 tests, OK** |
| `py -3.13 -B -m unittest discover -s tools/author/tests` | **58 tests, OK** |
| `py -3.13 -B -m unittest discover -s tools/locopt/tests` | **86 tests, OK** |
| `py -3.13 -B -m unittest discover -s tools/locopt/gui/tests` | **26 tests, OK** |
| `git diff --check` | clean |

Total: **481 tests, OK**.

The added cases cover validation errors, viewer report wording, the shared
recipe schema and deterministic re-application.

### Current counts (2026-11-13)

The table above is the audit snapshot. Two suites were re-run against the
current tree:

| Command | Result |
|---|---|
| `py -3 -B -m unittest discover -s tools/assets` | **299 tests, OK** |
| `py -3 -B -m unittest discover -s tools/gameref` | **110 tests, OK** |

`tools/gameref` is new since the audit: the actor-value catalog, the `CTDA`
condition core and leveled-list selection. See `docs/UPSTREAM-fnv_decomp.md`.

Notes:

- The repository's plain `python` is 3.12 (devkitPro) and may lack numpy.
  Always use `py -3.13` for niflod.
- On PowerShell, unittest writes to stderr; redirect both streams when
  capturing output:

```powershell
py -3.13 -B -m unittest discover -s tools/niflod/tests *> nl-tests.txt
Select-String nl-tests.txt -Pattern '^Ran |^OK|^FAILED'
```

### Test coverage present today

| Suite | Covers |
|---|---|
| `tools/assets/test_assets.py` | ESM/NIF/BSA/DDS/F3M basics |
| `tools/assets/test_cell.py` | Cell conversion |
| `tools/assets/test_esm.py` | ESM parsing |
| `tools/assets/test_game_data.py` | G5M round-trip, v2–v5 compatibility, dynamic records, items, containers, NPC inventories |
| `tools/assets/test_npc_objects.py` | NPC records: flags, `FULL`/template/editor-ID name chain, capsule clamps, filtering |
| `tools/assets/test_item_objects.py` | Item and container records: `LVLI` expansion (level bands, flags, chance-none), stack clamping, NPC inventories |
| `tools/gameref/test_actor_values.py` | Actor-value catalog: 77 rows, sections, lookups |
| `tools/gameref/test_conditions.py` | `CTDA` layout, operators, flags, AND/OR grouping, three-valued verdicts |
| `tools/gameref/test_leveled.py` | Leveled-list bands, `LVLF` flags, chance-none, nesting, depth guard |
| `tools/assets/test_item_index.py` | I5M1 catalog: display names, flags, collect, round-trip, bad magic, truncation |
| `tools/assets/test_dynamic_objects.py` | Dynamic-object extraction: quaternions, box bodies, mass, materials, doors |
| `tools/assets/test_terrain_bake.py` | Terrain compositing |
| `tools/assets/test_trim_esm.py` | Test-ESM trimming |
| `tools/assets/test_world_convert.py` | World conversion |
| `tools/assets/test_world_index.py` | W5M1 round-trip |
| `tools/niflod/tests/` | NIF import/export, LOD, runtime LOD, orchestrator, effects, skinning, assets |
| `tools/niflod/texture/tests/` | Texture import, resize, mips, DDS, atlas, recipes, metrics |
| `tools/converter/tests/` | VFS resolution, recipe packs, planning, build, validate/verify |
| `tools/author/tests/` | Contracts, evidence, candidates, providers, sessions, recipes, engine, review, CLI, fixture suite |
| `tools/locopt/tests/`, `tools/locopt/gui/tests/` | Location optimizer: scan, profile, candidates, validate, GUI models |
| `platform/test/test_plat.c` | Platform layer (host, ASan/UBSan) |
| `platform/fnvload/tools/test_*.py` | Trap/tool unit tests |
| `tools/dataextract/test/run_test.sh` | Extraction fixture test (Linux shell) |

---

## 3. 3DS builds

### 3.1 Platform library

```powershell
make -C platform/3ds DEVKITPRO=C:/devkitPro DEVKITARM=C:/devkitPro/devkitARM
```

Output: `platform/3ds/libfnvplat.a`.

On-console platform test:

```powershell
make -C platform/3ds plattest DEVKITPRO=C:/devkitPro DEVKITARM=C:/devkitPro/devkitARM
```

Output: `platform/3ds/plattest.3dsx`; copy to the SD card and run. It writes
`sdmc:/3ds/plattest.txt`.

Observed in this audit: the library build **succeeded**. There is one
pre-existing warning worth recording, not fixing in this phase:

```text
../src/crt.c:387: warning: format '%s' expects 'char *', argument 3 has type 'int'
```

The warning is a logging format mismatch in `game_fopen`. It does not stop the
build. A later diagnostics/cleanup commit may fix it if the log output is
confirmed wrong.

### 3.2 Main runtime (`fnvload`)

Prerequisites, prepared outside this repository:

- devkitARM + libctru;
- the user's `FalloutNV.exe` and `units.json`;
- stitched objects in `platform/fnvload/obj/*.o`;
- generated inputs in `platform/fnvload/inputs/` (`data_defs.tsv`,
  `data_refs.tsv`, `func_defs.tsv`, `aliases.ld`, `vt_override.txt`,
  `tls_own.txt`, `init_objs.txt`).

Build:

```bash
cd platform/fnvload
make data EXE='D:/.../FalloutNV.exe' UNITS='C:/fnv-tools/units.json'
make
```

`make data` reads the user's EXE locally and writes `fnv_data.o`. It does not
copy game data out. `make` produces `fnvload.3dsx`.

**Build provenance:** the Makefile is run from `platform/fnvload`, so its
`build/%.o: platform/src/%.c` rule resolves to the gitignored local copy
`platform/fnvload/platform/src/`, not the tracked `platform/src/`. After
editing a tracked platform source, copy it into that local tree before `make`,
or the change will not reach the binary. The two trees were identical on
2026-11-13 apart from the save-directory fix, which was synced before the
final build.

Clean:

```bash
make clean
```

Heavy generated targets are listed in `platform/fnvload/Makefile` and include
`fnv_data.o`, named traps, TLS stubs, shader objects, `fnvload.elf`,
`fnvload.3dsx` and the map.

A clean clone cannot run this build because `obj/` and `inputs/` are external
build products. This is a baseline limitation. Do not "fix" it by committing
decompiled objects or game data.

### 3.3 Standalone viewer

```powershell
make -C platform/3dsviewer DEVKITPRO=C:/devkitPro DEVKITARM=C:/devkitPro/devkitARM
```

Output: `platform/3dsviewer/fnvviewer.3dsx`. The `build/`, `.elf` and `.3dsx`
files are gitignored.

Not run in this audit.

### 3.4 SD card layout used by the runtime

```text
sdmc:/3ds/fnvload.3dsx
sdmc:/3ds/fnv/                     # logs and debug switches
sdmc:/3ds/fnv/Data/                # FalloutNV.esm and user data
sdmc:/3ds/fnvviewer/area.f3m
sdmc:/3ds/fnvviewer/area.game
sdmc:/3ds/fnvviewer/interior.f3m
sdmc:/3ds/fnvviewer/interior.game
sdmc:/3ds/fnvviewer/world/world.idx
sdmc:/3ds/fnvviewer/world/cells/*.f3m
sdmc:/3ds/fnvviewer/world/cells/*.game
sdmc:/3ds/fnvviewer/world/lod/*.f3m
sdmc:/3ds/fnvviewer/world/textures/...
sdmc:/3ds/fnvviewer/world/textures.pak   # optional; see below
sdmc:/3ds/fnvviewer/world/textures.idx
```

`textures.pak` is built after the world is deployed, from the `.t3x` files
already on the card:

```bash
py -3 tools/assets/pack_textures.py <world_dir>
py -3 tools/assets/pack_textures.py <world_dir> --check
```

It is optional. Without it the runtime logs `texpack: no ...` and reads each
texture with its own `fopen`, which costs ~32 ms per file on the 3DS instead
of ~5 ms (see §4.12 of `docs/OPTIMIZATION-REPORT.md`). Re-run the packer
whenever the texture tree changes.

The baked terrain atlases can be re-sized without a full re-convert. This
rewrites only `textures/terrain/*.t3x`; cell geometry, collision and LOD
blocks are left alone:

```bash
py -3 tools/assets/rebake_terrain.py <world_dir> \
    --game "D:/SteamLibrary/steamapps/common/Fallout New Vegas enplczru" \
    --size 256
```

512 is 170.7 KiB per cell, 256 is 43.7 KiB. Re-run `pack_textures.py`
afterwards. `--world` must match the worldspace that was converted, because
grid coordinates are only unique inside one worldspace.

---

## 4. Host platform tests

```bash
make -C platform/test
make -C platform/test run
```

The Makefile compiles the platform sources with
`-fsanitize=address,undefined` and runs `test_plat`.

Not run in this audit because no host `gcc`/`cc` was available. Latest recorded
hardware result is `platform/results/plattest-new3ds-2026-11-06.txt`:
**116 checks, 0 failed**.

Do not claim host tests passed if the compiler is unavailable. Report exactly
what was skipped.

### 4.1 Runtime host suites (`platform/fnvload/tests`)

The runtime modules that do not need libctru are built and tested on the host
with the MSYS2 UCRT64 gcc. It is not on `PATH` by default:

```bash
export PATH="/c/msys64/ucrt64/bin:$PATH"
make -C platform/fnvload/tests run
```

`make run` builds and runs all seventeen suites:

| Suite | Covers | Latest result |
|---|---|---|
| `test_pipboy` | Pip-Boy state, tabs, notifications, inventory | 154 checks, 0 failed |
| `test_top_ui` | Top-screen HUD, crosshair, prompts, markers, dialogue, FPS readout | 155 checks, 0 failed |
| `test_physics` | Shapes, quaternions, state machine, broadphase, solver, world step, sleep, interaction, projectiles, save, budget profiles, timing and peaks | 207 checks, 0 failed |
| `test_save` | CES1 header/sections, CRC, truncation, slots, atomic replace, hooks, dynamic bridge | 167 checks, 0 failed |
| `test_npc` | Actor spawn, capsule ray, damage/death, talk lines, wander, ground snap, NPCS section | 143 checks, 0 failed |
| `test_perf` | Frame ring, average/worst/1% low, memory trend, `perf:` line format | 96 checks, 0 failed |
| `test_render_sort` | Material key, stable order, opaque vs transparent, transition counting | 66 checks, 0 failed |
| `test_tex_budget` | VRAM/linear accounting, priority + LRU eviction, pinning, over-budget frames | 320 checks, 0 failed |
| `test_lod_select` | Projected pixel size, level dead band, sub-pixel cull | 88 checks, 0 failed |
| `test_cell_tier` | Full plus-shape, mid square ring, slack, mid/full exclusivity | 31 checks, 0 failed |
| `test_occlusion` | Depth quantisation, occluder rasteriser, backface rule, max pyramid, conservative box test | 3,129 checks, 0 failed |
| `test_combat` | Item catalog, weapon condition, fire/reload/melee, ammo reserve, Pip-Boy provider | 59 checks, 0 failed |
| `test_loot` | Authored container contents, random fallback, corpse inventory | 110 checks, 0 failed |
| `test_quest` | Quest stages, objectives, completion, save round-trip | 65 checks, 0 failed |
| `test_effects` | Radiation, limb condition, chem effects, timers | 163 checks, 0 failed |
| `test_audio` | Mixer voices, gain, pan, DSP buffer accounting | 162 checks, 0 failed |
| `test_dialogue` | Dialogue tree, topics, conditions, bottom-screen layout | 53 checks, 0 failed |
| `test_character` | C3M load/reject, bone roles, topological order, bind pose, arm drop, walk cycle | 78 checks, 0 failed |
| `test_character_set` | CHR1 index, FormID lookup, LRU cache, eviction, pose through the cache | 81 checks, 0 failed |

Total: **2,167 checks, 0 failed**. The optimization suites are pure host
modules with no libctru dependency, so they run in CI as well as locally. See
`docs/OPTIMIZATION-REPORT.md` and `docs/CHARACTER-CONTROLS.md`.

`test_save` did not link before the optimization pass: `SAVE_SRC` in
`platform/fnvload/tests/Makefile` was missing `save_npc.c`, so the suite failed
with two undefined references. The file is now in `SAVE_SRC` and the suite
runs 167 checks.

The save suite uses a temporary `platform/fnvload/tests/save_test_out/`
directory as the slot root, so it never touches the game data folder or a real
SD-card save. See `docs/SAVE.md`.

The physics core is platform-neutral on purpose: it includes `pipboy_types.h`
rather than `<3ds.h>` and reaches static world collision through the
`PhysicsWorldQuery` callback, so the whole simulation runs on the host. See
`docs/PHYSICS.md`.

The NPC module follows the same rule: it includes `pipboy_types.h` and
`save_format.h`, and reaches the terrain through an `NpcGroundFn` callback, so
the actor pool, its interaction ray and the save bridge run on the host. See
`docs/NPC.md`.

---

## 5. Emulator workflow

### 5.1 `fnvemu` (WSL2 + qemu-arm, full game start-up)

From `tools/fnvemu/README.md`:

```bash
# one time
./setup.sh

# after fnvload objects or fnv_data.o change
./build.sh /mnt/c/msys64/home/vasya/Downloads/fnvload/fnvload

# run
./run.sh "/mnt/d/SteamLibrary/steamapps/common/Fallout New Vegas enplczru"
```

Outputs: `report.txt`, `run.log`. Optional early stop:
`./run.sh <dir> 2`; timeout: `FNVEMU_TIMEOUT=1800 ./run.sh ...`.

### 5.2 `tools/emu` (fast local cycle)

`cycle.sh`, `rebuild.sh`, `dbg.sh` and `triage.py` are the local WSL cycle
used for rapid decompilation fixes. They are not part of the asset or renderer
test path.

### 5.3 Emulator vs hardware

- Azahar is the renderer/streaming smoke target.
- qemu-arm `fnvemu` is the decompilation/crash target.
- Neither proves PICA200 timing, SD timing or hardware hangs.
- Record emulator name, version, CPU/JIT settings, renderer backend, frame
  count and scene for every measurement.

---

## 6. Asset conversion commands

All commands run on the PC and write to a separate output tree. They never
modify the game install.

### 6.1 Inspect and prepare

```powershell
py -3 tools/assets/cell_probe.py --game "D:/FNV" --cell RanchHouseInterior03 --details
py -3 tools/assets/trim_esm.py --esm "D:/FNV/Data/FalloutNV.esm" `
    --cell RanchHouseInterior03 --out D:/fnv-quick/Data/FalloutNV.min.esm --minimal
```

### 6.2 Single cell / several cells

```powershell
py -3 tools/assets/convert_cell.py --game "D:/FNV" `
    --cell RanchHouseInterior03 --out D:/fnv-cell --max-texture 256

py -3 tools/assets/convert_cells.py ...
```

### 6.3 Exterior slice + interiors

```powershell
py -3 tools/assets/convert_area.py --game "D:/FNV" `
    --cell Goodsprings --out D:/fnv-area --game-data --stream

py -3 tools/assets/convert_area.py --game "D:/FNV" `
    --interior <CELL_EDID> --out D:/fnv-interior --game-data
```

### 6.4 Full per-cell world

```powershell
py -3 tools/assets/convert_world.py --game "D:/FNV" `
    --out D:/fnv-world --region x0,y0,x1,y1 --jobs 4
```

Options that matter for memory and determinism:

- `--bake-terrain` (default) / `--no-bake-terrain`;
- `--terrain-bake-size`, `--terrain-texture-size`, `--max-detail`;
- `--max-texture`, `--max-normal`, `--max-cell-triangles`;
- `--mesh-bin`, `--decimate`, `--lod-clip-near`;
- `--character-mode preserve|experimental-cluster` (preserve is the default;
  oversized source assets are an error, not silently clustered);
- `--character-triangles` (only used by the experimental cluster mode);
- `--no-mid-lod`, `--mid-drop-size` (the simplified `cell_<gx>_<gy>.mid`
  entries the streaming mid ring uses; see `docs/formats/F3M.md` §2.3);
- `--rebuild`, `--no-cache`.

The world output is described in `docs/REPOSITORY-MAP.md` §4 and
`tools/assets/README.md`.

### 6.5 Textures and models

```powershell
py -3 tools/assets/convert_textures.py ...
py -3 tools/assets/convert_model.py ...
```

### 6.6 Required checks after asset changes

```powershell
py -3.13 -B -m unittest discover -s tools/assets
git diff --check
```

For a format change, additionally:

- read the written file back with the reader in the same module;
- verify the runtime reader accepts it (F3M/G5M/W5M);
- record the format version and a hash of a fixture;
- keep the old version readable.

---

## 7. niflod commands

### 7.1 Model pipeline

```powershell
py -3.13 tools/niflod/converter.py profiles
py -3.13 tools/niflod/converter.py analyze model.nif --json
py -3.13 tools/niflod/converter.py simplify model.nif `
    --out out/model --ratio 0.5 --profile static_prop --export `
    --recipe out/model/recipe.json
py -3.13 tools/niflod/converter.py apply-recipe model.nif out/model/recipe.json --out out/applied
py -3.13 tools/niflod/converter.py verify-recipe model.nif out/model/recipe.json
py -3.13 tools/niflod/converter.py export-lods model.nif out/model/recipe.json --out out/lods
py -3.13 tools/niflod/converter.py validate model.nif --candidate out/final.nif --out out/validation
```

### 7.2 Texture pipeline

```powershell
py -3.13 tools/niflod/texture_tool.py analyze texture.dds --json
py -3.13 tools/niflod/texture_tool.py optimize texture.dds `
    --out out/tex --ratio 0.5 --semantic diffuse --recipe out/tex/texture_recipe.json
py -3.13 tools/niflod/texture_tool.py apply-recipe texture.dds out/tex/texture_recipe.json --out out/tex_applied
py -3.13 tools/niflod/texture_tool.py verify-recipe texture.dds out/tex/texture_recipe.json
```

### 7.3 Batch pipeline

```powershell
py -3.13 tools/niflod/asset_tool_entry.py scan extracted/ `
    --out build/asset_graph.json --cache build/graph_cache.json --jobs 4
py -3.13 tools/niflod/asset_tool_entry.py profile `
    --graph build/asset_graph.json --out build/profile_report.json
py -3.13 tools/niflod/asset_tool_entry.py generate-candidates extracted/ `
    --out build/candidates --limit 5
py -3.13 tools/niflod/asset_tool_entry.py optimize extracted/ `
    --recipes build/recipes --out build/optimized --dry-run
py -3.13 tools/niflod/asset_tool_entry.py optimize extracted/ `
    --recipes build/recipes --out build/optimized --backup
py -3.13 tools/niflod/asset_tool_entry.py validate build/optimized `
    --out build/validation --recipes build/recipes
py -3.13 tools/niflod/asset_tool_entry.py report build --out build/report
py -3.13 tools/niflod/asset_tool_entry.py pipeline extracted/ `
    --out build --jobs 4 --recipes build/recipes
```

### 7.4 Converter (VFS + recipe packs + overlay)

```powershell
py -3.13 -B -m unittest discover -s tools/converter/tests -v

py -3.13 tools/converter/ce_convert.py scan "D:/FNV/Data" `
    --mod "D:/mods/A" --out build/resolved_graph.json --vfs-out build/resolved.json
py -3.13 tools/converter/ce_convert.py plan "D:/FNV/Data" `
    --recipes recipes/ --profile safe --out build/plan.json
py -3.13 tools/converter/ce_convert.py build "D:/FNV/Data" `
    --recipes recipes/ --profile safe --out build
py -3.13 tools/converter/ce_convert.py validate build/build-<id>
py -3.13 tools/converter/ce_convert.py verify build/build-<id>
py -3.13 tools/converter/ce_convert.py report build/build-<id> --open
py -3.13 tools/converter/ce_convert.py rollback build/build-<id>
```

`--mo2 <profile>` reads `modlist.txt`; `--include-bsa` adds winning Data BSA
entries that no loose file provides. The converter never edits the game or mod
folders. Contract and limitations: `docs/CONVERTER.md`.

### 7.5 Agent API

```powershell
py -3.13 tools/niflod/converter.py api model.nif --session out/session
py -3.13 tools/niflod/texture_tool.py api texture.dds --session out/tex_session
```

One JSON request per line, one JSON response per line. The API must remain
deterministic and must not be bypassed by direct binary edits.

### 7.6 Recipe rules

- Source SHA-256 mismatch is a hard error.
- Normalized mesh hash mismatch is a hard error.
- Output hash mismatch is a warning requiring revalidation, not a silent pass.
- `apply-recipe` and `verify-recipe` must produce the same output hash when
  the tool version and inputs match.
- Failed validation must list failed checks. "No warnings" is only valid when
  the status is `passed` and there are no non-fatal warnings.

Previously known defect (fixed in Phase 2): the HTML viewer could render
`status: failed` together with the text `No warnings.` when a validation failed
without populating the warnings list. The validator must surface failed checks
as errors, or the viewer must label the state accurately.

**Phase 2 status: fixed.** `validator.py` now returns an `errors` list for
failed checks, `validate_exported` carries errors for import/reimport failures,
and the model viewer renders an Errors section. A failed report never presents
"No warnings." as its only diagnostic.

### 7.7 Authoring tool (`ce-author`)

```powershell
py -3.13 tools/author/ce_author.py init build/session extracted/
py -3.13 tools/author/ce_author.py analyze build/session --no-ai
py -3.13 tools/author/ce_author.py review build/session --open
py -3.13 tools/author/ce_author.py approve build/session <asset-id> --actor me
py -3.13 tools/author/ce_author.py export-recipes build/session `
    --out build/recipe-pack --name ce-lite-fnv --version 1
py -3.13 tools/author/ce_author.py verify build/recipe-pack
py -3.13 tools/author/ce_author.py fixtures .tmp/author-fixtures --suite
```

Canonical contract: `docs/AUTHOR.md`. The fixture suite is the gate before any
canary or base-game run. It generates synthetic NIF/DDS/PNG/BSA/MO2 fixtures
and requires no game files.

### 7.8 Studio application layer

```powershell
py -3.13 -B -m unittest discover -s tools/studio/tests
py -3.13 -m tools.studio capabilities
py -3.13 -m tools.studio init D:\celite\demo --source D:\mods\model.nif
py -3.13 -m tools.studio run D:\celite\demo --wait
py -3.13 -m tools.studio serve D:\celite\demo --port 8765
py -3.13 -m tools.studio init D:\celite\pack --source D:\Game\Data `
    --kind asset_pack --mod D:\mods\A --mod D:\mods\B
py -3.13 -m tools.studio run D:\celite\pack --ratios 0.5 --limit 8 --wait
py -3.13 -m tools.studio export-pack D:\celite\pack --run <run-id> --wait
py -3.13 -m tools.studio provider set D:\celite\demo `
    --model <model-id> --persist
```

The studio calls the same deterministic modules as the CLIs. Interactive UI
state lives in SQLite; portable output is in `exports/<id>/`. Advisory AI is
text-only, opt-in, budgeted and cannot approve. Contract, security model and
current limitations: `docs/STUDIO.md`. Studio tests use synthetic fixtures and
include real child-process, mock HTTP provider and two-mod-override cases.

---

## 8. CI

`.github/workflows/ci.yml` currently runs:

1. checkout;
2. Python 3.13;
3. `pip install -r tools/niflod/requirements.txt`;
4. `python -B -m unittest discover -s tools/assets -v`;
5. `python -B -m unittest discover -s tools/niflod/tests -v`;
6. `python -B -m unittest discover -s tools/niflod/texture/tests -v`;
7. `python -B -m unittest discover -s tools/converter/tests -v`;
8. `python -B -m unittest discover -s tools/author/tests -v`;
9. `git diff --check`;
10. separate line-ending check:
   `python tools/niflod/tools/normalize_eol.py --check tools/niflod tools/converter tools/author docs`.

CI does not build the 3DS binary and does not run an emulator. Phase 10 will
extend it without making 3DS builds mandatory when devkitPro is unavailable.

---

## 9. Debug switches (current contract)

All switches are opt-in files under `sdmc:/3ds/fnv/`. A missing file means
normal behavior. Do not remove or rename them during restructuring.

| Switch | Subsystem | Effect |
|---|---|---|
| `renderonly.txt` | `main.cpp` | Skip stages 0–3, run stage 4 |
| `gameonly.txt` | `main.cpp` | Skip stages 0–3, run stage 5 slice |
| `worldonly.txt` | `main.cpp` | Skip stages 0–3, run M5 world viewer |
| `play.txt` | `main.cpp` | Run stage 5 after stage 3 |
| `auto.txt` | `main.cpp` | No button prompts |
| `master.txt` | `main.cpp` | Master file name |
| `spawn.txt` | game/world | Spawn override `x y z yaw [pitch]` |
| `autoplay.txt` | game/world | Unattended input (`turn`, `look`, `combat`, `talk`, `still`) |
| `maxframes.txt` | world | Stop after N frames |
| `frametrace.txt` | world | Per-pass GPU sync/log (large timing distortion) |
| `nosky.txt` | world | Skip sky |
| `nolod.txt` | world | Skip LOD pass |
| `nocells.txt` | world | Skip resident cell pass |
| `nofog.txt` | world | Force fog off |
| `fog.txt` | world | Opt in fog |
| `worldgame.txt` | world | Enable player/collision mode in free-fly |
| `crosshair.txt` | world | Draw crosshair |
| `nocull.txt` | render | Disable per-mesh culling |
| `nostate.txt` | render | Disable redundant-state cache |
| `nodist.txt` | render | Keep small distant meshes |
| `drawtrace.txt` | render | Log every draw |
| `batchcolors.txt` | render | Flat color per batch |
| `notex.txt` | render | Debug texture mode |
| `noalpha.txt` | render | Disable alpha test/blend |
| `notrans.txt` | render | Skip transparent pass |
| `nomip.txt` / `mips.txt` | render | Mip policy debug |
| `nocollect.txt` | render | Keep unused textures resident |
| `texretain.txt` | render | Retention mode: keep unreferenced textures while the budget allows, evict by priority + LRU |
| `nosort.txt` | render | Disable material-key sorting (draw in cell order) |
| `sort.txt` | render | Enable material-key sorting for the opaque pass only (opt-in; measured neutral) |
| `nonobumpshader.txt` | render | Force the full vertex shader (disables the default no-bump variant) |
| `lodpx.txt` | render | Sub-pixel cull threshold in pixels (default 2; large value disables) |
| `lodfar.txt` | render | `<units>` — drop LOD blocks whose nearest point is beyond this distance (opt-in; −7.1k tris, +1.9 fps, changes 0.73% of pixels) |
| `freeze.txt` | diagnostics | Pin the camera to its spawn pose so two runs render the same view and a screenshot diff isolates the change under test |
| `nopipboy.txt` | diagnostics | Skip the bottom-screen Pip-Boy pass entirely |
| `texrefs.txt` | render | Log texture refcounts |
| `loadtrace.txt` | render | Log load phases |
| `nodetail.txt` | render | Disable terrain detail stage |
| `detailw.txt` | render | `<0..1>` — how much of the tiled ground detail map is blended over the baked cell texture (default 0.5; 0.25 is the old value) |
| `detailt.txt` | render | `<1..256>` — how many times the detail map tiles across one 4096-unit cell (default 16 = 1 unit/texel; 8 is the old value, 32 is sharper but reads as gravel) |
| `lodbias.txt` | world | `<units>` — how far to sink the LOD carpet below the streamed cells (default 48; 0 disables the sink and lets the carpet cover the ground again) |
| `nonormal.txt` | render | Disable bump path |
| `nocloudsky.txt` | render | Procedural sky only |
| `readdelay.txt` | diagnostics | `<ms> [<KiB>]` read delay. Bypasses `textures.pak` so the per-file cost is still simulated |
| `readchunk.txt` | diagnostics | Chunked read mode |
| `readtime.txt` | diagnostics | Log the open / size / read / close split for every read over 20 ms. This is what showed that 87% of the texture load time is `fopen`/`fclose`, not bytes |
| `physdebug.txt` | physics | Log every resolved shot: candidate distances, selected body, state/type/shape/mass, hit point, impulse and velocity before/after. Off by default; never enable for a performance run |

Before an A/B run, remove all debug files that are not part of the experiment.

---

## 10. Performance baseline (Azahar, not hardware)

The following numbers are recorded in `docs/PLAN-optimization.md`. They are
**Azahar** results at 100% CPU, JIT off, Vulkan, Goodsprings centre, `pan`
camera, 1800 frames. Do not present them as New 3DS hardware results.

| Configuration | Draws | Triangles | Culled | FPS windows |
|---|---:|---:|---:|---|
| 25k budget, no culling | 84.0 | 112.3k | 0% | 27–34 |
| 25k budget, culling | 52.5 | 86.8k | 37% | 30–49 |
| 25k, mesh-bin 2048 + alpha flag + culling | 75.1 | 69.6k | 48% | 40–54 |
| All objects, culling | 78.7 | 75.4k | 47% | 34–46 |
| All objects + decimate 0.4 (rejected) | 90.6 | 66.4k | 65% | 24–32 |
| Authored LOD, 5 resident + 25 LOD | 124.4 | 139.4k | 57% | 22–26 |

Notes from the same record:

- `worst` 48–59 ms; `linear free` 5.7 MiB; `vram free` ~104 KiB;
- decimation was rejected because visual quality fell and draw calls rose;
- the 5.8 FPS hardware log with `frametrace.txt` was a diagnostic artifact
  (`C3D_FrameSync` waits two VBlanks per trace), not a real baseline.

`docs/PLAN-stage5.md` records an earlier M5g run: 1800 frames, 5 resident + 9
LOD, ~26–35 FPS in Azahar, no holes/crashes.

The first reliable hardware baseline must be recorded in `platform/results/`
with build ID, scene, route, frame count and clock setting.

---

## 11. What was executed for this audit

| Check | Executed | Result |
|---|---|---|
| Git status/log | yes | Branch `main`, baseline `78318ca`; one local modification (`cc1_target.json`), one untracked junk file, one untracked zero-length recipe |
| `tools/assets` tests | yes | 110 OK |
| `tools/niflod/tests` | yes | 71 OK |
| `tools/niflod/texture/tests` | yes | 18 OK |
| `platform/3ds` library build | yes | Success; one pre-existing `crt.c` format warning |
| `platform/3ds` plattest | no | Not needed for the audit |
| `platform/test` host tests | no | No host C compiler on PATH |
| `platform/3dsviewer` | no | Not needed for the audit |
| Full `fnvload` link | no | External `obj/`, `inputs/`, `fnv_data.o`, EXE and `units.json` absent |
| Emulator | no | WSL2/qemu not run in this session |
| `git diff --check` | after docs | See final audit report |

No source code was modified during the audit.

---

## 12. Per-phase verification template

Every later phase report must include:

```text
Phase:
Changed files:
Reason per file:
Tests executed (exact commands):
Build commands:
Measurements (before/after, emulator/hardware, scene, frames):
Known limitations:
Rollback:
```

Minimum gate for any runtime change:

```powershell
python -B -m unittest discover -s tools/assets
py -3.13 -B -m unittest discover -s tools/niflod/tests
py -3.13 -B -m unittest discover -s tools/niflod/texture/tests
py -3.13 -B -m unittest discover -s tools/converter/tests
py -3.13 -B -m unittest discover -s tools/author/tests
py -3.13 -B -m unittest discover -s tools/locopt/tests
py -3.13 -B -m unittest discover -s tools/locopt/gui/tests
py -3.13 -B -m unittest discover -s tools/studio/tests
py -3 -B -m unittest discover -s tools/gameref
git diff --check
```

Plus, when the build workspace is available:

```powershell
make -C platform/3ds DEVKITPRO=C:/devkitPro DEVKITARM=C:/devkitPro/devkitARM
make -C platform/3dsviewer DEVKITPRO=C:/devkitPro DEVKITARM=C:/devkitPro/devkitARM
```

And for runtime behavior, an Azahar run plus a New 3DS run before claiming a
performance win.
