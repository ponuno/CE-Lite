#!/usr/bin/env python3
"""C3M: a skinned, animated character mesh for the CE-Lite runtime.

The runtime draws actors as real geometry instead of coloured billboards, so
the converter has to hand it three things the static F3M path never needed:

* a **skeleton** -- bone names, parents and bind-pose local transforms;
* a **skinned mesh** -- bind-pose vertices plus up to four bone influences;
* a **material** -- the diffuse texture of the outfit.

Animation itself is not stored.  The runtime drives the skeleton procedurally
from the bone names (``Bip01 L Thigh`` and friends), which keeps the asset small
and works for every actor without shipping a KF per creature.  ``docs/formats/
C3M.md`` describes the layout.

Vertex layout, 28 bytes:

    i16 pos[3]      bind-pose position, quantised around the mesh origin
    i16 pad
    f32 uv[2]
    s8  normal[3]
    s8  pad
    u8  bone[4]     skeleton bone index, 0xFF = unused
    u8  weight[4]   normalised to sum to 255

Run the unit tests with:
    python tools/assets/test_c3m.py
"""

from __future__ import annotations

import math
import os
import struct

MAGIC = b"C3M1"
VERSION = 1

HEADER = struct.Struct("<4sHHHHIHH6f")
BONE = struct.Struct("<24shh12f")
MESH = struct.Struct("<HHIIHH4f")
VERTEX = struct.Struct("<3h h 2f 3b b 4B 4B")
INDEX = struct.Struct("<H")

BONE_NAME_MAX = 24
TEXTURE_PATH_MAX = 64
MAX_INFLUENCES = 4
UNUSED_BONE = 0xFF

# Mirrors platform/fnvload/character.h.  These are hard limits: the runtime
# rejects the whole asset, and the actor then falls back to its billboard.
# The arrays behind them are heap-allocated per loaded body.  The 2026-11-14
# values come from the measured worst case in the expanded region: 10,854
# vertices / 40,644 indices; the old 4096 rejected every human body.
RUNTIME_MAX_BONES = 96
RUNTIME_MAX_MESHES = 12
RUNTIME_MAX_VERTICES = 16384
RUNTIME_MAX_INDICES = 65535
RUNTIME_LIMITS = {
    "max_bones": RUNTIME_MAX_BONES,
    "max_meshes": RUNTIME_MAX_MESHES,
    "max_vertices": RUNTIME_MAX_VERTICES,
    "max_indices": RUNTIME_MAX_INDICES,
    "max_textures": RUNTIME_MAX_MESHES,
    "max_influences": MAX_INFLUENCES,
}

# Quantisation of the bind-pose position, same convention as F3M v5: the mesh
# stores an origin and a scale, and the vertex holds (pos - origin) * scale.
POS_SCALE_MAX = 8.0
POS_HALF_RANGE = 32760.0

# Mesh flags.
MESH_FLAG_ALPHA_BLEND = 0x0001
MESH_FLAG_ALPHA_TEST = 0x0002
MESH_FLAG_TWO_SIDED = 0x0004
MESH_FLAG_UNLIT = 0x0008


class C3mError(Exception):
    pass


class Bone:
    """One skeleton bone.

    ``local`` is the bind-pose transform relative to the parent, as a 3x4
    row-major matrix (rotation and scale in the first three columns, the
    translation in the fourth).
    """

    __slots__ = ("name", "parent", "local")

    def __init__(self, name: str, parent: int, local):
        self.name = name
        self.parent = parent
        # Accept a 3x4 or 4x4 matrix, or an already flattened 12-float list.
        # Only the first three rows are stored: the fourth is always 0 0 0 1.
        if local and isinstance(local[0], (list, tuple)):
            self.local = [float(value) for row in local[:3] for value in row]
        else:
            self.local = [float(value) for value in local[:12]]

    def __repr__(self) -> str:
        return f"Bone({self.name!r}, parent={self.parent})"


class Mesh:
    """One drawable part of a character.

    ``vertices`` holds ``(pos, uv, normal, bones, weights)`` tuples in bind
    pose, ``indices`` is a triangle list into that array and ``origin``/``scale``
    are the quantisation the file uses.
    """

    __slots__ = ("name", "texture", "flags", "origin", "scale", "vertices",
                 "indices")

    def __init__(self, name: str = "", texture: str = ""):
        self.name = name
        self.texture = texture
        self.flags = 0
        self.origin = [0.0, 0.0, 0.0]
        self.scale = 1.0
        self.vertices: list[tuple] = []
        self.indices: list[int] = []

    @property
    def triangle_count(self) -> int:
        return len(self.indices) // 3


