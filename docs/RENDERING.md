# Rendering contract: material key, state cache, shader manifest, LOD

Status: **implemented**, 2026-11-11. This document is the contract for the
renderer changes made for the PICA200 optimization pass. It describes what the
code does today, not what is planned.

Related: `docs/ARCHITECTURE.md` (invariants), `docs/OPTIMIZATION-REPORT.md`
(baseline, measurements, gates), `docs/BUILD-AND-TEST.md` (commands).

---

## 1. Shader manifest

The runtime has one vertex shader today: `platform/fnvload/meshview.v.pica`.
It is assembled by picasso into `build/meshview.shbin` and embedded with
bin2s.

| Property | Value |
|---|---|
| File | `platform/fnvload/meshview.v.pica` |
| Static instructions | 68 |
| Branches | 2 nested `ifc` blocks (quaternion case discrimination) |
| Inputs | `v0` position (float3 or int16x4), `v1` uv (float2), `v2` normal (float3 or s8x4), `v3` tangent (float3 or s8x4) |
| Outputs | `outpos` (position), `outtc0`/`outtc1` (texcoord0/1), `outclr` (color), `outview` (view), `outnq` (normalquat) |
| Float uniforms | `projection[4]`, `modelView[4]`, `tex1Scale`, `posScale`, `meshOrigin` |
| Constants | `myconst(0, 1, 2, 0.5)` |

Instruction mix: 24 `mov`, 20 `dp*`, 7 `mul`, 6 `add`, 3 `mad`, 3 `ifc`,
2 `rsq`, 1 `sge`, 1 `cmp`, 1 `end`.

Rules that must not change:

- every declared output is written completely (`xyzw` where the output is a
  vector); a partially written texture output can hang PICA200 on hardware;
- `outtc1` carries the same UV as `outtc0` scaled by `tex1Scale`, because the
  bump unit samples the normal map from texture unit 1;
- `posScale`/`meshOrigin` expand F3M v5 int16 positions; float paths pass
  `posScale = 1`, `meshOrigin = 0`;
- the shader normalises byte/short attributes itself: PICA200 does not
  normalise them, it passes the raw integer as a float.

### 1.1 Variant plan (not shipped)

The material key already carries a `shader_variant` field
(`F3M_VARIANT_PLAIN`, `BUMP`, `DETAIL`, `UNLIT`), so the sorter groups meshes
by program as soon as more than one program exists. The variants themselves
are **not** shipped in this pass, because each one changes lighting or output
semantics and must be measured on Azahar and New 3DS before it becomes the
default. The gates are:

| Variant | Change | Gate |
|---|---|---|
| `plain` | no tangent attribute, no cross products, branchless quaternion from the normal | A/B on Goodsprings centre: identical lighting within 1/255 on a fixed camera, then GPU time |
| `unlit` | no `outview`/`outnq`, lighting unit disabled for the draw | A/B on a window-glow batch: identical pixels, then GPU time |
| `detail` | current shader with `tex1Scale = 8` | already the current path |
| `ui` | position + UV + color only | A/B on the Pip-Boy and top-screen HUD |

A variant is accepted only when the pixel comparison passes **and** the
measured GPU time drops. Until then the single shader stays the default and
`shadervariants.txt` does not exist.

---

## 2. Material key and draw order

`platform/fnvload/render_sort.c` builds a complete key per mesh:

```text
pass group (textured, water)
shader variant
diffuse texture
unit-1 texture (normal map or detail map)
TEV stage 0 configuration
TEV stage 1 configuration
wrap/filter mode
alpha-test function and threshold
blend source and destination
cull mode
```

Ordering rules:

1. **Pass group first.** Textured batches before untextured, water before the
   rest of the blended geometry. The renderer depends on this for correct TEV
   behaviour and for the water background layer.
2. **Opaque meshes sort by material key.** This is what removes state changes.
3. **Transparent meshes sort back-to-front by view depth**, with the material
   key as a tie-break. Sorting blended geometry by material alone would change
   the blend result, so depth stays primary there.
4. **The sort is stable.** Equal keys keep their input order, so a cell draws
   deterministically.

`nosort.txt` restores the pre-sort submission order for A/B runs.

### 2.1 Reported counters

`F3mStats` carries both numbers every frame:

- `state_changes` — material-key transitions actually emitted;
- `state_changes_unsorted` — what the identity order would have cost.

Both count the first draw of a pass, so the delta is the sorting win and not a
constant offset. The unified report line prints the sorted value; the event log
carries both through `event=pass` when `drawtrace.txt` is present.

---

## 3. Redundant-state cache

`f3m_draw_cell_pass()` remembers the last emitted value of every piece of
state and skips the `C3D_*` call when it has not changed:

| State | Sentinel |
|---|---|
| TEV stage 0 / stage 1 | `-1` |
| cull mode | `-1` |
| blend factors | `-2` |
| alpha test | `-2` |
| bump mode | `-1` |
| `tex1Scale` | `-1.0` |
| position scale / origin | `-1.0` |
| TEV constant colour | `0xFFFFFFFF` |
| texture unit 0 / 1 | `NULL` |

