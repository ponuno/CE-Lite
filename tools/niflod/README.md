# niflod — NIF LOD tooling for Bethesda statics

`niflod` is the deterministic tool layer for simplifying Fallout 3 / New Vegas /
Oblivion static NIF models for New 3DS. **The AI agent is external**: this
package exposes analysis, attribute-aware simplification, rendering, metrics,
validation, export and recipes. It never picks a candidate on its own.

It reuses the repository's Gamebryo reader (`tools/assets/nif.py`) and writes
optimized meshes back into a copy of the original NIF by replacing only the
`NiTriShapeData` / `NiTriStripsData` blocks. Shaders, materials, node hierarchy,
collision, animation and LOD links are copied byte-for-byte unless an explicit
`atlas_uv` or `simplify_collision` recipe operation asks otherwise.

The portable recipe and validation contracts are defined in
`docs/formats/RECIPE.md` and `docs/formats/TEXTURE-RECIPE.md`; the pipeline
boundary is in `docs/ASSET-PIPELINE.md`.

The production cell/area/world converter consumes this optimizer through
`niflod/nif_adapter.py`.  `convert_cell.decimate_batches()` no longer uses a
separate geometry-only decimator, so a converted F3M and an asset-tool
candidate go through the same attribute-aware QEM.  The adapter reports the
backend and triangle before/after in `cell.json`.

## Requirements

- Python 3.13 with numpy and Pillow. On this machine the repo's default
  `python` is devkitPro's 3.12 without numpy, so use `py -3.13`.
- Optional: a legal local game install (`Data/` with BSAs) for textures in
  renders and for real NIFs.

```powershell
py -3.13 -m pip install -r tools/niflod/requirements.txt
```

## Quick start

```powershell
# inspect
py -3.13 tools/niflod/converter.py profiles
py -3.13 tools/niflod/converter.py analyze model.nif --json

# simplify one mesh and write a NIF + report + views
py -3.13 tools/niflod/converter.py simplify model.nif `
    --out out/model --ratio 0.5 --profile static_prop `
    --views front --views three_quarter --size 512 `
    --export --recipe out/model/recipe.json

# all LODs from a recipe (no AI)
py -3.13 tools/niflod/converter.py apply-recipe model.nif out/model/recipe.json --out out/optimized
py -3.13 tools/niflod/converter.py export-lods model.nif out/model/recipe.json --out out/lods
py -3.13 tools/niflod/converter.py verify-recipe model.nif out/model/recipe.json
```

The `converter.cmd` shim in this folder runs the same commands.

## Viewing results

Two portable HTML viewers are generated without Blender/OpenGL:

```powershell
# original NIF vs optimized NIF/model.npz
py -3.13 tools/niflod/converter.py view model.nif `
    --optimized out/final.nif --out out/view --open

# several LODs/candidates in one page with a model selector
py -3.13 tools/niflod/converter.py view model.nif `
    --optimized out/lods/model_lod1.nif `
    --variant LOD0=out/lods/model_lod0.nif `
    --variant LOD2=out/lods/model_lod2.nif `
    --variant LOD3=out/lods/model_lod3.nif `
    --out out/view --open

# or build a gallery from an agent session (current + every candidate + outputs)
py -3.13 tools/niflod/converter.py gallery --session out/session --out out/gallery --open

# original texture vs optimized texture
py -3.13 tools/niflod/texture_tool.py view texture.dds `
    --optimized out/tex/outputs/texture_512x512.dds --out out/tex_view --open
```

The NIF viewer has a **model selector** when `--variant` is used: each card shows
a thumbnail, triangle count, reduction and validation status; clicking a card
opens that model in the embedded comparison page. The `gallery` command
automatically collects `current.npz`, `candidates/*/model.npz` and files from
`outputs/` in a session.

The NIF viewer has view tabs (`front`, `back`, `left`, `right`, `top`,
`three_quarter`, three gameplay distances), modes (`shaded`, `wireframe`,
`normals`, `uv`, `material_ids`, `silhouette`), side-by-side, draggable slider,
difference and a metrics/validation panel. It writes `comparison.json`.

The texture viewer has side-by-side, slider, colour difference, alpha
difference, normal visualization, mip-level browser, text-region crops and a
metrics panel. It writes `texture_comparison.json`.

Both viewers are static `index.html` pages; images are relative, so the whole
output folder can be copied to another machine.

