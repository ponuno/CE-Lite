# G5M1 game-data sidecar format

Status: canonical contract for version 5.

- Producer/reader: `tools/assets/game_data.py`.
- Runtime reader: `platform/fnvload/game_data.c`.
- Purpose: data the renderer does not store: terrain heights, spawn, door
  links, static collision shapes, dynamic physics objects, placed actors,
  loose items, container contents and NPC inventories.
- Endianness: little-endian.
- Alignment: none; fields are written and read sequentially with no padding.
- Variability: variable-length door/shape/dynamic arrays and terrain grids.
- Strings: one fixed 32-byte ASCII name per NPC record (section 7).

---

## 1. File header

| Type | Field | Notes |
|---|---|---|
| `char[4]` | magic | `G5M1` |
| `u32` | version | 5 when written; readers accept 2, 3, 4 and 5 |
| `u32` | scene_count | current reader limit: 64 |

Then `scene_count` scene records.

---

## 2. Scene record

Fixed region first:

| Type | Field | Notes |
|---|---|---|
| `u32` | form_id | ESM form ID |
| `i32` | grid_x | world grid X |
| `i32` | grid_y | world grid Y |
| `u32` | flags | scene flags |
| `f32` | water_height | world Z |
| `f32[3]` | spawn | feet position, world units |
| `f32` | spawn_yaw | radians |
| `u32` | cell_count | current reader limit: 4096 |

Then `cell_count` cell records.

After all cells:

| Type | Field |
|---|---|
| `f32[6]` | lod_aabb: min xyz, max xyz |

### 2.1 Scene flags

| Bit | Name | Meaning |
|---:|---|---|
| 0 | `SCENE_EXTERIOR` | exterior scene |
| 1 | `SCENE_HAS_WATER` | water present; `water_height` valid |
| 2 | `SCENE_INTERIOR` | interior scene |

---

## 3. Cell record

| Type | Field | Notes |
|---|---|---|
| `u32` | form_id | ESM cell form ID |
| `i32` | gx | grid X |
| `i32` | gy | grid Y |
| `u32` | flags | cell flags |
| `f32[1089]` | terrain | 33×33 world-space Z, row-major `y*33 + x` |
| `u32` | door_count | current reader limit: 65536 |
| door records | | see section 4 |
| `u32` | shape_count | current reader limit: 65536 |
| shape records | | see section 5 |
| `u32` | dynamic_count | **v3+ only**; current reader limit: 65536 |
| dynamic records | | **v3+ only**; see section 6 |
| `u32` | npc_count | **v4+ only**; current reader limit: 65536 |
| npc records | | **v4+ only**; see section 7 |
| `u32` | item_count | **v5 only**; current reader limit: 65536 |
| item records | | **v5 only**; see section 8 |
| `u32` | container_count | **v5 only**; current reader limit: 65536 |
| container records | | **v5 only**; see section 9 |

Terrain is always present. A cell without LAND data must still write the grid
(the converter uses a flat/zero or fallback grid) and clear
`CELL_HAS_TERRAIN`.

The dynamic section is the only difference between v2 and v3. A v2 file ends
the cell record after the last shape; a v3 file always writes `dynamic_count`,
even when it is zero. The NPC section is the only difference between v3 and
v4: a v4 file always writes `npc_count`, even when it is zero. The item and
container sections are the only difference between v4 and v5: a v5 file always
writes both counts, even when they are zero.

### 3.1 Cell flags

| Bit | Name | Meaning |
|---:|---|---|
| 0 | `CELL_HAS_TERRAIN` | terrain grid is valid |
| 1 | `CELL_INTERIOR` | interior cell |

---

## 4. Door record

`<I3f f 6f i i 3f f I`

| Type | Field | Notes |
|---|---|---|
| `u32` | form_id | door REFR form ID |
| `f32[3]` | pos | world position |
| `f32` | yaw | radians |
| `f32[6]` | aabb | min xyz, max xyz for the interaction ray |
| `i32` | dest_scene | index into the file's scenes, or -1 |
| `i32` | dest_cell | index into the destination scene's cells, or -1 |
| `f32[3]` | dest_pos | destination feet position |
| `f32` | dest_yaw | destination yaw, radians |
| `u32` | locked | 0 = open, 1 = locked |

