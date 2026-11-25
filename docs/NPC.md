# Placed actors (NPCs)

Status: **stage-5 slice**, implemented. Canonical for the NPC subsystem.

Related documents:

- `docs/formats/G5M.md` — the v5 NPC record and NPC inventory in the
  game-data sidecar.
- `docs/TOP-UI.md` — the crosshair actor state and NPC markers the HUD shows.
- `docs/SAVE.md` — the CES1 container the `NPCS` section lives in.
- `docs/PHYSICS.md` — the dynamic-object subsystem the actor pool mirrors.

---

## 1. What an NPC is here

An NPC is a **placed actor reference** (`ACHR` or `ACRE`) whose base object is
an `NPC_` or `CREA` record. The converter writes one record per placement into
the G5M cell; the runtime spawns a bounded pool of actors from it.

The slice deliberately stops before animation and combat AI:

| In scope | Out of scope |
|---|---|
| Spawn from the converted cell | Skeleton, skinning, ragdoll |
| Idle wander inside a home radius | Navmesh pathfinding |
| Face the player, hostile approach | Perception, factions |
| Melee attack with a wind-up telegraph | Ranged attacks, weapon skills |
| Skinned C3M bodies with a procedural walk cycle | Authored `.kf` animation, animated textures |
| Interaction ray and crosshair state | Barter UI, skill checks |
| Dialogue trees on the lower screen (`docs/DIALOGUE.md`) | `DIAL`/`INFO` records |
| Health, damage, death, essential flag | Armour, damage types, crippled limbs |
| Corpse and container loot | Full levelled lists, merchants |
| Save/load of actor state | Streaming actors across cells |
| Ground snapping through a callback | Actor collision with walls, the player or each other |

An actor is a vertical capsule: feet at `pos[2]`, `radius` around the Z axis,
`height` up. That is the same shape the interaction ray tests and the same
shape the HUD marker anchors to.

---

## 2. Data path

```
ESM ACHR/ACRE + NPC_/CREA
        │  tools/assets/npc_objects.py
        ▼
G5M v5 cell.npcs[]          (72-byte record, see docs/formats/G5M.md §7)
        │  platform/fnvload/game_data.c
        ▼
G5mNpc[]                    (runtime cell)
        │  game.c: npc_load_scene()
        ▼
NpcSpawnDesc[]  ->  npc_world_spawn()
        │
        ├── npc_world_update()   idle behaviour + melee attacks
        ├── npc_raycast()        weapon target
        ├── npc_raycast_corpse() loot target
        ├── npc_damage()         health / death
        └── npc_world_collect_save()  ->  CES1 NPCS section
```

The converter is the only place that knows about ESM. The runtime never reads
the ESM, and the save never duplicates the base object, capsule or name.

### 2.1 Which references count as actors

Fallout: New Vegas writes placed actors under two signatures:

| Signature | Meaning | Where it appears |
|---|---|---|
| `ACHR` | Actor created from a template | Mostly interior cells |
| `ACRE` | Actor placed directly in the cell | Almost every exterior cell |

Both carry the same `NAME`/`DATA`/`XSCL` subrecords, so `esm.py` reads them
through one `ACTOR_REF_TYPES` tuple. Reading only `ACHR` — which the reader did
until the gameplay slice — silently dropped 2999 of the 6385 actors in
`FalloutNV.esm`, including every Goodsprings settler.

A second trap is the **world-persistent pseudo-cell**. The engine keeps every
world-persistent actor in one cell (`0x000846EA` in the base game) whatever its
position, so Easy Pete is filed under grid 0,0 while standing in grid -17,0.
`EsmFile._assign_actors_to_grid()` runs after the scan and moves each actor to
the cell whose 4096-unit grid square contains it, keyed by worldspace so grids
that repeat across worlds do not mix. Interior cells have no grid and are left
alone.

### 2.2 Converter policy

`tools/assets/npc_objects.py`:

| Base signature | Health | Radius | Height | Flags |
|---|---:|---:|---:|---|
| `NPC_` | 50 | 16 | 128 | `NPC_FLAG_FRIENDLY \| NPC_FLAG_HUMANOID` |
| `CREA` | 35 | 24 | 48 | `NPC_FLAG_HOSTILE` |

- The display name is the base object's editor ID, else its signature.
- `XSCL` scale is applied to the capsule when it is in `0.25..4.0`; anything
  outside that range is ignored rather than producing a giant or invisible
  capsule.
- Radius and height are clamped to `MIN_RADIUS` / `MIN_HEIGHT` so the
  interaction ray can always hit the actor.
- `--no-npcs` disables the section for a conversion run.

The 128 is the shipped human C3M's height, soles to the top of the hair. The
old 72 stopped at the chest, which put the head outside the hitbox and made
headshots impossible. `NPC_FLAG_HUMANOID` selects the humanoid body-part
layout; a `CREA` gets the quadruped one. The converter can only guess a
creature's height, so the runtime corrects it from the mesh bounds when the
actor is drawn (`npc_set_height`).

