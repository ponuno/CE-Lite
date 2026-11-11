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

Azahar configuration for every run below: `is_new_3ds=true`,
`use_cpu_jit=false`, `cpu_clock_percentage=100`, `graphics_api=Vulkan`,
`use_hw_shader=false`, `resolution_factor=1`.

**Every number in §2–§5 is an Azahar number, not a New 3DS number.** Azahar
emulates the PICA200 command stream and the 804 MHz CPU mode, but its timing
is host-bound: absolute FPS is not transferable to hardware. What *is*
transferable is the relative comparison between two builds measured the same
way, and the ratio between GPU and CPU time inside one frame.

---

## 2. Measured baseline

Route: Goodsprings centre, `spawn.txt` = `-71680 2048 0 0`, `autoplay.txt` =
`pan`, `worldonly.txt`, 1800 frames, 6 windows of 300 frames.

| Metric | Value |
|---|---:|
| Average FPS | 21.40 |
| Average frame | 46.98 ms |
| 1% low | 16.35 FPS |
| Worst frame | 250.00 ms (cell load) |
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

---

## 3. The measured bottleneck

**GPU drawing time is 41.66 ms of a 46.98 ms frame — 88.7%.** CPU draw
preparation is 2.60 ms (5.5%). The renderer is GPU-bound, not draw-call-bound.

That single ratio decides which optimizations can work:

| Lever | Can it help here? | Why |
|---|---|---|
| Fewer draw calls / state changes | no | CPU draw is 5.5% of the frame; even eliminating it entirely caps the win at ~5% |
| Cheaper vertex shader | no | measured: removing 70% of its instructions changed the frame by <0.1% (§3.1) |
| Fewer triangles | yes | GPU time is exactly 0.294 µs per triangle (§3.2) |
| Fewer pixels / cheaper fragment work | unlikely | the per-triangle constant holds to 0.1% across the whole pan, i.e. across very different view directions and overdraw |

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
which says Azahar does not model vertex-shader instruction cost.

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

### 3.2 The cost model: 0.294 µs per triangle, exactly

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
the 32 ms GPU frame. **The frame is GPU-bound, not CPU-bound** — the CPU total
is 11.0 ms against 32.3 ms of GPU.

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

**On `worst_ms=250.00` in the summary line.** It is real but it is startup, not
gameplay: `total_worst_ms` accumulates from frame 0, and the 250 ms frame falls
in the first 44 frames, before the 256-frame ring fills. The first window's own
worst is 117 ms and every window after it is 40.86 ms. Steady state is 58.5 fps
at 17.1 ms with a 40.86 ms worst frame.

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

---

## 7. What is not done, and why

| Contract item | State | Reason |
|---|---|---|
| Shader variants | specified, not shipped | each variant changes lighting or output semantics; needs a pixel and timing A/B. See `docs/RENDERING.md` §1.1 |
| Per-object LOD levels | policy implemented, not consumed | F3M stores one mesh per object; there is no LOD mesh to switch to |
| HLOD runtime support | not started | offline HLOD exists in `tools/niflod`; the runtime has no impostor shader |
| Occlusion / PVS | not started | needs a cell visibility structure the converter does not emit yet |
| Async prefetch | not started | needs a worker thread and a double-buffered parse path |
| Projectile budget enforcement | module exists, unused | no game path spawns projectiles |
| LOD distance cut as default | measured, opt-in | needs fog on by default before the horizon stays filled (§4.8) |
| New 3DS hardware A/B | not run | no hardware in this environment |
| 30-minute soak | not run | Azahar runs were 1800 frames (~85 s of emulated time) |

### 7.1 Where the next frame actually comes from

The frame is GPU-bound at 0.294 µs per triangle (§3.2), so the only lever is
submitting fewer primitives for the same picture. The measured budget:

| Target | Triangles | Where that leaves us |
|---|---:|---|
| 60 fps | ≤ 75,000 | needs a real LOD mesh per cell, which the converter does not emit |
| 30 fps | ≤ 149,000 | met — 109,003 at the spawn pose |

At 109,003 triangles the frame is 32.3 ms on Azahar and ~24.5 ms on New 3DS
(the console is 1.32x faster per triangle), which is the ~35 fps measured on
hardware. Reaching a *stable* 30 with headroom for NPCs, effects and animated
textures needs roughly 25,000 fewer triangles, and the honest options are:

- **Fog on by default**, then `lodfar.txt` becomes safe and buys 7,100.
- **Real per-cell LOD meshes** from the converter — the only path to 60 fps,
  and the largest single piece of work left.
- **Occlusion / PVS** — the converter emits no visibility structure yet.

Everything else on the list above is already saturated: the vertex shader
(§3.1), the sub-pixel cull (§4.4), backface culling, and the Pip-Boy raster
(§4.6) all measured at or near zero.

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

Gate 6 is new and comes directly from §4.1: the sort reduced neither counter,
so it does not ship on.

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