class Character:
    """A complete character asset: one skeleton and one or more meshes."""

    def __init__(self):
        self.bones: list[Bone] = []
        self.meshes: list[Mesh] = []
        self.textures: list[str] = []
        self.bounds_min = [0.0, 0.0, 0.0]
        self.bounds_max = [0.0, 0.0, 0.0]

    @property
    def triangle_count(self) -> int:
        return sum(mesh.triangle_count for mesh in self.meshes)

    @property
    def vertex_count(self) -> int:
        return sum(len(mesh.vertices) for mesh in self.meshes)

    def bone_index(self, name: str) -> int:
        for index, bone in enumerate(self.bones):
            if bone.name == name:
                return index
        return -1

    def texture_index(self, path: str) -> int:
        if path not in self.textures:
            self.textures.append(path)
        return self.textures.index(path)


# ---- quantisation -----------------------------------------------------------


def _quantise(mesh: Mesh) -> None:
    """Pick the origin/scale that keeps the bind pose inside int16."""
    lo = [1e30, 1e30, 1e30]
    hi = [-1e30, -1e30, -1e30]
    for pos, _uv, _n, _b, _w in mesh.vertices:
        for k in range(3):
            if pos[k] < lo[k]:
                lo[k] = pos[k]
            if pos[k] > hi[k]:
                hi[k] = pos[k]
    if lo[0] > hi[0]:
        mesh.origin = [0.0, 0.0, 0.0]
        mesh.scale = 1.0
        return
    mesh.origin = [(lo[k] + hi[k]) * 0.5 for k in range(3)]
    half = max((hi[k] - lo[k]) * 0.5 for k in range(3))
    mesh.scale = (min(POS_SCALE_MAX, POS_HALF_RANGE / half)
                  if half > 1e-6 else POS_SCALE_MAX)


def _q8(value: float) -> int:
    return max(-127, min(127, int(round(value * 127.0))))


# ---- influences and normalisation -------------------------------------------


def normalise_influences(pairs) -> tuple[list[int], list[int]]:
    """Return four bone slots and weights that sum to exactly 255.

    ``pairs`` may contain more than four influences, duplicate bones or an
    unused slot.  Invalid/zero entries are dropped, the strongest four are
    kept, and the largest weight absorbs integer rounding so the runtime never
    sees a short weight sum.
    """
    cleaned: dict[int, float] = {}
    for bone, weight in pairs:
        try:
            bone = int(bone)
            weight = float(weight)
        except (TypeError, ValueError):
            continue
        if bone < 0 or bone == UNUSED_BONE or weight <= 0.0:
            continue
        cleaned[bone] = cleaned.get(bone, 0.0) + weight
    ranked = sorted(cleaned.items(), key=lambda item: (-item[1], item[0]))
    ranked = ranked[:MAX_INFLUENCES]
    if not ranked:
        ranked = [(0, 1.0)]
    total = sum(weight for _bone, weight in ranked)
    if total <= 0.0:
        ranked = [(0, 1.0)]
        total = 1.0
    scaled = [max(0, min(255, int(round(weight / total * 255.0))))
              for _bone, weight in ranked]
    diff = 255 - sum(scaled)
    if diff:
        scaled[0] = max(0, min(255, scaled[0] + diff))
        if sum(scaled) != 255:
            # Defensive fallback for pathological rounding; the first slot is
            # always the strongest and carries the remainder.
            scaled = [0] * len(scaled)
            scaled[0] = 255
    bones = [UNUSED_BONE] * MAX_INFLUENCES
    weights = [0] * MAX_INFLUENCES
    for slot, ((bone, _weight), value) in enumerate(zip(ranked, scaled)):
        bones[slot] = bone
        weights[slot] = value
    return bones, weights


# ---- decimation -------------------------------------------------------------