If `dest_scene == -1` or `dest_cell == -1`, the runtime may use `dest_pos` or
fall back to the current scene. It must not treat the door as a valid link to
another file.

---

## 5. Static shape record

Header `SHAPE_HEADER`:

| Type | Field |
|---|---|
| `u32` | type |
| `f32[16]` | transform, row-major 4×4 |
| `f32[3]` | dims |
| `f32[6]` | bounds: world AABB min xyz, max xyz |
| `u32` | vertex_count |

Then:

| Type | Field |
|---|---|
| `f32[vertex_count*3]` | vertices |
| `u32` | index_count |
| `u16[index_count]` | indices |

### 5.1 Shape types

| Value | Type | `dims` meaning |
|---:|---|---|
| 1 | box | half extents |
| 2 | sphere | radius in `dims[0]` |
| 3 | capsule | radius, height |
| 4 | convex | ignored; use vertices |
| 5 | triangle mesh | ignored; use vertices/indices |

`transform` is row-major. Translation is at `[3], [7], [11]`. Shapes with no
vertices still have a valid `dims`/`bounds` for primitives.

---

## 6. Dynamic object record (v3)

`DYNAMIC_RECORD`, `<IIIII 3f 4f 8f f f f IIII`, 108 bytes.

| Type | Field | Notes |
|---|---|---|
| `u32` | form_id | REFR form ID; unique within the cell |
| `u32` | base_form_id | base object form ID |
| `u32` | flags | `FLAG_*` bits, see 6.2 |
| `u32` | body_type | `BODY_*`, see 6.1 |
| `u32` | shape_type | same values as 5.1 |
| `f32[3]` | position | world-space centre of mass |
| `f32[4]` | rotation | quaternion `x, y, z, w` |
| `f32[8]` | shape_data | shape parameters, see 6.3 |
| `f32` | mass | kg-equivalent; 0 for static/kinematic |
| `f32` | friction | 0..1 |
| `f32` | restitution | 0..1 |
| `u32` | material | material class index, 0 = default |
| `u32` | interaction_flags | `ACTION_*` bits, see 6.4 |
| `u32` | breakable_id | 0 = not breakable, else a breakable group ID |
| `u32` | linked_reference | form ID this body drives (door leaf, breakable) |

### 6.1 Body types

| Value | Name | Meaning |
|---:|---|---|
| 0 | `BODY_STATIC` | never moves; solver treats as immovable |
| 1 | `BODY_DYNAMIC` | full rigid body |
| 2 | `BODY_KINEMATIC` | moved by script/door logic, pushes dynamics |
| 3 | `BODY_TRIGGER` | no collision response, fires events |
| 4 | `BODY_PROJECTILE` | swept-sphere integration |

### 6.2 Body flags

| Bit | Name | Meaning |
|---:|---|---|
| 0x0001 | `FLAG_PICKUP` | can be taken into the inventory |
| 0x0002 | `FLAG_PUSH` | responds to the player push action |
| 0x0004 | `FLAG_THROW` | can be thrown |
| 0x0008 | `FLAG_ACTIVATE` | responds to the activate action |
| 0x0010 | `FLAG_BREAKABLE` | participates in breakables |
| 0x0020 | `FLAG_PERSISTENT` | always streamed with the cell |
| 0x0040 | `FLAG_NO_PLAYER_COLLIDE` | excluded from player collision |
| 0x0080 | `FLAG_APPROXIMATED` | shape is a bounding-box approximation |
| 0x0100 | `FLAG_LOCKED` | door is locked |
| 0x0200 | `FLAG_DOOR` | body is a door leaf |
| 0x0400 | `FLAG_TRIGGER` | body is a trigger volume |

`0x0800` (`PHYSICS_FLAG_HELD`) is runtime-only and never written to disk.

### 6.3 `shape_data` layout

| Index | Box | Sphere | Capsule | Convex / mesh |
|---|---|---|---|---|
| 0 | half x | radius | radius | unused |
| 1 | half y | unused | half height | unused |
| 2 | half z | unused | unused | unused |
| 3..7 | unused | unused | unused | unused |

Unused slots are written as 0.0. Convex and triangle-mesh dynamic bodies are
not supported in v3: the converter must emit a box or sphere and set
`FLAG_APPROXIMATED`. The runtime rejects a dynamic record whose `shape_type`
is 4 or 5.

### 6.4 Interaction flags

