# Plan: Jolt, animated textures, OpenDSP, ARM11 cores

Status: **plan only**, 2026-11-12. Nothing in this document is implemented yet.

This plan covers the four subsystems requested after the gameplay steps 1-5:

1. Full physics migration to Jolt.
2. Animated textures.
3. OpenDSP audio with the original game sounds.
4. A core layout that uses every available ARM11 core.

The four are coupled. Jolt and the audio mixer both want worker threads, and
animated textures want a per-frame material update that must not fight the
renderer for the main thread. The core layout (4) is therefore a prerequisite
for (1) and (3), and should land first.

---

## 0. Current state

| Area | Today | File |
|---|---|---|
| Physics | Custom impulse solver, 4285 lines, 39 bodies in the Goodsprings slice | `physics*.c` |
| Audio | **None.** No `ndsp`, no `csnd`, no sound at all | — |
| Threads | One worker: the F3M prefetch thread | `render_f3m.c:1593` |
| Cores | `os_cpu_count()` returns 2; the prefetch worker is pinned to **core 1** | `os_3ds.c:178` |
| Materials | Static UVs, one texture per material | `render_f3m.c` |

Two facts drive the whole plan:

- **The prefetch worker runs on core 1.** On both Old and New 3DS core 1 is the
  system core. A worker there competes with the OS and can be starved for long
  stretches. This is the leading suspect for the two unexplained hangs seen at
  frames ~720 and ~731 (`cell_load_begin` followed by a 484 ms read and then no
  further frames). Moving it is the first fix, not a later optimisation.
- **`os_cpu_count()` under-reports.** A New 3DS application may use cores 0, 2
  and 3. Core 1 stays with the system. The current code uses 0 and 2 and leaves
  3 idle.

---

## 1. Core layout (do this first)

### 1.1 Target assignment

| Core | Owner | Work |
|---|---|---|
| 0 | Main thread | Input, gameplay, NPC update, render submission, GPU command buffer |
| 2 | Stream worker | SD reads, decompression, mesh/texture staging, prefetch queue |
| 3 | Simulation worker | Jolt step, NPC pathing, animated-texture material update |
| 1 | System | Never touched |

The DSP does audio mixing, so audio costs no ARM11 time beyond feeding voices.

### 1.2 Job system

A single `jobs.c` with a fixed worker pool replaces ad-hoc `os_thread_start`
calls. Requirements:

- One worker thread per core, created once at boot, never joined.
- A small lock-free ring per worker for submitted jobs.
- A `jobs_wait(group)` barrier the main thread can block on with a timeout, so a
  stuck worker degrades to a slow frame instead of a hang.
- A frame-scoped arena so a job never allocates from the heap.
- Per-job deadline accounting written to `event_log` so a starving core is
  visible in the log rather than inferred from a freeze.

### 1.3 Ordering contract

The renderer must never read data a worker is still writing. The existing
prefetch handshake already has this shape (`prefetch_worker` /
`prefetch_take`); the job system generalises it:

```
worker:  produce into slot  ->  publish (release store)
main:    acquire load       ->  consume     ->  recycle slot
```

GPU upload stays on the main thread. Workers only produce CPU-side buffers.

### 1.4 Acceptance

- Prefetch worker moved off core 1.
- A 30-minute run with no frame gap above 250 ms.
- `event_log` shows per-core busy time; core 3 is not idle.

---

## 2. Jolt physics

### 2.1 Why Jolt and not more custom code

The custom solver is 4285 lines and still has no continuous collision, no
constraints, no ragdolls and no stable stacking. Jolt provides all four and is
already used by shipped games on constrained hardware. The migration is worth it
because ragdolls and constraints are exactly what NPC death and doors need next.

### 2.2 Port constraints

Jolt is C++11/17 and assumes a hosted environment. On devkitARM:

| Requirement | Action |
|---|---|
| No exceptions, no RTTI | `-fno-exceptions -fno-rtti` for the Jolt objects only |
| No SSE | `JPH_USE_SSE*` off; `JPH_USE_NEON` on for ARMv6K VFP |
| Asserts | `JPH_ENABLE_ASSERTS` off in release, on in the host test build |
| Allocator | Route `JPH::Allocate`/`Free`/`AlignedAllocate`/`AlignedFree` to the linear allocator |
| Trace/assert hooks | `JPH::Trace`, `JPH::AssertFailed` to `event_log` |
| Job system | `JPH::JobSystem` backed by `jobs.c`, not `JobSystemThreadPool` |
| Determinism | Fixed 1/60 step, no variable dt |

