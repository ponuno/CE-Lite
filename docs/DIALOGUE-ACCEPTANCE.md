# Dialogue completion: acceptance and performance report

Date: 2026-11-15. This is the acceptance record for
`docs/PLAN-dialogue-completion.md`. A stage is **not** marked complete just
because a function exists or a synthetic test passes.

## 1. Snapshot

| Item | Value |
|---|---|
| Git revision | `9da611d5b4c1522c76eeec3297d8e7327ab76aa1` + the uncommitted work described below |
| Working tree | dirty (255 entries before this delivery); no user change reverted |
| Gameplay pack | `build/g0/gameplay.g6m`, 204,844 bytes |
| Pack SHA-256 | `A15169C9980524B7ACF2EBCE2DED929B71F8CAC2C1FB56424C50D4C9653239D6` |
| Pack contents | G6M v2, 1,895 strings, 180 forms, 435 units, 8 quests, 401 topics, 781 INFO |
| Build (3DS) | `2026-11-15T12:57:40Z-c33187b9555f` |
| `fnvload.3dsx` | 14,415,092 bytes, SHA-256 `2FD48200CFD551FAF4620CA89C53707E0F50A35BD0FDADA64AC0AC6D8726ED10` |
| `fnvload.elf` | 26,783,612 bytes, SHA-256 `1DE532B39AD0321198ED3CDB156E6CB469CEA478742AF29A9E4F4917EBBB5BCB` |
| `fnvload.map` | 53,343,252 bytes, same link |

Real-pack facts measured from the pack (not from a UI screenshot):

| Metric | Value |
|---|---|
| Replies (INFO) | 1,013 response strings |
| Longest response | 202 characters |
| 95th percentile response | 144 characters |
| Longest topic prompt | 88 characters |
| Max `TCLT` links on one INFO | **17** |
| Infos in one topic | max 274, median 1 |

The 17 links are why the old 4-choice UI and the old `GMP_DIALOGUE_CHOICES = 8`
were real information loss, not a cosmetic limit.

## 2. Host and data

Command:

```powershell
make -C platform/fnvload/tests all
# then run every test_*.exe with G6M_REAL_PACK set
```

26 suites, **6,589 checks, 0 failures** on this snapshot. The suites touched by
this delivery:

| Suite | Checks | Covers |
|---|---:|---|
| `test_dialogue` | 106 | fallback tree, 691-character line paging, 3 ordered response lines, 17-link scroll/selection, voice-hook line transitions, real Sunny → Doc Mitchell → VCG02 |
| `test_dialogue_camera` | 40 | blend endpoints, fixed target, creature/degenerate bounds, angle wrap, blocked fallback |
| `test_character_detail` | 72 | CHQ1 parsing, chunked load, adopt/pin, cancel, corrupt/missing fallback, invalidation |
| `test_dialogue_metrics` | 24 | stage timestamps, percentile math, sample bound |
| `test_dialogue_voice` | 32 | VOI1 parsing, same-line no restart, stop-then-play, missing/failed decoder, replay |
| `test_gameplay` | 130 | synthetic/real quests, conditions, scripts, GAMEPLAY round trip, said-once persistence, script-not-rerun, truncated/foreign payload rejection |
| `test_save` | 274 | CES1 v2 section, fake GAMEPLAY hook collect/prepare/apply, rejection keeps live state, framing bounds |
| `test_pipboy` | 158 | nested pause reasons: dialogue release leaves inventory paused |

The real-pack dialogue test now fails when the Doc Mitchell answer or VCG02
start is missing; it does not silently skip. The real pack has 6 available
answers for the Sunny greeting (condition-filtered and de-duplicated), and the
last test selects the Doc Mitchell one.

Address sanitizer: the MSYS/UCRT GCC here has no `libasan`, so the ASan runs
used the MSVC toolchain (`cl /fsanitize=address`). `test_dialogue`,
`test_dialogue_camera` and `test_gameplay` ran with real-pack data and reported
no ASan error. MSVC has no UBSan, and `test_save` cannot be built by MSVC
because `save_debug.h` uses a GCC attribute and the test includes POSIX headers;
`test_save` was therefore run only in the normal GCC build. UBSan is still an
open gate item, not a claimed pass.

Python asset/data suites: **365 tests, OK** (`python -m unittest discover -s
tools/assets`), including the CHQ1 manifest writer.

## 3. Real pack (host)

