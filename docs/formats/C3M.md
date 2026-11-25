# C3M — skinned character mesh

A `C3M` file is one actor's body: a skeleton, a bind-pose skinned mesh and the
diffuse texture of the outfit. The runtime poses the skeleton procedurally and
skins the vertices on the CPU every frame, so the file carries **no animation
data**.

| | |
|---|---|
| Magic | `C3M1` |
| Version | 1 |
| Endianness | little-endian |
| Alignment | none; every record is packed |
| Writer | `tools/assets/c3m.py` |
| Reader | `platform/fnvload/character.c` |

## Why there is no animation

Fallout: New Vegas animates actors with `.kf` files. Those are large, they are
per-actor, and the euler rotation blocks (`rotationType == 4`) are not decoded
yet. A procedural pose built from the bone *names* is deterministic, costs a few
hundred bytes of code, works for every actor that shares an outfit, and reads
fine at 400×240. The runtime therefore ships one asset per **body model**, not
per actor: the twenty Goodsprings settlers wearing `OutfitRepublican01` share
one file.

## Layout

```
header      44 bytes
bones       76 bytes each
meshes      32 bytes each
vertices    28 bytes each
indices     u16 each
textures    64 bytes each
```

### Header (44 bytes)

| Offset | Type | Field |
|---|---|---|
| 0 | `char[4]` | `"C3M1"` |
| 4 | `u16` | version, `1` |
| 6 | `u16` | bone count, 1–255 |
| 8 | `u16` | mesh count, 1–12 |
| 10 | `u16` | vertex count, total across meshes |
| 12 | `u32` | index count, total across meshes |
| 16 | `u16` | texture count |
| 18 | `u16` | reserved, `0` |
| 20 | `f32[3]` | bind-pose bounds minimum, actor space |
| 32 | `f32[3]` | bind-pose bounds maximum, actor space |

The bounds are the bind pose, not the animated pose. The runtime uses them for
the frustum test and widens them by the walk-cycle swing.

### Bone (76 bytes)

| Offset | Type | Field |
|---|---|---|
| 0 | `char[24]` | name, NUL-padded |
| 24 | `s16` | parent index, `-1` for a root |
| 26 | `u16` | reserved, `0` |
| 28 | `f32[12]` | bind-pose **local** transform, 3×4 row-major |

The local transform is parent-relative, so the runtime resolves the world
matrices once at load. The bone array is **not** in topological order — an
outfit lists `Bip01 L Hand` before `Bip01 L Forearm` — so the loader builds an
`order[]` array in which a parent always precedes its children.

The name is what drives the animation: `character_role_for()` maps
`Bip01 L Thigh`, `Bip01 Head`, `Bip01 Spine1` and friends to a `CharacterRole`,
and the poser rotates by role. A bone whose name matches nothing keeps its bind
transform.

### Mesh (32 bytes)

| Offset | Type | Field |
|---|---|---|
| 0 | `u16` | first vertex |
| 2 | `u16` | vertex count |
| 4 | `u32` | first index |
| 8 | `u32` | index count |
| 12 | `u16` | texture index |
| 14 | `u16` | flags |
| 16 | `f32[3]` | quantisation origin |
| 28 | `f32` | quantisation scale |

Flags: `0x0001` alpha blend, `0x0002` alpha test, `0x0004` two-sided,
`0x0008` unlit.

### Vertex (28 bytes)

| Offset | Type | Field |
|---|---|---|
| 0 | `s16[3]` | bind-pose position, `(pos - origin) * scale` |
| 6 | `s16` | reserved, `0` |
| 8 | `f32[2]` | UV, V already flipped for PICA |
| 16 | `s8[3]` | normal, `-127..127` |
| 19 | `s8` | reserved, `0` |
| 20 | `u8[4]` | bone indices, `0xFF` = unused |
| 24 | `u8[4]` | weights, normalised to sum to 255 |

The quantisation is the same convention as F3M v5: `scale` is chosen so the
bind pose fits in `int16`, capped at 8.0.

### Texture (64 bytes)

A path relative to the asset root, NUL-padded, forward slashes, pointing at a
`.t3x` produced by `tex3ds`.

## `characters.idx` — the FormID map

The runtime cannot find an actor's body from the G5M sidecar, because the body
is not cell geometry. `characters.idx` is the missing link.

| Offset | Type | Field |
|---|---|---|
| 0 | `char[4]` | `"CHR1"` |
| 4 | `u16` | version, `1` |
| 6 | `u16` | count |
| 8 | `u32` | base FormID |
| 12 | `char[32]` | asset key, NUL-padded, no extension |

One row per `NPC_`/`CREA` base object the converted cells place. Rows with a
zero FormID or an empty key are dropped by the writer, and the runtime drops
them again on read. A missing file is not an error: the actors then keep their
billboards.

The writer only indexes assets that actually landed on disk. A row pointing at
a missing file would make the runtime retry the SD read every frame.

## Runtime contract

```
world_load()            -> character_set_load_index(<dir>/characters.idx)
character_set_acquire() -> character_load(<dir>/characters/<key>.c3m)
character_pose()        -> CharacterOutVertex[] for f3m_draw_character_mesh()
```

`CharacterOutVertex` is byte-identical to `F3mPacked5Vertex`, so the world
shader draws a character with the same program it uses for static geometry.

The pose is built in NIF space — `+X` right, `+Y` forward, `+Z` up — and the
actor's yaw is folded in once at the root as `Rz(yaw - π/2)`, because the
runtime measures yaw from `+X`. The skinning matrix is
`boneWorld * inverse(bindWorld)`, which is the identity in the bind pose.

## Error handling

The loader rejects a file and leaves the `Character` empty when:

- the magic is not `C3M1`;
- the version is not `1`;
- the bone count is 0 or above `CHARACTER_MAX_BONES` (96);
- the mesh count is 0 or above `CHARACTER_MAX_MESHES` (12);
- the vertex count exceeds `CHARACTER_MAX_VERTICES` (16384);
- the index count exceeds `CHARACTER_MAX_INDICES` (65535);
- the file is shorter than the header claims.

A rejected asset is not cached, so the actor falls back to its billboard.

## Build modes and validation

The converter has two explicit modes:

| Mode | Geometry | Status |
|---|---|---|
| `preserve` (default) | vertices and triangles unchanged | stable |
| `experimental-cluster` | vertex clustering to a triangle budget | experimental; deformation preservation is not verified |

There is no silent fallback. In `preserve` mode an asset that exceeds the
runtime limits is reported as an error and not written; it is never silently
clustered. In `experimental-cluster` mode the clustered output must pass the
same validation and fit the same limits.

Before writing, and again after reading the written file back, the builder
checks:

- bone count, parent indices and acyclic hierarchy;
- finite bone transforms;
- mesh/vertex/index/texture runtime limits;
- triangle-aligned indices inside each mesh;
- finite positions, UVs and normals;
- bone indices reference the skeleton or are unused;
- every vertex has at least one influence and weights sum to exactly 255;
- the written C3M parses and passes the same checks.

The machine-readable report is `tools/assets/capabilities.py`. It states that
skinned inspection and bind-pose C3M conversion are supported, while verified
deformation-preserving simplification is not yet supported.

## Compatibility

Adding a field means a version bump. The reader accepts version 1 only; a
version it does not know is rejected rather than guessed at.