Memory budget: Jolt's `PhysicsSystem` plus a 39-body world is well under 1 MB.
The risk is not RAM, it is code size and the C++ runtime. Measure the `.text`
delta before committing to the migration.

### 2.3 Migration shape

Do not rewrite the call sites. Keep `physics.h` as the public surface and swap
the implementation behind it:

```
physics.h            unchanged public API
physics_jolt.cpp     new implementation
physics_*.c          deleted once parity is reached
```

The existing API already covers what gameplay uses: `physics_world_step`,
`physics_world_raycast`, `physics_world_apply_impulse`,
`physics_interaction_*`, `physics_projectiles_*`, `physics_save`.

### 2.4 Staged cutover

| Stage | Content | Gate |
|---|---|---|
| J1 | Jolt builds for ARMv6K, empty world steps | `boot audit` OK, no `.text` overflow |
| J2 | Static bodies from the cell collision, raycast parity | `test_physics` 207 checks pass against Jolt |
| J3 | Dynamic bodies, impulses, grab/throw | Goodsprings slice behaves as today |
| J4 | Player capsule, projectiles | Shots and movement unchanged |
| J5 | Constraints, ragdolls, breakables | New capability, no regression |
| J6 | Delete the custom solver | `physics_*.c` gone |

`test_physics` is the contract. It must pass unchanged at J2 and J3; if a test
needs editing, the migration changed behaviour and that needs a decision, not a
test edit.

### 2.5 Save compatibility

`physics_save.c` writes 1728 bytes today. Jolt body state is a different shape.
Bump the save version and write a migration that drops physics state on load
(bodies respawn at their cell placement) rather than pretending to convert it.

---

## 3. Animated textures

### 3.1 What the original data uses

Fallout: New Vegas animates textures through three Gamebryo mechanisms:

| Mechanism | NIF block | Typical use |
|---|---|---|
| UV scroll / rotate | `NiUVController` + `NiUVData`, `NiTextureTransformController` | Water, lava, screens, smoke |
| Flipbook | `NiFlipController` + `NiSourceTexture` list | Monitors, fire, sparks, terminals |
| Shader UV animation | `BSShaderPPLightingProperty` + `NiTextureTransformController` | Signs, holograms |

The converter currently drops all three. `tools/assets/nif.py` needs to read
them and emit a per-material animation record.

### 3.2 Data contract

Add an animation block to F3M2, one record per animated material:

```
u16 material_index
u8  kind          (0 = uv scroll, 1 = uv rotate, 2 = flipbook)
u8  flags         (loop, ping-pong)
f32 speed_u, speed_v, speed_rot
f32 phase
u16 frame_count   (flipbook only)
u16 frame_ms      (flipbook only)
u16 texture_index[frame_count]
```

Flipbook frames reference the existing texture table, so no new texture path is
introduced.

### 3.3 Runtime

- **UV scroll/rotate**: one uniform update per animated material per frame. Cost
  is a `float2` write into the existing model matrix block. This is essentially
  free and covers water, lava and most screens.
- **Flipbook**: swap the bound texture on the material at `frame_ms`
  boundaries. Cost is a texture bind, which the renderer already batches. The
  memory cost is the real constraint: a 16-frame 128x128 flipbook is 512 KiB in
  VRAM. Cap resident flipbook frames and fall back to the first frame when the
  budget is exhausted.
- **Update site**: the material update belongs on core 3 (§1), writing into a
  double-buffered material array the main thread reads.

### 3.4 Budget

| Item | Limit |
|---|---|
| Animated materials per cell | 64 |
| Flipbook frames resident | 128 total |
| Flipbook VRAM | 2 MiB |
| Per-frame material update | under 0.3 ms |

### 3.5 Acceptance

- Water in Goodsprings scrolls.
- A terminal or monitor flipbooks.
- No frame-time regression above 0.5 ms in the Goodsprings slice.

---

## 4. OpenDSP audio

### 4.1 What OpenDSP gives us

OpenDSP replaces `ndspInit()` with `opendspInit()` and adds, over stock ndsp:

