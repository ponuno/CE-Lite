# Optimization report: PICA200 pass 1

Status: **implemented, measured on Azahar, hardware A/B pending**.
Date: 2026-11-11. Baseline commit: `34b8ddd`.

This report covers the first implementation pass of the PICA200 optimization
contract. It records what changed, what was measured, what the measurements
say, and how to roll each change back.

Read `docs/RENDERING.md` for the renderer contract and `docs/ARCHITECTURE.md`
for the invariants this pass had to respect.

---

## 1. Environment

| Capability | Available | Used for |
|---|---|---|
| Python 3.13 + numpy + Pillow | yes | asset, converter, niflod, author suites |
| devkitARM 15.2.0 + libctru + picasso | yes | full `fnvload.3dsx` build, shader assembly |
| MSYS2 UCRT64 gcc | yes | host runtime suites |
| Azahar 2126.2 (MXE) | yes | the measurements in this report |
| New 3DS hardware | **no** | — |

Azahar configuration for the §2–§5 measurements: `is_new_3ds=true`,
`use_cpu_jit=false`, `cpu_clock_percentage=100`, `use_hw_shader=false`,
`resolution_factor=1`, and the **software renderer**: the surviving log of that
slow configuration (`azahar_log.txt.old11`, rotated 2026-11-10 18:49) says
`Renderer_GraphicsAPI: Software`. The config backup taken before the 13.11
restore used OpenGL with the same JIT/shader/resolution settings
(`graphics_api=1`, `qt-config.ini.before-perf-restore`, 13.11 00:43). An earlier
revision of this section said Vulkan — that was wrong, and it matters: Vulkan +
hardware shader + JIT is the *current* configuration (13.11 01:55 log), and the
same frame measures 14.20 ms there.

**That configuration is the slowest one Azahar offers, and it is not the one
the tree runs today.** The emulator config was changed on 2026-11-13 00:43 to
`use_cpu_jit=true`, `use_hw_shader=true`, `resolution_factor=6`. The same
scene, same build, same 160,481 triangles:

| Config | `frame_ms` | `gpu_ms` |
|---|---:|---:|
| §1 config (JIT off, software renderer, 1x) | 53.27 | 47.16 |
| current (JIT on, hardware shader, 6x) | **14.20** | 0.25 |

So the two configurations are not comparable, and the consequences are not
cosmetic:

- **§3.2's 0.294 µs per triangle is the software rasteriser's cost, not the
  PICA200's.** It is a property of the emulator, and §7.1's whole budget table
  (60 fps ≤ 23,000 triangles, 30 fps ≤ 79,600) is built on it. Treat that table
  as unvalidated until it is re-measured with hardware shaders.
- **§6.13's "the GPU is 88% of the frame" is an artifact of the software
  renderer.** Under the current config the same frame is 14.20 ms and `gpu_ms`
  reads 0.25, which is a timer floor, not a GPU cost: the GPU share is
  *unknown*, not zero, and "pure CPU-bound" is not established either.
- **The CPU-side numbers survive.** `cpu_prepare_ms`, `cpu_submit_ms`,
  `physics_ms` and the occlusion cost are emulated-ARM11 time; they are
  inflated by the interpreter under the §1 config and are closer to hardware
  with the JIT on. Relative comparisons inside one run are valid either way.
- **§6.15 and §6.16 were measured with the current config** (JIT on, hardware
  shader), so they are internally consistent but not comparable to §2–§5.

**Every number in §2–§5 is an Azahar number, not a New 3DS number.** Azahar
emulates the PICA200 command stream and the 804 MHz CPU mode, but its timing
is host-bound: absolute FPS is not transferable to hardware. What *is*
transferable is the relative comparison between two builds measured the same
way, and the ratio between GPU and CPU time inside one frame — and that ratio
is only meaningful when the emulator is not itself the bottleneck, which the
§1 config guarantees it is.

---

## 2. Measured baseline

Route: Goodsprings centre, `spawn.txt` = `-71680 2048 0 0`, `autoplay.txt` =
`pan`, `worldonly.txt`, 1800 frames, 6 windows of 300 frames.

| Metric | Value |
|---|---:|
| Average FPS | 21.40 |
| Average frame | 46.98 ms |
| 1% low | 16.35 FPS |
| Worst frame | ≥250.00 ms (cell load; clamped, see below) |
| GPU drawing time | 41.66 ms |
| GPU processing time | 2.91 ms |
| CPU draw preparation | 2.60 ms |
| CPU update | 0.03 ms |
| UI draw | 10.54 ms |
| Draw calls | 127.8 |
| Triangles | 141,699 |
| Meshes submitted | 295.7 |
| Meshes culled | 168.6 |
| Texture binds | 85.73 |
| Material state changes | 284.73 |
| TEV updates | 48.18 |
| Linear free | 4,702,720 |
| VRAM free | 977,408 |
| Command buffer | 12% |

This matches the "authored LOD, 5 resident + 25 LOD" row of the older Azahar
table in `docs/PLAN-optimization.md` (124.4 draws, 139.4k triangles, 22–26
FPS), which is the expected result: the same route and the same content.

**These are the §1 software-renderer numbers.** Under the current configuration
the same scene reports `frame_ms` 14.20 with `gpu_ms` 0.25 (§6.15); do not mix
the two. The CPU columns (`cpu_prepare_ms`, `cpu_update_ms`, `ui_draw_ms`) are
emulated ARM11 time and stay comparable only within one configuration.

---

## 3. The measured bottleneck

**GPU drawing time is 41.66 ms of a 46.98 ms frame — 88.7%.** CPU draw
preparation is 2.60 ms (5.5%). The renderer is GPU-bound, not draw-call-bound.

**Caveat (2026-11-13):** these windows were measured under the §1 software
renderer, so "GPU-bound" and the table below describe *that* configuration.
Under the current one (Vulkan + hardware shader + JIT) the same frame is
14.20 ms with `gpu_ms` 0.25, and the GPU share is unknown — 0.25 is a timer
floor. The relative CPU figures stay valid; re-measure the GPU rows before using
them. The table is kept because the levers it rules out are still plausible
low-value ones, not because the percentages transfer.

| Lever | Can it help here? | Why |
|---|---|---|
| Fewer draw calls / state changes | likely no | CPU draw is 5.5% of the *software* frame; re-measure before quoting a cap |
| Cheaper vertex shader | no | measured under software shaders: removing 70% of its instructions changed the frame by <0.1% (§3.1); not verified on hardware |
| Fewer triangles | yes | geometry is submitted per primitive; the 0.294 µs constant itself is invalid (§3.2) |
| Fewer pixels / cheaper fragment work | unlikely | the per-triangle constant held across the pan *in the software path*; unknown on hardware |

This is why the material sort measured neutral (§4.1) and why the next pass
should target geometry and shader cost, not submission order.

### 3.1 The vertex shader is not the cost — measured, not assumed

The bump unit is never enabled on the canonical route: `bump tris` is 0 in all
six windows, so every triangle takes the no-bump path. The vertex shader
(`meshview.v.pica`, ~70 instructions) spends roughly 50 of them transforming
the normal and tangent and building the normal quaternion that only the bump
unit reads. That looked like the obvious win, so it was built and measured.

`meshview_nobump.v.pica` keeps the position, view, UV and colour outputs
identical and writes a constant normal quaternion. Both programs resolve the
same uniform locations (0/4/8/9/10), so the switch needs no uniform re-upload.

| Window | Full shader frame_ms | No-bump frame_ms | Full gpu_ms | No-bump gpu_ms |
|---|---:|---:|---:|---:|
| 1 | 54.23 | 54.10 | 37.16 | 37.09 |
| 2 | 43.82 | 43.82 | 40.83 | 40.82 |
| 3 | 48.31 | 48.35 | 45.13 | 45.14 |
| 4 | 44.36 | 44.34 | 41.34 | 41.31 |
| 5 | 47.90 | 47.96 | 44.78 | 44.81 |
| 6 | 44.08 | 44.13 | 41.06 | 41.08 |

**No difference in the window averages — under 0.25% in every window, and a
third run reproduced it.** Removing
70% of the vertex shader's instructions does not move the logged frame time,
which says Azahar's *software* path does not model vertex-shader instruction
cost; this was not re-tested with hardware shaders.

The variant still ships **on by default**, for two reasons. It is provably
output-identical: the only consumer of the normal quaternion is the bump unit,
and the bump unit is always bound to the full shader, so the constant `outnq`
is never read. And real PICA200 hardware does pay for those instructions, so
the change can only remove work. `nonobumpshader.txt` forces the full shader
back for an A/B.

One caveat on reading the numbers live: the first window is world load
(`cpu_update_ms=19.48`, `worst_ms=250`, 54 ms average), so a run killed early
shows ~60 ms regardless of build. Compare steady-state windows, not the first
one.

### 3.2 The cost model: 0.294 µs per triangle in the software path

Dividing each window's GPU time by its triangle count gives a constant to
three digits, in every configuration measured:

| Window | Triangles | gpu_ms | µs per triangle |
|---|---:|---:|---:|
| 1 | 126,318 | 37.16 | 0.2942 |
| 2 | 138,623 | 40.83 | 0.2945 |
| 3 | 153,355 | 45.13 | 0.2943 |
| 4 | 140,410 | 41.34 | 0.2944 |
| 5 | 152,205 | 44.78 | 0.2942 |
| 6 | 139,442 | 41.06 | 0.2945 |

The same constant holds for the no-bump run (0.2938–0.2945), for the sorted
runs, and for `nolod` (110,009 tris → 32.58 ms → 0.2962). The frame is
therefore **exactly linear in primitives submitted**, at 0.294 µs each.

**Caveat added 2026-11-13: this constant is the software rasteriser's, not the
PICA200's.** It was measured with `use_hw_shader=false` and, for these windows,
the Azahar software renderer (§1: `Renderer_GraphicsAPI: Software`). The linearity is
a real property of the emulator's software path and the relative comparisons
built on it still hold, but the absolute 0.294 µs cannot be used to predict
hardware frame time, and §7.1's budget table inherits that error. Re-measure
with hardware shaders before quoting it.

That is the whole optimisation surface. It also explains why §3.1 could not
move the frame: the cost is per primitive, not per vertex-shader instruction,
so making the shader cheaper changes nothing while the primitive count stands.

Two consequences worth stating plainly:

- **Draw calls, state changes, texture binds and shader cost are all off the
  critical path.** Only the primitive count is.
- **The only lever is submitting fewer triangles for the same picture** —
  tighter LOD selection, tighter sub-pixel culling, and merging. The `nolod`
  probe already demonstrates the headroom: −22.4% triangles bought +34% fps.

---

## 4. Changes and measurements

### 4.1 Material-key sorting — measured neutral, shipped opt-in

**Files:** `render_sort.c`, `render_sort.h`, `tests/test_render_sort.c`;
wired into `f3m_draw_cell_pass()`.

Three configurations, same route, same build family:

| Configuration | avg FPS | avg ms | 1% low | GPU ms | CPU draw ms | texbind | state_changes |
|---|---:|---:|---:|---:|---:|---:|---:|
| pre-sort order (`nosort.txt`) | 21.40 | 46.98 | 16.35 | 41.66 | 2.60 | 85.73 | 284.73 |
| sort all passes | 21.35 | 47.12 | 16.28 | 41.66 | 2.71 | **88.97** | **293.27** |
| sort opaque only | 21.27 | 47.28 | 16.17 | 41.72 | 2.69 | 85.70 | 283.53 |

Against the pre-sort order:

- **sort all passes: texture binds +3.8%, state changes +3.0%, FPS −0.2%.**
  A regression. Depth-ordering the transparent pass destroys the material
  grouping the converter already provides, and the opaque pass does not save
  enough to cover it.
- **sort opaque only: texture binds −0.03%, state changes −0.4%, FPS −0.6%.**
  Neutral. The −0.6% FPS is inside the run-to-run spread; the sort's own CPU
  cost is visible in `cpu_draw_ms` (2.69 vs 2.60).

**Decision: sorting is opt-in (`sort.txt`) and opaque-only.** The converter
already emits meshes grouped by material, so the cell's own order is close to
optimal and there is nothing for a key sort to recover. The code stays because
it is correct, tested, and may help in a denser scene; it does not ship on.

`nosort.txt` still forces the pre-sort order and remains a documented switch.

**Rollback:** remove `sort.txt` (the default).

### 4.2 Unified performance report

**Files:** `perf_report.c`, `perf_report.h`, `tests/test_perf.c`; wired into
`world_run.c` and `game.c`.

One record aggregates CPU update/draw, GPU drawing/processing, draw calls,
triangles, visible/culled meshes, material-state changes (emitted and
unsorted), TEV updates, texture binds, texture cache bytes, vertex/index
bytes, linear heap, VRAM, streaming stalls, physics step time, UI update/draw
time, command-buffer usage, LOD transitions and the memory trend.

- Window aggregation over a 256-frame ring gives the average, the worst frame
  and the **1% low**.
- A negative measurement means "not available" and is skipped, never averaged
  as zero.
- The line carries build ID, baseline ID, profile, region/camera route,
  console model, CPU mode and frame count.
- `perf_report_format_summary()` prints the run totals and the linear/VRAM
  delta, which is the 30-minute soak gate.

**Rollback:** delete the two `perf_report_*` call sites; the legacy log lines
are independent.

