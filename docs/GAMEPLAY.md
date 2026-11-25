# Gameplay slice

Status: **stage-5 gameplay**, implemented. Canonical for the gameplay systems
added on top of the world renderer.

Related documents:

- `docs/NPC.md` — the actor pool, melee combat and billboard rendering.
- `docs/CHARACTER-CONTROLS.md` — weapons, damage, pickups, save/load.
- `docs/PIPBOY.md` — the Pip-Boy tabs, including the DATA tab this slice fills.
- `docs/SAVE.md` — the CES1 container the quest state lives in.

---

## 1. What the slice adds

Five systems, each a platform-neutral module with its own host test suite:

| Module | Files | Owns |
|---|---|---|
| Loot | `loot.h` / `loot.c` | Deterministic corpse and container contents |
| Effects | `effects.h` / `effects.c` | Muzzle flash, tracer, blood, sparks |
| Quests | `quest.h` / `quest.c` | Three hand-authored quests and their objectives |
| Combat | `npc.c`, `game_state.c` | Hostile melee, player damage, death, respawn |
| Characters | `character.c`, `character_set.c` | C3M load, procedural pose, CPU skinning, LRU body cache |

None of them includes `<3ds.h>`; `game.c` is the only place that wires them to
the renderer, the HUD and the input.

---

## 2. Loot

Container and corpse contents come from the G5M v5 records the converter
writes (`CNTO` stacks and `LVLI` expansion). Only references the converter did
not carry fall back to the deterministic tables below, which are generated from
the reference's FormID with a small LCG.

```
npc death / container activate
        │  loot_create(form_id, base_form_id, flags)
        ▼
LootContainer { items[8], count, caps, flags }
        │  loot_take() / loot_take_caps()
        ▼
game.c: loot_take_all()  ->  inventory_runtime_add_ammo / pickup
```

| Table | Rolls | Caps | Contents |
|---|---:|---:|---|
| Corpse | 1–3 | 0–23 | 10mm, 9mm, stimpak, Nuka-Cola, Rad-X, knife, bat |
| Container | 2–4 | 5–64 | 10mm, 5.56mm, stimpak, Nuka-Cola, Rad-Away, pistol, leather armour |

- `loot_create()` is find-or-create: an existing container is returned
  untouched, so a second interaction never rerolls it.
- Stacks merge by base FormID, so a container never lists the same base object
  twice.
- `LOOT_MAX_CONTAINERS` is 64; a new FormID past the cap is refused rather than
  evicting a live container.
- An emptied container or corpse is recorded in the world references with
  `SAVE_REF_PICKED`. `game.c` checks that flag before offering loot, so a
  save/load or a cell reload does not refill it. `loot_mark_empty()` clears the
  in-memory copy as well.

`game.c` offers the prompt through `npc_raycast_corpse()` for corpses and
through the existing activate path for containers.

---

## 3. Effects

A bounded pool of 96 particles with no allocation and no GPU state of its own.
`render_f3m.c` draws the pool in the same batched billboard pass as the actors.

| Kind | Life | Size | Motion |
|---|---:|---:|---|
| `EFFECT_KIND_MUZZLE` | 0.05 s | 6.0 | Static, 12 units in front of the eye |
| `EFFECT_KIND_TRACER` | 0.10 s | 2.5 | Constant velocity from muzzle to impact |
| `EFFECT_KIND_BLOOD` | 0.45 s | 3.0 | 5 particles, spray back along the shot, gravity |
| `EFFECT_KIND_SPARK` | 0.25 s | 2.0 | 4 particles, bounce back, gravity |

- The pool overwrites the **oldest** particle when full: effects are cosmetic,
  and the newest is the one the player just caused.
- `effects_update()` clamps its step to 0.1 s, so a stalled frame cannot fling
  a particle across the cell.
- Retirement is a swap-remove, so the pool stays dense without a memmove per
  death.
- The RNG is a module-level LCG reset by `effects_init()`, so a burst is
  reproducible in the host tests.

`game.c` raises a muzzle flash and a tracer on every shot, blood on an actor
hit and sparks on a solid-body hit.

---

## 4. Quests

The converter does not carry `QUST` records, so the slice ships three
hand-authored quests tied to Goodsprings. Each is a list of objectives with a
trigger and a count; gameplay calls the `quest_note_*` hooks and the engine
advances the stage and completes the quest.