These numbers are converter policy, not game data. A recipe that needs a
different capsule or a friendly creature changes the record, not the runtime.

---

## 3. Runtime module (`platform/fnvload/npc.h`)

The module is platform-neutral: it includes `pipboy_types.h` and
`save_format.h`, never `<3ds.h>`, so the host tests drive it directly.

| Function | Contract |
|---|---|
| `npc_world_init` / `npc_world_clear` | Zero the pool / drop every actor |
| `npc_world_spawn` | Add up to `NPC_MAX` actors; a duplicate FormID replaces |
| `npc_world_update` | Idle behaviour and melee; returns landed strikes |
| `npc_raycast` | Nearest live capsule along the view ray, or `-1` |
| `npc_raycast_dir` | Same test with an explicit unit direction (weapon spread) |
| `npc_raycast_corpse` | Nearest dead capsule, for the loot prompt |
| `npc_describe` | Copy the UI-facing fields (name, health, flags) |
| `npc_damage` | Apply damage; returns true when the hit killed |
| `npc_talk` | Deterministic greeting line |
| `npc_world_snap_ground` | Ground callback for feet Z |
| `npc_world_collect_save` / `npc_world_apply_save` | CES1 bridge |

### 3.1 Behaviour

Per fixed update, for every live actor:

1. **Player inside `NPC_NOTICE_RADIUS` (320)** — turn to face the player. A
   hostile actor also walks toward the player until `NPC_APPROACH_DISTANCE`
   (64) and then holds.
2. **Otherwise** — wander. A deterministic LCG seeded from the FormID picks a
   new heading every 2–6 s; the actor walks at `NPC_WALK_SPEED` (32) and
   steers back when it leaves `NPC_WANDER_RADIUS` (96) around its spawn point.

The RNG is per-actor and seeded from the FormID, so the same cell produces the
same wander path on every run and in the host tests. `dt` is clamped to 0.1 s
so a stalled frame cannot teleport an actor.

Z is not simulated: the actor keeps the height it was snapped to. Terrain
slope inside one cell is small enough that this is invisible at stage-5
distances; a later milestone can sample the terrain per step.

Actors do not collide with static geometry, the player or each other. A
wandering actor can therefore walk through a wall, and a hostile actor can
walk into the player capsule. Both are deliberate stage-5 limits: the actor
pool has no broadphase and no navmesh, and adding one is a separate
milestone.

### 3.2 Melee combat

A hostile actor inside `NPC_ATTACK_RANGE` (72) stops closing and runs a small
state machine:

```
attack_timer -= dt
    attack_timer <= 0  ->  attacking = true, windup = NPC_ATTACK_WINDUP (0.45)
attacking:
    windup -= dt
    windup <= 0        ->  strike lands, attack_timer = NPC_ATTACK_INTERVAL (1.6)
```

- `NPC_APPROACH_DISTANCE` must stay **inside** `NPC_ATTACK_RANGE`, otherwise an
  actor that walked up would stop just out of reach and never strike. The host
  test `test_attack_range` pins this.
- Leaving the range cancels a wind-up that has not landed and clamps the next
  strike to 0.3 s, so closing back in is followed by a hit rather than a full
  interval of standing still.
- Leaving `NPC_NOTICE_RADIUS` clears the whole attack state, so an actor the
  player left behind does not hit on return.

`npc_world_update()` never touches the player's health. It writes landed
strikes into a caller-supplied `NpcAttackEvent[]` and returns how many it
wrote; `game.c` applies `game_state_damage_player()` and raises the damage
indicator. Damage scales with the actor's maximum health
(`NPC_ATTACK_DAMAGE` 8 at 50 HP) and is clamped to
`NPC_ATTACK_DAMAGE_MIN`..`NPC_ATTACK_DAMAGE_MAX` (4..24), so a 1 HP actor still
hurts and a boss does not one-shot.

### 3.3 Interaction

`game.c` casts one view ray and resolves the nearest of door / dynamic body /
actor. The actor capsule test is analytic (cylinder plus two sphere caps), so
it is exact for the shape and costs no allocation.

| Input | Effect |
|---|---|
| `A` | Talk: `npc_talk()` line in a top-screen notification, `EVT_NPC` log line |
| `A` on a corpse | Loot prompt: `loot_create()` then `loot_take_all()` |
| `X` | Melee: `NPC_MELEE_DAMAGE` (25) to the targeted actor |
| — | Crosshair `TOP_INTERACT_ACTOR`, hostile actors use the hostile state |

A dead actor stays in the world as a corpse: it is skipped by the weapon ray,
by the markers and by the update loop, and it cannot be damaged again. It is
still reachable through `npc_raycast_corpse()`, which is what the loot prompt
uses.

### 3.4 Rendering

An actor is drawn as a **skinned mesh**, not a billboard. The body comes from a
C3M asset (`docs/formats/C3M.md`), found through `characters.idx`:

```
npc->base_form_id
  -> character_set_key_for()          characters.idx
  -> character_set_acquire()          characters/<key>.c3m, LRU cached
  -> character_pose()                 CPU skinning into CharacterOutVertex[]
  -> f3m_character_upload()           one dynamic vertex block
  -> f3m_draw_character_mesh()        one draw per mesh, its own texture
```

- Assets are keyed by **body model**, so the twenty settlers wearing
  `OutfitRepublican01` share one file and one load.
- The pose is procedural: `character_role_for()` maps `Bip01 L Thigh` and
  friends to a role, and the poser swings by role. `bob_phase` advances with
  distance travelled (`NPC_BOB_STRIDE` 40 units per cycle), so the walk cycle
  is driven by movement rather than by a timer.
- The arms are dropped from the bind T-pose by an angle **measured at load**
  from the shoulder→elbow vector, so it is correct for every outfit.
- `CharacterOutVertex` is byte-identical to `F3mPacked5Vertex`, so the world
  shader draws a character with the same program it uses for static geometry.
- An actor whose base FormID is not in `characters.idx` keeps its billboard, so
  a world converted without `--characters` still works. Billboards are also
  what the effects pass uses.
- The pass must run **after** `stream_draw()`, which calls
  `f3m_camera_begin()`.
- `s_character_tex_key[]` records which asset a cache slot's textures belong
  to: the pool evicts least recently used bodies, so a slot can be handed to a
  different outfit between frames.

### 3.5 Essential actors

`NPC_FLAG_ESSENTIAL` actors never die: damage that would take them to zero
leaves them at 1 HP. The converter does not set the flag yet; a recipe or a
script can.

---

## 4. Persistence

The `NPCS` section (`SAVE_SECTION_NPCS`, required, version 1) stores one
32-byte record per actor:

| Type | Field |
|---|---|
| `u32` | `form_id` |
| `u32` | `cell_id` |
| `u32` | `flags` (includes `NPC_FLAG_DEAD`) |
| `f32` | `health` |
| `f32[3]` | `position` |
| `f32` | `yaw` |

- The section is written from `GameState.npcs`, which `game.c` fills with
  `npc_collect_state()` before a save and before a door transition.
- On load, `save_apply_world` re-applies the section to the live pool by
  FormID. An actor that is not in the loaded scene is ignored, so a section
  written for another world applies nothing.
- A killed actor stays dead across a save/load and across a door round-trip.
- `SAVE_MAX_NPCS` is 64; the pool is `NPC_MAX` 64, so a full cell always fits.

---

## 5. Limits

| Limit | Value | Where |
|---|---:|---|
| Actors per world | 64 | `NPC_MAX` |
| Name length | 31 chars + NUL | `NPC_NAME_MAX` |
| Interaction reach | 128 units | `NPC_REACH` |
| Wander radius | 96 units | `NPC_WANDER_RADIUS` |
| Notice radius | 320 units | `NPC_NOTICE_RADIUS` |
| Approach distance | 64 units | `NPC_APPROACH_DISTANCE` |
| Attack range | 72 units | `NPC_ATTACK_RANGE` |
| Attack interval | 1.6 s | `NPC_ATTACK_INTERVAL` |
| Attack wind-up | 0.45 s | `NPC_ATTACK_WINDUP` |
| Attack damage | 4..24 | `NPC_ATTACK_DAMAGE_MIN`..`_MAX` |
| Billboards per frame | 128 | `F3M_BILLBOARD_MAX` |
| Save records | 64 | `SAVE_MAX_NPCS` |

The pool is a static array: spawning never allocates, and a cell with more
than 64 actors keeps the first 64 in cell order.

---

## 6. Tests

Host suite (`platform/fnvload/tests/test_npc.c`, 135 checks):

- spawn, duplicate replacement, zero FormID, pool cap;
- capsule ray: centre hit, miss, reach limit, nearest of two, dead skipped,
  eye inside the capsule;
- damage, death, essential protection, invalid indices;
- talk lines per flag and for a dead actor;
- wander stays inside the radius, paused freezes, hostile approach distance
  and facing;
- melee: first strike lands after the wind-up, the next waits out the
  interval, leaving the range cancels a wind-up, a friendly or dead actor
  never strikes, damage scaling clamps, the event buffer capacity is honoured;
- corpse ray finds a dead actor that the weapon ray skips;
- ground snap callback;
- save collect/apply round-trip and the CES1 section round-trip.

Converter suite (`tools/assets/test_npc_objects.py`, 14 tests) covers flags,
names, defaults, scale handling, capsule clamps, filtering and a G5M
round-trip. `tools/assets/test_esm.py` covers `ACRE` recognition and the
persistent-cell grid assignment.

The name tests pin the display-name chain: `FULL` first, then the `TPLT`
template chain, then a cleaned editor ID. That is what makes the dialogue box
read "Doc Mitchell" and "Goodsprings Settler" instead of `DocMitchell` and
`GSSettlerAM`, and "Powder Ganger" for a leveled actor whose own record has no
`FULL`.

Run both with:

```bash
make -C platform/fnvload/tests run
python -B -m unittest discover -s tools/assets
```