### 4.3 Resident texture budget and LRU

**Files:** `tex_budget.c`, `tex_budget.h`, `tests/test_tex_budget.c`; wired
into the F3M texture cache.

- Byte accounting per entry, split into VRAM and linear pools.
- LRU ordering with priority classes and pinning.
- Eviction returns only unreferenced, unpinned entries.
- `f3m_texture_cache_stats()` exposes entries, referenced/pinned, bytes used
  against the budget, evictions, over-budget frames and pinned skips.
- Retention mode (`texretain.txt`) keeps unreferenced textures while the
  budget allows.

**Default behaviour is unchanged:** accounting is always on, eviction only runs
in retention mode. The measured runs show `tex_vram` steady at ~4.0–4.2 MiB
against the 4 MiB budget and `vram_free` steady at ~0.8–1.0 MiB, with no
over-budget frames.

**Rollback:** `texretain.txt` absent = old behaviour.

### 4.4 Screen-space LOD policy

**Files:** `lod_select.c`, `lod_select.h`, `tests/test_lod_select.c`; wired
into `mesh_visible()`.

- Projected pixel size from world radius, view distance, vertical FOV and
  screen height.
- Five levels with a 10% dead band.
- Sub-pixel cull below `cull_px` (default 2 px); `lodpx.txt` overrides.

**Default behaviour:** the 2 px cull only removes geometry that cannot cover a
pixel. The old `radius < 320 && depth > 8000` rule stays, because it is more
aggressive and removing it unmeasured would raise draw calls.

**Rollback:** `lodpx.txt` with a large value disables the cull.

### 4.5 Physics budgets and timing

**Files:** `physics.c`, `physics.h`, `tests/test_physics.c`; wired into
`game.c`.

- `physics_config_for_budget()` provides `safe`, `balanced` and `performance`
  budgets with the same names as the runtime optimization profiles.
- `PhysicsMetrics` gains `broadphase_us`, `projectiles`, `peak_awake` and
  `peak_pairs`.
- An optional microsecond clock lets the world time its own broadphase without
  depending on libctru.

**Finding:** the stage-5 slice never instantiates a projectile pool. The
projectile module exists and is tested, but no game path creates one, so the
projectile budget is unenforced in practice. Recorded as an open item.

**Rollback:** the new fields are additive; `physics_config_default()` is
unchanged.

### 4.6 The Pip-Boy raster is free — measured, not assumed

The bottom screen is rasterised in software into the BGR8 framebuffer at
**8.2 ms a frame** (`pipboy: draw 8336 us raster 8210 us`, 361 rects, 206
glyphs). That is a quarter of a 33 ms frame budget, so it looked like the
obvious next target.

It is not on the critical path. `nopipboy.txt` removes the pass entirely and
the frame time does not move:

| | `ui_draw_ms` | `frame_ms` | `gpu_ms` | fps |
|---|---:|---:|---:|---:|
| Pip-Boy drawn | 8.76 | 35.06 | 32.32 | 28.5 |
| `nopipboy.txt` | 0.38 | 35.03 | 32.31 | 28.5 |

`C3D_FrameEnd(0)` submits the 3D frame and the GPU starts working; the CPU
rasterises the bottom screen while it runs. The 8.4 ms is fully overlapped by
the 32 ms GPU frame. **Under that run the frame is GPU-bound, not CPU-bound** —
the CPU total is 11.0 ms against 32.3 ms of GPU.

**Caveat (2026-11-13):** the overlap was measured under the §1 software renderer
with a 32 ms GPU frame. Under the current configuration `gpu_ms` is 0.25, so
there is no 32 ms to hide the 8.4 ms raster behind — the Pip-Boy cost may be
exposed now. The refresh gate (§4.7) and the redraw count still hold; re-measure
`ui_draw_ms` against `frame_ms` with hardware shaders before quoting "free".

This matters for planning: CPU work only buys frames once GPU time drops below
CPU time. Until then the only lever is the primitive count (§3.2).

### 4.7 The Pip-Boy refresh gate

Even though it does not buy frames today, the raster is still 8.2 ms of CPU
that the NPC, effect and animated-texture work will eventually need. The
bottom screen now redraws only when its content changes.

**Files:** `pipboy.c` (`pipboy_draw_key()`, gate in `pipboy_draw()`).

The key is FNV-1a over every field the renderer reads: the status scalars
(level, HP, AP, XP, radiation, ammo, condition, caps), the SPECIAL block, the
effect and location/weapon/ammo strings, mode, tab, the scanline and debug
settings, and the notification count. The in-game minute
(`game_hours * 60`) is part of the key, which makes it the refresh floor: one
game minute is one real second at the 60x timescale, so anything the key misses
is still corrected within a second.

Flicker and active notifications bypass the gate — both animate per frame.

**Measured:** `ui_draw_ms` 9.08 → 0.67 in steady state, `pipboy: draw 0 us
raster 0 us` on skipped frames. Frame time unchanged at 35.06 ms, as §4.6
predicts. The clock still advances on screen (08:19 → 08:25 over 12 s).

**Rollback:** `nopipboy.txt` still skips the pass outright; there is no switch
to force a redraw every frame, because the gate is a strict improvement.

### 4.8 LOD distance cut — measured, shipped opt-in

`lodfar.txt` drops LOD blocks whose nearest bounding-box point is beyond the
given distance. The nearest point is used rather than the centre so a block
that reaches towards the camera is not dropped early.

**Measured at the spawn pose** (`freeze.txt`, so both runs see the same view):

| `lodfar.txt` | Triangles | `gpu_ms` | fps |
|---|---:|---:|---:|
| absent | 109,003 | 32.32 | 28.5 |
| 25000 | 101,904 | 30.25 | 30.4 |

−7,099 triangles for +1.9 fps, at 0.292 µs per triangle — the §3.2 model again.

**Why it is not the default:** a pixel diff against the uncut run changes
0.73% of the frame. The cut is only invisible where fog has already flattened
the terrain to a single colour, and fog is off by default (`fog.txt` opts in)
because New Vegas uses a light aerial haze rather than a fog wall. Without fog
the far LOD blocks are fully shaded terrain, so dropping them can expose sky at
the horizon. That is a look decision, not a measurement, so the switch stays
opt-in until fog is on by default.

**Rollback:** delete `lodfar.txt`.

### 4.9 Ground sharpness — the detail map was doing a quarter of its job

The complaint was that textures near the player look mushy next to textures
that look fine. Two separate causes, both measured at the spawn pose with
`freeze.txt`.

**Cause 1: the terrain detail map was 128×128.** The baked cell texture is
512×512 over a 4096-unit cell, so 8 units per texel — that is the mush. The
detail map is the only high-frequency layer, and it is tiled 8× per cell
(`tex1Scale = 8.0f`), so at 128×128 it lands at 4 units/texel and at 256×256
at 2 units/texel. It was also blended at only 25% (`C3D_TexEnvColor(env1,
0x40FFFFFF)`), so three quarters of every ground pixel was the blurry bake.

`--max-detail` now defaults to 256 and the blend weight to 0.5. Measured on
the foreground dirt patch (mean luminance / stddev / mean horizontal
neighbour difference, higher is sharper):

| detail map | weight | mean | stddev | hf energy |
|---|---:|---:|---:|---:|
| 128 | 0.25 | 63.70 | 29.78 | 6.64 |
| 512 | 0.25 | 63.68 | 30.07 | 8.16 |
| 512 | 0.50 | 71.10 | 30.33 | 11.81 |
| **256** | **0.50** | **71.12** | **29.18** | **8.70** |

512 at 0.5 has the most high-frequency energy but reads as television static:
at 1 unit/texel with mips disabled (§4.6 note) it aliases at the distance the
player actually stands. 256 at 0.5 is the coarser, natural-looking grain and
is what shipped. The ground brightens by 12% because the detail map's mean is
87 against the bake's 64 — a colour shift, not a bug, and closer to the tan
Goodsprings ground than the flat brown it replaced.

**Cause 2: one 8× outlier.** Across the exterior world 174 textures sit at 2×
downscale and 104 at 1×, which is consistent. `nv_rockformations_01_d.dds` was
the single exterior texture at 8× (2048 → 256) and it is the rock formation
the player stands next to, so it read as a smooth blob beside sharp props.
Raised to 512 (4×). The remaining 215 textures at ≥4× are all interiors, which
use the separate `--interior-max-texture 128` budget.

**Cost:** none measurable. `gpu_ms` stayed at 29.42 and `frame_ms` at 47.55
across every variant. The larger maps do not fit the VRAM budget, so they land
in linear memory: `tex_linear` 573,152 → 764,288 B, `linear_free` 6,529,280 →
6,338,176 B, `vram_free` 766,464 → 793,472 B. A pixel diff of the shipped
build against the previous one changes 22.4% of the frame by more than 6
levels, all of it ground and rock.

**Rollback:** `detailw.txt` with `0.25` restores the old blend weight without a
rebuild; the old maps are in `tools/` history.

### 4.10 The real cause of the soap: the LOD carpet was covering the ground

§4.9 was necessary but not sufficient. The user's follow-up screenshot showed
the ground still mushy, and the detail weight had become a no-op: `detailw.txt`
at `0.5` and at `1.0` produced **pixel-identical frames**. That is the tell —
the terrain mesh was being drawn (confirmed with `drawtrace.txt`) but its
pixels were not reaching the screen.

**Cause: the LOD carpet sits above the real terrain.** The world draws resident
cells first, then the 16384-unit LOD blocks, on the assumption that the carpet
is below the cells and fails the depth test. It is not reliably below. Measured
against the streamed LAND meshes over the whole WastelandNV region (2712
samples, `lod_z - terrain_z`):

| percentile | p50 | p90 | p99 | p99.9 | max |
|---|---:|---:|---:|---:|---:|
| LOD − terrain (units) | −63.2 | −30.8 | +2.3 | +19.4 | **+24.2** |

So the carpet is usually 63 units *under* the ground but reaches 24 units
*over* it, and at the spawn pose it was 13 units over. The LOD texture is
64×64 over a 16384-unit block — 256 units per texel — which is exactly the
flat brown gradient that filled the screen when looking down.

**Fix:** `f3m_cell_sink()` moves every LOD block down by `WORLD_LOD_SINK`
(48 units) at load time. Quantised meshes only need their `origin[2]` moved,
so it costs nothing. 48 clears the measured 24-unit worst case with margin;
at the ring edge (~8000 units) it subtends 0.4°, well inside the LOD's own
error. `lodbias.txt` overrides it, `0` disables it.

**Second fix: the detail map was still 20× magnified.** With the carpet out of
the way the ground showed the detail map at 2 units/texel, which is soft at
eye height. `tex1Scale` is now `s_dbg_detail_tiling`, default 16 (1 unit/texel,
about 1.5 screen pixels per texel at 108 units eye height, tile repeats every
256 units). `detailt.txt` overrides it up to 256; 32 is sharper but oversamples
the screen and reads as gravel.

Measured on the foreground patch, looking down at the spawn pose:

| state | mean | stddev | hf energy |
|---|---:|---:|---:|
| LOD carpet (before) | 52.98 | 30.80 | 2.47 |
| real terrain, tiling 8 | 60.03 | 30.57 | 3.31 |
| real terrain, tiling 16 (shipped) | 59.88 | 30.84 | 4.07 |
| real terrain, tiling 32 | 60.17 | 30.84 | 5.32 |

**Cost:** none. `gpu_ms` and `frame_ms` are unchanged across every variant;
the sink is a uniform update and the tiling is a vertex-shader constant.

**Diagnostic contract fixed on the way:** `spawn.txt` documents
`x y z yaw_deg [pitch_deg]`, but player mode discarded both the yaw and the
pitch (`player_init(&player, feet, world_spawn_yaw())`). Both are honoured now,
which is what made the look-down reproduction possible.

**Rollback:** `lodbias.txt` with `0` and `detailt.txt` with `8` restore the
previous behaviour without a rebuild.

### 4.11 Streaming: the cell you walk into is now loaded before you get there

The ring is Manhattan distance 1 (5 cells). Only the centre cell was streamed
as a full cell; the other four were the authored `.lod.f3m` versions. When the
camera crossed a boundary the new centre was still an LOD slot, so
`world_update()` unloaded it and reloaded it as a full cell — the "the chunk
only loads once you are standing on it" behaviour.

**Fix:** `update_target()` picks the cell the camera is walking into and
`world_update()` streams it as a full cell. The target is always Manhattan
distance 1, so it is inside the ring; when both boundaries are close only the
one crossed first is chosen, because a diagonal cell is not resident.

Two rules keep the heap bounded:

- **Never downgrade.** A full cell that stops being the centre or the target
  stays full until it leaves the ring. Downgrading it to LOD would only force
  a reload when the camera turns back.
- **Cap at 3 full cells** (`WORLD_MAX_FULL`). When a fourth is needed,
  `evict_full_slot()` drops a full cell that is neither the centre nor the
  target. In practice the cap never bound: the free-fly run logged
  `stream_evict` zero times and held 8.3 MB of linear heap free.

`WORLD_PREFETCH_MIN_SPEED` is 20 u/s: below it the camera counts as standing
still and nothing is prefetched.