Route: load `gameplay.g6m` → open Sunny Smiles (ref `0x00104E85`, base
`0x00104E84`) → advance to choices → select "Doc Mitchell said you could teach
me to survive in the desert." → VCG02 (`0x0010A214`) is running.

Result: **pass** (part of `test_dialogue`, 106/0).
Not yet exercised: second NPC, save/load continuation, unload/reload.

D2 limits: imported objectives are persisted in the objective masks but the
Pip-Boy still does not display them; wiring them to the real DATA tab is the
shared G3 task and is not claimed here. Mid-dialogue save is refused rather
than serialized.

## 4. Azahar / New 3DS

| Check | Status |
|---|---|
| Sunny real conversation → quest → exit → save/load → continue | **pending** — no Azahar run this session |
| 5+ answers and a long line fully visible/selectable | **pending on device**; synthetic fixture passes |
| World clocks/NPC/physics stopped while result scripts run | **pending on device**; code path is the pause gate |
| Camera with obstacle, sitting NPC, exterior/interior, exit | **pending on device**; host math passes |
| HQ success/fallback/cancel, outfit change, missing/corrupt asset | **pending on device**; host loader/fallback passes; 8 real HQ bodies built |
| Voice playback, next-line/skip, missing file/decoder | **pending on device**; host policy passes; area path only |
| 50 open/close cycles, 30-minute mixed route | **pending** |
| RAM/cache counts return to baseline | **pending** |

No hardware deployment was performed. The Azahar emulator SD was populated with
a separate candidate (stable `3ds/fnvload.3dsx`, world assets and saves were not
overwritten):

```text
%APPDATA%/Azahar/sdmc/3ds/fnvload-d5d7.3dsx
%APPDATA%/Azahar/sdmc/3ds/fnvviewer/characters_hq/          (8 C3M)
%APPDATA%/Azahar/sdmc/3ds/fnvviewer/voice.idx               (736 lines)
%APPDATA%/Azahar/sdmc/3ds/fnvviewer/voice/                  (736 OGG, 20.6 MB)
%APPDATA%/Azahar/sdmc/3ds/fnvviewer/world-gamefix2/characters_hq/
                                                            (18 C3M, 10.3 MB)
```

Candidate copy and manifest: `build/azahar/d5d7-2026-11-15/`. The emulator was
not launched; the table above remains pending.

## 5. Performance

No CPU/GPU/frame-time/RAM/SD numbers were collected for this delivery. The
previous hardware-path baseline (`docs/HANDOFF.md`, 2026-11-13) remains the last
measured set; it predates the camera and the larger dialogue buffers.

To produce the required report next:

1. Deploy a candidate build to a separate SD/emulator sandbox (do not overwrite
   the stable set).
2. Measure four points separately: normal scene → paused dialogue → camera
   active → (if D5 lands) HQ speaker.
3. Record avg/p95/p99/worst CPU and GPU, RAM peak, time-to-first-line,
   time-to-HQ, SD read latency, triangles/draw calls and skinning cost.
4. Label Azahar and New 3DS results separately; never infer hardware FPS from
   Azahar speed.

Memory added by this delivery is static, not per-frame:
`Dialogue` ≈ 16 nodes × (512 B text + 32 pointers) ≈ 9 KiB, `dialogue_camera`
≈ 100 B, the GAMEPLAY staging payload ≈ 32 KiB, and the save GAMEPLAY section
≤ 32 KiB. The largest realistic gameplay payload for the shipped pack is about
18 KiB (32 quest records with variables + said-once FormIDs). One HQ speaker
adds its C3M (≈0.2 MB) plus the textures it references (≈0.3–0.6 MB) and is
released on conversation exit. The voice manifest is 736 × ~120 B ≈ 90 KiB;
the stream decoder's ring is the existing OpenDSP cost, not a new bank.

## 6. D5–D7 status

### D5 — dialogue-tier speaker

**Implemented and host-verified; hardware pending.**

- `tools/assets/character_hq.py` re-converts the actors named by a world
  `characters.idx` from the user's ESM/BSA into a separate root. Two sets were
  built on 2026-11-15: the 10-actor `fnvviewer` index (**8 human bodies, 78,126
  triangles, 4.12 MB**) and the active `world-gamefix2` index (**18 humanoids,
  197,074 triangles, 10.30 MB**), both with 512px textures. The world head
  texture is 7.5 KiB; the HQ one is 103.8 KiB.