| Bit | Name |
|---:|---|
| 0x01 | `ACTION_PUSH` |
| 0x02 | `ACTION_PICKUP` |
| 0x04 | `ACTION_DROP` |
| 0x08 | `ACTION_THROW` |
| 0x10 | `ACTION_ACTIVATE` |
| 0x20 | `ACTION_OPEN` |
| 0x40 | `ACTION_TRIGGER` |
| 0x80 | `ACTION_DAMAGE` |

---

## 7. NPC record (v4)

`NPC_RECORD`, `<III 3f f f f f 32s`, 72 bytes.

| Type | Field | Notes |
|---|---|---|
| `u32` | form_id | ACHR reference form ID; unique within the cell |
| `u32` | base_form_id | `NPC_` or `CREA` base object |
| `u32` | flags | `NPC_FLAG_*` bits, see 7.1 |
| `f32[3]` | pos | feet position, world units |
| `f32` | yaw | radians |
| `f32` | health | starting health; the runtime clamps `<= 0` to 1 |
| `f32` | radius | interaction capsule radius |
| `f32` | height | interaction capsule height |
| `char[32]` | name | NUL-padded ASCII display name |

`pos[2]` is the actor's feet and `height` runs up from there to the top of
the head. A record with a non-positive radius or height is repaired by the
runtime to 16 / 128 and logged; the converter already clamps them.

The runtime does not use `radius`/`height` as a single capsule. It lays out a
set of body-part capsules -- head, torso, pelvis, two arms, two legs for a
humanoid, body plus head for a quadruped -- scaled from `height`, so a shot
reports which part it struck and the damage is scaled accordingly. See
`platform/fnvload/hitbox.h`.

### 7.1 NPC flags

| Bit | Name | Meaning |
|---:|---|---|
| 0x0001 | `NPC_FLAG_HOSTILE` | attacks on sight; the HUD uses the hostile crosshair |
| 0x0002 | `NPC_FLAG_ESSENTIAL` | cannot die; damage leaves it at 1 HP |
| 0x0004 | `NPC_FLAG_DEAD` | starts dead |
| 0x0008 | `NPC_FLAG_FRIENDLY` | greeting line, neutral crosshair |
| 0x0010 | `NPC_FLAG_TRADER` | trader greeting line |
| 0x0020 | `NPC_FLAG_GUARD` | guard greeting line |
| 0x0040 | `NPC_FLAG_PERSISTENT` | always streamed with the cell |
| 0x0080 | `NPC_FLAG_HUMANOID` | biped: use the humanoid body-part layout, not the quadruped one |

Flags are append-only and must stay in sync with `platform/fnvload/npc.h` and
`platform/fnvload/game_data.h`.