**The first version of this was wrong, and hardware found it.** It chose the
target by distance to the boundary (1600 units). But the ring fills every
neighbour as LOD the moment the centre changes, so by the time the camera was
within 1600 units the forward cell was already resident as LOD — and becoming
the target meant an LOD → full upgrade, which is a full unload and reload.
`events.log` from the console showed the same cell loaded four times in a row:

```
t=8633  stream_begin  gx=-16 gy=1 lod=1
t=10691 stream_unload gx=-16 gy=1 lod=1
t=12879 stream_begin  gx=-16 gy=1 lod=1
t=15551 stream_unload gx=-16 gy=1 lod=1
t=18658 stream_begin  gx=-16 gy=1 lod=1
t=20051 stream_unload gx=-16 gy=1 lod=1
t=21698 stream_begin  gx=-16 gy=1 lod=0
```

The target is now chosen by **direction of travel**, not distance: the
neighbour in the dominant axis of motion is streamed as a full cell from the
start. The distance threshold is gone. Same run afterwards:

```
stream_begin gx=-16 gy=1 lod=0 center=-17,1 target=-16,1 full=1
stream_begin gx=-15 gy=1 lod=0 center=-16,1 target=-15,1 full=2
```

Every cell loads exactly once. Over a 30 s free-fly run: 10 cells, 10
`stream_begin`, 10 terrain-atlas imports (was 22 imports for 11 unique
atlases), `slow mesh` 168 events / 12223 ms → 12 events / 1349 ms.

Measured in free-fly at 600 u/s (3× walk speed), from `events.log`:

```
stream_begin gx=-16 gy=1 lod=0      <- prefetched as a full cell
stream_center gx=-16 gy=1 from=-17,1 <- crossed; no unload, no reload
stream_begin gx=-15 gy=1 lod=0      <- next target
stream_center gx=-15 gy=1 from=-16,1 <- crossed; no unload, no reload
stream_unload gx=-17 gy=1 lod=0     <- old centre, only once out of the ring
```

**Cost:** none per frame. The prefetch replaces a load that would have
happened anyway, just earlier.

### 4.12 The texture stall was `fopen`, not bandwidth

The 222 ms mesh steps were assumed to be a read-bandwidth problem, so the
first plan was to split the read across frames. That was wrong, and the
measurement says so.

`readtime.txt` splits every `read_file_delayed()` into open / size / read /
close. Over 179 textures (3.2 MB total):

| phase | total | per file |
|---|---:|---:|
| `fopen` | 3085 ms | 17.2 ms |
| `fseek`+`ftell`+`rewind` | 0 ms | 0.0 ms |
| `fread` | 803 ms | 4.5 ms |
| `fclose` | 2601 ms | 14.5 ms |

**87% of the cost is the open/close pair; the bytes are 12%.** Chunking the
read would have made it slower, not faster. The corroboration is the cell
file: `-17_1.f3m` is 5.3 MB and reads in 979 ms (5.4 MB/s) because it is
opened once and read sequentially — no per-mesh `fopen`.

**Fix:** `tools/assets/pack_textures.py` concatenates every `.t3x` in a world
directory into `textures.pak` with a `textures.idx` header, and `tex_pack.c`
keeps one handle open for the session, serving each texture with
`fseek`+`fread`. A missing pack falls back to the per-file path, so old world
directories still work.

| metric | before | after |
|---|---:|---:|
| textures read through `fopen` | 179 | **0** |
| `slow texture` events | 69 | **12** |
| total slow-texture time | 4725 ms | **1319 ms** |
| total slow-mesh time | 5270 ms | **1460 ms** |

The 12 survivors are all `textures/terrain/<gx>_<gy>.t3x` — 160 KB baked
terrain atlases, one per cell, where `import` (79 ms) now dominates `read`
(31 ms). That is `Tex3DS_TextureImport`, not I/O, and it is the next target.

**Diagnostic contract kept:** `readdelay.txt` simulates the per-file SD cost,
so it bypasses the pack. Otherwise the switch would silently stop doing
anything.

**Rollback:** delete `textures.pak` from the world directory; the runtime logs
`texpack: no ...` and uses `read_file_delayed()` again.

### 4.13 What the terrain atlas costs

The baked terrain texture is the largest single consumer of texture memory.
One cell is `textures/terrain/<gx>_<gy>.t3x`: **512×512 ETC1 with mipmaps =
174,752 bytes = 170.7 KiB**. The base level is 131,072 bytes and the mip chain
adds a third on top.

Measured on the console over a 30 s walk that visited 11 cells:

| | value |
|---|---:|
| per atlas | 170.7 KiB |
| unique atlases in the run | 11 |
| peak `cache_vram` | 4,128,736 B = 3.94 MiB |
| VRAM budget | 4 MiB |
| lowest `vram_free` | 779,776 B = 761 KiB (reserve is 768 KiB) |

So the atlas set is ~1.9 MiB of the 3.94 MiB peak, and the pool runs at its
reserve floor. The ring only needs 5 atlases (853 KiB); the rest is the LRU
holding cells that have already been left.

512 is the native resolution for the current bake: the source tiles are
downscaled to 128×128 and tiled twice per quadrant, so one atlas texel is one
source texel. Halving to 256 would be a 2× magnification of the source and
would cut the cost to 42.7 KiB per cell (4× less, ~2.75 MiB saved at the same
resident count). `--terrain-bake-size` on `convert_cell.py` is the knob.

The cheaper lever is not resolution but residency: an atlas is unique to its
cell and never shared, so caching it after the cell unloads is pure waste.
That is what the LOD → full churn in §4.11 was doing — 22 imports for 11
unique atlases, i.e. 11 redundant 170.7 KiB imports and ~860 ms of import
time.

**Shipped: 128×128.** `tools/assets/rebake_terrain.py` rewrites only
`textures/terrain/*.t3x`; cell geometry, collision and LOD blocks are not
touched, so it takes 43 s instead of a full re-convert.

| | 512 | 256 | 128 |
|---|---:|---:|---:|
| bytes per atlas | 174,752 | 43,680 | **10,912** |
| 30 atlases on disk | 4,812,578 | 1,192,854 | **311,538** |
| `textures.pak` | 12,602,624 | 8,982,900 | **8,101,584** |
| `slow texture` events (Azahar, same scene) | 11 / 1209 ms | 9 / 446 ms | **1 / 108 ms** |
| terrain atlases over the 40 ms threshold | 22 (console) | 0 | **0** |
| texture budget evictions | 16 (console) | 0 | **0** |

The atlas no longer reaches the slow-texture threshold at all: a 43 KiB
import finishes inside the 40 ms window, and at 10.9 KiB it is not measurable.

**What it costs visually.** Compared at 1:1 the 256 atlas is visibly softer —
individual gravel grains are gone. On screen the difference is much smaller
because the atlas is already magnified (8 units/texel at 512, 16 at 256, 32 at
128) and the tiled detail map (§4.9, 1 unit/texel) supplies the near-ground
grain. The large-scale structure — road, dirt patches, rock — is preserved at
128; the atlas reads as a colour wash under the detail map rather than as
ground texture, which is the intended division of labour.

**Note on what this does not do.** The texture cache fills whatever budget it
is given, so `cache_vram` still peaks at ~4 MiB and `vram_free` still bottoms
out at the 768 KiB reserve. The win is that the same 4 MiB now holds sixteen
times as many atlases as at 512, which is why evictions went to zero. Freeing
VRAM for NPC and effect textures means lowering `F3M_TEX_VRAM_BUDGET`, which is
a separate decision.

**Rollback:** `D:/fnv-world-lod/_terrain.512.bak` and `_terrain.256.bak` hold
the older atlases. Copy one back over `textures/terrain/` and re-run
`pack_textures.py`.

### 4.14 The stutter was the log file

The console log from the 256 build recorded **243 slow meshes totalling
17,502 ms** across 8 cells: p50 61 ms, p90 132 ms, max 181 ms. A mesh load is
one frame's entire streaming budget, so every one of those is a dropped frame.

Splitting that 17.5 s by source:

| source | cost | how it was measured |
|---|---:|---|
| SD read of all geometry | 6.5 s | 1,197,874 verts × 24 B + 1,056,998 tris × 6 B at the measured 5.4 MB/s |
| texture imports | ~3.4 s | 68 `slow texture` events at 47–68 ms |
| **unexplained** | **~7.6 s** | |

The unexplained part was `os_log_write()`: it called `fflush(s_log)` on **every
line**. Cell streaming logs one to three lines per mesh (`render: cell mesh N`,
`render: texture …`, `world: slow mesh …`), so the loader was doing an SD write
per mesh — and on the 3DS an `fflush` to SD costs several milliseconds. The log
was more expensive than the geometry it was describing.

`event_log.c` already buffered 16 KiB and only flushed when full, which is why
`events.log` never showed the problem.

**Fix.** `os_log_write()` now buffers and flushes on a size or time budget:
8 KiB pending, or 1 s since the last flush, whichever comes first. `os_log_flush()`
is called explicitly from `plat_fatal()` before `abort()` and from `main.cpp`
before the process exits, so a crash still leaves the log on the card and the
final `worldonly: done` line is never lost to the exit path.

The trade-off is bounded: at most one second of log can be lost to a hard
fault, against an SD write per line during streaming.

**Instrumentation added.** `load_mesh()` now times its own phases and logs them
for meshes over 40 ms:

```
render: mesh cell 12: 74 ms (hdr 0, verts 41, post 6, idx+flush 3, tex 24)
```

That line is what decides the next step: if `verts` dominates, the vertex read
has to be chunked across frames; if `tex` dominates, the texture import does.

**Verified on Azahar after the fix** (build `da8c79dd201b`, 128 atlases, no
`readtime.txt`): 2 slow meshes / 180 ms total, down from 12 / 1349 ms at 256.
Both are texture-bound — `render: mesh cell 26: 109 ms (hdr 0, verts 0, post 0,
idx+flush 0, tex 108)`. Geometry reads to 0 ms because Azahar serves the card
from the host file system, so this run cannot price the SD read; that number
only comes from hardware. Streaming stayed clean: 0 evictions, every cell
loaded exactly once, `cache_vram` peaking at 2.1 MiB instead of 4 MiB, and the
log still ends with `worldonly: done`, which is the exit flush working.

### 4.15 Streaming: resumable loads, a read worker, and the pack that was never opened

§4.14 left two numbers open: a mesh load was still one frame's whole budget,
and the SD read was still synchronous. Both are fixed here, and the pass turned
up two more causes that were costing more than either.

**Resumable mesh load.** `load_mesh()` was a single blocking function. It is now
a state machine, `load_mesh_step()`, returning 1 = done, 0 = more, -1 = fail,
with phases `HEADER`, `VERTICES`, `POST`, `INDICES`, `FLUSH`, `TEX_DIFFUSE`,
`TEX_NORMAL`, `DONE`. The vertex and index reads are chunked at
`F3M_READ_CHUNK` = 32 KiB, so a cell's geometry is spread over as many frames as
it needs. The two synchronous callers (`f3m_load_cell_into`,
`f3m_reload_cell_file`) spin the same machine to completion, so there is one
loader, not two. The phase log now carries the frame count:

```
render: mesh cell 77: 226 ms (hdr 0, verts 159, post 10, idx+flush 33, tex 24, frames 27)
```

226 ms of work, 27 frames, ~8 ms each. That is the whole point: the same bytes,
none of them in one frame.

**Read worker on core 1.** `render_f3m.c` gained a `F3mPrefetch` queue and
`prefetch_worker()` on the second core (64 KiB stack, `priority_delta` 1).
`f3m_cell_prefetch(path, offset, size)` queues a read; `prefetch_take()` hands
the buffer to `f3m_cell_load_begin`, which falls back to a synchronous read when
nothing is ready. GPU upload stays on the main thread — the worker only touches
the card.

**The range read was reading the whole container.** `f3m_cell_load_begin` used
to read the entire `.f3m` and then index into it. It now reads only
`[meta->offset, meta->offset + meta->size)`. That is the difference between
5.6–12.6 MiB and 351–2378 KiB per cell.

**Two streaming implementations, and the wrong one was running.** `world.c`
(selected by `worldonly.txt`) had every fix from §4.11. `stream.c` (selected by
`gameonly.txt`, which `main.cpp` checks first) was a separate 215-line
synchronous loader that had none of them. It is now rewritten on the same
primitives: incremental `f3m_cell_load_begin`/`_step`, one cell load started per
frame, a prefetch for the next wanted cell when nothing is loading, and
`STREAM_UNLOAD_SLACK 1` so a cell is only dropped once `dx + dy > radius + 1`.
That slack is what stopped the churn — the old code unloaded a cell the moment
it left the ring and reloaded it on the way back.

| `gameonly` run, Azahar | before | after |
|---|---:|---:|
| loads / unloads | 22 / 17 | **4 / 2** |
| times each cell was loaded | up to 3 | **1** |
| bytes read per cell | 5,643–12,602 KiB | **351–2,378 KiB** |
| read time per cell | 2,390–2,415 ms | **125–484 ms** |
| steady fps | 26–52 | **58.3–58.7** |
| steady `worst_ms` | 250 | **40.86** |
| slow meshes | 0 | 0 |
| slow textures | 33 | 27 |
| errors | 0 | 0 |