## Screen-space LOD, hidden geometry, HLOD

LOD policy uses projected object size, not only a triangle ratio:

```powershell
py -3.13 tools/niflod/converter.py lod-policy model.nif `
    --out out/lod_policy.json --viewport 240 --fov 60 --hysteresis 0.25
```

Policy rules: LOD0 above 200 px, LOD1 100–200, LOD2 40–100, LOD3 below
40 px (configurable). Every LOD carries `enter_px`, `exit_px`,
`min_distance`/`max_distance` and `screen_error_limit`; `exit_px` is larger
than `enter_px` for hysteresis. Recipes written by `simplify --recipe` and the
agent API include this policy automatically.

```powershell
# remove geometry never visible from sampled cameras, then simplify
py -3.13 tools/niflod/converter.py simplify model.nif `
    --out out/model --ratio 0.45 --remove-hidden --hidden-samples 64

# merge distant objects into material batches (one standalone NIF + OBJ)
py -3.13 tools/niflod/converter.py hlod house_a.nif house_b.nif crate.nif `
    --out out/hlod --ratio 0.25

# alpha foliage batches become crossed billboards in the same HLOD merge
py -3.13 tools/niflod/converter.py hlod tree_a.nif tree_b.nif `
    --out out/hlod --billboard-foliage

# crossed billboard impostor for a distant tree/prop
py -3.13 tools/niflod/converter.py impostor tree.nif --out out/impostor
```

- **Perceptual/material rules**: `material_rules.py` adjusts weights per
  material: metal keeps creases, glass keeps UV/alpha, skin/face is
  conservative, dirt/grunge is reduced more. `protect_region face`,
  `weapon_edge`, `silhouette`, `thin_parts` are supported.
- **Hidden geometry** (`visibility.py`) is conservative: alpha meshes are
  skipped, sampling uses 32–48 directions at low resolution, and boundary
  preservation is optional.
- **HLOD** (`hlod.py`) groups meshes by material, simplifies the merged batch,
  and writes a standalone static NIF via `nifwriter.py` plus OBJ/npz/report.
  With `--billboard-foliage`, alpha tree/leaf/plant batches are replaced by
  crossed billboards at their merged bounds.
- **Impostors** (`impostor.py`) generate crossed or single quads with the
  source material and full UV range.
- **Character LOD** (`converter.py character-lod --nif model.nif`) writes bone/
  partition/animation budgets and includes a read-only skin analysis. Skinned
  geometry is never decimated implicitly: `export_model` refuses a changed
  vertex/triangle count for `NiSkinInstance` assets.

Skinning inspection:

```powershell
py -3.13 tools/niflod/converter.py skinning npc.nif --out out/skin.json
py -3.13 tools/niflod/converter.py character-lod --out out/character_policy.json `
    --nif npc.nif --bones 60 --partitions 6
```

`skinning.py` parses `NiSkinInstance`, `NiSkinData` and `NiSkinPartition`,
checks weight sums, unweighted vertices, influence counts and bone-index ranges.
The output status is `validated` or `needs_review`; no block is modified.
Importer opt-in is explicit (`allow_skinned=True`) for analysis only.

Linked texture LOD:

```powershell
py -3.13 tools/niflod/texture_tool.py lod-plan texture.dds --out out/tex/texture_lod_plan.json
py -3.13 tools/niflod/texture_tool.py lod-export texture.dds --out out/tex/lods
```

The planner maps model LOD levels to texture resolutions and mip bias, keeps
sign/UI textures at a higher minimum resolution, and stores deterministic
`recipe_operations` per level.

## Asset Graph and batch pipeline

The batch entry point is `asset_tool_entry.py` (`asset-tool.cmd`):

```powershell
# 1. map models/textures/animations and hashes
py -3.13 tools/niflod/asset_tool_entry.py scan extracted/ --out build/asset_graph.json

# index game BSAs as well (no extraction needed; entries stay lazy)
py -3.13 tools/niflod/asset_tool_entry.py scan --game "D:/FNV/Data" `
    --include-bsa --out build/game_graph.json

# 2. profile cost: triangles, draw calls, texture VRAM, collision, animation
py -3.13 tools/niflod/asset_tool_entry.py profile --graph build/asset_graph.json `
    --out build/profile_report.json --profile static_prop

