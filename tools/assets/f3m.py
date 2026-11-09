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
MAGIC2 = b"F3M2"
VERSION2 = 1
VERTEX_FORMAT = "<8f"
VERTEX_SIZE = struct.calcsize(VERTEX_FORMAT)

SCENE_HEADER = struct.Struct("<4sII6f")
MESH_HEADER = struct.Struct("<II4fI")
CELL_HEADER = struct.Struct("<I6f5fI")   # name_len, bounds_min/max, eye, yaw, pitch, mesh_count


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

    @property
    def material_color(self):
        return self.color[:3]

    @property
    def material_alpha(self):
        return self.color[3]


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
            _write_mesh(f, mesh, flip_v)
    return lo, hi


def _write_mesh(f, mesh, flip_v: bool) -> None:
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
        f.write(struct.pack(VERTEX_FORMAT, p[0], p[1], p[2], u, v, nx, ny, nz))
    f.write(struct.pack(f"<{len(mesh.indices)}H", *mesh.indices))


def write_f3m2(path: str, cells, flip_v: bool = True,
               transparent_last: bool = True) -> None:
    """Write several cells into one F3M2 container.

    ``cells`` is a list of dicts with ``name``, ``bounds_min``, ``bounds_max``,
    ``camera`` (``eye``, ``yaw``, ``pitch``) and ``meshes`` (mesh-like objects).
    The runtime switches cells with L/R; each cell keeps its own camera.
    """
    prepared = []
    for cell in cells:
        name = str(cell.get("name") or "cell")
        batches = [m for m in cell.get("meshes", ()) if m.vertices and m.indices]
        if not batches:
            continue
        if transparent_last:
            batches.sort(key=lambda m: 1 if _alpha(m) < 0.999 else 0)
        for mesh in batches:
            if len(mesh.vertices) > 0xFFFF:
                raise F3MError(
                    f"{name}: {len(mesh.vertices)} vertices; F3M2 supports at most 65535")
            if mesh.indices and max(mesh.indices) >= len(mesh.vertices):
                raise F3MError(f"{name}: index out of range")
        lo = list(cell.get("bounds_min") or compute_bounds(batches)[0])
        hi = list(cell.get("bounds_max") or compute_bounds(batches)[1])
        cam = cell.get("camera") or {}
        eye = list(cam.get("eye") or ((lo[0] + hi[0]) * 0.5,
                                      (lo[1] + hi[1]) * 0.5,
                                      (lo[2] + hi[2]) * 0.5))
        yaw = float(cam.get("yaw", 0.0))
        pitch = float(cam.get("pitch", 0.0))
        prepared.append((name, lo, hi, eye, yaw, pitch, batches))

    if not prepared:
        raise F3MError("no renderable cells")

    with open(path, "wb") as f:
        f.write(struct.pack("<4sII", MAGIC2, VERSION2, len(prepared)))
        for name, lo, hi, eye, yaw, pitch, batches in prepared:
            raw = name.encode("utf-8")
            f.write(CELL_HEADER.pack(len(raw), *lo, *hi, *eye, yaw, pitch,
                                     len(batches)))
            f.write(raw)
            for mesh in batches:
                _write_mesh(f, mesh, flip_v)


def _alpha(mesh) -> float:
    alpha = getattr(mesh, "material_alpha", 1.0)
    try:
        alpha = float(alpha)
    except (TypeError, ValueError):
        alpha = 1.0
    alpha = min(1.0, max(0.0, alpha))
    if alpha >= 0.999 and getattr(mesh, "alpha_blend", False):
        return 0.99
    return alpha


def _read_mesh(data: bytes, p: int, index: int) -> tuple[F3MMesh, int]:
    if p + MESH_HEADER.size > len(data):
        raise F3MError(f"mesh {index}: truncated header")
    vcount, icount, r, g, b, a, tlen = MESH_HEADER.unpack_from(data, p)
    p += MESH_HEADER.size
    texture = data[p:p + tlen].decode("utf-8", "replace")
    p += tlen
    expected = vcount * VERTEX_SIZE + icount * 2
    if p + expected > len(data):
        raise F3MError(f"mesh {index}: truncated vertex/index data")
    mesh = F3MMesh()
    mesh.name = f"mesh{index}"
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
    return mesh, p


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
        mesh, p = _read_mesh(data, p, i)
        meshes.append(mesh)
    return {"bounds_min": lo, "bounds_max": hi, "meshes": meshes}


def read_f3m2(path: str) -> dict:
    """Read an F3M2 multi-cell container."""
    with open(path, "rb") as f:
        data = f.read()
    if len(data) < 12:
        raise F3MError("file is too short for an F3M2 header")
    magic, version, count = struct.unpack_from("<4sII", data, 0)
    if magic != MAGIC2:
        raise F3MError("not an F3M2 file")
    if version != VERSION2:
        raise F3MError(f"unsupported F3M2 version {version}")
    p = 12
    cells = []
    for ci in range(count):
        if p + CELL_HEADER.size > len(data):
            raise F3MError(f"cell {ci}: truncated header")
        (nlen, lo0, lo1, lo2, hi0, hi1, hi2, eye0, eye1, eye2, yaw,
         pitch, mcount) = CELL_HEADER.unpack_from(data, p)
        p += CELL_HEADER.size
        name = data[p:p + nlen].decode("utf-8", "replace")
        p += nlen
        meshes = []
        for mi in range(mcount):
            mesh, p = _read_mesh(data, p, mi)
            meshes.append(mesh)
        cells.append({
            "name": name,
            "bounds_min": [lo0, lo1, lo2],
            "bounds_max": [hi0, hi1, hi2],
            "camera": {"eye": [eye0, eye1, eye2], "yaw": yaw, "pitch": pitch},
            "meshes": meshes,
        })
    return {"cells": cells}