**The texture pack was never opened in `gameonly` mode.** `tex_pack_open()` was
called from exactly one place, `world_load()`, which `gameonly` never reaches.
So every `.t3x` in the playable slice paid the per-file `fopen`/`fclose` that
§4.12 built the pack to remove — 27 slow textures at 40–80 ms each, every one
logged `packed 0`. `f3m_load_scene()` now calls `tex_pack_open_scene(asset_root)`,
which looks for `<asset_root>textures.pak` and then
`<asset_root>world/textures.pak`, so one call site serves stage 4/5 and the
world streamer.

That exposed a second problem: the two trees are not the same tree. The viewer
root (`sdmc:/3ds/fnvviewer/textures/`, 327 files, 148 normal maps) is what
stage 4/5 names; the world directory (`world/textures/`, 552 files, no normal
maps) is what the pack was built from. Opening the world pack for a viewer
scene matched only the diffuse maps and left every `_n.t3x` on the slow path.
The viewer tree now has its own pack, and `tex_pack_open_scene` prefers the
archive beside the textures the scene actually names.

**The viewer tree's terrain atlases were never rebaked.** §4.13 shipped 128×128
atlases, but only into `world/textures/terrain/`. The viewer tree still held the
512 versions — 160 KB each, `import 79 ms`, three of them over the threshold.
`rebake_terrain.py --size 128` on the viewer tree took 1,446,169 → 94,329 bytes
(1,320 KiB less) and removed the last slow textures.

| `gameonly` run, Azahar, build `3ef637657905` | before | after |
|---|---:|---:|
| `texpack:` line | absent | **196 textures** |
| slow textures | 27 | **0** |
| first 300 frames | 30.7 fps | **49.9 fps** |
| `avg_fps` over 1800 frames | 50.8 | **56.8** |
| steady fps / `worst_ms` | 58.5 / 40.86 | 58.5 / 40.86 |
| `vram_free` at start | 3,810,688 | **4,302,208** |
| errors | 0 | 0 |

**On `worst_ms=250.00` in the summary line.** It is startup, not gameplay:
`total_worst_ms` accumulates from frame 0, and the slow frame falls in the first
44 frames, before the 256-frame ring fills. The first window's own worst is
117 ms and every window after it is 40.86 ms. Steady state is 58.5 fps at
17.1 ms with a 40.86 ms worst frame.

**But the value itself was a floor, not a measurement.** `game.c` clamped `dt`
at 0.25 s and then reported `sample.frame_ms = dt * 1000`, so every frame slower
than 250 ms printed exactly `250.00` and `4.0 fps` — which is `1/0.25`. Fixed on
2026-11-13: the clamp now applies to the simulation only, and the sample carries
the unclamped delta. Re-measured, the occlusion run that used to read `250.00`
reads `252.77` with `worst_ms=281.32` and `low1_fps=3.6`. Any `250.00` or
`4.0 fps` in this report predates that fix and means "at least".

**Rollback:** `stream.c` and `world.c` are independent — removing
`gameonly.txt` returns to the `world.c` path. `tex_pack_open_scene()` degrades to
the per-file read when no pack is present, so deleting `textures.pak` is a valid
rollback. The 512 atlases are in `sdmc:/3ds/fnvviewer/_terrain.512.bak/`.

---

## 5. Bugs found and fixed during the measurement pass

### 5.1 The log truncated every perf line at 512 bytes

`plat_vlog()` formatted into a 512-byte stack buffer, so the `perf:` line was
cut at `tex_linear=` and the vertex/index/heap fields never reached the log.
Fixed by moving the buffer to BSS at 1024 bytes and taking the log lock before
formatting instead of after. Applied to both `platform/fnvload/platform/src/core.c`
and `platform/src/core.c`.

`tests/test_perf.c` now asserts that a line with maximum-length identity fields
and full memory values fits the runtime buffer and that every field group
survives to the end.

### 5.2 `state_changes_unsorted` was never reported

The A/B gate in the previous revision of this report depended on a field that
did not exist. Added to `PerfFrameSample`, `PerfWindow` and the `perf:` line.
A pass that is not sorted contributes the same value to both counters, so the
difference is exactly the sorting effect.

### 5.3 A 256-byte stack increase crashed the texture importer

Raising the perf line buffer in `world_run()` from 768 to 1024 bytes pushed the
main-thread stack far enough that `ui_textures_init()` → `Tex3DS_TextureImport`
→ `decompressV` → `decompress_huff` ran off the end of its Huffman table and
read unmapped memory at `0x0C800000`. The emulator reported an unmapped read
with a runaway table index; the log stopped right after `pipboy: initialised`.

The buffer is back at 768 bytes, which is enough for the ~630-byte perf line,
and the 1024-byte log buffer in `plat_vlog()` absorbs the rest.

**Constraint for future work:** the 3DS main-thread stack is tight enough that
a 256-byte local in `world_run()` is the difference between booting and
crashing. Large buffers in the runtime loop must be `static`, as
`f3m_draw_cell_pass()` already does for its candidate and sort arrays.

### 5.4 `test_save` did not link

`SAVE_SRC` in `platform/fnvload/tests/Makefile` was missing `save_npc.c`, so
the suite failed with two undefined references. Added; the suite runs 167
checks.

### 5.5 A misspelled extern linked to a trap stub and blanked the HUD

**Symptom:** the top screen drew every untextured quad correctly — panel
borders, frames, bars — but no text glyph and no icon. The log confirmed the
glyphs were submitted (`topui: quads 128 glyphs 108`).

**Cause:** `ui_textures.c` declared the embedded atlases as
`ui_font_monofonto_t3x` / `ui_font_monofonto_t3x_size`. `bin2s` names its
symbols after the *input file*, so `ui/font_monofonto.t3x` produces
`font_monofonto_t3x` and `font_monofonto_t3x_end`. The declared names did not
exist.

The link still succeeded, because `tools/gen_named_traps.py` emits a 12-byte
stub for **every undefined symbol** so the game binary can call into the
runtime. The misspelled names resolved to those stubs, so
`ui_font_monofonto_t3x` was a pointer to executable code and
`ui_font_monofonto_t3x_size` read the stub's instruction words as a length —
`3844063232` bytes. `Tex3DS_TextureImport` rejected the header and returned
NULL for three of the four atlases; the fourth happened to read a plausible
header out of adjacent code and imported garbage UVs
(`sub 48.446,0.000..7.938,40.474`).

**Fix:** use the real `bin2s` names and derive the length from the `_end`
symbol:

```c
extern const u8 font_monofonto_t3x[], font_monofonto_t3x_end[];
#define ATLAS_SIZE(name) ((u32)(name##_end - name))
```

A misspelled name now collapses the size to zero instead of importing garbage,
and the import-failure path logs the byte count.

**Diagnostic added:** `ui_textures.c` logs every atlas on load —
`ui: atlas 128x128 fmt 5 sub 0.000,1.000..1.000,0.000 vram=1`. A blank HUD is
now one grep away from the answer.

**Lesson:** the named-trap generator makes undefined symbols link silently.
Any `extern` that is supposed to be *data* must be checked against the map
file, not just against the compiler.

---

## 6. Verification executed

### 6.1 Build

```text
make -C platform/fnvload DEVKITPRO=C:/devkitPro DEVKITARM=C:/devkitPro/devkitARM PYTHON="py -3.13"
```

Result: **`fnvload.3dsx` linked**. `verify_boot.py` reported
`boot audit: runtime functions, linker bounds and Hunger globals OK`.
The shader assembled with picasso (68 static instructions).

### 6.2 Host runtime suites

```text
make -C platform/fnvload/tests run
```

| Suite | Checks | Failed |
|---|---:|---:|
| `test_pipboy` | 152 | 0 |
| `test_top_ui` | 147 | 0 |
| `test_physics` | 207 | 0 |
| `test_save` | 167 | 0 |
| `test_npc` | 99 | 0 |
| `test_perf` | 96 | 0 |
| `test_render_sort` | 66 | 0 |
| `test_tex_budget` | 320 | 0 |
| `test_lod_select` | 88 | 0 |
| **Total** | **1,342** | **0** |

### 6.3 Python suites

| Suite | Tests | Result |
|---|---:|---|
| `tools/assets` | 171 | OK |
| `tools/niflod/tests` | 90 | OK |
| `tools/niflod/texture/tests` | 19 | OK |
| `tools/converter/tests` | 31 | OK |
| `tools/author/tests` | 58 | OK |
| **Total** | **369** | **OK** |

### 6.4 Azahar runs

Four full 1800-frame runs on the route in §2: pre-sort order, sort all passes,
sort opaque only, and the shipped default. All completed without a crash, all
produced six `perf:` windows and a `perf_summary`, and the memory trend was
flat (`linear_free` delta 0, `vram_free` delta 0) in every run.

### 6.5 Occlusion culling — implemented, measured, shipped off

**Files:** `occlusion.c`, `occlusion.h`, `tests/test_occlusion.c` (3,129
checks); wired into `mesh_visible()` and the draw pre-pass of `stream.c` and
`world.c`.

A 64×36 software depth buffer is rasterised each frame from occluder geometry
only (terrain plus opaque meshes above a triangle threshold), a max pyramid is
built over it, and each candidate mesh's world-space box is tested against it.
Two conservatisms keep it from removing visible geometry: a triangle is
rasterised at the *farthest* of its three vertex depths, and a box that
straddles the near plane is never culled.

**Measured at the Goodsprings spawn** (`spawn.txt` = `-73162.93 1312.435
8686.427 72.8 0`, `autoplay.txt` = `still`, 400 frames):

| | fps | frame_ms | tris | draws | occl_culled | occl_tris |
|---|---:|---:|---:|---:|---:|---:|
| `nooccl.txt` | 12.5 | 80.06 | 220,441 | 128 | 0 | 0 |
| occlusion on | 4.0 | ≥250.00 | 217,931 | 123 | 5 | 53,518 |

The `250.00` is the `dt` clamp, not a measurement (§2); the true value is at
least 250 ms. §6.15 re-measured the same scene after the clamp was fixed.

**It culls 5 meshes and 2,510 triangles — 1.1% — while rasterising 53,518
occluder triangles a frame.** A net loss by a wide margin, so the pass is
opt-in (`occl.txt`).

**Why the cull rate is 1.1% and not the 12–35% the algorithm can reach.** The
converter merges geometry by material, so one "mesh" is every object in the
cell that shares a texture. Its bounding box spans the whole 4096-unit cell,
which contains the camera, and `mesh_visible()` short-circuits on
`depth < radius` before the occlusion test ever runs. At the spawn, **46 of the
106 resident meshes are short-circuited that way**; the 60 that are tested are
the small single-object batches, and 5 of those are hidden.

An offline model of the same algorithm over the same cells, with that
short-circuit removed, culls 30 meshes / 25,896 triangles (12.4%) at the spawn
and 20–26% looking up or across the valley. So the algorithm is sound and the
granularity is the blocker. §6.17 re-measured the ceiling on the current
`--mesh-bin` build: 13.52% at the spawn, consistent with this.

**The fix is `--mesh-bin`.** `split_batches()` in `convert_cell.py` already cuts
merged batches into spatial squares, but `convert_area.py` never exposed the
flag and `convert_world.py` defaults it to 0, so the shipped `area.f3m` had no
bins. It is now a `convert_area.py` option, and §6.7 has the measurement.

**That diagnosis was incomplete.** `--mesh-bin` shipped in §6.7 and the pass was
re-measured in §6.15: the cull rate stays at 2.4% and the cost is 209 ms,
because the pass walks 104,003 triangles at 2.0 µs each and the cap on the cull
rate is `mesh_visible()`'s camera-inside-box short-circuit, not the batch
granularity. Read §6.15 before acting on this section.

**Rollback:** `occl.txt` absent is the default and costs nothing.

### 6.6 What a draw call actually costs, and what the CPU is really doing

The `--mesh-bin` decision needed one number: the CPU cost of submitting a draw
call. Two earlier attempts to get it from a log were both wrong, and the way
they were wrong is worth recording.

**Attempt 1 — `cpu_draw_ms`.** It is sampled from before
`C3D_FrameBegin(C3D_FRAME_SYNCDRAW)`, which blocks until the previous frame's
GPU work retires. It therefore tracks `gpu_ms` (37.82 vs 36.17 ms on the
console) and measures the GPU, not the CPU.

**Attempt 2 — `gpu_proc_ms` divided by draws.** The console log fits
`gpu_proc_ms ≈ 0.067 × draws` almost exactly (7.86 ms at 120 draws, 2.11 ms at
34.6), which looks like a per-draw price. It is not. `gpu_proc_ms` tracks the
*whole* CPU submission span, so the slope is a correlation: scenes with more
draws also have more of everything else.

**The measurement that works.** `cpu_submit_ms` is now sampled from the first
draw command to `C3D_FrameEnd()`, which excludes the sync wait. To separate the
per-draw cost from the fixed cost, `drawsplit.txt` splits every mesh into N
index-range draws with identical vertices, state and triangles — only the draw
count changes. At the Goodsprings spawn on Azahar:

| `drawsplit.txt` | draws | tris | meshes | state_changes | `cpu_submit_ms` | `gpu_ms` |
|---|---:|---:|---:|---:|---:|---:|
| absent (N=1) | 128 | 220,441 | 167 | 345 | 15.56 | 64.27 |
| `8` | 920 | 220,441 | 167 | 345 | 22.19 | 64.53 |