def decimate(mesh: Mesh, target_triangles: int) -> Mesh:
    """Vertex-cluster ``mesh`` down to roughly ``target_triangles``.

    Clustering is crude next to a real edge-collapse, but it is stable, it never
    produces holes, and at 400x240 the difference does not read.  Vertices that
    land in the same grid cell are merged: positions and UVs are averaged, bone
    weights are summed and renormalised, and triangles that collapse to a line
    are dropped.
    """
    if target_triangles <= 0 or mesh.triangle_count <= target_triangles:
        return mesh

    lo = [1e30, 1e30, 1e30]
    hi = [-1e30, -1e30, -1e30]
    for pos, _uv, _n, _b, _w in mesh.vertices:
        for k in range(3):
            if pos[k] < lo[k]:
                lo[k] = pos[k]
            if pos[k] > hi[k]:
                hi[k] = pos[k]
    extent = max(hi[k] - lo[k] for k in range(3))
    if extent <= 1e-6:
        return mesh

    def cluster(cell: float):
        inv = 1.0 / cell
        lookup: dict[tuple[int, int, int], int] = {}
        remap = [0] * len(mesh.vertices)
        out: list[list] = []
        for index, (pos, uv, normal, bones, weights) in enumerate(mesh.vertices):
            key = (int((pos[0] - lo[0]) * inv),
                   int((pos[1] - lo[1]) * inv),
                   int((pos[2] - lo[2]) * inv))
            slot = lookup.get(key)
            if slot is None:
                slot = len(out)
                lookup[key] = slot
                # Weights accumulate per *bone*, not per influence slot.  Two
                # vertices in the same cell routinely carry different bones in
                # the same slot, and summing by slot would hand one bone's
                # weight to another -- including to the unused slot, whose
                # weight the runtime drops, which drags the vertex toward the
                # origin and spikes it out of the mesh.
                out.append([list(pos), list(uv), list(normal),
                            {bone: weight for bone, weight in zip(bones, weights)
                             if weight > 0 and bone != UNUSED_BONE}, 1])
            else:
                acc = out[slot]
                for k in range(3):
                    acc[0][k] += pos[k]
                    acc[2][k] += normal[k]
                for k in range(2):
                    acc[1][k] += uv[k]
                for bone, weight in zip(bones, weights):
                    if weight > 0 and bone != UNUSED_BONE:
                        acc[3][bone] = acc[3].get(bone, 0) + weight
                acc[4] += 1
            remap[index] = slot
        indices = []
        for tri in range(0, len(mesh.indices) - 2, 3):
            a = remap[mesh.indices[tri]]
            b = remap[mesh.indices[tri + 1]]
            c = remap[mesh.indices[tri + 2]]
            if a == b or b == c or a == c:
                continue
            indices.extend((a, b, c))
        return out, indices

    # Binary search the cell size.  Eight steps is plenty: the result only has
    # to land near the budget, and a monotone search cannot oscillate.
    best = None
    low, high = extent * 0.002, extent * 0.5
    for _ in range(8):
        cell = (low + high) * 0.5
        out, indices = cluster(cell)
        count = len(indices) // 3
        if best is None or abs(count - target_triangles) < abs(
                best[0] - target_triangles):
            best = (count, out, indices)
        if count > target_triangles:
            low = cell
        else:
            high = cell
    if best is None:
        return mesh

    _count, out, indices = best
    result = Mesh(mesh.name, mesh.texture)
    result.flags = mesh.flags
    for pos, uv, normal, bone_weights, n in out:
        inv = 1.0 / n
        merged_pos = [pos[k] * inv for k in range(3)]
        merged_uv = [uv[k] * inv for k in range(2)]
        merged_normal = [normal[k] * inv for k in range(3)]
        length = sum(v * v for v in merged_normal) ** 0.5
        if length > 1e-9:
            merged_normal = [v / length for v in merged_normal]
        else:
            merged_normal = [0.0, 0.0, 1.0]
        # Keep the four strongest influences and renormalise to 0..255.
        merged_bones, merged_weights = normalise_influences(
            list(bone_weights.items()))
        result.vertices.append((tuple(merged_pos), tuple(merged_uv),
                                tuple(merged_normal), tuple(merged_bones),
                                tuple(merged_weights)))
    result.indices = indices
    _quantise(result)
    return result


# ---- writing ----------------------------------------------------------------