# 3. generate candidates for an external agent (no winner selection)
py -3.13 tools/niflod/asset_tool_entry.py generate-candidates extracted/ `
    --out build/candidates --limit 5

# 4. apply approved recipes by source hash (no AI)
py -3.13 tools/niflod/asset_tool_entry.py optimize extracted/ `
    --recipes build/recipes --out build/optimized --dry-run
py -3.13 tools/niflod/asset_tool_entry.py optimize extracted/ `
    --recipes build/recipes --out build/optimized --backup

# 5. validate outputs and build a report dashboard
py -3.13 tools/niflod/asset_tool_entry.py validate build/optimized --out build/validation
py -3.13 tools/niflod/asset_tool_entry.py report build --out build/report

# or run the whole chain once
py -3.13 tools/niflod/asset_tool_entry.py pipeline extracted/ --out build `
    --jobs 4 --recipes build/recipes --limit 5
```

`pipeline` writes `asset_graph.json`, `profile_report.json`,
`pipeline_report.json` and `report/index.html`, and records byte/triangle/VRAM/
draw-call savings by profiling the optimized outputs. With `--recipes` it also
writes `profile_optimized.json`, `asset_graph_optimized.json` and
`validation_report.json`. `--dry-run` stops before candidates/optimization.
`--skip-candidates` is useful when an external agent already has candidates.

Scan behaviour:

- loose files are hashed by default (`--no-hash` disables it);
- `--include-bsa` indexes NIF/DDS/TGA/KF entries from `game/Data/*.bsa`;
  BSA entries are hashed only with `--hash-bsa` (reading every entry is slow);
- `--jobs N` parses models in parallel and keeps a deterministic node/edge
  order; `--cache graph_cache.json` reuses metadata for unchanged files
  (mtime+size, no absolute paths inside the cache).

The graph stores original path, SHA-256, size, type, material IDs, texture
references, LOD links, animation/collision costs and reverse `used_by_models`
references. BSA nodes additionally carry `source: {type: "bsa", archive,
inner, compressed}`. The profile report shows hotspots (triangles, draw calls,
texture VRAM, collision) and a manual-review queue. Optimize queues hash
mismatches, import errors and stale recipes (`source_sha256` not present in the
scanned inputs) instead of touching them.

Single-asset analysis:

```powershell
py -3.13 tools/niflod/converter.py scan extracted/ --out out/graph.json
py -3.13 tools/niflod/converter.py profile-assets --graph out/graph.json `
    --out out/profile_report.json
py -3.13 tools/niflod/converter.py plan model.nif --out out/plan.json
py -3.13 tools/niflod/converter.py materials model.nif --out out/materials.json
py -3.13 tools/niflod/converter.py collision model.nif --out out/collision.json
```

`plan` is deterministic: it proposes operations and rationale, not a final
decision. `materials` reports batches/near-duplicates/alpha modes. `collision`
reports bhk cost and a near/mid/far collision-LOD policy; writing is opt-in via
the `simplify_collision` recipe operation.

## External agent API

Start a persistent JSON-lines session:

```powershell
py -3.13 tools/niflod/converter.py api model.nif --session out/session --profile static_prop
```

Send one request per line, read one response per line:

```json
{"operation":"analyze"}
{"operation":"classify"}
{"operation":"protect_region","region":"thin_parts"}
{"operation":"simplify","target_ratio":0.5,"silhouette_weight":12,"uv_weight":8,"from_source":true}
{"operation":"generate_lod","ratio":0.2}
{"operation":"render_views","modes":["shaded","normals","uv","wireframe","silhouette"],"views":["front","three_quarter"],"size":512}
{"operation":"validate"}
{"operation":"export_nif","output":"out/final.nif"}
{"operation":"save_recipe","classification":"static_prop","review":{"status":"approved","author":"user"}}
{"operation":"rollback"}
```

`simplify` returns a candidate id, settings, metrics, image paths and difference
images. The agent reads those and chooses the next parameters; the tool does not
score or select a winner. `candidates` generates a parameter sweep and returns
all candidates with metrics/images, explicitly without selecting one.

All paths in responses are server-local. The session keeps `session.json`,
`current.npz`, `history/`, `baseline/`, `candidates/`, `renders/`, `outputs/`
and `decision.json` (written by `set_decision`). Every mutating operation pushes
an undo snapshot; `rollback` restores it.

## What the simplifier does

`optimizer.py` implements attribute-aware quadric edge collapse:

- positions are welded into a topological mesh;
- UVs, colours and normal groups are kept per corner, so a UV seam is two
  wedges at one topological vertex;
- UV charts are built by connecting wedge ids inside each triangle (seam edges
  stay disjoint); normal charts are built the same way, so hard edges stay hard;
- quadrics include face planes plus boundary, crease, UV-seam and material
  boundary constraints (weights from the profile);
- material-boundary vertices are locked, hard/UV/silhouette/thin regions can be
  protected per request;
- each collapse is rejected if it flips a triangle, creates a sliver, leaves the
  source bounding box or moves farther than the local edge / global error budget;
- the result is split back into NIF vertices by `(topological vertex, UV chart,
  normal chart)`, and UV/colour values are averaged per chart so no new cracks
  appear;
- tangents are regenerated from UV derivatives and orthogonalized.

`metrics.py` reports triangle/vertex/material counts, vertex-buffer size,
bounding-box error, UV texel-density distortion, new UV seam count,
boundary-edge change (holes), silhouette XOR, visible-area difference,
normal-buffer angle error, draw-call estimate and the full per-mesh breakdown.

`uv_error` is a texture-mapping distortion, not a seam count: it compares UV
area per world-space area before and after.  Uniformly scaling every UV by 100
therefore produces a large error, while preserving seams alone does not prove
the mapping is intact.  New seams are reported separately as `new_uv_seams`.

`validate` never substitutes a missing metric with a favourable zero.  Missing
core metrics produce `status: not_checked`; missing render metrics are listed in
`not_checked` and cap acceptance at `acceptance_level: "geometry-only"`.
Silhouette/normal measurements are required for `acceptance_level: "full"`.

`renderer.py` is a small software rasterizer with fixed cameras (`front`,
`back`, `left`, `right`, `top`, `three_quarter`, `gameplay_close`,
`gameplay_medium`, `gameplay_distant`), DDS textures from loose files/BSAs when a
game folder is given, and modes `shaded`, `wireframe`, `normals`, `uv`,
`material_ids`, `silhouette`. `Difference` images mark silhouette XOR in red.

## Runtime LOD and in-game profiling

```powershell
# recipe lods[] -> portable JSON + C header with the hysteresis state machine
py -3.13 tools/niflod/converter.py runtime-lod out/model/recipe.json --out out/runtime `
    --name crate --sizes 300 190 205 240 260

# CSV or JSONL frame log -> summary and optional A/B comparison
py -3.13 tools/niflod/converter.py ingame-report baseline.csv candidate.csv `
    --out out/ingame_report.json --compare baseline.csv candidate.csv
```

The generated header contains `NIFLOD_<NAME>_LEVELS[]`, `NIFLOD_<NAME>_COUNT`
and `niflod_lod_select(levels, count, current, size_px)`. The reference Python
state machine in `runtime_lod.py` is tested against the same enter/exit rule.

In-game logs may use CSV or JSON-lines with these columns (aliases allowed):
`frame,time_ms,fps,frame_ms,draw_calls,cpu_ms,gpu_ms,vram_mb,stream_stalls,lod`.
The report includes FPS min/avg/p1, frame-time p95, draw calls, CPU/GPU, VRAM,
streaming stalls, LOD transitions/oscillations and an A/B verdict.

## Orchestrator

```powershell
py -3.13 tools/niflod/converter.py orchestrate extracted/ --out build/orchestrator `
    --profile static_prop --ratios 0.5 0.3 --max-assets 20 --time-limit 600
```

`orchestrator.py` runs Classifier -> Planner -> Candidates -> Metrics/Validator
critics -> recipe without an AI call. It writes
`orchestrator_report.json`, `decisions/<asset>.json` (full candidate history),
`recipes/`, `optimized/` and `manual_review.json`. Character assets are queued
for manual review unless `--allow-character`; failures, validation rejects and
timeouts go to the same queue. A second run reuses a recipe when both the source
SHA-256 and output hash match, so no candidates are generated again.

## Impostor atlas, particles and foliage

```powershell
# 8/16-view impostor atlas + UV mapping + coverage metrics
py -3.13 tools/niflod/converter.py impostor-atlas tree.nif --out out/impostor `
    --views 8 --size 128

# alpha-aware particle/foliage atlas
py -3.13 tools/niflod/converter.py particle-atlas smoke.dds spark.dds `
    --out out/particles --max-size 1024
```

`impostor_atlas.py` renders evenly spaced yaw views, packs them into one DXT5
atlas, writes `impostor_atlas.json` (direction, pixel rect, `uv_scale`,
`uv_offset`, silhouette/alpha coverage) and a preview. The runtime shader is
external; the tool produces the deterministic atlas and metrics.
`particles.py` also exposes `overdraw_estimate`, `spawn_rate_policy` and
`foliage_lod_policy` for mesh/cross-billboard/impostor transitions.

## Texture module (`texture-tool`)

The texture toolchain is deterministic and independent from mesh
simplification, but shares recipes/manifests:

```powershell
# inspect + semantic suggestion (diffuse/normal/specular/gloss/glow/...)
py -3.13 tools/niflod/texture_tool.py analyze texture.dds --json
py -3.13 tools/niflod/texture_tool.py classify textures/trees/oak_leaf.dds

# resolution variants 100/75/50/25/12.5 %
py -3.13 tools/niflod/texture_tool.py variants texture.dds --out out/tex --ratios 1 0.5 0.25

# resize + semantic mipmaps + DDS export + previews + recipe
py -3.13 tools/niflod/texture_tool.py optimize texture.dds --out out/tex `
    --ratio 0.5 --semantic diffuse --recipe out/tex/texture_recipe.json

# recipes are deterministic and hash-checked
py -3.13 tools/niflod/texture_tool.py apply-recipe texture.dds out/tex/texture_recipe.json --out out/optimized
py -3.13 tools/niflod/texture_tool.py verify-recipe texture.dds out/tex/texture_recipe.json
py -3.13 tools/niflod/texture_tool.py apply-folder --input extracted/ --recipes recipes/ --output optimized/

# NIF -> material -> texture dependencies + shared manifest
py -3.13 tools/niflod/texture_tool.py deps meshes/a.nif meshes/b.nif --game "D:/FNV" --metadata --duplicates
py -3.13 tools/niflod/texture_tool.py manifest meshes/a.nif --out out/asset_manifest.json

# pack compatible textures; writes DDS + atlas_mapping.json for atlas_uv
py -3.13 tools/niflod/texture_tool.py atlas textures/wood.dds textures/metal.dds `
    --out out/atlas --atlas-path textures/atlas/props.dds
```

Implemented semantics:

- **diffuse/foliage/glow** — premultiplied-alpha resize;
- **normal** — vectors are averaged and renormalized per level (BC5 zero-blue
  input is handled);
- **specular/gloss/alpha_mask** — channel-preserving resize;
- **sign_text** — optional OCR regions, sharper filter inside text rectangles,
  minimum-resolution warnings, per-region pixel/OCR comparison;
- **mipmaps** — semantic chain with alpha coverage, luminance and normal-length
  stats;
- **DDS** — BC1/BC2/BC3/BC5 encoders and uncompressed RGBA, full mip chain;
- **metrics** — pixel error, PSNR, SSIM, alpha coverage, normal angle,
  luminance, VRAM estimate, file savings;
- **atlas** — shelf packer returns `uv_scale`/`uv_offset` JSON; the model
  recipe applies it with `atlas_uv` and the exporter rewrites
  `BSShaderTextureSet` references;
- **duplicates/unused** — byte-hash duplicate groups and unused-file scan;
- **recipes** — `texture_recipe.json`, exact source-hash enforcement:
  `Source texture does not match recipe.\nManual review or AI re-analysis required.`

OCR (`pytesseract`) is optional. Without it, the external agent can pass text
rectangles through the JSON API; the tool still performs region pixel checks and
never invents letters.

Texture JSON API:

```powershell
py -3.13 tools/niflod/texture_tool.py api texture.dds --session out/tex_session
```

```json
{"operation":"analyze"}
{"operation":"set_semantic","semantic":"normal"}
{"operation":"set_text_regions","regions":[{"bbox":[120,84,240,132],"text":"GUNS","minimum_resolution":[512,256]}]}
{"operation":"resize","ratio":0.5,"generate_mipmaps":true}
{"operation":"variants","ratios":[0.75,0.5,0.25]}
{"operation":"metrics"}
{"operation":"render_previews"}
{"operation":"export","format":"dxt5"}
{"operation":"save_recipe"}
{"operation":"rollback"}
{"operation":"atlas","textures":["a.dds","b.dds"],"max_size":2048}
```

## Recipes

`profiles/` holds shared defaults (`static_prop`, `weapon`, `building`,
`clutter`, `foliage`, `interior`, `default`; `character` is explicitly
unsupported in v1). A recipe stores the exact operations, weights, LOD ratios,
hashes and validation result for one asset.

- Applying a recipe checks `source_sha256` and the normalized mesh hash.
- A mismatch stops with `Source asset does not match recipe.\nAI re-analysis or
  manual review is required.`
- `verify-recipe` re-applies the recipe and compares the output hash.
- `export-lods` writes LOD0 as a byte copy of the source and generates the rest
  from the recipe's simplify operation at each ratio.
- Tool/recipe version mismatches produce a revalidation warning, not silent
  acceptance. See `docs/NIFLOD-VERSIONS.md` for fields and migration.

### Atlas UV operation

`texture-tool atlas` already returns packer entries with `uv_scale`/`uv_offset`.
The model recipe can apply them explicitly:

```json
{"type": "atlas_uv",
 "atlas": "textures/atlas/props_atlas.dds",
 "clamp": "error",
 "mapping": [
   {"source": "textures/wood.dds",
    "uv_scale": [0.5, 0.5], "uv_offset": [0.0, 0.0]},
   {"source": "textures/metal.dds",
    "uv_scale": [0.5, 0.5], "uv_offset": [0.5, 0.0]}
 ]}
```

`atlas_uv` rewrites UVs of every mesh whose material uses a mapped diffuse
texture, changes the material reference to the atlas, and makes the exporter
patch the matching `BSShaderTextureSet` blocks in the NIF copy. `clamp` is
`error` (reject UVs outside `[0,1]`), `clamp` (clip) or `allow`; UV seam counts
are checked after the rewrite. `merge_materials` collapses materials with an
identical full state (it is a bookkeeping/HLOD step, not a texture edit).
`material_analysis.atlas_groups` lists compatible textures before building an
atlas.

### Collision LOD operation

Collision is independent from the render mesh and only changes when a recipe
says so:

```json
{"type": "simplify_collision",
 "settings": {"mode": "box", "max_triangles": 500}}
```

- `mode: "box"` converts the shape block to a real `bhkBoxShape`;
  `"convex"` writes `bhkConvexVerticesShape` (box hull);
  `"capsule"` writes `bhkCapsuleShape`; `"box_mesh"`/`"simplified_mesh"`
  keep `bhkPackedNiTriStripsShape` and rewrite its data (`ratio`, default
  `0.5`, `preserve_bbox`); `"keep"` is a no-op.
- `max_triangles` skips the operation when the source collision is already
  small enough.
- For real box/convex/capsule shapes the body translation is shifted by the
  source AABB centre, so collision stays where the mesh was.
- For packed meshes the surrounding `bhkPackedNiTriStripsShape`, rigid body
  transform, Havok scale, filter and material are preserved.
- A stale MOPP tree is bypassed by re-pointing the rigid body at the shape;
  the old MOPP block stays in the file unreferenced.
- The NIF header is rebuilt when a block type changes (a new type string is
  appended), so block offsets and the size table stay valid.
- The exporter re-parses the result and rejects degenerate collision; render
  geometry, shaders and the source file are untouched.

## Layout

```
tools/niflod/
  importer.py     NIF -> normalized Model
  model.py        Model/MeshData/Material + npz cache + hashes
  optimizer.py    attribute-aware QEM, vertex-cache reorder
  atlas_uv.py     atlas_uv/merge_materials recipe operations
  collision_write.py  packed collision LOD writer + MOPP bypass
  nifpatch.py     header rebuild for block retyping/size changes
  runtime_lod.py  JSON/C runtime LOD export + hysteresis state machine
  ingame_log.py   in-game CSV/JSONL profiling and A/B reports
  orchestrator.py classify -> plan -> candidates -> critics -> recipe
  skinning.py     read-only NiSkinInstance/NiSkinData/NiSkinPartition analysis
  impostor_atlas.py   multi-view impostor atlas + coverage
  particles.py    particle atlas, overdraw/spawn/foliage policy
  exporter.py     patch NiTriShapeData/NiTriStripsData in a NIF copy
  renderer.py     fixed-camera software renderer + difference
  metrics.py      counts and render/attribute errors
  validator.py    acceptance checks, NIF health, re-import validation
  recipes.py      profiles, recipes, apply/verify/export-lods
  asset_graph.py  loose/BSA graph, hashes, mtime+size cache
  profiling.py    cost hotspots and manual-review recommendations
  pipeline.py     scan -> profile -> candidates -> optimize -> validate -> report
  asset_tool.py   batch `asset-tool` commands
  agent_api.py    JSON-lines session for the external agent
  cli.py          `converter` commands
  texture/        DDS/PNG/TGA analyze, resize, mips, metrics, recipes, atlas
  texture/profiles/  semantic texture policies
  texture_tool.py `texture-tool` entry point
  profiles/       shared profiles
  tests/          synthetic NIF fixtures + unit tests
  variants/       agent scratch space (generated)
  recipes/        reusable recipes (generated)
  outputs/        generated NIFs/renders (generated)
```

## Scope and limitations (v1)

- Static `NiTriShape` / `NiTriStrips` only. Skinned meshes are rejected by the
  optimizer by default; `skinning`/`character-lod --nif` provide read-only
  analysis and unchanged skinned NIFs can be re-exported safely.
- Collision is copied byte-for-byte unless `simplify_collision` is present;
  only packed triangle-strip collision data is rewritten.
- Hidden-geometry removal is camera-sampling based, not PVS/occlusion; it is
  conservative and skips alpha-test/blend meshes.
- HLOD exports a standalone static NIF/OBJ; it does not create BSA/LOD links or
  rewrite the world's references.
- Impostors: crossed/single billboards plus a multi-view octahedral-style atlas
  with UV mapping; the runtime shader itself is not generated by this tool.
- Character LOD is policy-only; NiSkinInstance/NiSkinPartition decimation and
  weight remapping are not implemented. Destructive edits are refused instead
  of silently breaking skinning.
- Asset Graph scans loose files by default; `--include-bsa` indexes archives,
  but BSA entries are hashed only with `--hash-bsa` and are not extracted or
  rewritten in place.
- Collision output is analysis/policy by default. `simplify_collision` can
  write `bhkBoxShape`/`bhkConvexVerticesShape`/`bhkCapsuleShape` or rebuild
  `hkPackedNiTriStripsData`; MOPP is bypassed, not rebuilt.
- Batch `generate-candidates` is intentionally limited; run it on hotspots, not
  blindly on a whole game.
- Textures are optional for rendering. Without a game folder, renders use flat
  material colours; metrics still work.
- In-game verification is a manual step. Recipes carry
  `require_game_test: true`.
- NIF limits are respected: 65,535 vertices/triangles per geometry data block.
- The NIF reader supports the Fallout 3 / New Vegas stream
  (`20.2.0.7`, BSVER 34). Oblivion's `20.0.0.5` stream needs a separate reader or
  converter; the tool reports the unsupported version instead of guessing.
- Texture format conversion is opt-in. Default is the source format; use
  `--format dxt5`/`bc5` when the target supports it.
- OCR is optional (`pytesseract`). Text regions supplied by the external agent
  are still measured and protected.

## Data safety and CI

- `tools/niflod/variants/` and `tools/niflod/outputs/` hold generated artifacts
  and stay out of git. Never edit them as source; rebuild from a recipe.
- Line endings are fixed by `.gitattributes` (LF for text, binary for
  `*.nif`/`*.dds`/`*.png`/`*.bsa`/...). Use the safe normalizer below instead of
  rewriting files with `open(path, "wb").write(open(path, "rb").read())`, which
  truncates the file first:

```powershell
py -3.13 tools/niflod/tools/normalize_eol.py --check tools/niflod docs
py -3.13 tools/niflod/tools/normalize_eol.py tools/niflod docs --dry-run
py -3.13 tools/niflod/tools/normalize_eol.py tools/niflod docs --backup
```

- Use `py -3.13` locally. The repository's default `python` may be devkitPro's
  build without numpy/Pillow.
- GitHub Actions (`.github/workflows/ci.yml`) runs all three suites on Python
  3.13 and checks whitespace/line endings on every push and pull request.

## Tests

```powershell
py -3.13 -B -m unittest discover -s tools/niflod/tests
py -3.13 -B -m unittest discover -s tools/niflod/texture/tests
python -B -m unittest discover -s tools/assets   # existing asset tests
```

The fixture builder in `tests/helpers.py` writes a minimal valid Gamebryo
20.2.0.7 NIF, so no game files are needed.