| Feature | Use in CE-Lite |
|---|---|
| 24 voices | Enough for footsteps, gunfire, ambience, music and UI at once |
| PCM8/PCM16, DSP-ADPCM | WAV from `Sound/` plays directly; ADPCM halves SD traffic |
| 3 interpolation modes | Linear for effects, none for voice |
| Per-voice filters | Interior muffling without a second mix pass |
| Reverb + delay on the DSP | Cave and interior acoustics at zero ARM11 cost |
| Streaming decoders (WAV, Ogg Vorbis, Opus, MP3, AAC, MSU-1) | `Sound/Voice/*.ogg` and `Music/*.mp3` stream without conversion |
| `opendspGetLoad()` | Decoder vs mixing cost visible in the perf report |

### 4.2 Build

OpenDSP is not in devkitPro portlibs; it must be built from source and vendored.

```
third_party/opendsp/          vendored, BSD 2-Clause
  include/opendsp/*.h
  lib/libopendsp.a
```

Makefile: `LIBDIRS := $(PORTLIBS) $(CTRULIB) third_party/opendsp/lib`,
`LIBS += -lopendsp`. Keep the licence file next to the library.

### 4.3 Sound bank

The runtime must not walk `Sound/` on the SD. The converter emits one bank:

```
sound/bank.idx     path hash -> offset, length, format, channels, rate
sound/bank.dat     concatenated payloads
```

Lookup is a hash probe, so a sound plays without a directory scan. The bank is
built by a new `tools/assets/sound.py` step and is deterministic like the rest of
the pipeline.

### 4.4 Subsystem

New `audio.c` / `audio.h`:

| Function | Purpose |
|---|---|
| `audio_init` | `opendspInit`, reserve channels, load the bank index |
| `audio_play_3d` | Positional one-shot with distance attenuation and pan |
| `audio_play_ui` | Non-positional, fixed volume |
| `audio_music` | Streamed track with crossfade |
| `audio_ambience` | Looping bed per region |
| `audio_set_reverb` | Interior/cave preset on the DSP aux bus |
| `audio_update` | Listener transform, voice retirement, streaming pump |

Voice policy: 24 voices, oldest non-looping voice stolen first, music and
ambience pinned. Footsteps and gunfire are the only high-churn sources.

### 4.5 Wiring

| Event | Sound |
|---|---|
| Weapon fire | Per-weapon `Sound/Weapons/*.wav` |
| Impact | Material-dependent ricochet or thud |
| Footstep | Surface-dependent, from the collision material |
| NPC attack / death | `Sound/Voice/` line, streamed |
| Door | `Sound/Fx/` |
| Pip-Boy open/close | UI blips |
| Region entry | Ambience bed + music |

`.xwm` is unsupported by OpenDSP. Those tracks need a one-time conversion to Ogg
in the asset pipeline.

### 4.6 Acceptance

- Gunfire, footsteps and ambience audible in the Goodsprings slice.
- Interior reverb audible on entering the saloon.
- Audio costs no measurable ARM11 time (`opendspGetLoad` in the perf report).
- No underruns over a 10-minute run.

---

## 5. Order of work

| Step | Work | Depends on | Risk |
|---|---|---|---|
| 1 | Move the prefetch worker off core 1 | — | Low, fixes a known hang |
| 2 | `jobs.c` worker pool on cores 2 and 3 | 1 | Medium |
| 3 | OpenDSP build, `audio_init`, one test sound | — | Low, self-contained |
| 4 | Sound bank converter + full wiring | 3 | Medium |
| 5 | Animated texture converter + UV scroll | — | Low |
| 6 | Flipbook with a VRAM budget | 5 | Medium |
| 7 | Jolt builds and steps an empty world | 2 | High |
| 8 | Jolt parity for static and dynamic bodies | 7 | High |
| 9 | Jolt constraints and ragdolls | 8 | Medium |
| 10 | Delete the custom solver | 9 | Low |

Steps 1, 3 and 5 are independent and can run in parallel. Step 7 is the only one
that can fail outright: if Jolt's `.text` plus the C++ runtime does not fit, the
fallback is to keep the custom solver and add continuous collision and
constraints to it instead.

---

## 6. What this plan does not cover

- Networking, co-op, or any second player.
- `.xwm` decoding; those tracks are converted offline.
- Facial animation and lip sync.
- Full ragdoll authoring; Jolt gives the solver, the bone mapping is separate
  work.