- `character_detail.c` reads `characters_hq.idx` (CHQ1), loads the C3M in
  `hqbudget.txt`-sized steps, and adopts it as `hq:<key>` in the normal
  character cache. One body is resident and pinned per conversation; the
  world body remains the fallback.
- Missing/corrupt/OOM/cancel and conversation end all leave or restore the
  world body. The generation counter prevents a late completion from applying.
  The camera re-binds its head anchor when the HQ body becomes ready.
- Unsupported/not claimed: FaceGen morphs/disassembly beyond the shared head +
  hair/eyes/beard assembly already in `character.py`; NPC outfit editing
  (hashes are stored and `character_detail_invalidate` exists, but the runtime
  has no equip path to call it); the two budgets are texture resolution plus
  the existing preserve/cluster geometry mode, not a measured triangle budget.

### D6 — measurements and cache

**Measurement code implemented, hardware numbers pending; cache refused.**

- `dialogue_metrics.c` + `dialogue_perf` events record first-line, HQ-ready,
  dialogue frame avg/p95/p99/worst, HQ bytes/triangles/load steps.
  `event_log_memory("dialogue_end")` records the RAM snapshot.
- No Azahar/New 3DS run was made, so no CPU/GPU/RAM/SD numbers are claimed.
- Background cache: **refused**. Citro3D exposes a raw depth renderbuffer, not a
  depth texture (`C3D_FrameBufTex()` attaches colour only); a colour-only cache
  cannot prove foreground occlusion. Full conditions in
  `docs/DIALOGUE-CACHE.md`.

### D7 — voice / lip-sync

**Voice implemented and host-verified; lip-sync not implemented (honest
pending).**

- `tools/gameref/voice_index.py` maps INFO FormID + response to the shipped OGG
  in `Fallout - Voices1.bsa`, matches the speaker's VTYP name, and writes
  `voice.idx` (VOI1). The 2026-11-15 run indexed **736 response lines** (0
  duplicate paths after VTYP filtering, 282 unresolved lines left silent).
- `dialogue_voice.c` plays through the existing `audio_voice()` OpenDSP stream.
  A new response line stops the previous stream; the choice list is silent.
  Missing manifest/file/decoder/error makes only audio fail; text and choices
  continue. Host tests cover each path.
- Lip-sync is **not** implemented: `.lip` is FaceGen phoneme/morph data, C3M
  has no morph targets or jaw bone, and the shared head is not the FaceGen
  head. A volume-driven mouth would be a fake, so none is drawn.
- World mode has no audio subsystem yet; voice is wired in the area game path.
  Text works in both.

The text mode delivered here works without any of them.

### Candidate deployment layout (not performed)

```text
sdmc:/3ds/fnvviewer/characters_hq/      <- build/hq-characters
  characters_hq.idx
  characters/*.c3m
  textures/...
sdmc:/3ds/fnvviewer/voice.idx           <- build/voice/voice.idx
sdmc:/3ds/fnvviewer/voice/...           <- build/voice/voice
```

The stable SD set and the user's saves were not modified. Deployment needs the
user's consent and a separate sandbox, as required by the plan.

## 7. Reproduction

```powershell
# host suites
$env:G6M_REAL_PACK = "$PWD\build\g0\gameplay.g6m"
make -C platform/fnvload/tests all
# run platform/fnvload/tests/test_*.exe

# dialogue-tier bodies (derived data; not committed)
#   fnvviewer index      -> 8 bodies
#   world-gamefix2 index -> 18 bodies (active world set)
python tools/assets/character_hq.py `
    --esm "D:/.../Data/FalloutNV.esm" `
    --game "D:/.../Fallout New Vegas enplczru" `
    --index "$env:APPDATA/Azahar/sdmc/3ds/fnvviewer/world-gamefix2/characters.idx" `
    --out build/hq-characters-gamefix2 --max-texture 512

# voice manifest and extracted OGGs (derived data; not committed)
python tools/gameref/voice_index.py `
    --pack build/g0/gameplay.g6m `
    --esm "D:/.../Data/FalloutNV.esm" `
    --data "D:/.../Data" --out build/voice --extract

# 3DS build
make -C platform/fnvload DEVKITPRO=/c/devkitPro
```

Expected final artefacts: `platform/fnvload/fnvload.elf`,
`platform/fnvload/fnvload.map`, `platform/fnvload/fnvload.3dsx` and the build id
in `platform/fnvload/build/build_id.c`. The hashes in §1 are from the final
relink on 2026-11-15 12:57 UTC (D5–D7), after the last source edit.
