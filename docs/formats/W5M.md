# W5M1 world index format

Status: canonical contract for version 1.

- Producer/reader: `tools/assets/world_index.py`.
- Runtime reader: `platform/fnvload/world.c`.
- Purpose: one compact index describing an exterior world grid, per-cell
  bounds, separate terrain-LOD blocks, spawn point and asset roots.
- Endianness: little-endian.
- Alignment: none; sequential fields.
- Strings: `u32` byte length followed by UTF-8 bytes. Maximum accepted length
  in the Python reader: 4096 bytes.

The index stores no file offsets. File names are derived from the grid:

```text
<cell_dir>/<gx>_<gy>.f3m
<cell_dir>/<gx>_<gy>.game
<lod_dir>/<bx>_<by>.f3m
```

---

## 1. Header

| Type | Field | Notes |
|---|---|---|
| `char[4]` | magic | `W5M1` |
| `u32` | version | must be 1 |
| `u32` | world_id | ESM world form ID |
| `i32[2]` | grid_min | `x, y` |
| `i32[2]` | grid_max | `x, y` |
| `u32` | cell_count | current reader limit: 1,000,000 |

Then `cell_count` cell records.

## 2. Cell record (`<ii6fI`, 28 bytes)

| Type | Field | Notes |
|---|---|---|
| `i32` | gx | grid X |
| `i32` | gy | grid Y |
| `f32[3]` | bounds_min | world AABB minimum |
| `f32[3]` | bounds_max | world AABB maximum |
| `u32` | flags | cell flags |

### 2.1 Cell flags

| Bit | Name | Meaning |
|---:|---|---|
| 0 | `CELL_HAS_LAND` | cell has terrain/LAND |
| 1 | `CELL_HAS_WATER` | cell has water |
| 2 | `CELL_HAS_SCENE` | `cells/<gx>_<gy>.f3m` exists |
| 3 | `CELL_HAS_GAME` | `cells/<gx>_<gy>.game` exists |

## 3. LOD block count and records

After all cells:

| Type | Field | Notes |
|---|---|---|
| `u32` | lod_count | current reader limit: 1,000,000 |

Then `lod_count` records (`<ii6fI`, 28 bytes):

| Type | Field |
|---|---|
| `i32` | bx |
| `i32` | by |
| `f32[3]` | bounds_min |
| `f32[3]` | bounds_max |
| `u32` | flags |

### 3.1 LOD flags

| Bit | Name | Meaning |
|---:|---|---|
| 0 | `LOD_HAS_SCENE` | `lod/<bx>_<by>.f3m` exists |

## 4. Spawn

| Type | Field | Notes |
|---|---|---|
| `f32[3]` | spawn | world units |
| `f32` | spawn_yaw | radians |

## 5. Asset roots

Three length-prefixed UTF-8 strings in order:

1. `texture_root` — texture directory relative to the world root.
2. `cell_dir` — cell directory relative to the world root.
3. `lod_dir` — LOD directory relative to the world root.

They must be relative paths. The runtime resolves them under the world
directory selected by `worldonly.txt` or the default `sdmc:/3ds/fnvviewer/world/`.

## 6. Error handling

The Python reader enforces:

| Condition | Behavior |
|---|---|
| Not `W5M1` | reject |
| Version != 1 | reject and name the version |
| `cell_count > 1,000,000` | reject |
| `lod_count > 1,000,000` | reject |
| Truncated fixed data | reject with offset |
| String length > 4096 | reject |
| Trailing bytes after the last string | reject |

The runtime must reject an unsupported version or a short read and fail the
world load. It must not infer missing cells by scanning the directory.

## 7. Compatibility rules

- Version 1 is the only accepted version.
- Grid/file naming is part of the format. Do not change it without a version
  bump and a runtime migration.
- Adding a field requires a version bump.
- Flag bits are append-only.