+792 draws cost 6.63 ms and moved `gpu_ms` by 0.26 ms. **8.4 µs of CPU per draw
call on Azahar**, which is ~3.4 µs on New 3DS at the 2.46x CPU ratio the same
runs show for `physics_ms` (17.0 vs 6.92).

So `--mesh-bin 1024` — +85 draws for −60,101 triangles — costs **0.3 ms of CPU
against a 10.8 ms GPU saving**. The bins are safe, and the concern that extra
draw calls would hurt a CPU-bound future does not survive the measurement.

**The 14.5 ms that is not draws.** Splitting the submit window further:

| Phase | Azahar ms | Share |
|---|---:|---:|
| `cpu_actors_ms` — `draw_characters()` | 12.25 | 79% |
| `cpu_world_ms` — cell passes, culling, draws | 2.29 | 15% |
| `cpu_hud_ms` — `top_ui_draw()` | 0.70 | 4% |
| sky, fog, billboards, vignette | 0.33 | 2% |
| **`cpu_submit_ms`** | **15.57** | |

**Character rendering is the CPU hot spot, not draw calls.** `character_pose()`
skins every vertex of every visible actor on the CPU every frame — up to
`CHARACTER_INFLUENCES` bones, six 3x3 products and a `sqrtf` per vertex — and
`f3m_character_upload()` then copies the result into the vertex buffer. At
~5 ms on the console that is the largest single CPU item in the frame, larger
than physics (6.92 ms) once the 2.46x ratio is applied, and it scales linearly
with the number of visible NPCs. It is also the item that grows as the game
gains population, dialogue and animated actors.

The obvious lever is pose throttling: an idle actor's pose changes only by the
breathing term, so re-posing it at 10 Hz instead of 30 Hz and reusing the
cached vertex range is invisible and cuts the cost by two thirds. That is the
next measurement, not a guess.

**Rollback:** `drawsplit.txt` absent is the default and costs nothing.

### 6.7 `--mesh-bin 1024` — shipped, −15.7 ms of frame time

The re-convert at `--mesh-bin 1024` splits the merged material batches into
1024-unit squares: 344 meshes become 625, the triangle total is unchanged at
574,794, and per-mesh bounds become small enough for frustum culling to bite.
Measured at the Goodsprings spawn on Azahar, 300-frame windows:

| | bin 0 | bin 1024 | delta |
|---|---:|---:|---:|
| triangles | 220,441 | 160,481 | −59,960 |
| draws | 128 | 207 | +79 |
| meshes / culled | 167 / 61 | 388 / 199 | +221 / +138 |
| `gpu_ms` | 64.27 | 47.16 | **−17.11** |
| `cpu_world_ms` | 2.29 | 3.47 | +1.18 |
| `cpu_submit_ms` | 8.75 | 9.93 | +1.18 |
| `frame_ms` | 73.16 | 57.48 | **−15.68** |
| fps | 13.7 | 17.4 | +3.7 |

The CPU cost is 1.18 ms for 79 extra draws plus 221 extra meshes through three
cell passes — 0.66 ms of it is the draws, which is 8.4 µs each and confirms
§6.6 independently. Against a 17.11 ms GPU saving that is a 14:1 trade.

**Two things this broke, both now guarded.** `F3M_MAX_MESHES` was 160 and the
busiest cell reached 165, so the whole scene failed to load with only
`stage 5: could not start` in the log. The cap is now 192 (≈390 KiB more BSS
across the two 48-cell pools), the loader names the cell and the cap when it
rejects one, and `convert_area.py` refuses to write a scene whose busiest cell
exceeds `MAX_CELL_MESHES` — the same shape as the existing
`MAX_STREAM_ENTRIES` check.

**Rollback:** re-run the converter without `--mesh-bin`; the runtime needs no
change.

### 6.8 Character skinning — the pose cache and the distance throttle

§6.6 left `draw_characters()` at 12.25 ms of a 15.57 ms submission, skinning
5,440 vertices for 6 visible actors — 2.25 µs per vertex on Azahar. Two changes:

**Pose cache.** `bob_phase` advances with distance travelled and `gait` is
cleared for an actor that stood still, so a standing actor's pose inputs are
identical frame to frame and `character_pose()` rebuilds the same vertices.
Each slot now keeps its last posed buffer and re-uploads it when nothing
changed. Buffers are allocated lazily at the actor's real vertex count, so the
visible set costs a few hundred KiB rather than 16 × 4096 × 24 B.

**Distance throttle.** An actor 6,000 units away covers a handful of pixels, so
it is re-posed less often and re-uploaded from the cache in between.
`char_skinned` reports how many vertices actually went through the loop.

The interval is in **seconds, not frames** (`pose_rate_hz()`): 30 Hz inside
2,500 units, 15 Hz to 6,000, 7.5 Hz beyond. A frame-based interval degrades
with the frame rate — at 17 fps "every fourth frame" is 235 ms, so a distant
actor would stutter *because* the frame rate is low, which is exactly the
situation the throttle exists to fix. Seconds keep the visual rate constant
whatever the frame time.

**Influence budget.** `pose_influences()` drops an actor beyond 4,000 units to
its two heaviest bones. That is only safe because `character_load()` sorts each
vertex's influences by weight descending — `character_pose()` takes the first N,
so an unsorted vertex would drop the bone that actually drives it and the limb
would snap to a different transform. `test_character.c` pins both halves: the
sort order after load, and that posing at 2 influences lands closer to the
4-influence result than posing at 1 does.

| | before | after |
|---|---:|---:|
| `cpu_actors_ms` | 12.27 | **5.44** |
| `cpu_submit_ms` | 15.58 | **8.75** |
| `char_skinned` of 5,440 | 5,440 | **2,506** |
| `frame_ms` | 79.96 | **73.16** |
| fps | 12.5 | 13.7 |

The saving tracks the skinned-vertex count almost exactly (54% fewer vertices,
56% less time), so the per-vertex cost is unchanged at ~2.2 µs. Micro-work in
the loop — hoisting the per-mesh dequantisation reciprocal out of the vertex
loop, replacing six `lrintf()` calls per vertex with a nearest-integer cast,
and skipping the normal's `sqrtf` when the blend already produced a unit
vector — bought only ~4%. The cost is the four-influence blend itself, and the
next lever is fewer influences or a GPU skinning path, not more micro-work.

Verified with `chardebug.txt`: the Goodsprings settler poses to
x −25..26, y −20..14, z −1..129 with the head at z 103..114, hair 106..128 and
eyes 112..129 — anatomically correct, so the cache is not serving stale poses.

**Cost.** The cache is heap, not BSS: `heap_free` drops from 2,581,288 to
1,465,520 bytes because each of the 16 slots grows to the largest actor it has
ever held (the biggest Goodsprings body is 1,797 vertices, so 16 × 1,797 × 24 B
plus realloc slack). `linear_free` is unaffected. 1.4 MB of heap is enough for
the current scene, but if a busier area runs out the fix is a byte budget with
a shared scratch buffer for actors that do not fit — not a smaller cache.

**Rollback:** the cache and throttle are unconditional; reverting means
restoring the single `s_character_pose` buffer.

**Neither threshold engages at the Goodsprings spawn.** Measured after both
changes: `cpu_actors_ms` 5.43 against 5.44 before, `char_skinned` 2,549 against
2,506. All six drawn actors sit inside 2,500 units of the spawn point, so every
one of them is due at 30 Hz and keeps all four influences. The changes are
correct and cost nothing, but they are insurance for the open Mojave, not a win
here — do not read the flat number as a regression.

### 6.9 `--mesh-bin 2048` — measured, rejected

§6.7 left the bin size as a live question: 1024 splits the merged batches into
1024-unit squares, so 2048 should halve the mesh count again. It does — 625
meshes become 463, the busiest cell drops from 165 to 106 — and it loses.

| | bin 1024 | bin 2048 | delta |
|---|---:|---:|---:|
| draws | 207 | 174 | −33 |
| triangles | 160,481 | 184,577 | **+24,096** |
| meshes / culled | 388 / 199 | 266 / 110 | −122 / −89 |
| `gpu_ms` | 47.16 | 54.03 | **+6.87** |
| `cpu_world_ms` | 3.47 | 2.95 | −0.52 |
| `frame_ms` | 57.42 | 63.74 | **+6.32** |
| fps | 17.4 | 15.7 | −1.7 |

The break-even from §6.6 is one draw ≈ 29 triangles. 2048 saved 33 draws and
paid 24,096 triangles — 730 triangles per saved draw, 25× over budget. Coarser
bins cull worse than they batch: the culled fraction falls from 51% to 41%, and
the triangles that come back are the ones behind the camera.

This also retires the offline model. It predicted 48% culled at 1024 when the
runtime culled 27%, and it would have called 2048 a win. Mesh count is not a
proxy for draw count, and draw count is not a proxy for frame time — only the
runtime numbers are.

**Rollback:** none needed; 1024 is what ships.

### 6.10 The 2D HUD is not expensive — the Pip-Boy raster is

`ui_draw_ms` read 5.29 and looked like a demanding HUD. It is not. The field is
`(pipboy_draw_us + top_ui_draw_us) / 1000`, and the two halves are nothing
alike:

| | cost | when |
|---|---:|---|
| Top-screen HUD (`top_ui_draw`) | **0.67 ms** | every frame, 152 quads, 117 glyphs |
| Bottom screen (`pipboy_draw`) | **8.22 ms** | only on frames that redraw |

The bottom screen is a software rasteriser writing 320×240 pixels — 107 ns per
pixel, ~29 cycles at 268 MHz — and `last_raster_us` 8,221 of `last_redraw_us`
8,346 says the raster is the whole cost, not the cache flush or the buffer
swap. It is throttled to a one-second floor, so on most frames it costs
nothing and the average hides it.

**The bug was the notification path.** `pipboy_draw()` skipped the throttle
entirely whenever `pipboy_notify_count() > 0`, on the reasoning that a toast
animates. It does not: `PipBoyNotification` is a static rect and a string with
no fade, and `pipboy_draw_key()` already mixes in `pipboy_notify_count()`, so
pushing or expiring a toast changes the key and redraws on its own. The bypass
was pure waste. The startup toast is `pipboy_notify("PIP-BOY ONLINE", …, 150)`
— 150 frames — so the first 150 frames each paid a full 8.22 ms raster. The
reason counters made it unambiguous: `forced 149 key 6 due 4`.

Removing the bypass leaves `flicker` — an explicit user setting, off by default
— as the only every-frame path.

| | before | after |
|---|---:|---:|
| `redraws` of 300 frames | 159 | **20** |
| of which forced | 149 | **0** |
| `ui_draw_ms` | 5.29 | **1.26** |
| `frame_ms` | 57.42 | 57.49 |

A 150-frame toast now costs two rasters (push and expire) instead of 150. The
remaining 1.26 ms is 0.67 ms of top-screen HUD plus 20 redraws × 8.22 ms / 300
frames = 0.55 ms.

`frame_ms` is flat because the raster runs after `C3D_FrameEnd`, overlapping the
GPU — it costs CPU headroom and shows up as `worst_ms`, not as average frame
time. That is why it never surfaced as a frame-rate problem, only as stutter.

**Rollback:** restore the `notify_count() == 0` condition in `pipboy_draw()`.

### 6.11 The GPU is vertex-bound, not fill-bound — measured

Every GPU plan before this section assumed the frame was fill-limited, which
would have made resolution scaling, overdraw reduction and texture bandwidth
the obvious levers. Two switches settle it, and both say no.

**`viewscale.txt`** shrinks the viewport without touching the geometry: the
vertex shader still runs for every vertex, the rasteriser covers fewer pixels.
At 25% (1/16 the pixels) the scene renders into a 100×60 corner — confirmed by
screenshot — and `gpu_ms` is **47.16, bit-identical to the full-resolution
run**. Fill cost is zero.

**`nobump.txt`** forces the no-bump vertex shader even for normal-mapped meshes:
same geometry, same vertex count, ~50 fewer instructions per vertex. `gpu_ms`
47.16 → **47.25**. Shader ALU is not the cost either.

What is left is fixed-function vertex fetch, primitive assembly and clipping,
which scale with geometry. So the only GPU lever is **fewer vertices and
triangles** — and the corollary is that resolution scaling, overdraw work,
texture compression and shader tuning are all dead ends on this renderer.

The geometry itself has redundancy worth attacking: the shipped scene is
676,604 vertices for 574,794 triangles, **1.18 verts/tri**, where a well-shared
mesh is ~0.5. The busiest cell (`cell_-18_0`) is 119,784 vertices for 100,389
triangles with only 69,875 distinct positions — 42% of its vertices are exact
position duplicates. Whether deduplicating them helps depends on whether the
cost is per-vertex or per-primitive, which these two switches do not separate;
a deduplicated cell A/B would.

**Measured 2026-11-13 (`tools/lod/dedup_probe.py`): the 42% is a mirage.**
Merging on position alone would remove 44.4% of the vertices, but a vertex with
a different normal, tangent or UV is a different vertex to the GPU. Merging on
the full attribute tuple removes **27,758 of 676,604 vertices (4.1%)**, taking
the vertex buffer from 15.49 to 14.85 MiB. 405 of 625 meshes gain nothing at
all; the median mesh gains 0.0%. Dedup also removes no triangles. **Not worth
the index rebuild — dropped.** See `docs/PLAN-lod.md` §3.1.

**Rollback:** both switches are opt-in files, absent by default.

### 6.12 Double-buffered submission — implemented, no gain, and why

