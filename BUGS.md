# BUGS — Goodsprings parity build

Date: 2026-11-14. Status: **first fix pass applied** (see “Fix log” below).

## Fix log — 2026-11-15 (second pass: invisibles, doors, dialogue, NPC, light)

| Item | Change | State |
|---|---|---|
| B-10 invisible walls | Skip Havok layer 27 (`FOL_INVISIBLE_WALL`), remove all XPRM CollisionMarker collision, keep the rendered-model filter. Re-patched all 102 sidecars. | fixed in data + converter |
| Doors | Inflated the stored door AABB by 24 units and added a short-range view-cone fallback, so A activates anywhere on/near the leaf instead of only the hinge-sized box. | fixed in runtime |
| Dialogue | A gameplay-pack line with no choices (Easy Pete) is used as the greeting, then the hand-written topic tree supplies replies; actors without a pack entry fall back instead of refusing to talk. | fixed in runtime |
| NPC AI | World mode now has a lightweight resident-actor wander/face-player motion (small radius, stops and faces the player within 140 units). | first AI slice; full game AI remains game.c |
| Light meshes | `glowscale.txt` default lowered to **0.25**; every unlit additive material (blend dst = ONE), not only `softglow` textures, now uses the scale. | fixed in runtime; tunable |
| Close house/LOD | A full-cell prefetch target within 700 units of the camera may evict horizon/LOD to load full detail, so the house the player is walking up to does not stay at LOD. | improved; exact visual still needs a location/ref if it persists |

The final sandbox state is `world-gamefix3` with the runtime build
`2026-11-15T…`; the live Azahar session must be restarted to use it.

---

## Fix log — 2026-11-14 (runtime + converter)

| Bug | Change | State |
|---|---|---|
| B-01 | Texture cache raised 256 → 768; failed imports are reusable; full-cache logging rate-limited. The old ceiling was below the loaded window's texture count, so new maps were dropped and meshes rendered grey. | fixed in code, needs visual re-test |
| B-02 | Three causes: (a) interior light material; (b) blend-flagged materials with `material_alpha = 1.0` were classified opaque; (c) additive light-shaft/glow textures stack and clip to white. Blend-flagged v3+ meshes now use the transparent pass, and `FXSoftGlowBeam/Spot` materials are scaled by `glowscale.txt` (default 0.5). | fixed in code, per-light pass still open |
| B-03 | Collision bodies were built in root-included model space while meshes use root replacement. For models with a non-identity root (modular window/wall pieces, clock, etc.) the collider was rotated/shifted relative to its mesh; identity-root models looked fine, matching “some objects are correct”. `collision_shapes(strip_root=True)` now applies the inverse root. | fixed in the converter; probe on Doc Mitchell: 26/205 shapes corrected, F3M unchanged |
| B-04 | Character maps share the same cache as the world; raising the ceiling keeps body/hair textures resident. | fixed in code via B-01, needs visual re-test |
| B-05 | Cache ceiling + reuse + rate limiting; see B-01. | fixed in code |
| B-06 | The 3x3 Chebyshev collision ring now has `.game` data (diagonal neighbours are `.far` + `.game`), a single-cell memory admission (`make_room_for`) can evict horizon/LOD scenery for the cell under the player, and a boundary stop shows a real loading screen instead of a toast. | fixed in code |
| B-07 | `nif.py` reads the Havok collision layer and drops NonCollidable/trigger/zone bodies. Because NV plants are often authored on Static/Clutter layers, `collision_policy.py` also skips an explicit vegetation model list; pickable plants keep their body with `FLAG_NO_PLAYER_COLLIDE`. Visuals are untouched. | fixed in converter + world sidecars patched |
| B-08 | Unchanged (test configuration). | environment |
| B-09 | Collision root stripping (see B-03) plus the full-cell admission rule. The “skewed shutters” can be a misplaced collider making geometry look wrong at the contact edges, and the `-18,0` building uses modular window/wall models with non-identity roots. | fixed in the converter, needs a visual A/B |

The full admission window is the 3x3 collision ring, the Chebyshev-2 horizon
ring and the LOD carpet around the camera (34 resident items). The whole
90-cell world cannot be resident in the 20 MiB linear heap (a single full cell
is 1–5 MiB); “load everything” therefore means “finish the complete streaming
window before gameplay and after every transition”.

## Recorded issues

Build/world under test:

- Runtime build `2026-11-14T04:07:47Z-441b107003c7`
- World `build/world-parity-2026-11-14/world/` (90 cells, 12 interiors)
- Azahar sandbox `%APPDATA%\Azahar\sdmc\3ds\fnvviewer\world-parity/`
- Old world/binary backup: `build/world-parity-2026-11-14/audit/azahar-before-parity/`

---

## B-01 — Missing textures in interiors

**Symptom (user):** in houses many surfaces have no texture; walls/furniture
show as flat white/grey.

**Where:** Goodsprings interiors (Doc Mitchell house, saloon, general store and
others).

**Evidence:**

- Azahar log contains **92,224** `texture cache full (256 in use), dropping …`
  lines in one session.
- The same log contains `render: cell mesh … untextured` for meshes that were
  textured in the cell file.
- `F3M_TEX_CACHE_MAX` is **256** (`platform/fnvload/render_f3m.c:360`).
- The rebuilt full world references **1,212** textures; 25 resident cells + 25
  LOD blocks are loaded at once.
- Example dropped paths include interior/furniture textures and character
  textures (`armor/leatherarmor/outfitm`, `characters/male/upperbodymale`,
  `characters/hair/hairbun_*`, `characters/female/handfemale`).

**Suspected cause (hypothesis):** texture-cache capacity/thrash. The cache fills
with near/far-cell and LOD-carpet textures, then evicts textures still needed by
resident meshes. The mesh keeps a null texture slot and renders with the
material colour (white/grey). This is not a missing-file error: the validator
found every referenced `.t3x`, and `textures.pak` contains 1,212 entries.

**Status:** fixed in code (cache ceiling/reuse); needs a re-test in interiors.
The entry table now holds 768 entries and failed imports are reused, so the
window (3x3 cells + horizon + LOD carpet + actors) no longer exceeds it.

---

## B-02 — Interior lighting is unacceptable

**Symptom (user):** lighting looks “incredibly ugly”; several screenshots are
almost fully blown-out white.

**Evidence:** screenshots from Azahar show white walls/objects and very harsh
contrast. The same session logs many untextured meshes (B-01), so some white
surfaces may be missing-texture fallback rather than lighting alone.

**What is known:**

- The runtime uses one simple sun/ambient pass; no per-interior light data
  (`LIGH`/`XCLL`) is applied by this renderer.
- Glow/unlit/transparent materials and the constant ambient/sun values from
  previous sessions are unchanged by the transform rebuild.

**Suspected cause (hypothesis):** combination of (a) untextured white material
fallback from B-01 and (b) the existing flat interior lighting. The two are not
separated yet.

**Status:** fixed in code (three parts). `f3m_lighting_interior()` keeps the
interior material dimmer; blend-flagged materials with `material_alpha = 1.0`
now use the transparent pass instead of the opaque one; and soft additive
light-shaft/glow textures (`FXSoftGlowBeam/Spot`) get a `glowscale.txt`
multiplier (default **0.5**) because several refs stack additively and clip to
white. A real LIGH/XCLL pass is still not implemented.

---

## B-03 — A house is visibly warped / “расколбасило”

**Symptom (user):** one house is geometrically distorted; a large roof/wall
surface is stretched/triangular.

**Evidence:** Azahar screenshot only. No coordinates, reference FormID or cell
were captured. The screenshot also shows large white/untextured surfaces, so
part of the appearance may be B-01 (missing texture makes planes read as
stretched white).

**What is known:**

- 319 refs in the target region use a model with a non-identity root; the new
  build replaces the root by design (`ref-transform/2`).
- The modular-seam test supports root replacement for Doc Mitchell and the
  saloon (360:40 and 140:16).
- SCOL combined meshes are a separate case: their part nodes compose the part
  root (41 parts measured).
- No individual ref has been identified as the warped house yet.

**Status:** fixed in the converter (`collision_shapes(strip_root=True)`).
Visuals already replaced the model root; the colliders did not, so every model
with a non-identity root had its collision rotated or shifted while
identity-root models looked correct. A Doc Mitchell probe corrected 26 of 205
shapes and left the F3M byte-identical. A visual A/B on the specific building
is still needed if something remains.

**Update 2026-11-14:** the Doc Mitchell house is now normal, but another
building at `Wasteland -18,0` is broken (skewed window/shutter geometry). This
moves the issue from “one bad house” to a **LOD/full representation mismatch**;
see B-09.