| FormID | Title | Location | Objectives |
|---|---|---|---|
| `0x0010C001` | FIRST STEPS | GOODSPRINGS | visit a cell, talk to a local |
| `0x0010C002` | PEST CONTROL | GOODSPRINGS | kill 3 creatures |
| `0x0010C003` | SUPPLY RUN | HIGHWAY 95 | pick up 5 items, use a door |

```
gameplay event
        │  quest_note_kill / _talk / _item / _door / _visit
        ▼
Quest { objectives[], stage, complete }
        │  quest_sync()
        ▼
GameState.quests[]  ->  CES1 QUESTS section  +  Pip-Boy DATA tab
```

- `stage` is the number of finished objectives, so the Pip-Boy shows progress
  without a second counter.
- A zero objective target matches anything; a non-zero target has to equal the
  base FormID the event carries.
- "KILL 3 CREATURES" uses `QUEST_TRIGGER_KILL_CREATURE`: `game.c` calls
  `quest_note_kill_creature()` for a non-humanoid actor and `quest_note_kill()`
  for a humanoid one, so three settlers do not complete a creature hunt.
- "PICK UP 5 ITEMS" advances once per stack taken (`quest_note_items()`), from
  both container/corpse loot and physics pickups.
- A completed quest ignores further events, so a kill after completion does not
  push the counter past `needed`.
- `quest_sync()` writes `SAVE_QUEST_ACTIVE` for every quest and adds
  `SAVE_QUEST_COMPLETED` when it is done. `quest_apply_save()` restores the
  engine from the loaded `GameState.quests`; the save stores the number of
  completed objectives, so an objective that was in progress restarts at zero.
  `pipboy_data_reset()` reads the same table, so the DATA tab and the save never
  disagree.

The DATA tab is no longer a placeholder: `pipboy_data_placeholder()` returns
`false` and the tab renders the live quest list.

---

## 5. Combat, death and respawn

### 5.1 Hostile melee

A hostile actor inside `NPC_ATTACK_RANGE` (72) stops closing and runs a
wind-up/strike state machine. `npc_world_update()` reports landed strikes as
`NpcAttackEvent[]` and never touches the player's health; `game.c` applies
`game_state_damage_player()` and raises the damage indicator.

Damage scales with the actor's maximum health and is clamped to 4..24, so a
1 HP actor still hurts and a boss does not one-shot. See `docs/NPC.md` §3.2 for
the full state machine and the `NPC_APPROACH_DISTANCE` invariant.

### 5.2 Player death

`GameState.dead` is set when health reaches zero:

1. input is frozen (no movement, no fire, no interact);
2. a red vignette (`0x8B000060`) covers the screen;
3. after `DEATH_RESPAWN_FRAMES` (180, three seconds) the player respawns at
   `scene->spawn` with full health; `A` skips the wait.

`game_state_player_from_save()` clears `dead` and floors HP at 1, so a save
written mid-death cannot load into an unplayable state.

### 5.3 Actor rendering

Actors are skinned `C3M1` meshes, not billboards. `game.c` culls them against
the same frustum as the world geometry, poses the skeleton procedurally and
skins the vertices on the CPU before `C3D_FrameBegin`, then uploads one vertex
block per actor. `submit_characters()` only records the draws.

- The pose cache is keyed by cache slot, asset key, vertex count, yaw, gait
  phase and speed. A standing actor reuses the previous pose bit for bit; only
  `char_skinned` vertices are re-skinned.
- `character_set_begin_frame()` pins every body acquired during a prepare pass.
  A town with more distinct outfits than `CHARACTER_SET_MAX` (16) skips the
  extra actor for that frame instead of evicting a slot that an earlier actor
  already points at. Without the pin, `submit_characters()` would draw the new
  body's meshes with the old actor's uploaded vertices.
- An actor whose body asset is missing keeps its fallback billboard, so a world
  converted without `--characters` still renders.

The pass must run after `stream_draw()`, which sets the camera basis.

### 5.4 Shot blocking

`resolve_shot()` casts three rays: the live-actor hitboxes, the dynamic
physics bodies and `collision_raycast()` against the static world. The nearest
hit wins. A static hit produces a tracer and a spark but no hitmarker and no
damage, so a wall or a ridge protects an actor behind it.
`collision_raycast()` walks the 4096-unit cell grid along the ray, tests the
G5M oriented boxes and triangle meshes, then marches the terrain heightfield
(32-unit steps with a bisection refinement) up to the nearest shape.
`world_run.c` uses the same function for its shot probe.

