# Runtime event log

Status: **implemented**, 2026-11-11.

`<game root>/events.log` (normally `sdmc:/3ds/fnv/events.log`) is a second,
machine-readable trace written next to the human-readable `fnvplat.log`.  It
answers three questions without parsing prose:

1. what happened, in which order;
2. which subsystem/asset did it;
3. how much linear memory, VRAM and heap it cost.

The log is truncated when a run starts and is flushed after every streaming,
GPU and error event, so a crash still leaves the last events on the SD card.
The human `fnvplat.log` remains the place for free-form diagnostics; this file
is for timelines and resource attribution.

## Format

One event per line:

```text
t=<elapsed ms> f=<frame> cat=<CATEGORY> event=<name> key=value ...
```

Example:

```text
t=26822 f=240 cat=PERF event=frame fps=22.6 update_ms=0.03 draw_ms=1.70 ...
t=25789 f=216 cat=GPU event=texture_import path=textures/... \
    w=64 h=64 fmt=12 bytes=2720 where=linear cache_vram=4192160 \
    cache_linear=2099264 vram_free=977152 linear_free=5002240
t=...    f=... cat=STREAM event=cell_loaded name=-17_2 meshes=51 \
    gpu_bytes=1835424 ms=152.0 linear_free=7642496
```

Values never contain spaces; paths use `/`.  Unknown keys may be added later,
so consumers should ignore keys they do not know.

## Categories

| Category | Contents |
|---|---|
| `BOOT` | build id, root, selected mode, log open/close |
| `STREAM` | world/scene metadata, cell load start/finish/failure, stream ring center changes, cell unload, door transitions (game path) |
| `GPU` | texture import (VRAM/linear choice, bytes, cache totals, free memory), texture cache collection |
| `MEM` | periodic `linear_free` / `vram_free` / `heap_used` / `heap_free` / `app_free` samples and texture-cache totals |
| `UI` | reserved for HUD/Pip-Boy counters (also present in `PERF`) |
| `PHYSICS` | body count per scene; per-frame bodies/awake are in `PERF` |
| `SAVE` | save/load/delete commands and physics-save size |
| `INPUT` | reserved for input/pause transitions |
| `ERROR` | failed load, failed transition, bad command, queue overflow |
| `PERF` | 60-frame heartbeat: FPS, update/draw time, draw calls, triangles, meshes, culled meshes, resident cells/LODs, texture count, HUD quads/glyphs, physics body counts, memory snapshot |

## Resource attribution

- **Cell geometry**: `event=cell_loaded` includes `gpu_bytes`, the sum of every
  mesh's vertex buffer (`vertex_count * vertex_stride`) plus index buffer.
  `event=cell_unload` reports the same before the buffers are retired.
- **Textures**: `event=texture_import` reports the imported block size, whether
  it went to VRAM or linear memory, and the running cache totals.  The renderer
  keeps a 4 MiB VRAM texture budget plus a 768 KiB reserve so the render target,
  depth buffer and next upload always fit; above the budget textures fall back
  to linear memory.
- **Draw chunks**: meshes larger than 8192 triangles are submitted as several
  index ranges (`event=mesh_chunks`).  Meshes with more than 32767 vertices,
  and transparent meshes with more than 16384 triangles, are skipped by
  default (`event=mesh_skipped`); the dense plant batches in that class were
  the trigger for a driver fault.  `bigmeshes.txt` opts them back in for
  hardware A/B runs.
- **Memory pressure**: every heartbeat carries `linear_free`, `vram_free`,
  `heap_used`, `heap_free` and `app_free`.  `event=texture_cache` adds the
  current VRAM/linear texture totals and the number of deferred geometry frees.
- **Physics**: scene loads log `bodies`, heartbeats log `bodies`/`awake`.
- **Pip-Boy/HUD**: heartbeats log HUD quads/glyphs; the existing
  `pipboy:`/`topui:` lines in `fnvplat.log` carry the detailed timings.

## Analysing a run

Copy `events.log` from the SD card and run:

```bash
python tools/eventlog/analyze.py events.log
python tools/eventlog/analyze.py events.log --tail 60
python tools/eventlog/analyze.py events.log --json report.json
```

The summary shows minimum free linear/VRAM, peak heap, average/min FPS, worst
update/draw time, the slowest cell loads with their GPU bytes, texture
VRAM/linear totals and fallbacks, all errors, and the last events (the crash
context).

## Debug switches

All optional files live in `sdmc:/3ds/fnv/`:

| File | Effect |
|---|---|
| `notopui.txt` | do not draw the top-screen HUD (updates still run) |
| `nopipboy.txt` | do not draw the lower-screen Pip-Boy |
| `nocollect.txt` | never free unused textures (streaming A/B) |
| `nonormal.txt` | disable normal maps / bump mapping |
| `nodetail.txt` | disable terrain detail maps |
| `notex.txt` | draw textured meshes as `REPLACE(TEXTURE0)`, no lighting |
| `noalpha.txt` | force alpha test and blending off |
| `noatest.txt` | keep blending, disable alpha test |
| `noatestblend.txt` | keep alpha test but disable blending for alpha-tested meshes |
| `atestopaque.txt` | draw alpha-tested cutouts in the opaque (depth-writing) pass |
| `transdepth.txt` | transparent pass writes depth (diagnostic for driver faults) |
| `noeffects.txt` | skip unlit transparent effects/glows |
| `notransuntex.txt` | skip untextured transparent meshes |
| `allopaque.txt` | draw all transparent geometry in the opaque pass |
| `bigmeshes.txt` | draw meshes with more than 32767 vertices (off by default) |
| `notrans.txt` | skip the transparent pass |
| `nocull.txt` | disable per-mesh culling |
| `nostate.txt` | disable the redundant-state cache |
| `nomip.txt` / `mips.txt` | force / allow mip level 0 only |
| `batchcolors.txt` | flat per-mesh colour to identify a batch |
| `drawtrace.txt` | log every mesh draw (last line before a hang) |
| `loadtrace.txt` | log every cell-load phase |
| `texrefs.txt` | log texture refcount changes |

## Why the log is buffered

The event buffer is 16 KiB.  It is flushed when full, after every
`STREAM`/`GPU`/`ERROR`/`SAVE` line, and by the 60-frame heartbeat.  This keeps
the SD card out of the inner loop while still bounding data loss on a crash to
the current frame.  Event-log calls are no-ops until `event_log_init()` runs,
so renderer/asset code can call them unconditionally.