def write_c3m(path: str, character: Character) -> None:
    """Serialise ``character`` to ``path``."""
    if not character.bones:
        raise C3mError("character has no bones")
    if len(character.bones) > 255:
        raise C3mError(f"{len(character.bones)} bones exceeds the 255 limit")

    # Build the texture table before the header: the header carries its size and
    # the mesh records carry indices into it.
    character.textures = []
    for mesh in character.meshes:
        character.texture_index(mesh.texture)
    if len(character.textures) > 0xFFFF:
        raise C3mError("too many textures")

    vertex_total = 0
    index_total = 0
    for mesh in character.meshes:
        _quantise(mesh)
        vertex_total += len(mesh.vertices)
        index_total += len(mesh.indices)
    if vertex_total > 0xFFFF:
        raise C3mError(f"{vertex_total} vertices exceeds the 65535 limit")

    lo = [1e30, 1e30, 1e30]
    hi = [-1e30, -1e30, -1e30]
    for mesh in character.meshes:
        for pos, _uv, _n, _b, _w in mesh.vertices:
            for k in range(3):
                if pos[k] < lo[k]:
                    lo[k] = pos[k]
                if pos[k] > hi[k]:
                    hi[k] = pos[k]
    if lo[0] > hi[0]:
        lo = [0.0, 0.0, 0.0]
        hi = [0.0, 0.0, 0.0]
    character.bounds_min = lo
    character.bounds_max = hi

    with open(path, "wb") as f:
        f.write(HEADER.pack(MAGIC, VERSION, len(character.bones),
                            len(character.meshes), vertex_total, index_total,
                            len(character.textures), 0,
                            lo[0], lo[1], lo[2], hi[0], hi[1], hi[2]))
        for bone in character.bones:
            name = bone.name.encode("utf-8")[:BONE_NAME_MAX - 1]
            f.write(BONE.pack(name.ljust(BONE_NAME_MAX, b"\0"),
                              bone.parent, 0, *bone.local))
        first_vertex = 0
        first_index = 0
        for mesh in character.meshes:
            f.write(MESH.pack(first_vertex, len(mesh.vertices),
                              first_index, len(mesh.indices),
                              character.texture_index(mesh.texture),
                              mesh.flags,
                              mesh.origin[0], mesh.origin[1], mesh.origin[2],
                              mesh.scale))
            first_vertex += len(mesh.vertices)
            first_index += len(mesh.indices)
        for mesh in character.meshes:
            for pos, uv, normal, bones, weights in mesh.vertices:
                q = [max(-32767, min(32767, int(round(
                    (pos[k] - mesh.origin[k]) * mesh.scale)))) for k in range(3)]
                f.write(VERTEX.pack(q[0], q[1], q[2], 0,
                                    uv[0], uv[1],
                                    _q8(normal[0]), _q8(normal[1]),
                                    _q8(normal[2]), 0,
                                    bones[0], bones[1], bones[2], bones[3],
                                    weights[0], weights[1], weights[2],
                                    weights[3]))
        for mesh in character.meshes:
            f.write(struct.pack(f"<{len(mesh.indices)}H", *mesh.indices))
        for texture in character.textures:
            raw = texture.encode("utf-8")[:TEXTURE_PATH_MAX - 1]
            f.write(raw.ljust(TEXTURE_PATH_MAX, b"\0"))


# ---- reading ----------------------------------------------------------------


def read_c3m(path: str) -> Character:
    """Parse a C3M file.  Used by the tests and by the asset inspector."""
    with open(path, "rb") as f:
        data = f.read()
    if len(data) < HEADER.size:
        raise C3mError(f"{path}: file is too short")
    (magic, version, bone_count, mesh_count, vertex_count, index_count,
     texture_count, _reserved, *bounds) = HEADER.unpack_from(data, 0)
    if magic != MAGIC:
        raise C3mError(f"{path}: bad magic {magic!r}")
    if version != VERSION:
        raise C3mError(f"{path}: unsupported version {version}")

    character = Character()
    character.bounds_min = bounds[0:3]
    character.bounds_max = bounds[3:6]

    p = HEADER.size
    for _ in range(bone_count):
        if p + BONE.size > len(data):
            raise C3mError(f"{path}: truncated bone table")
        fields = BONE.unpack_from(data, p)
        p += BONE.size
        name = fields[0].split(b"\0", 1)[0].decode("utf-8", "replace")
        character.bones.append(Bone(name, fields[1], fields[3:15]))

    mesh_headers = []
    for _ in range(mesh_count):
        if p + MESH.size > len(data):
            raise C3mError(f"{path}: truncated mesh table")
        mesh_headers.append(MESH.unpack_from(data, p))
        p += MESH.size

    vertex_base = p
    p += vertex_count * VERTEX.size
    index_base = p
    p += index_count * INDEX.size
    for _ in range(texture_count):
        if p + TEXTURE_PATH_MAX > len(data):
            raise C3mError(f"{path}: truncated texture table")
        raw = data[p:p + TEXTURE_PATH_MAX]
        p += TEXTURE_PATH_MAX
        character.textures.append(
            raw.split(b"\0", 1)[0].decode("utf-8", "replace"))

    for (first_vertex, count, first_index, indices, texture, flags,
         ox, oy, oz, scale) in mesh_headers:
        mesh = Mesh("", character.textures[texture]
                    if texture < len(character.textures) else "")
        mesh.flags = flags
        mesh.origin = [ox, oy, oz]
        mesh.scale = scale if scale > 1e-6 else 1.0
        for i in range(count):
            fields = VERTEX.unpack_from(data, vertex_base +
                                        (first_vertex + i) * VERTEX.size)
            pos = tuple((fields[k] / mesh.scale) + mesh.origin[k]
                        for k in range(3))
            uv = (fields[4], fields[5])
            normal = (fields[6] / 127.0, fields[7] / 127.0, fields[8] / 127.0)
            bones = tuple(fields[10:14])
            weights = tuple(fields[14:18])
            mesh.vertices.append((pos, uv, normal, bones, weights))
        mesh.indices = list(struct.unpack_from(
            f"<{indices}H", data, index_base + first_index * INDEX.size))
        character.meshes.append(mesh)
    return character


