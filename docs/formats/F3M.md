# F3M1 / F3M2 binary format

Status: canonical contract for the current writer (version 5) and readers
(versions 1–5).

- Producer: `tools/assets/f3m.py`, used by `convert_cell.py`,
  `convert_cells.py`, `convert_area.py`, `convert_world.py`.
- Consumers: `platform/fnvload/render_f3m.c`,
  `platform/3dsviewer/source/main.c`.
- Endianness: little-endian.
- Alignment: none. Every field is read/written sequentially; there is no
  padding between fields or records. Do not add implicit padding.
- Strings: raw UTF-8 bytes preceded by a `u32` byte length. They are not
  NUL-terminated. An empty string means "no texture" where applicable.

---

## 1. F3M1 scene

Magic: `F3M1`.

### 1.1 Scene header (36 bytes)

| Offset | Type | Field | Notes |
|---:|---|---|---|
| 0 | `char[4]` | magic | `F3M1` |
| 4 | `u32` | version | writer: 5; reader accepts 1–5 |
| 8 | `u32` | mesh_count | number of mesh records that follow |
| 12 | `f32[3]` | bounds_min | scene AABB minimum |
| 24 | `f32[3]` | bounds_max | scene AABB maximum |

No scene name in F3M1. The camera, if any, is in `camera.txt` for the debug
viewer.

### 1.2 Mesh records

The mesh header depends on the scene version. All versions end with
`index_count` `u16` indices immediately after the vertex array.

#### Version 1 (legacy)

Header (`<II4fI`, 28 bytes):

| Type | Field |
|---|---|
| `u32` | vertex_count |
| `u32` | index_count |
| `f32[4]` | color RGBA |
| `u32` | texture_length |

Then `texture_length` bytes of UTF-8 texture path.

Vertex (`<8f`, 32 bytes): `position[3]`, `uv[2]`, `normal[3]`.
Version 1 has no flags, no normal-map name and no tangent.

#### Versions 2–3

Header (`<II4fIII`, 36 bytes):

| Type | Field |
|---|---|
| `u32` | vertex_count |
| `u32` | index_count |
| `f32[4]` | color RGBA |
| `u32` | flags |
| `u32` | texture_length |
| `u32` | normal_length |

Then texture bytes, then normal-map bytes.

Vertex (`<11f`, 44 bytes): `position[3]`, `uv[2]`, `normal[3]`,
`tangent[3]`.

Version 2 and version 3 use the same layout. Version 3 defines
`FLAG_ALPHA_BLEND`; older files infer transparency from `alpha < 1`.

#### Version 4

Same 36-byte header as versions 2–3.

Vertex (`<5f8b`, 28 bytes): `position[3]` (`f32`), `uv[2]` (`f32`),
`normal[4]` (`s8`, last component is padding/127), `tangent[4]` (`s8`,
last component is padding/127).

Normals and tangents are signed bytes in `[-127, 127]`, decoded as
`component / 127.0`.

#### Version 5 (current writer)

Header (`<II4fIII3ff`, 52 bytes):

| Type | Field |
|---|---|
| `u32` | vertex_count |
| `u32` | index_count |
| `f32[4]` | color RGBA |
| `u32` | flags |
| `u32` | texture_length |
| `u32` | normal_length |
| `f32[3]` | origin |
| `f32` | scale |

Then texture bytes, normal bytes.

Vertex (`<4h2f8b`, 24 bytes):

| Type | Field |
|---|---|
| `s16[4]` | quantized position `x y z pad` |
| `f32[2]` | UV |
| `s8[4]` | normal `x y z 127` |
| `s8[4]` | tangent `x y z 127` |

Position decoding:

```text
world_xyz = quantized_xyz / scale + origin
```

`scale` is chosen by the writer as
`min(8.0, 32760.0 / max_half_extent)`, with a minimum behavior for degenerate
meshes. The runtime vertex shader receives `posScale` and `meshOrigin`.

### 1.3 Flags

| Bit | Name | Meaning |
|---:|---|---|
| 0 | `FLAG_UNLIT` | no fixed-function lighting |
| 1 | `FLAG_ALPHA_TEST` | enable alpha test |
| 2 | `FLAG_TWO_SIDED` | disable back-face culling |
| 3 | `FLAG_TERRAIN` | terrain batch |
| 4 | `FLAG_WATER` | water batch; drawn first in the transparent pass |
| 5 | `FLAG_DETAIL` | unit 1 is a tiled detail map, not a normal map |
| 6 | `FLAG_ALPHA_BLEND` | material belongs in the blended pass |
| 8–15 | alpha threshold | `u8` in the low byte of the field |
| 16–19 | alpha test func | Gamebryo test function + 1; 0 = legacy |
| 20–23 | blend source | Gamebryo `AlphaFunction` source + 1 |
| 24–27 | blend destination | Gamebryo `AlphaFunction` destination + 1 |

