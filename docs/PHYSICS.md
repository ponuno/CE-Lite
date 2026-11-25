# Dynamic physics objects

Status: **implemented**, v1. Covers the runtime physics core, the G5M v3
dynamic section, the converter extraction rules and the game-loop wiring.

Related documents:

- `docs/formats/G5M.md` — the on-disk dynamic-object record.
- `docs/ARCHITECTURE.md` — module boundaries and invariants.
- `docs/BUILD-AND-TEST.md` — how to build and run the host test suites.

---

## 1. Scope

The runtime simulates a small, bounded set of movable props: clutter, crates,
weapons, chems, books, keys, armour, soul gems and small activators. Doors
become kinematic bodies so the existing teleport flow keeps working while the
leaf still blocks the player.

It does **not** simulate ragdolls, vehicles, cloth, water or debris fields.
Static world collision keeps using the G5M triangle meshes; dynamic bodies
never use a triangle mesh.

---

## 2. Module layout

| File | Responsibility |
|---|---|
| `physics_shapes.h/.c` | `PhysicsShape`, quaternion helpers, shape validation/AABB/volume/mass, narrowphase (sphere-sphere, sphere-box, box-box SAT, capsule-sphere, capsule-box, sphere-mesh, point-mesh) |
| `physics_events.h/.c` | Bounded 32-entry event ring (`PhysicsEventType`, `PhysicsBreakEvent`) |
| `physics_objects.h/.c` | `PhysicsBody`, `PhysicsBodyRuntime`, `PhysicsBodyPool`, the explicit object state machine |
| `physics_broadphase.h/.c` | Single-bucket AABB grid plus a large-body list |
| `physics_solver.h/.c` | Sequential-impulse contact solver |
| `physics.h/.c` | `PhysicsWorld`, `PhysicsConfig`, `PhysicsMetrics`, `PhysicsWorldQuery`, the fixed step |
| `physics_interaction.h/.c` | Probe, describe, pickup, drop, throw, push, activate, damage, hold |
| `physics_projectiles.h/.c` | Swept-sphere projectiles against expanded AABBs and terrain |
| `physics_save.h/.c` | `PHS1` v1 persistent state |
| `physics_debug.h/.c` | Debug draw callback, metrics formatting, state colours |
| `collision.c` | `collision_physics_query()` — the static-world adapter |

The physics core is **platform-neutral**. It includes `pipboy_types.h`, not
`<3ds.h>`, so the whole simulation builds and unit-tests on a host. Static
world collision arrives through the `PhysicsWorldQuery` callback interface, so
physics has no dependency on G5M or libctru.

---

## 3. Data model

`PhysicsBody` is the logical record (form ID, type, shape, transform, mass,
friction, restitution, flags, material, interaction mask, breakable ID, linked
reference, cell ID). Runtime-only data lives in a parallel
`PhysicsBodyRuntime` array: object state, cached shape, cell, priority, AABB,
inverse mass and broadphase bucket.

`PHYSICS_MAX_BODIES` is 64. There is no allocation during gameplay: a body slot
is reused only after its object reached `PHYSICS_STATE_REMOVED`, so indices
handed to the broadphase, the solver and the renderer stay valid for a whole
step.

### 3.1 Object state machine

```
SPAWNED -> ACTIVE -> SLEEPING -> ACTIVE
ACTIVE  -> GRABBED -> HELD -> THROWN -> ACTIVE
ACTIVE  -> DAMAGED -> BROKEN -> DISABLED -> REMOVED
```

Transitions are an explicit table in `physics_objects.c`; an illegal
transition is rejected rather than silently applied.

---

## 4. Fixed step

`physics_world_step(world, real_dt)` clamps `real_dt` to 0.25 s, caps the
substep count at `max_substeps` (4) and drops the backlog instead of starting a
simulation spiral. `physics_world_fixed_step(world, dt)` runs one deterministic
step and is what the tests use.

Order inside one step:

```
integrate -> broadphase_update -> solver_begin
  -> per body: terrain_contacts, static_contacts (awake only), player_contacts
  -> pair_contacts
  -> solver_solve -> sleep_pass -> kill_pass -> refresh AABBs
```

Defaults (`physics_config_default`):

| Setting | Value |
|---|---|
| gravity | 3000 units/s² |
| max dynamic bodies | 64 |
| max awake bodies | 32 |
| max contact pairs | 128 |
| solver iterations | 4 |
| max substeps | 4 |
| sleep linear | 6.0 units/s |
| sleep angular | 0.35 rad/s |
| sleep frames | 45 |
| kill Z | -100000 |

