# G5M1 game-data sidecar format

Status: canonical contract for version 2.

- Producer/reader: `tools/assets/game_data.py`.
- Runtime reader: `platform/fnvload/game_data.c`.
- Purpose: data the renderer does not store: terrain heights, spawn, door
  links and static collision shapes.
- Endianness: little-endian.
- Alignment: none; fields are written and read sequentially with no padding.
- Variability: variable-length door/shape arrays and terrain grids.
- Strings: none in G5M1 v2.

---

## 1. File header

| Type | Field | Notes |
|---|---|---|
| `char[4]` | magic | `G5M1` |
| `u32` | version | must be 2 |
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
| door records | | see below |
| `u32` | shape_count | no explicit reader limit beyond file size |
| shape records | | see below |

Terrain is always present in v2. A cell without LAND data must still write the
grid (the converter uses a flat/zero or fallback grid) and clear
`CELL_HAS_TERRAIN`.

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

## 6. Error handling

| Condition | Required behavior |
|---|---|
| Not `G5M1` | reject: "not a G5M1 file" |
| Version != 2 | reject and name the version |
| `scene_count > 64` | reject |
| `cell_count > 4096` | reject |
| `door_count > 65536` | reject |
| Truncated fixed/array data | reject and report the offset |
| `shape.vertex_count * 3` not matching bytes | reject |
| Door destination index out of range | keep the door, mark the link unusable |
| Missing terrain flag | use the stored grid only if the flag is set; otherwise fall back |

The Python reader rejects invalid counts and truncation. The runtime reader
must not read past the file buffer and must fail the scene load rather than
continuing with partially initialized arrays.

---

## 7. Compatibility rules

- v2 is the only version the current Python and runtime readers accept.
- v1 files are not silently upgraded; a migration must be explicit.
- Adding a field requires a version bump.
- Shape type values are append-only.
- Scene/cell flags are append-only bit assignments.