Bits outside these ranges are reserved. Readers must not interpret them as
new semantics; writers must not silently reuse them.

### 1.4 Limits and validation

- `vertex_count` and `index_count` are `u32`, but indices are `u16`, so a mesh
  may address at most 65,535 vertices.
- The writer rejects an empty scene, a mesh with no vertices/indices, an
  out-of-range index, or more than 65,535 vertices.
- The reader rejects a short header, an unsupported version, a truncated mesh
  header, and truncated vertex/index data.
- Mesh order is the draw order the converter chose. Do not reorder on read.

---

## 2. F3M2 multi-cell container

Magic: `F3M2`.

### 2.1 Container header (12 bytes)

| Type | Field |
|---|---|
| `char[4]` | magic |
| `u32` | version (same accepted range 1–5; writer 5) |
| `u32` | cell_count |

### 2.2 Cell record

Cell header (`<I6f5fI`, 52 bytes):

| Type | Field |
|---|---|
| `u32` | name_length |
| `f32[3]` | bounds_min |
| `f32[3]` | bounds_max |
| `f32[3]` | camera eye |
| `f32` | yaw (degrees) |
| `f32` | pitch (degrees) |
| `u32` | mesh_count |

Then `name_length` UTF-8 bytes, then `mesh_count` mesh records encoded exactly
as the F3M1 mesh records for the same container version.

### 2.3 Entry names and streaming tiers

The runtime does not read grid coordinates from the file: it parses the entry
name. Three shapes exist.

| Name | Meaning |
|---|---|
| `cell_<gx>_<gy>` | Full geometry of one exterior cell: terrain, water, props, doors, items. |
| `cell_<gx>_<gy>.mid` | Simplified copy of the same cell: authored `_lod.nif` geometry with props below `--mid-drop-size` dropped, no terrain, no water, no alpha-blended materials. |
| `lod` | The baked level-4 terrain carpet, one entry for the whole area. |

`convert_area.py --stream` writes the full entry for every cell and, unless
`--no-mid-lod` is given, a `.mid` entry next to it. The runtime keeps a
Manhattan radius-1 bubble of full cells, a Chebyshev radius-2 ring of `.mid`
cells around it, and the `lod` carpet. A `.mid` entry is never resident at the
same time as the full entry of its cell: the full one wins, so the same
building is never drawn twice. When a cell becomes full, its `.mid` entry stays
resident until the full one has finished streaming, so walking into a mid cell
does not open a hole for the frames the full cell takes to arrive.

The entry count is bounded by `F3M_MAX_CELLS` (48) in
`platform/fnvload/render_f3m.h`; `convert_area.py` refuses to write a file that
would not fit.

### 2.4 Compatibility

- F3M2 v1–v5 are readable with the same per-mesh version rules as F3M1.
- The converter writes F3M2 v5.
- A cell with no renderable meshes is omitted by the writer. A container with
  no cells is an error.
- The runtime treats each cell as an independent streamable unit. Cell names
  are diagnostic; grid coordinates are carried separately in G5M/W5M.
- A file without `.mid` entries still streams: the mid ring is simply empty and
  the world ends at the full bubble, which is the pre-mid behaviour.

---

## 3. Coordinate and texture conventions

- Positions are world-space, Z-up, right-handed in the same convention as the
  converted source geometry.
- Camera yaw/pitch in F3M2 are degrees. Yaw 0 points +X; yaw 90 points +Y.
- UVs are stored after the converter's V decision. The default is
  `v' = 1 - v` because Gamebryo/D3D uses a top-left texture origin while
  tex3ds/PICA200 uses bottom-left. `--no-flip-v` is debug-only.
- Normal maps use texture unit 1. Detail maps also use unit 1 and are selected
  by `FLAG_DETAIL`.
- Alpha-test-only materials stay in the opaque pass when
  `FLAG_ALPHA_BLEND` is clear. Do not infer blending from alpha alone for v3+
  files.

---

## 4. Error handling contract

| Condition | Required behavior |
|---|---|
| Not `F3M1`/`F3M2` | reject with a clear "not an F3M" error |
| Unsupported version | reject and name the version |
| Truncated header/data | reject and name the record/offset |
| Index >= vertex_count | writer rejects; reader should reject or skip the mesh, never crash |
| Empty scene/container | writer rejects |
| Unknown flag bits | preserve; do not invent behavior |
| Missing texture file | runtime falls back and logs; never fail the whole world load |

---

## 5. Compatibility rules

1. A reader must accept every version it claims to support.
2. A writer must write one version and document it. Current: 5.
3. Adding a field requires a version bump. Do not extend a version in place.
4. Removing or reinterpreting a flag requires a version bump or a new flag.
5. Old files must remain loadable unless a deliberate migration is recorded in
   `docs/decisions/`.