---

## B-04 — Female characters: floating heads, no body/hair

**Symptom (user):** female NPCs show only heads; bodies and hair are missing.

**Evidence:**

- The Azahar session repeatedly drops character textures from the cache:
  `characters/female/handfemale.t3x`, `characters/hair/hairbun_*.t3x`,
  `characters/hair/eyebrow_*.t3x`, `characters/male/upperbodymale.t3x`,
  `armor/leatherarmor/outfitm.t3x`.
- `characters.idx` has 35 actor rows / 25 assets. The female Goodsprings settler
  ref `0x00104F06` / base `0x00104F05` is `initially_disabled` in the source and
  therefore has no runtime asset (expected for this state policy).
- Visible female actors have assets: e.g. `0x000E595C` -> `greatkhan_v1_3d75`,
  `0x00176783` -> `outfit_6bf9`.
- The body/hair meshes are likely present but untextured (B-01), which would
  read as a white bell/body with a floating head; the hair texture also evicted.

**Suspected cause (hypothesis):** primarily B-01 (character body/hair textures
evicted), possibly plus a character-asset/gender path issue for a specific
actor. Not yet separated.

**Status:** fixed in code via B-01 (body/hair maps stay resident); needs the
exact female actor/ref ID from the screenshot if anything is still missing.

---

## B-05 — Texture-cache thrash (root-cause candidate for B-01/B-04)

**Symptom:** constant `texture cache full` eviction during world streaming and
interior entry.

**Evidence:** 92,224 cache-full events in one Azahar session; 256-entry cache;
25 resident cells + 25 LOD blocks + 1,212 textures.

**Status:** fixed in code. The cache is 768 entries, failed imports no longer
pin slots, and a full cache is reported at most once every 5 seconds. Re-test
in interiors and around actors.

---

## B-06 — LOD/far cells cannot be entered; “WAITING FOR CELL”

**Symptom (user):** visible LOD houses cannot be entered; the game stops with
“WAITING FOR CELL”.

**Counts in the built world:**

| Kind | Files |
|---|---:|
| Full cells (`.f3m` + `.game`) | **90** |
| Near LOD (`.lod.f3m`) | **90** |
| Horizon far (`.far.f3m`) | **76** (14 terrain-only cells have no far props) |
| Coarse LOD carpet blocks | **25** |

So the build has **more full cells than far cells**; the “more far than full”
impression comes from the runtime window, not the data: only the centre/target
and their near neighbours are loaded full, while a 5×5 horizon ring is loaded
as `.far`/LOD.

**Evidence / mechanism:**

- `WORLD_NEAR_RADIUS 1` (5 cells) and `WORLD_FAR_RADIUS 2` (25 cells)
  (`platform/fnvload/world.h`).
- `world_move_allowed()` (`platform/fnvload/world.c:866`) refuses a horizontal
  step when `world_find_cell(gx,gy)` is null, with reason 1 = “neighbour
  collision not resident”.
- Horizon `.far` cells deliberately load **no `.game`** data
  (`world.c:493: if (s_want_game && slot->tier != WORLD_TIER_FAR)`), so they
  cannot provide `world_find_cell`/collision.
- The gate can therefore stop the player at a cell that is still only LOD/far;
  if the cell you walk into is not the current forward target, the centre may
  not advance, producing a stuck “WAITING FOR CELL”.
- The notice text is emitted from `world_run.c:1910`; the corresponding log
  reason is `move blocked ... neighbour collision not resident`.

**Status:** fixed in code. The collision ring is now Chebyshev radius 1:
the four diagonals are loaded as `.far` for rendering but with their `.game`
sidecar, so the capsule gate always finds collision. `make_room_for()` can
evict horizon/LOD scenery to admit the full cell under the player, and a
boundary stop now runs a loading screen (`world_wait_cell`) instead of a toast.

---

## B-07 — Vegetation has solid collision and blocks the player

**Symptom (user):** a sprawling vine/plant cannot be walked through; the
screenshot shows the player stopped by leaves/branches on open ground.

**Evidence (data):** the converter loads Havok collision from plant NIFs and
adds every shape as a solid G5M collider. Examples of vegetation models in the
region that currently carry collision:

| Base | Editor ID | Collision |
|---|---|---|
| `0x0010AB66` | `nevadaagave` | box 16.6×15.0×8.5 |
| `0x000EAC9F` | `NVHoneyMesquite` | box 7.5×8.8×49.8 |
| `0x000EAC99` | `NVBananaYucca` | box 20.1×18.9×37.0 |
| `0x000E8B32` | `YuccaCNV` | 104-triangle mesh |
| `0x000E8AA1` | `YuccaBNV` | 332-triangle mesh |
| `0x0010AB6F` | `PricklyPearCactusPickable` | box 38.9×51.2×35.8 |

`nif.py` (`_collect_shape`) produces box/mesh `CollisionShape` objects without
the Havok sub-part layer; `convert_area.append_collision_shapes()` writes every
shape into `GameShape`, and `game_data.GameShape` has no layer field. In the
original game these plants are on the **Non Collidable** layer (15), so the
player should pass through them. The runtime therefore cannot distinguish a
plant from a wall.

**Status:** fixed in the converter. `NifFile._collision_layer()` reads the
Havok filter (Fallout 3/NV `Fallout3Layer`) and drops NonCollidable/trigger/
zone bodies. The Havok layer alone was not enough: Goodsprings mesquite and
some agave models are authored on Static/Clutter (1/4) layers, so
`collision_policy.py` also handles an explicit vegetation model list (agave,
mesquite, yucca, cactus, gourd, maize, vines/ivy, bushes, ferns, shrubs,
grass, flowers). Static plant geometry loses its collider; a pickable plant
keeps its body but gets `FLAG_NO_PLAYER_COLLIDE`, so the pickup still works and
the player walks through it. Visual geometry is never removed. The world is
being re-patched from the local game data so the shipped `.game` files change
too.

---

## B-08 — “Game drops” after a fixed number of frames (diagnosed, environment)

**Symptom (earlier user report):** game appears to drop after a while.

**Finding:** the Azahar sandbox had `maxframes.txt = 1800`; the runtime cleanly
exits after that test budget (`worldonly: done`), which looks like a crash.

**Status:** diagnosed as test configuration, not a data/engine crash. The
`maxframes.txt` and `autoplay.txt` files were removed from the Azahar sandbox
for normal play; the deploy script now removes them too. This was an
environment change, not a code fix.

---

## B-09 — LOD/full building mismatch moves between houses

**Symptom (user):** after the root/transform fix the Doc Mitchell house is
normal, but another building at **`Wasteland -18,0`** has broken/skewed
window and shutter geometry. The screenshot shows the player outside the long
white building; several window boards are rotated/floating.

**Evidence:** Azahar screenshot; HUD cell `-18,0`. No ref ID or exact
coordinates were captured. The cell's full scene is
`build/world-parity-2026-11-14/world/cells/-18_0.f3m`; its authored LOD is
`-18_0.lod.f3m`.

**Suspected cause (hypothesis):** the full model and its `.lod`/far variant do
not share the same pivot/root/part transform for this building, or the building
is a SCOL whose combined mesh must compose a part root while the reference
replaces the top root. The “broken house moves” symptom is consistent with a
per-model LOD/full mismatch rather than one global rotation error. The texture
cache (B-01) can also make missing shutter textures look like broken geometry.

**Status:** fixed in the converter/code. Colliders were built in root-included
space (B-03), which shifted every modular window/wall collider relative to its
mesh and could read as “skewed shutters” at contact edges. The full-cell
admission rule from B-06 also keeps the eye/target cell at full detail. A
visual A/B on `-18,0` is still the final check.

Do not “fix” this by shifting the whole cell or by removing the building from
full detail.

---

## Verification — 2026-11-14 fix pass

- **Build:** `platform/fnvload/fnvload.3dsx` rebuilt from the changed sources
  (devkitARM, no errors). Build ID is written to `build/build_id.c`.
- **Python:** `tools/assets/test_assets.py` — 35 tests, OK (3 skipped), plus
  three new Havok-layer cases.
- **Collision root-strip probe:** one-cell conversion of `-18,0` with the local
  game data produced a byte-identical `00103DF9.f3m` and a corrected
  `00103DF9.game`; 26 of 205 collision shapes moved by ~16 units (the modular
  window/wall root rotation), dynamic props stayed put.