The `name` field is the record's `FULL` subrecord — the string the game shows
in the dialogue box and the crosshair label ("Doc Mitchell", "Goodsprings
Settler"). When a base object has no `FULL`, the converter follows its `TPLT`
template chain and uses the first template that has one; a leveled actor such
as `LvlGoodspringsPowderGanger` therefore still reads "Powder Ganger". Only
when the whole chain is nameless does the converter fall back to the editor
ID, and then it strips the template/spawner prefix and size qualifier
(`VSpawnTier1CoyoteMed` -> "Coyote"). An editor ID that starts with an acronym
run is kept verbatim, because splitting it reads worse than the ID itself.

---

## 8. Item record (v5)

`ITEM_RECORD`, `<III 3f 3f i i f`, 48 bytes.

| Type | Field | Notes |
|---|---|---|
| `u32` | form_id | REFR form ID; unique within the cell |
| `u32` | base_form_id | the concrete item base object, after leveled-list expansion |
| `u32` | flags | `G5M_FLAG_*` bits, see 8.1 |
| `f32[3]` | pos | world position |
| `f32[3]` | rot | Euler rotation, radians |
| `i32` | count | stack size, 1..9999 |
| `i32` | value | caps per unit, from the base object's `DATA` |
| `f32` | weight | pounds per unit, from the base object's `DATA` |

A loose item is a reference the player can pick up without opening a
container. References that already became a dynamic physics body are not
repeated here: those carry `G5M_FLAG_PICKUP` in the dynamic record instead.

### 8.1 Item flags

| Bit | Name | Meaning |
|---:|---|---|
| 0x0001 | `G5M_ITEM_WEAPON` | weapon |
| 0x0002 | `G5M_ITEM_AID` | aid, food or chem |
| 0x0004 | `G5M_ITEM_APPAREL` | armor or clothing |
| 0x0008 | `G5M_ITEM_AMMO` | ammunition |

The flags are a display hint for the Pip-Boy, not a behaviour switch.

---

## 9. Container record (v5)

`CONTAINER_HEADER`, `<III`, 12 bytes, then `stack_count` item stacks.

| Type | Field | Notes |
|---|---|---|
| `u32` | form_id | REFR form ID |
| `u32` | base_form_id | `CONT` base object |
| `u32` | stack_count | 0..8; current reader limit: 8 |

Each stack is `ITEM_ENTRY`, `<Ii`, 8 bytes:

| Type | Field | Notes |
|---|---|---|
| `u32` | base_form_id | concrete item base object |
| `i32` | count | stack size, 1..9999 |

The contents are the authored `CNTO` list with every `LVLI` expanded, so the
runtime shows what the crate actually holds instead of rolling its own loot.
An empty container is authoritative: the runtime must not substitute a random
table. `stack_count` above 8 is a format error; the converter merges stacks of
the same base object and drops the smallest until it fits.

---

## 10. NPC inventory (v5)

Immediately after the NPC records, a v5 cell writes one inventory per NPC:

`NPC_ITEMS_HEADER`, `<II`, 8 bytes, then `stack_count` `ITEM_ENTRY` records.

| Type | Field | Notes |
|---|---|---|
| `u32` | npc_form_id | the ACHR form ID from section 7 |
| `u32` | stack_count | 0..8 |

The runtime uses this for the "search the body" loot window. A missing header
for an NPC means an empty inventory, not an error.

---

## 11. Error handling

| Condition | Required behavior |
|---|---|
| Not `G5M1` | reject: "not a G5M1 file" |
| Version not in {2, 3, 4, 5} | reject and name the version |
| `scene_count > 64` | reject |
| `cell_count > 4096` | reject |
| `door_count > 65536` | reject |
| `shape_count > 65536` | reject |
| `dynamic_count > 65536` | reject |
| `npc_count > 65536` | reject |
| `item_count > 65536` | reject |
| `container_count > 65536` | reject |
| `stack_count > 8` | reject |
| Truncated fixed/array data | reject and report the offset |
| `shape.vertex_count * 3` not matching bytes | reject |
| Door destination index out of range | keep the door, mark the link unusable |
| Missing terrain flag | use the stored grid only if the flag is set; otherwise fall back |
| Dynamic `shape_type` 4 or 5 | coerce to a box and set `FLAG_APPROXIMATED` |
| Dynamic `body_type > 4` | coerce to `BODY_DYNAMIC` |
| Dynamic `mass <= 0` on a `BODY_DYNAMIC` | clamp to 1.0 and warn |
| NPC `radius` or `height` `<= 0` | use 16 / 128 and warn |
| NPC `health <= 0` | clamp to 1.0 |
| Item `count <= 0` | clamp to 1 |
| NPC inventory header with no matching NPC | ignore the block |

The Python reader rejects invalid counts and truncation. The runtime reader
must not read past the file buffer and must fail the scene load rather than
continuing with partially initialized arrays.

---

## 12. Compatibility rules

- Writers always emit version 5. Readers accept 2, 3, 4 and 5.
- A v2 file has no dynamic section; the runtime loads it with zero dynamic
  bodies and the cell behaves exactly as before.
- A v3 file has no NPC section; the runtime loads it with zero actors.
- A v4 file has no item or container section; the runtime loads it with zero
  loose items and zero authored containers, and falls back to its own loot
  tables.
- v1 files are not silently upgraded; a migration must be explicit.
- Adding a field requires a version bump.
- Shape type values are append-only.
- Scene/cell flags are append-only bit assignments.
- Body types, body flags and interaction flags are append-only and must stay
  in sync with `platform/fnvload/physics_objects.h` and
  `platform/fnvload/physics_interaction.h`.
- NPC flags are append-only and must stay in sync with
  `platform/fnvload/npc.h` and `platform/fnvload/game_data.h`.
- Item flags are append-only and must stay in sync with
  `platform/fnvload/item_catalog.h` and `platform/fnvload/game_data.h`.