# ---- validation -------------------------------------------------------------


def _finite(values) -> bool:
    try:
        return all(math.isfinite(float(value)) for value in values)
    except (TypeError, ValueError):
        return False


def _bone_cycle(bones) -> bool:
    for start in range(len(bones)):
        seen: set[int] = set()
        index = start
        while index != -1:
            if index in seen:
                return True
            seen.add(index)
            if index < 0 or index >= len(bones):
                break
            index = int(bones[index].parent)
    return False


def validate_character(character: Character, limits: dict | None = None) -> dict:
    """Check a C3M character before it is written or indexed.

    This validates the output contract, not the source NIF: index ranges,
    finite geometry, valid bone references, exactly-normalised weights and the
    runtime array limits.  A failed result is an error, never a review-only
    warning, because the runtime would reject the whole asset.
    """
    limits = {**RUNTIME_LIMITS, **(limits or {})}
    checks: list[dict] = []
    errors: list[str] = []
    warnings: list[str] = []

    def check(name: str, ok: bool, detail: str) -> None:
        checks.append({"id": name, "status": "passed" if ok else "failed",
                       "detail": detail})
        if not ok:
            errors.append(f"{name}: {detail}")

    bones = list(character.bones or [])
    meshes = list(character.meshes or [])
    total_vertices = sum(len(mesh.vertices) for mesh in meshes)
    total_indices = sum(len(mesh.indices) for mesh in meshes)
    measured = {
        "bones": len(bones),
        "meshes": len(meshes),
        "vertices": total_vertices,
        "indices": total_indices,
        "triangles": total_indices // 3,
        "textures": len({mesh.texture for mesh in meshes}),
    }

    check("bone_count", 1 <= len(bones) <= int(limits["max_bones"]),
          f"{len(bones)} bones (allowed 1..{limits['max_bones']})")
    bad_parents = [
        (index, bone.parent) for index, bone in enumerate(bones)
        if not (bone.parent == -1
                or 0 <= int(bone.parent) < len(bones))]
    check("bone_parents", not bad_parents,
          "all parents are -1 or a valid bone index"
          if not bad_parents else f"invalid parents: {bad_parents[:8]}")
    check("bone_cycles", not _bone_cycle(bones),
          "bone hierarchy has no cycle")
    bad_transforms = [
        index for index, bone in enumerate(bones)
        if len(bone.local) != 12 or not _finite(bone.local)]
    check("bone_transforms_finite", not bad_transforms,
          "all bind transforms are 12 finite floats"
          if not bad_transforms else
          f"invalid transforms on bones: {bad_transforms[:8]}")

    check("mesh_count", 1 <= len(meshes) <= int(limits["max_meshes"]),
          f"{len(meshes)} meshes (allowed 1..{limits['max_meshes']})")
    check("vertex_count", 0 < total_vertices <= int(limits["max_vertices"]),
          f"{total_vertices} vertices (max {limits['max_vertices']})")
    check("index_count", 0 < total_indices <= int(limits["max_indices"]),
          f"{total_indices} indices (max {limits['max_indices']})")
    check("texture_count",
          measured["textures"] <= int(limits["max_textures"]),
          f"{measured['textures']} textures (max {limits['max_textures']})")

    misaligned = [index for index, mesh in enumerate(meshes)
                  if len(mesh.indices) % 3]
    check("indices_triangle_aligned", not misaligned,
          "every index list is a triangle list"
          if not misaligned else f"meshes with a partial triangle: {misaligned[:8]}")

    bad_indices = []
    bad_positions = []
    bad_uvs = []
    bad_normals = []
    bad_bones = []
    bad_weights = []
    short_sums = []
    no_influence = []
    for mesh_index, mesh in enumerate(meshes):
        count = len(mesh.vertices)
        for index in mesh.indices:
            if not isinstance(index, int) or index < 0 or index >= count:
                bad_indices.append((mesh_index, index, count))
                break
        for vertex_index, (position, uv, normal, vertex_bones,
                           weights) in enumerate(mesh.vertices):
            if not _finite(position):
                bad_positions.append((mesh_index, vertex_index))
            if not _finite(uv):
                bad_uvs.append((mesh_index, vertex_index))
            if not _finite(normal):
                bad_normals.append((mesh_index, vertex_index))
            used = 0
            weight_sum = 0
            for bone, weight in zip(vertex_bones, weights):
                bone = int(bone)
                weight = int(weight)
                if not 0 <= weight <= 255:
                    bad_weights.append((mesh_index, vertex_index, weight))
                    break
                if bone == UNUSED_BONE:
                    if weight != 0:
                        bad_weights.append(
                            (mesh_index, vertex_index, "unused-bone weight"))
                        break
                    continue
                if not 0 <= bone < len(bones):
                    bad_bones.append((mesh_index, vertex_index, bone))
                    break
                if weight > 0:
                    used += 1
                    weight_sum += weight
            if used == 0:
                no_influence.append((mesh_index, vertex_index))
            elif weight_sum != 255:
                short_sums.append((mesh_index, vertex_index, weight_sum))

    check("indices_in_range", not bad_indices,
          "all indices point inside their mesh"
          if not bad_indices else f"out-of-range indices: {bad_indices[:8]}")
    check("finite_positions", not bad_positions,
          "all bind positions are finite"
          if not bad_positions else f"non-finite positions: {bad_positions[:8]}")
    check("finite_uvs", not bad_uvs,
          "all UVs are finite"
          if not bad_uvs else f"non-finite UVs: {bad_uvs[:8]}")
    check("finite_normals", not bad_normals,
          "all normals are finite"
          if not bad_normals else f"non-finite normals: {bad_normals[:8]}")
    check("bone_indices", not bad_bones,
          "all bone indices exist in the skeleton or are unused"
          if not bad_bones else f"invalid bone indices: {bad_bones[:8]}")
    check("vertex_influences", not no_influence,
          "every vertex has at least one weighted bone"
          if not no_influence else
          f"vertices without an influence: {no_influence[:8]}")
    check("weight_range", not bad_weights,
          "all weights are 0..255 and unused bones carry zero"
          if not bad_weights else f"invalid weights: {bad_weights[:8]}")
    check("weights_normalized", not short_sums,
          "all weights sum to 255"
          if not short_sums else f"weight sums: {short_sums[:8]}")

    return {
        "schema_version": 1,
        "status": "passed" if not errors else "failed",
        "checks": checks,
        "errors": errors,
        "warnings": warnings,
        "limits": dict(limits),
        "measured": measured,
    }


def validate_c3m_file(path: str, limits: dict | None = None) -> dict:
    """Read a written C3M and validate the contract it actually contains."""
    try:
        character = read_c3m(path)
    except Exception as exc:  # noqa: BLE001 - report the format error
        return {
            "schema_version": 1,
            "status": "failed",
            "checks": [{"id": "read", "status": "failed",
                        "detail": f"{type(exc).__name__}: {exc}"}],
            "errors": [f"read: {type(exc).__name__}: {exc}"],
            "warnings": [],
            "limits": {**RUNTIME_LIMITS, **(limits or {})},
            "measured": {},
        }
    report = validate_character(character, limits)
    report["path"] = path
    report["bytes"] = os.path.getsize(path)
    return report


# ---- CLI --------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Inspect a C3M character.")
    ap.add_argument("c3m")
    args = ap.parse_args(argv)
    character = read_c3m(args.c3m)
    print(f"{args.c3m}: {len(character.bones)} bones, "
          f"{len(character.meshes)} meshes, {character.vertex_count} verts, "
          f"{character.triangle_count} tris")
    for mesh in character.meshes:
        print(f"  {mesh.name or '-':24s} v={len(mesh.vertices):5d} "
              f"t={mesh.triangle_count:5d} {mesh.texture}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
