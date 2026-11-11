# Placed actors (NPCs)

Status: **stage-5 slice**, implemented. Canonical for the NPC subsystem.

Related documents:

- `docs/formats/G5M.md` — the v4 NPC record in the game-data sidecar.
- `docs/TOP-UI.md` — the crosshair actor state and NPC markers the HUD shows.
- `docs/SAVE.md` — the CES1 container the `NPCS` section lives in.
- `docs/PHYSICS.md` — the dynamic-object subsystem the actor pool mirrors.

---

## 1. What an NPC is here

An NPC is a **placed actor reference** (`ACHR`) whose base object is an `NPC_`
or `CREA` record. The converter writes one record per placement into the G5M
cell; the runtime spawns a bounded pool of actors from it.

The slice deliberately stops before animation and combat AI:

| In scope | Out of scope |
|---|---|
| Spawn from the converted cell | Skeleton, skinning, ragdoll |
| Idle wander inside a home radius | Navmesh pathfinding |
| Face the player, hostile approach | Perception, factions, combat AI |
| Interaction ray and crosshair state | Dialogue trees, quests, barter |
| Health, damage, death, essential flag | Weapons, armour, loot tables |
| Save/load of actor state | Streaming actors across cells |
| Ground snapping through a callback | Actor collision with walls, the player or each other |

An actor is a vertical capsule: feet at `pos[2]`, `radius` around the Z axis,
`height` up. That is the same shape the interaction ray tests and the same
shape the HUD marker anchors to.

---

## 2. Data path

```
ESM ACHR + NPC_/CREA
        │  tools/assets/npc_objects.py
        ▼
G5M v4 cell.npcs[]          (72-byte record, see docs/formats/G5M.md §6)
        │  platform/fnvload/game_data.c
        ▼
G5mNpc[]                    (runtime cell)
        │  game.c: npc_load_scene()
        ▼
NpcSpawnDesc[]  ->  npc_world_spawn()
        │
        ├── npc_world_update()   idle behaviour
        ├── npc_raycast()        interaction target
        ├── npc_damage()         health / death
        └── npc_world_collect_save()  ->  CES1 NPCS section
```

The converter is the only place that knows about ESM. The runtime never reads
the ESM, and the save never duplicates the base object, capsule or name.

### 2.1 Converter policy

`tools/assets/npc_objects.py`:

| Base signature | Health | Radius | Height | Flags |
|---|---:|---:|---:|---|
| `NPC_` | 50 | 16 | 72 | `NPC_FLAG_FRIENDLY` |
| `CREA` | 35 | 24 | 48 | `NPC_FLAG_HOSTILE` |

- The display name is the base object's editor ID, else its signature.
- `XSCL` scale is applied to the capsule when it is in `0.25..4.0`; anything
  outside that range is ignored rather than producing a giant or invisible
  capsule.
- Radius and height are clamped to `MIN_RADIUS` / `MIN_HEIGHT` so the
  interaction ray can always hit the actor.
- `--no-npcs` disables the section for a conversion run.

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
| `npc_world_update` | Idle behaviour; `paused` freezes it |
| `npc_raycast` | Nearest live capsule along the view ray, or `-1` |
| `npc_describe` | Copy the UI-facing fields (name, health, flags) |
| `npc_damage` | Apply damage; returns true when the hit killed |
| `npc_talk` | Deterministic greeting line |
| `npc_world_snap_ground` | Ground callback for feet Z |
| `npc_world_collect_save` / `npc_world_apply_save` | CES1 bridge |

### 3.1 Behaviour

Per fixed update, for every live actor:

1. **Player inside `NPC_NOTICE_RADIUS` (320)** — turn to face the player. A
   hostile actor also walks toward the player until `NPC_APPROACH_DISTANCE`
   (96) and then holds.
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

### 3.2 Interaction

`game.c` casts one view ray and resolves the nearest of door / dynamic body /
actor. The actor capsule test is analytic (cylinder plus two sphere caps), so
it is exact for the shape and costs no allocation.

| Input | Effect |
|---|---|
| `A` | Talk: `npc_talk()` line in a top-screen notification, `EVT_NPC` log line |
| `X` | Melee: `NPC_MELEE_DAMAGE` (25) to the targeted actor |
| — | Crosshair `TOP_INTERACT_ACTOR`, hostile actors use the hostile state |

A dead actor stays in the world as a marker-less corpse: it is skipped by the
ray, by the markers and by the update loop, and it cannot be damaged again.

### 3.3 Essential actors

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
| Save records | 64 | `SAVE_MAX_NPCS` |

The pool is a static array: spawning never allocates, and a cell with more
than 64 actors keeps the first 64 in cell order.

---

## 6. Tests

Host suite (`platform/fnvload/tests/test_npc.c`, 99 checks):

- spawn, duplicate replacement, zero FormID, pool cap;
- capsule ray: centre hit, miss, reach limit, nearest of two, dead skipped,
  eye inside the capsule;
- damage, death, essential protection, invalid indices;
- talk lines per flag and for a dead actor;
- wander stays inside the radius, paused freezes, hostile approach distance
  and facing;
- ground snap callback;
- save collect/apply round-trip and the CES1 section round-trip.

Converter suite (`tools/assets/test_npc_objects.py`, 9 tests) covers flags,
names, defaults, scale handling, capsule clamps, filtering and a G5M
round-trip.

Run both with:

```bash
make -C platform/fnvload/tests run
python -B -m unittest discover -s tools/assets
```