- **World sidecar patch:** the full visual rebuild was using ~10 GB RAM and
  was too slow, so the collision fix is applied as a G5M-only pass over the
  existing world: F3M/LOD/texture files stay byte-identical (293/293 F3M
  hashes match), only `cells/*.game` and `interiors/*.game` are rewritten.
  Result: **102/102 sidecars patched**, 492 static collision shapes removed
  (layer-15 + explicit vegetation policy), 25 pickable plant bodies kept but
  flagged `NO_PLAYER_COLLIDE`, 7 dynamic props corrected onto their meshes,
  doors/items/NPCs unchanged. Patched world:
  `build/world-gamefix-2026-11-14/world`.
- **Runtime:** final `fnvload.3dsx` built with the texture-cache, streaming,
  alpha-blend and glow-scale changes; build ID
  `2026-11-14T20:38:51Z-0c65862bba92`. Old and patched worlds both load.
- **Azahar smoke (900 frames, deployed world):** loading screen reached
  `25/25 cells, 9/9 LOD` in 25 frames; steady state stayed at **resident 25,
  LOD 9, 4.61 MiB linear free** with no eviction thrash, no `texture cache
  full`, 21.8 FPS average (worst after warm-up 58.9 ms). An earlier run
  exposed target-full prefetch evicting the window; `start_load_slot` now lets
  only the eye/centre cell evict horizon/LOD, and a target full that does not
  fit is simply held until the player reaches it.
- **Exterior invisible-wall patch:** collision for models skipped by the
  visual converter is removed (`visible_models` from `cells/*.json`), and XPRM
  portal boxes (kind 3) are no longer solid. Re-patch removed 60 more colliders
  across 21 exterior cells; interiors were unchanged by this pass. The saloon
  `00106185` had 7 colliders moved onto its meshes by the root-strip pass.
- **Sandbox staging:** while Azahar was running, the final world was installed
  beside the active one as `sdmc:/3ds/fnvviewer/world-gamefix2/` and
  `worldonly.txt` now points there; the live session continues on its
  already-loaded path until restart. The installed 3dsx already matches
  `platform/fnvload/fnvload.3dsx`.
- **Deploy helper:** `build/deploy-gamefix.ps1` installs the rebuilt
  `fnvload.3dsx` and the patched world as
  `sdmc:/3ds/fnvviewer/world-gamefix/`, then points `worldonly.txt` at it. It
  refuses to run while Azahar is open and backs up the old binary/settings.
- **2026-11-15 runtime:** build ID
  `2026-11-15T13:26:43Z-45061fdec59a` includes the door AABB/proximity, dialogue
  fallback, resident-NPC wander, glow scale 0.25 and close-target full loading.
- **2026-11-15 sidecars:** `gamefix5` removed layer-27 invisible walls and all
  XPRM CollisionMarker colliders (5043 shapes total, 787 dynamics). Sandbox
  world installed as `sdmc:/3ds/fnvviewer/world-gamefix3/`; `worldonly.txt`
  points there. The live Azahar session keeps its old loaded world/binary until
  restart.
- **Not run:** a fresh Azahar smoke for this build; Azahar was open during the
  final changes, and the runtime was intentionally not killed.
- **Memory reality:** a full cell is ~1–5 MiB and the linear heap is ~19 MiB
  free at boot, so the admission window is the 3×3 collision ring + Chebyshev-2
  horizon + 9 LOD blocks (~25 cells + 9 blocks), not all 90 world cells. The
  whole 90-cell world cannot be resident at once; pretending otherwise would
  OOM on the first big cell (`-18,-1.f3m` alone is 4.66 MiB).

---

## B-10 — Invisible walls in the exterior

**Symptom (user):** occasionally an invisible wall blocks the player outside.

**Causes:**
- `build_cell_game()` added static collision for every active reference,
  including references whose model the visual converter skipped (`no
  renderable mesh`, model/cell budget). The collider had no visible mesh.
- `append_primitive_collision()` treated XPRM kind 3 (portal box) as a solid
  box, although portals are room volumes, not scenery.

**Fix:** exterior collision is filtered by the cell report's rendered model
list (`visible_models`), and XPRM kind 3 is no longer collidable. Vegetation
and root-replacement rules still apply. The sidecars are re-patched with the
existing world's `cells/*.json` reports.

**Status:** fixed in code; exterior sidecars re-patched and deployed.

---

## Not yet reproduced / not claimed

- No original-game visual comparison.
- No New 3DS hardware run for these issues.
- B-03 is the only reported issue that may be a transform/geometry regression;
  it needs a concrete reference before any code change.
