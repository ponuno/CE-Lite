#!/usr/bin/env python3
"""Reader/writer for the F3M1 mesh format used by the 3DS viewers.

F3M1 is deliberately small: one static triangle mesh per batch, with
per-vertex position/UV/normal and 16-bit indices.  The same file is consumed by
``platform/3dsviewer`` and by stage 4 of ``platform/fnvload``.

Layout (little-endian)::

    char magic[4] = "F3M1"
    u32 version = 1
    u32 mesh_count
    f32 bounds_min[3]
    f32 bounds_max[3]
    per mesh:
        u32 vertex_count
        u32 index_count
        f32 color[4]                 # RGB tint + alpha (alpha < 1 = transparent)
        u32 texture_length
        char texture[texture_length] # UTF-8, "/" separators; empty = untextured
        f32 vertex[vertex_count][8]  # x y z | u v | nx ny nz
        u16 index[index_count]

The writer accepts any object with ``vertices`` (list of 3-tuples),
``indices`` (list of ints), ``uvs``, ``normals``, ``material_color``,
``material_alpha`` and ``texture`` attributes, i.e. ``nif.Mesh`` or the
grouped meshes built by ``convert_cell``.
"""

from __future__ import annotations

import struct

MAGIC = b"F3M1"
VERSION = 1
VERTEX_FORMAT = "<8f"
VERTEX_SIZE = struct.calcsize(VERTEX_FORMAT)

SCENE_HEADER = struct.Struct("<4sII6f")
MESH_HEADER = struct.Struct("<II4fI")


class F3MError(Exception):
    pass


class F3MMesh:
    """A mesh read back from an F3M1 file."""

    __slots__ = ("name", "vertices", "indices", "uvs", "normals", "color",
                 "texture")

    def __init__(self):
        self.name = ""
        self.vertices: list[tuple[float, float, float]] = []
        self.indices: list[int] = []
        self.uvs: list[tuple[float, float]] = []
        self.normals: list[tuple[float, float, float]] = []
        self.color = (1.0, 1.0, 1.0, 1.0)
        self.texture: str | None = None


def compute_bounds(meshes) -> tuple[list[float], list[float]]:
    lo = [1e30, 1e30, 1e30]
    hi = [-1e30, -1e30, -1e30]
    for mesh in meshes:
        for v in mesh.vertices:
            for i in range(3):
                if v[i] < lo[i]:
                    lo[i] = v[i]
                if v[i] > hi[i]:
                    hi[i] = v[i]
    if lo[0] > hi[0]:
        raise F3MError("scene has no vertices")
    return lo, hi


def write_f3m(path: str, meshes, flip_v: bool = True,
              transparent_last: bool = False) -> tuple[list[float], list[float]]:
    """Write ``meshes`` and return (bounds_min, bounds_max)."""
    batches = [m for m in meshes if m.vertices and m.indices]
    if not batches:
        raise F3MError("scene has no renderable geometry")

    if transparent_last:
        batches.sort(key=lambda m: 1 if _alpha(m) < 0.999 else 0)

    for mesh in batches:
        if len(mesh.vertices) > 0xFFFF:
            raise F3MError(
                f"{getattr(mesh, 'name', 'mesh')}: {len(mesh.vertices)} vertices; "
                "F3M1 supports at most 65535")
        if mesh.indices and max(mesh.indices) >= len(mesh.vertices):
            raise F3MError(
                f"{getattr(mesh, 'name', 'mesh')}: index out of range")

    lo, hi = compute_bounds(batches)

    with open(path, "wb") as f:
        f.write(SCENE_HEADER.pack(MAGIC, VERSION, len(batches), *lo, *hi))
        for mesh in batches:
            name = (mesh.texture or "").encode("utf-8")
            r, g, b = getattr(mesh, "material_color", (1.0, 1.0, 1.0))
            alpha = _alpha(mesh)
            f.write(MESH_HEADER.pack(len(mesh.vertices), len(mesh.indices),
                                     r, g, b, alpha, len(name)))
            f.write(name)
            for i, p in enumerate(mesh.vertices):
                u, v = mesh.uvs[i] if i < len(mesh.uvs) else (0.0, 0.0)
                if flip_v:
                    v = 1.0 - v
                nx, ny, nz = (mesh.normals[i] if i < len(mesh.normals)
                              else (0.0, 0.0, 1.0))
                f.write(struct.pack(VERTEX_FORMAT,
                                    p[0], p[1], p[2], u, v, nx, ny, nz))
            f.write(struct.pack(f"<{len(mesh.indices)}H", *mesh.indices))
    return lo, hi


def _alpha(mesh) -> float:
    alpha = getattr(mesh, "material_alpha", 1.0)
    try:
        alpha = float(alpha)
    except (TypeError, ValueError):
        alpha = 1.0
    return min(1.0, max(0.0, alpha))


def read_f3m(path: str) -> dict:
    """Read an F3M1 file into plain Python data (used by tests/tools)."""
    with open(path, "rb") as f:
        data = f.read()
    if len(data) < SCENE_HEADER.size:
        raise F3MError("file is too short for an F3M1 header")
    magic, version, count, *rest = SCENE_HEADER.unpack_from(data, 0)
    if magic != MAGIC:
        raise F3MError("not an F3M1 file")
    if version != VERSION:
        raise F3MError(f"unsupported F3M1 version {version}")
    lo, hi = rest[:3], rest[3:]
    p = SCENE_HEADER.size
    meshes = []
    for i in range(count):
        if p + MESH_HEADER.size > len(data):
            raise F3MError(f"mesh {i}: truncated header")
        vcount, icount, r, g, b, a, tlen = MESH_HEADER.unpack_from(data, p)
        p += MESH_HEADER.size
        texture = data[p:p + tlen].decode("utf-8", "replace")
        p += tlen
        expected = vcount * VERTEX_SIZE + icount * 2
        if p + expected > len(data):
            raise F3MError(f"mesh {i}: truncated vertex/index data")
        mesh = F3MMesh()
        mesh.name = f"mesh{i}"
        mesh.color = (r, g, b, a)
        mesh.texture = texture or None
        for _ in range(vcount):
            x, y, z, u, v, nx, ny, nz = struct.unpack_from(VERTEX_FORMAT, data, p)
            p += VERTEX_SIZE
            mesh.vertices.append((x, y, z))
            mesh.uvs.append((u, v))
            mesh.normals.append((nx, ny, nz))
        if icount:
            mesh.indices = list(struct.unpack_from(f"<{icount}H", data, p))
            p += icount * 2
        meshes.append(mesh)
    return {"bounds_min": lo, "bounds_max": hi, "meshes": meshes}