`frame_ms` is `gpu_ms` + `cpu_submit_ms` (57.35 = 47.16 + 9.97), so the GPU sits
idle for the whole submission. The plan was to overlap them. It does not work,
and the reason is worth recording.

**`C3D_FRAME_NONBLOCK` is not the flag for this.** Its header says "Return
false instead of waiting if the GPU is busy" — it makes `C3D_FrameBegin` *skip*
the frame, not pipeline it. The first attempt used it, ignored the return value,
and crashed on the first frame because the subsequent clear and draws ran
without a begun frame.

**`C3D_FrameBegin(0)`** (no `SYNCDRAW`) is the pipelined-looking variant, and it
changes nothing: 57.49 → 57.35, inside the noise. citro3d's command buffer is
single, so the CPU cannot build frame N+1 until the GPU has consumed frame N's
commands, which happens as it renders. There is no second command buffer to
build into.

The per-frame buffers are now double buffered anyway (`select_frame_buffers()`
in `render_f3m.c`): character arena, billboards, HUD batch, sky dome and the
physics debug box each get two halves, selected by a frame parity. That is
correct and it is the prerequisite for the change that *would* help, but on its
own it buys nothing.

| | before | after |
|---|---:|---:|
| `frame_ms` | 57.49 | 57.35 |
| `linear_free` | 4,558,848 | **3,151,872** |

**What the overlap window actually is.** `physics_ms` 13.99 already runs before
`C3D_FrameBegin` and is genuinely free — it hides behind the previous frame's
GPU work. So the window exists; the submission just cannot use it, because
issuing draws needs the command buffer. The work that *can* move there is the
CPU-only part of the submission: frustum culling, character posing and the
vertex upload. That is 8 of the 9.97 ms, and moving it would take `frame_ms` to
~49 ms (20.3 fps) without touching a triangle. It needs `draw_characters()` and
the world pass split into a prepare step and a submit step, which is why the
double buffering had to land first: the arena can only be written before
`C3D_FrameBegin` if the GPU is reading the other half.

**Rollback:** `C3D_FrameBegin(C3D_FRAME_SYNCDRAW)` in `game.c` and
`world_run.c`, and `F3M_FRAME_BUFFERS` 2 → 1.

### 6.13 Moving the CPU half of the submission before `C3D_FrameBegin`

§6.12 established that the overlap window exists (`physics_ms` already uses it)
and that only CPU-only work can move into it. This is that move, for both the
character pass and the world pass.

**The split.** Each pass is now two functions:

| Pass | CPU half (before `C3D_FrameBegin`) | GPU half (inside the frame) |
|---|---|---|
| characters | `prepare_characters()` — frustum cull, pose, skin, vertex upload | `submit_characters()` — the draw calls |
| world | `stream_prepare()` — camera matrices, occlusion pre-pass, per-mesh cull and sort | `stream_submit()` — the draw calls |

`f3m_camera_begin()` split into `f3m_camera_setup()` (matrices and the cached
frustum, pure CPU) and `f3m_camera_upload()` (the two uniform writes and the
light positions, GPU commands). `f3m_draw_cell_pass()` split into
`f3m_cell_pass_prepare()` and the draw loop: the prepare half appends
`{mesh, tev0}` to a flat `s_draw_list[]` and records the range per
`(cell, transparent, water_filter)`; the draw half consumes that range and
falls back to culling inline when there is none, so the single-cell debug paths
still work.

**One correctness trap.** `select_frame_buffers()` used to be called from
`f3m_gpu_begin_frame()`, i.e. *after* `C3D_FrameBegin`. Once the character arena
is written before the frame opens, the parity has to flip before that write, or
the draws read the other half and every actor is one frame stale. It is now
`f3m_frame_buffers_begin()`, called first thing in the frame, and
`f3m_gpu_begin_frame()` no longer flips.

**Measured** (Azahar, Goodsprings spawn, 300-frame windows, same scene):

| | §6.12 baseline | + character split | + world split |
|---|---:|---:|---:|
| `frame_ms` | 57.35 | 53.75 | **53.27** |
| `fps` | 17.4 | 18.6 | **18.8** |
| `cpu_submit_ms` | 9.97 | 6.35 | **5.85** |
| `cpu_prepare_ms` | — | 3.53 | 4.10 |
| `cpu_world_ms` | 3.45 | 3.48 | 2.97 |
| `cpu_actors_ms` | 5.50 | 1.85 | 1.85 |
| `gpu_ms` | 47.16 | 47.16 | 47.16 |
| `draws` / `tris` | 207 / 160,481 | 207 / 160,481 | 207 / 160,481 |

`draws` and `tris` are bit-identical across all three builds, which is the check
that the draw list is complete: nothing was dropped or drawn twice.

**What it bought, and what it did not.** Total CPU work per frame is unchanged
(9.97 ms before, 4.10 + 5.85 = 9.95 ms after) — it was moved, not removed. The
character split was worth 3.6 ms because `cpu_actors_ms` was 5.50 and 3.53 of it
was CPU-only. The world split was worth only 0.5 ms: `cpu_world_ms` was 3.48,
but 2.97 of that is the draw calls themselves and the per-pass state setup,
which cannot move. The culling and sorting were only ~0.5 ms.

**The conclusion that matters.** `frame_ms` is now `gpu_ms` + `cpu_submit_ms` =
47.16 + 5.85, and the GPU is 88% of the frame. Even a submission of zero would
land at 47.2 ms (21.2 fps). **The CPU is no longer a lever for the frame rate.**
The remaining 5.85 ms is 2.97 world draws + 1.85 actor draws + 0.70 HUD + 0.33
sky and billboards, and the actor figure is the one worth a second look: 1.85 ms
for 6 actors is ~77 µs per character mesh, nine times the 8.4 µs a world draw
costs, which points at the per-mesh uniform and `BufInfo` setup in
`f3m_draw_character_mesh()` rather than at the draw call itself.

**Caveat (2026-11-13).** `gpu_ms` 47.16 and "the GPU is 88% of the frame" belong
to the §1 software renderer. Under the current configuration the same scene is
`frame_ms` 14.20 with `gpu_ms` 0.25, so neither the 88% nor "GPU-bound"
transfers to it. The CPU split itself (9.97 → 4.10 + 5.85) is a valid relative
comparison inside that run.

**Rollback:** call `stream_draw()` and `draw_characters()` instead of the split
pair, and move `select_frame_buffers()` back into `f3m_gpu_begin_frame()`.

### 6.14 The texture free was still assuming `SYNCDRAW`

Found while validating §6.13. `f3m_texture_cache_flush()` was called from the
top of `f3m_draw_cell_pass()`, with the comment "Safe point: FrameBegin
(SYNCDRAW) has already waited for the previous frame". That stopped being true
when §6.12 dropped `SYNCDRAW`: a cell unload runs in `stream_update()`, before
`C3D_FrameBegin`, and the free then happened at the first cell pass of the same
frame — while the GPU could still be rendering the previous frame from exactly
those vertex buffers and textures. Freeing them there is a use-after-free on
the GPU.

The fix is a one-frame delay. `f3m_unload_cell()` sets `s_collect_pending`; the
new `f3m_texture_cache_flush_deferred()` promotes that to
`s_collect_pending_prev` and only acts on it on the *next* frame, from
`f3m_gpu_begin_frame()`, which runs after `C3D_FrameBegin` has waited for the
previous command list. The immediate `f3m_texture_cache_flush()` is kept for
the two callers that already run `C3D_FrameSync()` first (world teardown and
the interior transition).

No measurable cost: `tex_vram` 2,084,096 and `linear_free` 3,151,872 are
unchanged, so the extra frame of retention does not push the cache over budget.

### 6.15 Occlusion re-measured after `--mesh-bin` — the cost is the walk, not the fill

§6.5 left occlusion opt-in and blamed the 1.1% cull rate on merged batches
having cell-wide boxes, with `--mesh-bin` named as the prerequisite. §6.7
shipped `--mesh-bin 1024`, so the pass was re-measured on the same build and
the same scene. The prerequisite did not fix it, and the reason is not the one
§6.5 assumed.

**Method.** Azahar, Goodsprings spawn (`spawn.txt` = `-73162.93 1312.435
8686.427 72.8 0`), `autoplay.txt` = `still`, 1800 frames, six 300-frame
windows. `occltrace.txt` now also logs the triangles *walked* and the time
split between the add phase and the pyramid build. The `frame_ms` column was
taken before the `dt` clamp was fixed (§2), so the occlusion rows are floors:
the true value is at least 250 ms, and the sound version re-measured at 252.77.

| Run | walked | rasterised | covered | `add` ms | `build` ms | `cpu_prepare_ms` | `frame_ms` | culled | tris |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| occlusion off | 0 | 0 | — | 0 | 0 | 2.79 | **14.20** | 0 | 160,481 |
| `occlmin` 300 (default) | 104,003 | 45,985 | 539/2304 (23%) | **209.19** | 0.15 | 215.91 | **≥250** | 9 | 156,777 |
| `occlmin` 5000 | 17,738 | 5,563 | 72/2304 (3%) | 33.31 | 0.15 | 42.07 | 70.09 | 0 | 160,481 |
| `occlmin` 100000 (terrain only) | — | 702 | — | ~15 | 0.15 | 17.92 | 35.73 | 0 | 160,481 |

**The pass is geometry-bound, not fill-bound.** 104,003 triangles walked cost
209 ms, which is **2.0 µs per triangle** on the ARM11. A host build of the same
`occlusion.c` at `-O2` costs 17.5 ns per triangle and is flat across grid
densities from 372 to 91,638 triangles, so the rasteriser's inner loop is not
the driver: the per-triangle work is three vertex fetches, three projections
and the bounding-box setup, and ARM11 VFP with no NEON prices that at ~1,600
cycles. The pyramid build is 0.15 ms and irrelevant.