`nostate.txt` disables the cache for A/B. The cache is per pass, so the first
draw of each pass always configures everything.

---

## 4. Resident texture budget

`platform/fnvload/tex_budget.c` owns the policy; `render_f3m.c` owns the GPU
objects.

| Property | Value |
|---|---|
| VRAM budget | 4 MiB (`F3M_TEX_VRAM_BUDGET`) |
| VRAM reserve | 768 KiB (`F3M_TEX_VRAM_RESERVE`) |
| Linear budget | 6 MiB (`F3M_TEX_LINEAR_BUDGET`) |
| Table size | 256 entries |
| Eviction order | lowest priority, then least recently used |
| Never evicted | referenced or pinned entries |

Accounting is always on. Eviction runs only in the retention mode
(`texretain.txt`), because the default policy frees an unreferenced texture at
the next collect and therefore stays inside the budget by construction.

`f3m_texture_cache_stats()` returns entries, referenced/pinned counts, bytes
used against the budget, evictions, over-budget frames and pinned skips. The
report line and `event=texture_budget` carry them.

---

## 5. Screen-space LOD

`platform/fnvload/lod_select.c` converts a world radius and a view distance
into a projected pixel size and maps it to a level with a dead band.

| Level | Enter threshold | Exit threshold (10% band) |
|---|---:|---:|
| LOD0 | > 100 px | < 90 px |
| LOD1 | 50–100 px | < 45 px |
| LOD2 | 20–50 px | < 18 px |
| LOD3 | 8–20 px | < 7.2 px |
| impostor | < 8 px | — |

Projection: `px = 2 * radius * (screen_height / 2) / (distance * tan(fov/2))`,
with the runtime's 55° vertical FOV and 240 px top screen.

Runtime use today:

- **Sub-pixel cull.** A mesh whose projected diameter is below `cull_px`
  (default 2 px) is not submitted. It cannot cover a pixel, so it costs vertex
  work and draw setup for nothing. `lodpx.txt` overrides the threshold.
- **Distance fallback.** The older rule (radius < 320 and depth > 8000) stays
  in place until the screen-space path is measured on hardware; it is more
  aggressive than the 2 px rule and removing it without a measurement would
  raise draw calls.
- **Cell containing the camera is never culled.** `f3m_cell_visible()` first
  tests the cell AABB against the eye, then the bounding sphere and view dot.
  The sphere alone is not enough: a camera near a cell edge can sit just
  outside the sphere, and a small turn then rejected the whole cell — the
  world disappeared while the player was standing in it.

The per-object LOD *levels* are not consumed yet: F3M stores one mesh per
object, so there is nothing to switch to. The policy module is the contract the
converter's `screen_thresholds_px` will feed once per-object LOD meshes exist.

---

## 6. Debug switches added in this pass

| Switch | Effect |
|---|---|
| `nosort.txt` | keep the pre-sort submission order (A/B for material sorting) |
| `texretain.txt` | keep unreferenced textures while the byte budget allows |
| `lodpx.txt` | `<px>` overrides the screen-space cull threshold |

All three are opt-in files under `sdmc:/3ds/fnv/`. A missing file means the
default behaviour described above.

---

## 7. 2026-11-14: draw-list lifetime in the interior pass

`world_draw_interior()` called `f3m_draw_cell_pass()` without
`f3m_draw_list_reset()`. Doc Mitchell's interior has 156 meshes, so the
2048-entry draw list and the 152-entry prepared-pass table filled within a
second; every later pass returned early and the room disappeared while its
geometry was still resident. The interior path now resets the list exactly
like `world_draw()`. `f3m_draw_cell()` and `f3m_draw_cell_auto()` received the
same fix.

Large LOD vegetation is no longer dropped at 32767 vertices: the real limit is
the 16-bit index space (65535), and `f3m_draw_cell_pass` already splits a batch
into `F3M_MAX_CHUNK_INDICES` draws. `skipbig.txt` restores the old rule for an
A/B. Cost of the restored maize/foliage is not yet measured on hardware.

## 8. 2026-11-14: alpha-blend classification and collision root

A v3+ mesh with `F3M_FLAG_ALPHA_BLEND` used to be classified as transparent
only when `material_alpha < 0.999`. Window glass (`ApartmentPre01gla`) and
light shafts (`FXSoftGlowBeamMulti`) are authored with material alpha 1.0 and
an alpha texture, so they fell into the opaque pass: the soft texture became a
solid white plane. Blend-flagged, non-alpha-test meshes now always use the
transparent pass; the per-material `blend_src`/`blend_dst` still selects
additive (`SRC_ALPHA`, `ONE`) for glows and standard alpha for glass.

Soft additive light-shafts (`softglow`/`lightray` texture paths) additionally
get a `glowscale.txt` multiplier, default **0.5**. Several indoor lamp refs
overlap additively and the authored white texture clips to solid white; the
scale restores a soft beam. Set `glowscale.txt` to `1` to restore the raw
authored intensity or `0.25` for a subtler shaft.

Separately, colliders are now generated in the same root-replaced space as the
meshes (`collision_shapes(strip_root=True)`). Root-included collision left
modular walls/windows rotated or shifted relative to their own geometry while
identity-root props looked fine.

---