---

## 6. Converter prerequisites

Two converter bugs had to be fixed before any of this was visible in game:

1. **`ACRE` was ignored.** Fallout: New Vegas writes placed actors as `ACHR`
   in interior cells and `ACRE` in exterior cells. The reader only knew
   `ACHR`, so 2999 of the 6385 actors in `FalloutNV.esm` — including every
   Goodsprings settler — were dropped. `esm.py` now reads both through
   `ACTOR_REF_TYPES`.
2. **World-persistent actors were filed under grid 0,0.** The engine keeps
   them in one pseudo-cell (`0x000846EA`) whatever their position.
   `EsmFile._assign_actors_to_grid()` moves each one to the cell whose
   4096-unit grid square contains it, keyed by worldspace.

After both fixes the Goodsprings region (`-20,-2 .. -15,2`) converts 31
exterior and 27 interior actors.

---

## 7. Tests

| Suite | Checks | Covers |
|---|---:|---|
| `tests/test_loot.c` | 110 | create, determinism, no reroll, take, caps, empty, pool cap |
| `tests/test_quest.c` | 85 | init, visit/talk, creature vs human kill, item stacks, sync, save restore, clear |
| `tests/test_effects.c` | 163 | spawn, lifetimes, gravity, pool cap, determinism |
| `tests/test_npc.c` | 160 | spawn, ray, ray-by-direction, damage, talk, wander, melee, corpse ray, save |
| `tests/test_character.c` | 96 | C3M load/reject, bone roles, topological order, bind pose, arm drop, walk cycle |
| `tests/test_character_set.c` | 135 | CHR1 index, FormID lookup, LRU cache, eviction, frame pinning, pose through the cache |
| `tools/assets/test_esm.py` | 20 | `ACRE` recognition, persistent-cell grid assignment |

```bash
make -C platform/fnvload/tests run
python -B -m unittest discover -s tools/assets
```

### 7.1 Runtime verification

The scripted `combat` autoplay mode exercises the whole chain on the emulator.
It aims at the nearest live actor, teleports beside it once (the nearest actor
sits 1580 units out, beyond weapon range and behind scenery), fires on a 45-frame
cadence, and alternates between fighting and looting a nearby corpse.

Confirmed in `events.log`:

```
event=shot_hit target=npc id=0x00104C80 name=GSEasyPete damage=18.0 killed=0 health=32.0
event=shot_hit target=npc id=0x00104C80 name=GSEasyPete damage=18.0 killed=0 health=14.0
event=shot_hit target=npc id=0x00104C80 name=GSEasyPete damage=18.0 killed=1 health=0.0
event=shot_hit target=npc id=0x0014C448 name=NVCrRaven  damage=18.0 killed=1 health=0.0
event=loot_corpse id=0x00104C80 stacks=3
```

Two actors died from three and two hits respectively, which matches the 18-point
10mm damage against the 50-point actor health. The corpse then yielded three
stacks through the `A: loot` prompt.

The aimbot aims from the eye, not from the feet. A feet-relative pitch sends the
ray over the actor capsule, because the eye sits above the actor's head; that
mistake produced a run with 32 shots and zero hits before it was fixed.

---

## 8. Limits

| Limit | Value | Where |
|---|---:|---|
| Loot containers | 64 | `LOOT_MAX_CONTAINERS` |
| Stacks per container | 8 | `LOOT_MAX_ITEMS` |
| Effect particles | 96 | `EFFECT_MAX` |
| Quests | 8 | `QUEST_MAX` |
| Objectives per quest | 4 | `QUEST_MAX_OBJECTIVES` |
| Cached actor bodies | 16 | `CHARACTER_SET_MAX` |
| Vertices per actor body | 4096 | `CHARACTER_MAX_VERTICES` |
| Death respawn delay | 180 frames | `DEATH_RESPAWN_FRAMES` |

Out of scope for this slice: ranged NPC attacks, factions, full dialogue trees,
barter, merchants, authored `.kf` animations, ragdolls and animated textures.
Shots are blocked by the static G5M collision shapes (oriented boxes and
triangle meshes) and by the terrain heightfield through
`collision_raycast()`.