---

## 5. Broadphase

One bucket per 512-unit cell, 256 buckets, insertion by AABB centre, then a
27-neighbour walk. Bodies whose AABB spans more than one bucket go on a
separate "large body" list (8 slots) that is always visited.

`bucket_head` and `next` store `index + 1` so 0 means "empty"; the walk is
`j = bp->next[j] - 1`.

The pair budget (`PHYSICS_MAX_PAIRS`, 128) is checked **after** the AABB test,
so non-overlapping candidates do not consume it.

---

## 6. Solver

Sequential impulses with `position_correction = 1.0` and `position_bias = 0.0`.
The Baumgarte bias was tried and rejected: it injected energy and prevented
sleep. With full position correction the end-of-step position is stable and the
post-solve velocity is exactly 0, so bodies sleep.

`penetration_slop` is 0.05, not 0.5: the larger value left a visible
half-unit sink/lift cycle on a resting bottle. `integrate()` also applies a
small angular damping (0.97/step) because the centre terrain contact has no
lever arm, so friction alone cannot stop a slow spin.

Boxes use a diagonal principal inertia tensor in body-local axes
(`I = m/3 * (a^2 + b^2)` for the other two half extents), not the old scalar
sphere approximation. A bottle therefore spins quickly around its long axis
and resists end-over-end tumbling; the solver's effective mass and friction
use the same tensor.

One contact per body-pair and per static shape, with contact points chosen to
avoid spurious torque:

- terrain: body-centre XY at the highest ground under the box corners.  The
  contact is deliberately under the centre, not under the deepest corner: a
  single corner contact applies torque, makes a tilted bottle rock, and can
  keep it from sleeping.  This is the stable approximation the one-contact
  solver can afford.  `lowest_points()` samples all eight box corners and
  keeps the four with the lowest world Z; sampling only the local `-Z` face
  misses the ground under an upside-down or tumbling box;
- box vs box: closest point on B to A's centre;
- box vs mesh: corner contacts merged into one averaged contact.

---

## 7. Static world adapter

`collision_physics_query()` returns a `PhysicsWorldQuery`:

- `terrain_height` delegates to `collision_terrain_height`;
- `static_shapes` walks the 3×3 cell neighbourhood, copies every G5M box whose
  world AABB overlaps the query sphere, and appends **one** triangle-mesh shape
  built from a bounded window of at most 64 triangles that overlap the sphere.

The triangle window lives in a module-static scratch buffer. The solver
consumes the shapes immediately, so the pointers are valid only until the next
`static_shapes` call — that is the only supported use.

---

## 8. Converter extraction

`tools/assets/dynamic_objects.py` derives the records. A reference becomes a
dynamic body when **all** of these hold:

1. the base object signature is in `MOVABLE_SIGNATURES`
   (`MISC CONT WEAP AMMO ALCH INGR BOOK KEYM ARMO CLOT SLGM ACTI`);
2. the base object is not an actor;
3. the model has at least one `bhkBoxShape` collision primitive.

The largest box becomes the body shape. Triangle-mesh-only models are skipped:
G5M v3 has no dynamic mesh support.

Mass is `volume × density`, clamped to `[0.5, 250]`. Density, friction and
restitution come from a material class table:

| Material | Density | Friction | Restitution |
|---|---|---|---|
| default | 0.003 | 0.60 | 0.10 |
| metal | 0.020 | 0.45 | 0.35 |
| wood | 0.008 | 0.60 | 0.15 |
| plastic | 0.006 | 0.50 | 0.40 |
| glass | 0.005 | 0.35 | 0.25 |
| stone | 0.030 | 0.75 | 0.05 |
| fabric | 0.003 | 0.85 | 0.02 |
| organic | 0.005 | 0.70 | 0.05 |

Interaction bits follow the signature: `MISC` is pickup/throw/push, `CONT` is
push/activate, `ACTI` is activate/push, everything else is pickup/throw.

Doors are emitted separately as `BODY_KINEMATIC` bodies with
`FLAG_DOOR | FLAG_NO_PLAYER_COLLIDE`, derived from the G5M door record's AABB
and yaw. The existing door teleport flow is untouched.

Both converters accept `--no-dynamic` to write a v2-shaped file with an empty
dynamic section.

---

## 9. Game-loop wiring (`game.c`)