**A 64x36 buffer needs at most ~2,300 triangles to cover every cell.** The
occluder set is 104,003, which is 45 triangles per pixel. That is the wrong
shape by two orders of magnitude, and it is why the header's original claim
("the occluder set is a few thousand triangles, so the whole pass is well under
a millisecond") was wrong by 200x.

**Raising the threshold does not rescue it.** `occlmin` 5000 cuts the walk to
17,738 triangles and the cost to 33 ms, but coverage collapses to 3% and the
cull count goes to zero: the coverage comes from the many small opaque meshes,
not from the few large ones. Terrain alone covers almost nothing, because the
camera sits at ground level looking at the horizon and the heightfield is
mostly below the view.

**The cull rate is still capped at 2.4%.** 9 meshes and 3,704 triangles out of
160,481. Two code paths cap it, both in `mesh_visible()`:

- `if (depth < radius) return true;` — a mesh whose bounding sphere contains
  the camera is drawn without the occlusion test. Terrain is one mesh per cell
  spanning 4,096 units, so it always takes this branch.
- `if (s_occ_built && !m->terrain)` — terrain is excluded from the test
  outright, because a hole in the ground is more visible than the triangles it
  saves.

So the 12.4% the offline model predicted needs terrain binned *and* the
short-circuit relaxed, which is converter work, not a runtime flag. §6.17
re-measured that ceiling cleanly on the current `--mesh-bin` build — 13.52% at
the spawn, up to 61.85% looking at the houses — and added the part this section
could not answer: single-triangle proxies reach none of it (0%).

**Verdict: not viable as built, and not viable if the rasteriser were free.**
2.4% of 160,481 triangles is ~3,700 triangles. Under the withdrawn §3.2
constant that would be ~1 ms of `gpu_ms`; under the current configuration the
per-triangle GPU cost is unknown (§1), so that figure is not usable either — but
the verdict does not depend on it: the pass costs 213 ms of CPU per frame to
save a few thousand triangles, which is two orders of magnitude past any budget
it could justify. The honest options are a per-cell occluder proxy of a few
hundred triangles plus terrain binning, or leaving the pass off and spending the
effort on the LOD meshes of §7.1.

**Rollback:** `occl.txt` absent is the default and costs nothing. The
`occltrace.txt` counters are diagnostic only.

### 6.16 The raster pass was not conservative, and the sound version culls nothing

§6.15 measured the pass as slow. It is also **unsound**: it can remove visible
geometry. Both halves of the test were conservative in the wrong direction.

**The bug.** `raster()` marked a coarse pixel when the triangle covered its
*centre*. `occ_box_hidden()` then expanded the candidate's screen rectangle
outward with `floor`/`ceil`, so the rectangle covers every pixel the box
touches, and treated each of those pixels as fully occluded. A box in the
uncovered part of a pixel was therefore culled although it is visible.

Reproduced on the host: a triangle at screen `x 32.4..32.6, y 18.4..18.7` at
depth 1000, and a box projecting to `x 32.05..32.15, y 18.05..18.15` at depth
2000–2001. The two do not overlap on screen; `occ_box_hidden()` returned true.

**The fix, and the direction that matters.** For an *occluder* the conservatism
has to under-estimate coverage: a pixel may only claim a depth when the
triangle covers all of it. The candidate rectangle, by contrast, is
over-estimated outward. Marking on mere overlap — the obvious "conservative
rasterisation" — would make it worse, not better, because it attributes the
depth to a pixel the occluder only partly covers. `raster()` now tests the four
corners of the pixel square, which is sufficient because both the triangle and
the square are convex.

**The sound version has no coverage.** Re-measured on the same build and scene:

| Rasterisation | covered | `occl_culled` | tris | `add` ms | `frame_ms` |
|---|---:|---:|---:|---:|---:|
| pixel centre (unsound) | 539/2304 (23%) | 9 | 156,777 | 209.19 | ≥250 |
| full coverage (sound) | **24/2304 (1%)** | **0** | 160,481 | 213.61 | **252.77** |

The sound row is the only one measured after the `dt` clamp was fixed (§2); the
unsound row's 250 ms was the clamp, so its true cost is unknown but at least
that. Both are far past any budget the pass could justify.

Coverage collapses by 22x and the cull count goes to zero, for the same 213 ms.
The reason is structural: **a pixel straddling the shared edge of two adjacent
triangles is covered by neither of them**, so every edge in the mesh leaves a
gap. A two-triangle wall that fills the screen covers 2,232 of 2,304 cells
(97%) — the missing 72 are the diagonal seam. A real cell has thousands of
edges, so the buffer is mostly holes.

**Verdict: the pass cannot be made both sound and useful at 64x36.** Recovering
the coverage needs union coverage rather than per-triangle coverage — rasterise
at N× resolution into a coverage mask and mark a coarse cell only when all N²
sub-samples are covered — which multiplies the fill and the memory by N² on top
of a pass that already costs 213 ms. The honest move is to keep it off and
treat it as blocked, not merely default-off: it is incorrect, and correcting it
removes the only thing it did.

**Tests:** `test_occlusion` is now 3,133 checks. Two are new and encode the
sound behaviour: a box on the seam between two triangles is not culled, and a
triangle covering part of a pixel does not mark it. The positive tests moved
their box off the seam, which is why they still assert a cull.

**Rollback:** `occl.txt` absent is the default and costs nothing.

### 6.17 The offline ceiling, and why single-triangle volumes save nothing

The harness lives in `tools/occlusion/` (`walk_oracle.py`, `ceiling_spawn.py`,
`ceiling_sweep.py`, `volume_sweep.py`) and reads `area.f3m` (F3M2 v5, 19,775,411 B,
19 entries, 625 meshes, 574,794 triangles — the `--mesh-bin 1024` build of §6.7) with
`tools/assets/f3m.py`. Run it from the repository root; `FNV_AREA_F3M` overrides the
asset path.

**It reproduces the runtime to the triangle.** The walk mirrors `mesh_is_occluder()` /
`f3m_occlusion_add_cell()`: 104,003 walked triangles against 104,003 in `occltrace.txt`
from the 1800-frame spawn run; 46,012 rasterised against 45,985 (+27, 0.06%: near-plane
and backface cases in float32).

**Ceiling: ideal two-level depth buffer 320×192, mesh granularity, candidate excluded**
(the rule below is not optional):

| yaw | tris | cover | mesh-saved |
|---:|---:|---:|---:|
| 0 | 81,608 | 45.6% | 12,070 (14.79%) |
| 45 | 94,030 | 46.5% | 14,545 (15.47%) |
| 72.8 (spawn) | 65,117 | 62.0% | 8,803 (13.52%) |
| 90 | 53,146 | 71.8% | 4,633 (8.72%) |
| 135 | 28,886 | 100% | 13,717 (47.49%) |
| 180 | 31,417 | 100% | 19,430 (61.85%) |
| 225 | 18,489 | 100% | 6,481 (35.05%) |
| 270 | 25,584 | 75.8% | 186 (0.73%) |
| 315 | 33,754 | 49.4% | 236 (0.70%) |

13.52% at the spawn and several times that looking at the houses: the ceiling is above
the 8% gate, so the direction is not a dead end.

**Single-triangle analytic volumes: 0%.** Greedy selection of up to 8 proxies from the
1,500 largest opaque non-flat triangles, exact 5-plane AABB test with ε = 1 world unit:
0 at the spawn, 362 triangles (0.38%) at yaw 45, 0 at every other yaw.

**Why the gap is structural.** A render mesh's AABB diagonal at the spawn is p25 259,
p50 513, p75 983, p90 1,331, max 6,061 world units, while the nearest surface over its
screen rectangle is made of a median of 18 triangles (p90 47, max 54). One triangle's
shadow is a narrow wedge; a 500-unit AABB does not fit inside it. Reaching the ceiling
needs a **merged coplanar convex polygon** (~18 triangles at the median), which is §6
exporter work, not the hand-picked quads of `PLAN-occlusion.md` §4.

**Decision.** Hand-picked quads are skipped: 0% is measured, not assumed. The last
cheap step is the same harness with conservative coplanar-merge proxies (area coverage
checked, no hole filling), gated at **8% saved triangles at the spawn**; if the merge
does not reach it, stop and go back to LOD and spatial granularity.

**The merge was run and the gate failed: 0.00% at the spawn.** `merge_sweep.py` unions
triangles that share an edge *on welded world positions* (the F3M meshes are batched, so
adjacent triangles do not share vertex indices; keying on indices leaves 88% of the
components as single triangles), accepts a component only when `sum(triangle areas)`
equals the 2D hull area within 0.5% **and** a grid sample of the hull interior lands on
real triangles, then builds the volume from the hull plane plus one plane per hull edge.

| yaw | ceiling | merge, 8 proxies | merge, 32 proxies |
|---:|---:|---:|---:|
| 0 | 14.79% | 0.00% | 0.00% |
| 45 | 15.47% | 0.00% | 0.00% |
| **72.8 (spawn)** | **13.52%** | **0.00%** | **0.00%** |
| 90 | 8.72% | 0.01% | 0.01% |
| 135 | 47.49% | 3.33% | 3.33% |
| 180 | 61.85% | 17.50% | 17.50% |
| 225 | 35.05% | 24.57% | 24.57% |
| 270 | 0.73% | 0.00% | 0.00% |
| 315 | 0.70% | 0.00% | 0.00% |

The budget is not a lever: 8, 16 and 32 proxies give the same number, because the greedy
saturates on the first to fifth proxy. A full turn at the spawn is 11,012 / 386,914 =
**2.85%**, below the gate. Relaxing the constraints does not rescue it: `MIN_HULL_AREA`
25 units² with a 5,000-candidate pool gives 0.58% at the spawn, and a union of 128
volumes (every AABB corner covered by some volume) gives 0.35%.

**Why the ceiling is unreachable this way.** The ceiling is delivered by *per-pixel
unions* of occluders, not by one convex surface. Worked case at the spawn: a 272-triangle
mesh with a 34×8 px rectangle is hidden by a single triangle covering x 46–74, while its
AABB needs x 47–82 — the box pokes 8 px past one edge and the remainder is covered by
other geometry. No single wedge contains it, and neither does the union: the merge
accepts 674 of 43,597 components (94% rejected as non-convex or holed, because real walls
have windows and openings), so the proxy set does not tile the screen, while the ceiling
buffer is built from 45,835 triangles covering 62% of it.

**Outcome: the gate is not met (0.00% at the spawn), so the occlusion direction is
closed and the §6 exporter is not built.** The mechanism is not useless — facing the
houses it takes 17.5–24.6% against a 35–62% ceiling — but where the player starts it
takes nothing, while the cost (per-frame merge or a sidecar, proxy lifetime, tests) is
paid everywhere. Priority returns to LOD and spatial granularity, as the early stop
already said.

**Methodology that must not be repeated.** A ceiling estimate must exclude the
candidate from the depth buffer by owner mesh/triangle. Testing a mesh against its own
depth gives a false zero: the first version reported 0.46% instead of 13.52%.

**Limits.** One camera position per yaw, no street walk, interiors or cell edges; LOD
cull, the small-prop rule and draw-list overflow are not modelled. The spawn view here
is 65,117 opaque / 135,100 all triangles against 160,481 in this report — a different
build and LOD carpet; compare percentages, not absolute counts.

### 6.18 LOD measured: 11.23% at a realistic switch, and the component defect is fixed

The plan's 34% was arithmetic on projected-size bands. `tools/lod/` now runs the real
optimizer on the geometry the runtime draws and measures what it actually achieves.
Input: the four FULL cells resident at the spawn (`cell_-18_0`, `cell_-17_0`,
`cell_-18_1`, `cell_-19_0`), 179 opaque meshes, 125,137 triangles.

**The optimizer saturates at ~72%.** Asking for ratio 0.15 yields 0.282; 0.30 yields
0.314; 0.50 yields exactly 0.500. A five-step ladder down to 8 px is not reachable with
`max_error_ratio` 0.05 and the locked edges.

**"61.9% is triangle soup" was a counting artifact.** The figure depends entirely on
which connectivity is meant, and the two differ by an order of magnitude:

| connectivity | soup (median component ≤4) | solid | components |
|---|---:|---:|---:|
| render indices (what the GPU sees) | 101 meshes, 77,496 tris (**61.9%**) | 78 meshes, 47,641 tris | 26,295 |
| welded positions (what `_build_topology()` sees) | 8 meshes, 5,982 tris (**4.8%**) | 171 meshes, 119,155 tris | 2,414 |

Render indices split a surface at every UV and normal seam. The optimizer welds
coincident positions first, so by its own topology only 4.8% is soup. Simplifying the
welded-solid set at ratio 0.50 gives −47.6%, against −19.0% under the index-based
classification.

**The optimizer used to delete whole components; that is now fixed.** At ratio 0.5,
1,120 of 26,244 original components (4.3%) had no simplified surface within 5 wu.
`cell_-18_0/72` lost 18 components of 13–30 triangles and its z extent shrank from
8091.5–8389.0 to 8091.5–8358.0. `preserve_bbox` hid this: bounds and area looked right
while the piece was gone. The cause was that `boundary_edges` are locked only when
`protect_regions=("outer_silhouette",)`, which is not the default.

Two mechanisms replace the threshold tuning that was tried first:

1. **Structural guard** — `collapse_kills()` / `collapse_is_safe()` count the triangles a
   collapse would remove and reject the operation if it would destroy a component's last
   triangle. The check runs before the geometry is mutated.
2. **Quality gate** — `_components_lost()` samples each original component's triangle
   centroids against the simplified surface with a tolerance of 1% of the mesh diagonal.
   A failure returns the whole mesh unchanged (`stats["fallback"] = "component coverage"`).

`protect_small_components` now defaults to 4, so components of up to four triangles are
preserved outright. The value was not fitted to Goodsprings; 8 and 30 were rejected as
tuning.

| measure at ratio 0.5 | lost |
|---|---:|
| welded components, gate tolerance (1% of diagonal) | **0 of 2,100** |
| welded components, strict 5 wu | 1 of 2,100 (5.97 wu against a 12.64 wu gate tolerance) |
| render-index components, strict 5 wu | 677 of 24,364 |

The third row is not a defect: a render-index component is a part of a welded component
cut by a seam, and it is covered by the same surface. The optimizer works on welded
topology, so the gate's contract is the first row. 37 of 179 meshes stay at full
geometry — not simplifiable, or rejected by the gate. Missing the target ratio is a
normal result, not a reason to weaken the protection.

**Savings in submitted triangles, counted from the actual output meshes** (including
every fallback; 498,488 triangles over 10 cameras, LOD applied to FULL only). The
optimizer's real output at ratio 0.50 is 125,137 → 65,035 (−48.0%):

| scenario | 10 cameras | spawn |
|---|---:|---:|
| every FULL mesh simplified | −48.59% | −48.27% |
| 100 px switch | −29.69% | −32.62% |
| 50 px switch | −20.50% | −17.41% |
| 20 px switch | −11.23% | −9.33% |

The per-camera spread at a 20 px switch is wide: yaw 0 −18.68%, yaw 45 −18.40%, yaw 90
−4.86%, yaw 135 −1.53%, yaw 180 −2.63%, yaw 225 and 270 exactly 0.00%, yaw 315 −2.42%,
pitch −20 −18.43%, spawn −9.33%. The average hides that half the directions gain almost
nothing.

**Pixel budget** (a 1000 wu object at the switch distance): 100 px → p90 0.82 px, max
2.51 px; 50 px → 0.41 / 1.26; 20 px → 0.16 / 0.50; 8 px → 0.07 / 0.20. The 0.5–1 px
budget is met only at a 20 px switch, where the saving is 11.23%. Silhouette IoU p50
0.848, p10 0.673, min 0.408, and no mesh collapsed on every axis. The silhouette metric
itself needed three fixes: both variants are projected in the source frame (each used to
normalise by its own bounds, so a shrunken section stretched back), coverage is
conservative (a pixel counts on contact, not by centre), and an axis where the source
covers under 2% of the frame is skipped as uninformative. Before those fixes a flat mesh
reported IoU 0.000 — a rasterisation artifact, not a geometry defect.

**Outcome: LOD on the current merged FULL batches is not accepted.** The 15% gate is
missed (−11.23% over 10 cameras, −9.33% at spawn at a 20 px switch), and the limit is
structural: material batching merges pieces that need different detail into one mesh, so
granularity blocks the win the same way it blocked occlusion. Sidecar and runtime are
deferred, not blocked by a defect. `docs/PLAN-lod.md` §4.7 records the conditions for
returning; simplifying source models before material batching is a separate, unstarted
task.

**Tools:** `tools/lod/dedup_probe.py`, `bin_probe.py`, `optimizer_probe.py`,
`quality_probe.py`, `soup_probe.py`, `savings_probe.py`, `actual_savings.py`,
`lodlib.py`. The optimizer probes need numpy, so run them with `py -3`; the rest run
under `python`.

---

## 7. What is not done, and why

| Contract item | State | Reason |
|---|---|---|
| Shader variants | specified, not shipped | each variant changes lighting or output semantics; needs a pixel and timing A/B. See `docs/RENDERING.md` §1.1 |
| Per-object LOD levels | measured, not accepted | `lod_select.c` is written and unit tested but never called: F3M stores one mesh per object, so there is no variant to switch to. The real optimizer removes 48.0% of the geometry, but at a 20 px switch that is −11.23% of submitted triangles over 10 cameras and −9.33% at the spawn, against a 15% gate. The component-deletion defect is fixed (0 of 2,100 welded components lost at the gate tolerance, §6.18). `docs/PLAN-lod.md` §4.7 |
| HLOD runtime support | not started | offline HLOD exists in `tools/niflod`; the runtime has no impostor shader |
| Occlusion / PVS | closed, not shipped | the software pass was unsound and, corrected, culls 0 for the same 213 ms (§6.15–§6.16); the offline ceiling is 13.5% at the spawn but single-triangle volumes save 0% and the conservative coplanar merge saves 0.00% at the spawn, 2.85% over a full turn (§6.17); the ceiling needs per-pixel unions, which is the raster pass |
| `--mesh-bin` re-convert | shipped | −59,960 triangles for +79 draws, −15.7 ms of frame time (§6.7) |
| `--mesh-bin 2048` | measured, rejected | −33 draws for +24,096 triangles, +6.3 ms (§6.9) |
| Character pose cache + throttle | shipped | −6.8 ms of frame time, 54% fewer skinned vertices (§6.8) |
| Seconds-based pose rate + influence budget | shipped | no effect at the spawn, all 6 actors are inside 2,500 units (§6.8) |
| GPU character skinning | not started | the remaining 5.4 ms is the four-influence blend itself (§6.8) |
| Double-buffered submission | implemented, no gain | citro3d's command buffer is single, so the CPU cannot build ahead; buffers are doubled and ready for the real fix (§6.12) |
| Move culling/skinning/upload before `C3D_FrameBegin` | shipped | `frame_ms` 57.35 → 53.27, `cpu_submit_ms` 9.97 → 5.85; under the §1 software config the GPU became 88% of the frame (§6.13 — not comparable to the current config) |
| Deferred texture/geometry free | shipped | the free still assumed `SYNCDRAW` and could release buffers the GPU was reading; now one frame late (§6.14) |
| Pip-Boy notification redraw bypass | shipped | a 150-frame toast forced 149 full 8.22 ms rasters; the bypass was unnecessary, `ui_draw_ms` 5.29 → 1.26 (§6.10) |
| Pip-Boy software rasteriser | not started | 8.22 ms per 320×240 redraw, 107 ns/pixel; now only 20 redraws per 300 frames (§6.10) |
| Resolution scaling / overdraw / texture bandwidth | ruled out in the software path | 1/16 the pixels changed `gpu_ms` by 0.00 ms (§6.11); not re-tested with hardware shaders |
| Vertex-shader tuning | ruled out in the software path | forcing the cheap shader changed `gpu_ms` by +0.09 ms (§6.11); not re-tested with hardware shaders |
| Vertex deduplication | measured, dropped | full-attribute dedup removes 4.1% of vertices and no triangles; 405 of 625 meshes gain nothing (§6.11) |
| `--mesh-bin 512` | measured, blocked | −6.55% spawn triangles for +94 draws, but `cell_-18_0` needs 261 meshes against the 192 cap (`docs/PLAN-lod.md` §3.2) |
| Async prefetch | not started | needs a worker thread and a double-buffered parse path |
| Projectile budget enforcement | module exists, unused | no game path spawns projectiles |
| LOD distance cut as default | measured, opt-in | needs fog on by default before the horizon stays filled (§4.8) |
| New 3DS hardware A/B | not run | no hardware in this environment |
| 30-minute soak | not run | Azahar runs were 1800 frames (~85 s of emulated time) |

### 7.1 Where the next frame actually comes from

**Blocked until P0-0 is re-measured.** The 0.294 µs/triangle figure (§3.2) is
the §1 software renderer's; under the current configuration the same frame
reports `gpu_ms` 0.25, which is a timer floor, not a GPU cost. Neither the GPU
share nor triangles-per-millisecond is therefore known for the current run: the
old table (60 fps ≤ 23,000, 30 fps ≤ 79,600 triangles) is withdrawn, and the
"New 3DS is 1.32x faster per triangle → ~35.7 ms" arithmetic built on it goes
with it. Re-measure `baseline_frame_ms` and `gpu_ms_per_triangle` in one run
with hardware shaders, and use the model only as a filter:

    saved_triangles >= (0.05 * baseline_frame_ms + added_cpu_ms) / gpu_ms_per_triangle

Until that denominator is real, judge occlusion work in **saved triangles**
(`PLAN-occlusion.md` §4), not in milliseconds. The qualitative levers do not
depend on the constant, and the honest options are:

- **Fog on by default**, then `lodfar.txt` becomes safe and buys 7,100.
- **Mesh LOD** — measured, not accepted (§6.18). The runtime MVP would be full + one
  simplified geometry per mesh in a compact sidecar, and `lod_select.c` already exists
  and is unit tested but is never called. The real optimizer was run on the resident
  FULL geometry: it saturates at ~72%, and by its own welded topology only 4.8% of that
  geometry is soup it cannot simplify (the 61.9% figure counted render indices and split
  surfaces at every UV seam). The component-deletion defect is fixed — 0 of 2,100 welded
  components lost at the gate tolerance. Savings counted from the actual output meshes
  are 48.0% of the geometry, but **11.23% of submitted triangles over 10 cameras and
  9.33% at the spawn at a 20 px switch**, against a 15% gate. Sidecar and runtime are
  deferred; `docs/PLAN-lod.md` §4.7 records what has to change first.
- **Occlusion / PVS** — closed, not shipped. The software raster pass is closed
  (§6.15–§6.16). The offline model (§6.17) found a real ceiling — 13.5% of the spawn,
  up to 62% looking at the houses — but single-triangle volumes save 0%, and the
  conservative **coplanar-merge** proxy that was supposed to reach it saves **0.00% at
  the spawn** (2.85% over a full turn, 17.5–24.6% only when facing the houses). The
  ceiling is delivered by per-pixel unions of occluders, which is the raster pass
  itself, so no cheap analytic proxy reproduces it. The gate was 8% at the spawn; it
  was missed. The old "5% of a 53 ms frame is ~9,000–12,500 triangles" used the
  withdrawn 0.294 µs constant — recompute it from the new baseline before choosing a
  target.
- **Vertex deduplication** — measured and dropped. 1.18 verts/tri against an
  ideal 0.5 looked like the cheapest triangle-side win, but merging on the full
  GPU attribute tuple removes only 4.1% of the vertices and no triangles
  (§6.11). The 42% figure counts positions, not removable vertices.
- **`--mesh-bin 512`** — measured and blocked. It would cut submitted triangles
  by 6.55% at the spawn for +94 draws, but `cell_-18_0` needs 261 meshes against
  `F3M_MAX_MESHES` 192, so the cell would not load at all
  (`docs/PLAN-lod.md` §3.2).

Everything else on the list above is already saturated: the vertex shader
(§3.1), the sub-pixel cull (§4.4), backface culling, and the Pip-Boy raster
(§4.6) all measured at or near zero.

**The CPU side is no longer saturated, and it is not draws.** §6.6 prices a draw
call at 3.4 µs on the console, so even the 207-draw submission after §6.7 is
0.7 ms. The CPU cost was `draw_characters()` at ~5 ms — CPU skinning of every
visible actor every frame — and §6.8 cut it to ~2.2 ms, then §6.13 moved the
skinning itself out of the frame. What is left of the actor cost is 1.85 ms of
draw submission for 6 actors, which is 77 µs per character mesh and therefore
per-mesh state setup, not the blend.

---

## 8. Acceptance gates

The pass is accepted for a profile only when all of these hold on New 3DS:

1. `perf:` lines carry a build ID and a baseline ID that match the recipe pack.
2. `fps_1pct_low` improves or stays flat in Goodsprings centre.
3. `linear_free` stays above 1.5 MiB (the streaming reserve) and `vram_free`
   stays above the 768 KiB renderer reserve (`F3M_TEX_VRAM_RESERVE`).
4. `perf_summary` shows a flat linear delta over 30 minutes.
5. No visual regression in: sky, LOD ring, alpha cutouts, normal maps, doors,
   interiors, Pip-Boy, top-screen HUD.
6. Any change that claims a draw-call win must show it in `texbind` and
   `state_changes`, not only in `draws`.
7. Every run records the Azahar configuration it ran under (`use_cpu_jit`,
   `graphics_api`, `use_hw_shader`, `resolution_factor`, `use_vsync`,
   `frame_limit`) next to the numbers. Numbers from different configurations
   are not comparable and must not be mixed in one table (§1, §3.2, §7.1).

Gate 6 is new and comes directly from §4.1: the sort reduced neither counter,
so it does not ship on. Gate 7 is new and comes from §1: the 53.27 ms baseline
and the 14.20 ms one were measured under different renderers, and the report
mixed them for half a day.

### 8.1 Commands for the hardware run

```text
# clean the debug switches first
del H:\3ds\fnv\*.txt

# baseline: sorting off (the default)
echo. > H:\3ds\fnv\maxframes.txt
echo 1800 > H:\3ds\fnv\maxframes.txt
# run, copy fnvplat.log and events.log

# sorted: opt in
echo. > H:\3ds\fnv\sort.txt
# run again, same route and frame count
```

Compare the `perf:` lines field by field. `texbind` and `state_changes` are
the sorting result; `fps_1pct_low` and `worst_ms` are the frame-time result.

---

## 9. Rollback summary

| Change | Rollback |
|---|---|
| Material sorting | remove `sort.txt` (default is off) |
| Texture retention | remove `texretain.txt` (default is off) |
| Screen-space cull | `lodpx.txt` with a large value |
| Perf report | remove the call sites; legacy log lines are independent |
| Physics budgets | `physics_config_default()` unchanged; call `physics_config_for_budget()` only where a profile is chosen |
| Log buffer | revert `plat_vlog()` to the 512-byte stack buffer (the perf line will truncate again) |
| Test Makefile | revert the `save_npc.c` addition (the suite then fails to link again) |

No source asset, recipe or format version was changed by this pass. F3M stays
at v5, G5M at v3, W5M at v1.

---

## 10. 2026-11-13 recovery measurement

The last pre-recovery SD log (build `2026-11-12T22:55:14Z-5b519dd5cf4a`)
reported 3.9 fps / 253.37 ms / `cpu_prepare` 221.52 ms. The repository build
that already existed before the recovery (`2026-11-13T00:58:04Z-cc1a0ac9f405`)
and the recovery build (`2026-11-13T17:42:43Z-076ec146675d`) both report
65.2 fps / 15.35 ms / `cpu_prepare` 2.83 ms on the same still camera. The late
pose-cache and prepare/submit split had already removed the bottleneck; the
recovery changes are correctness fixes.

Azahar, 100% CPU clock, 1800 frames, `perf_summary`:

| Build | Mode | avg fps | avg ms | worst ms | cpu_prepare ms | draws | tris |
|---|---|---:|---:|---:|---:|---:|---:|
| `22:55` (SD) | still | 3.9 | 253.37 | 281.32 | 221.52 | 207 | 160481 |
| `00:58` (repo) | still | 65.2 | 15.35 | 50.75 | 2.83 | 207 | 160481 |
| `17:42` (new) | still | 65.2 | 15.35 | 50.75 | 2.83 | 207 | 160481 |
| `17:49` (final) | still | 65.0 | 15.38 | 50.75 | 2.83 | 207 | 160481 |
| `17:53` (final) | still | 65.0 | 15.38 | 50.75 | 2.84 | 207 | 160481 |
| `17:42` (new) | forward | 105.8 | 9.45 | 121.90 | 0.73 | 71 | 85967 |
| `17:42` (new) | combat | 135.7 | 7.37 | 52.87 | 0.62 | 144 | 119887 |

Still detail: `cpu_draw 6.72`, `cpu_submit 6.20`, `cpu_world 3.24`,
`cpu_actors 1.91`, `physics 5.06`, `gpu_proc 6.21`, `chars 6`,
`char_verts 5440`, `char_skinned 1025`, memory delta 0. Forward loads one new
cell's assets at frame ~1559 (linear −244 KiB, VRAM −34 KiB), then flat.

These are emulator numbers. They do not prove New 3DS timing, and the 30 fps
target is not claimed as reached on hardware. Full hashes and the audit log
are in `build/audit/2026-11-13-baseline/REPORT.md`.

The follow-up `collision_raycast()` pass adds a static-world ray to every shot.
On build `2026-11-13T18:13:31Z-9a896d1c8eaa` the still run is unchanged
(65.2 fps / 15.35 ms) because nobody shoots, while the combat autoplay reports
124.1 fps / 8.06 ms with 30 `target=world` (29 terrain + 1 shape) and 3
`target=npc` hits. The ray walks the cell grid, tests oriented boxes and
triangle meshes, then marches the terrain heightfield up to the nearest shape.