| Hook | Behaviour |
|---|---|
| init | `physics_world_init` with `collision_physics_query()` before the first world load |
| world load | `physics_load_scene` rebuilds the body set from the G5M dynamic section, then `physics_restore_state` applies the save |
| fixed step | `physics_world_set_player` + `physics_world_step(FIXED_DT)` inside the existing 60 Hz accumulator loop |
| interaction | the view ray is cast against doors and dynamic bodies; the nearer hit wins |
| A | take a pickable body into the inventory, otherwise activate or push it |
| ZL | grab the targeted throwable prop, or drop the currently held one |
| R | throw the held body; with no held body, fire the equipped weapon |
| ZR | melee / weapon bash (resolved by `combat_melee`) |
| hold | `physics_interaction_hold` keeps a held body 96 units in front of the eye |
| HUD | the body feeds `top_ui_set_interaction` as `TOP_INTERACT_ITEM` or `TOP_INTERACT_CONTAINER` |
| picked refs | `SAVE_REF_PICKED` makes `physics_load_scene` skip the body on the next load |
| debug draw | `physics_debug_draw` after the cell pass, awake bodies only, when the Pip-Boy debug HUD is on |
| logging | `physics_debug_format` every 300 frames |
| save | `sdmc:/3ds/fnv/physics.sav` on a door transition and at shutdown |

---

## 10. Save format

`PHS1` v1: a 12-byte header plus 44-byte records. Only logical state is
stored — form ID, cell, flags, transform and object state. Contact manifolds,
broadphase buckets and solver caches are transient and never saved.

`physics_save_read` validates the whole section before applying anything; a
malformed section returns -1 and leaves the world untouched. `HELD` and
`GRABBED` are mapped to `ACTIVE` on load.

---

## 11. Known limitations (v1)

- **Visible prop instances require `--dynamic-visuals`.** `prop_models.py`
  writes `props/<base>.f3m` in body-local space and the converter removes the
  static visual/collision copy; `prop_render.c` draws one instance per body.
  A build converted without the flag still has the old behaviour: the visible
  mesh is baked into the static batch and a shot hits the static copy first.
  See `docs/PH-0-physics-diagnosis.md`.
- **`world_run.c` physics is v1.** It now owns a `PhysicsWorld`, adds bodies
  from resident cells, steps them, applies a hit impulse and removes a picked
  body. `collision_set_cell_source(world_find_cell)` must be called before the
  first step, otherwise terrain/static queries fall back to the area singleton
  and props fall through the ground. `world_physics_publish()` copies the
  simulated transform back into `G5mDynamic` so the shot/prompt raycasts follow
  a moved body. The terrain contact is centred under the body (see §6), which
  stops the rocking/jumping that a corner contact caused. It does not yet
  save/restore that state, remove bodies when a cell streams out, or share the
  area path's interaction code.
- **Metrics were a zero snapshot.** `physics_world_refresh_metrics()` was not
  called from `game.c`, so the 300-frame log printed `bodies 0` for a scene
  with 51 bodies. It is now called after the fixed step.
- **One save file.** `physics.sav` holds the last world's dynamic state. Bodies
  are matched by form ID, so a section written for another world applies
  nothing, but the previous world's state is not preserved across a round trip.
- **Convex hulls are approximated.** The format accepts `SHAPE_CONVEX`, but the
  runtime substitutes the bounding box and sets `PHYSICS_FLAG_APPROXIMATED`.
- **No dynamic triangle meshes.** A dynamic record with shape type 4 or 5 is
  coerced to a box by the reader.
- **One mesh per static query.** A body overlapping two static meshes only
  collides with the first one found.
- **64 bodies.** A cell with more movable props than that drops the excess; the
  converter reports the count in `world_report.json`.
- **No ragdolls, vehicles, cloth or debris.**
- **Doors do not swing.** The leaf is a kinematic body at its authored
  transform; opening a door still teleports the player.

---

## 12. Tests

`platform/fnvload/tests/test_physics.c` — 174 checks across 19 functions:
shapes, quaternions, the state machine, broadphase, solver, world step, sleep,
interaction, projectiles, save round-trip and malformed input.

`tools/assets/test_dynamic_objects.py` — 29 tests: quaternion conversion, box
body extraction, shape selection, mass clamping, material and interaction
mapping, door bodies and a G5M round trip.

`tools/assets/test_game_data.py` — G5M v3 round trip, v2 compatibility, bad
dynamic counts, unsupported versions.
