#!/usr/bin/env python3
"""Reader/writer for the F3M1/F3M2 mesh formats used by the 3DS viewers.

F3M1 is deliberately small: one static triangle mesh per batch, with
per-vertex position/UV/normal/tangent and 16-bit indices.  The same file is
consumed by ``platform/3dsviewer`` and by stage 4 of ``platform/fnvload``.

Layout (little-endian, version 2)::

    char magic[4] = "F3M1"
    u32 version = 2
    u32 mesh_count
    f32 bounds_min[3]
    f32 bounds_max[3]
    per mesh:
        u32 vertex_count
        u32 index_count
        f32 color[4]                 # RGB tint + alpha (alpha < 1 = transparent)
        u32 flags                    # bit0 unlit, bit1 alpha-test, bit2 two-sided,
                                     # bits 8..15 alpha-test threshold,
                                     # bits 16..19 Gamebryo test func + 1,
                                     # bits 20..23 blend src + 1,
                                     # bits 24..27 blend dst + 1
        u32 texture_length
        u32 normal_length
        char texture[texture_length] # UTF-8, "/" separators; empty = untextured
        char normal[normal_length]   # normal map .t3x; empty = none
        f32 vertex[vertex_count][11] # x y z | u v | nx ny nz | tx ty tz
        u16 index[index_count]

Version 1 files stored only 8 floats per vertex (no tangent), no flags and no
normal-map name; the reader accepts them for older assets.

The writer accepts any object with ``vertices`` (list of 3-tuples),
``indices`` (list of ints), ``uvs``, ``normals``, ``material_color``,
``material_alpha``, ``texture``, ``normal_texture``, ``alpha_test``,
``alpha_threshold``, ``two_sided`` and ``unlit`` attributes, i.e.
``nif.Mesh`` or the grouped meshes built by ``convert_cell``.
"""

from __future__ import annotations

import struct

MAGIC = b"F3M1"
VERSION = 2
MAGIC2 = b"F3M2"
VERSION2 = 2
LEGACY_VERSION = 1
SUPPORTED_VERSIONS = (LEGACY_VERSION, VERSION)

VERTEX_FORMAT = "<11f"
VERTEX_SIZE = struct.calcsize(VERTEX_FORMAT)
LEGACY_VERTEX_FORMAT = "<8f"
LEGACY_VERTEX_SIZE = struct.calcsize(LEGACY_VERTEX_FORMAT)

SCENE_HEADER = struct.Struct("<4sII6f")
MESH_HEADER = struct.Struct("<II4fIII")       # vcount, icount, color, flags, lens
LEGACY_MESH_HEADER = struct.Struct("<II4fI")  # vcount, icount, color, tex_len
CELL_HEADER = struct.Struct("<I6f5fI")   # name_len, bounds_min/max, eye, yaw, pitch, mesh_count

FLAG_UNLIT = 0x01
FLAG_ALPHA_TEST = 0x02
FLAG_TWO_SIDED = 0x04
FLAG_TERRAIN = 0x08
FLAG_WATER = 0x10
FLAG_DETAIL = 0x20
ALPHA_SHIFT = 8          # bits 8..15: threshold
ALPHA_FUNC_SHIFT = 16    # bits 16..19: Gamebryo test func + 1 (0 = legacy)
ALPHA_FUNC_MASK = 0xF
BLEND_SRC_SHIFT = 20     # bits 20..23: Gamebryo AlphaFunction source
BLEND_DST_SHIFT = 24     # bits 24..27: Gamebryo AlphaFunction destination
BLEND_MASK = 0xF


class F3MError(Exception):
    pass


class F3MMesh:
    """A mesh read back from an F3M1/F3M2 file."""

    __slots__ = ("name", "vertices", "indices", "uvs", "normals", "tangents",
                 "color", "texture", "normal_texture", "flags")

    def __init__(self):
        self.name = ""
        self.vertices: list[tuple[float, float, float]] = []
        self.indices: list[int] = []
        self.uvs: list[tuple[float, float]] = []
        self.normals: list[tuple[float, float, float]] = []
        self.tangents: list[tuple[float, float, float]] = []
        self.color = (1.0, 1.0, 1.0, 1.0)
        self.texture: str | None = None
        self.normal_texture: str | None = None
        self.flags = 0

    @property
    def material_color(self):
        return self.color[:3]

    @property
    def material_alpha(self):
        return self.color[3]

    @property
    def alpha_blend(self):
        return self.color[3] < 0.999

    @property
    def unlit(self):
        return bool(self.flags & FLAG_UNLIT)

    @property
    def alpha_test(self):
        return bool(self.flags & FLAG_ALPHA_TEST)

    @property
    def two_sided(self):
        return bool(self.flags & FLAG_TWO_SIDED)

    @property
    def terrain(self):
        return bool(self.flags & FLAG_TERRAIN)

    @property
    def water(self):
        return bool(self.flags & FLAG_WATER)

    @property
    def detail(self):
        return bool(self.flags & FLAG_DETAIL)

    @property
    def alpha_threshold(self):
        return (self.flags >> ALPHA_SHIFT) & 0xFF

    @property
    def alpha_func(self):
        raw = (self.flags >> ALPHA_FUNC_SHIFT) & ALPHA_FUNC_MASK
        return ((raw - 1) & 0x7) if raw else 4

    @property
    def blend_src(self):
        raw = (self.flags >> BLEND_SRC_SHIFT) & BLEND_MASK
        return (raw - 1) if raw else 6

    @property
    def blend_dst(self):
        raw = (self.flags >> BLEND_DST_SHIFT) & BLEND_MASK
        return (raw - 1) if raw else 7


def _flags(mesh) -> int:
    flags = 0
    if getattr(mesh, "unlit", False):
        flags |= FLAG_UNLIT
    if getattr(mesh, "alpha_test", False):
        flags |= FLAG_ALPHA_TEST | (
            (int(getattr(mesh, "alpha_threshold", 128)) & 0xFF) << ALPHA_SHIFT)
        flags |= (((int(getattr(mesh, "alpha_func", 4)) + 1) & ALPHA_FUNC_MASK)
                  << ALPHA_FUNC_SHIFT)
    flags |= (((int(getattr(mesh, "blend_src", 6)) + 1) & BLEND_MASK)
              << BLEND_SRC_SHIFT)
    flags |= (((int(getattr(mesh, "blend_dst", 7)) + 1) & BLEND_MASK)
              << BLEND_DST_SHIFT)
    if getattr(mesh, "two_sided", False):
        flags |= FLAG_TWO_SIDED
    if getattr(mesh, "terrain", False):
        flags |= FLAG_TERRAIN
    if getattr(mesh, "water", False):
        flags |= FLAG_WATER
    if getattr(mesh, "detail", False):
        flags |= FLAG_DETAIL
    return flags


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


# ---- tangents ---------------------------------------------------------------

def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _normalize(v):
    length = _dot(v, v) ** 0.5
    return ((v[0] / length, v[1] / length, v[2] / length)
            if length > 1e-20 else (0.0, 0.0, 0.0))


def compute_tangents(vertices, normals, uvs, indices,
                     flip_v: bool = False) -> list[tuple[float, float, float]]:
    """Per-vertex tangent that matches the UVs stored in the file.

    The PICA200 lighting unit derives the bitangent as ``N x T``; computing
    the tangent from the same (possibly V-flipped) UVs keeps that frame
    consistent with the normal-map sampling convention.
    """
    count = len(vertices)
    accum = [[0.0, 0.0, 0.0] for _ in range(count)]

    def uv(i):
        u, v = uvs[i] if i < len(uvs) else (0.0, 0.0)
        return (u, 1.0 - v) if flip_v else (u, v)

    for t in range(0, len(indices) - 2, 3):
        i0, i1, i2 = indices[t], indices[t + 1], indices[t + 2]
        if max(i0, i1, i2) >= count:
            continue
        p0, p1, p2 = vertices[i0], vertices[i1], vertices[i2]
        u0, v0 = uv(i0)
        u1, v1 = uv(i1)
        u2, v2 = uv(i2)
        du1, dv1 = u1 - u0, v1 - v0
        du2, dv2 = u2 - u0, v2 - v0
        det = du1 * dv2 - du2 * dv1
        if abs(det) < 1e-12:
            continue
        r = 1.0 / det
        e1 = _sub(p1, p0)
        e2 = _sub(p2, p0)
        tx = (e1[0] * dv2 - e2[0] * dv1) * r
        ty = (e1[1] * dv2 - e2[1] * dv1) * r
        tz = (e1[2] * dv2 - e2[2] * dv1) * r
        for i in (i0, i1, i2):
            accum[i][0] += tx
            accum[i][1] += ty
            accum[i][2] += tz

    result = []
    for i in range(count):
        n = _normalize(normals[i] if i < len(normals) else (0.0, 0.0, 1.0))
        t = accum[i]
        d = _dot(t, n)
        t = (t[0] - n[0] * d, t[1] - n[1] * d, t[2] - n[2] * d)
        if _dot(t, t) < 1e-12:
            # Degenerate UVs: any direction perpendicular to the normal works.
            t = ((0.0, 0.0, 1.0) if abs(n[2]) < 0.9 else (0.0, 1.0, 0.0))
            t = _cross(n, t)
        result.append(_normalize(t))
    return result


# ---- writing ----------------------------------------------------------------

def write_f3m(path: str, meshes, flip_v: bool = True,
              transparent_last: bool = False) -> tuple[list[float], list[float]]:
    """Write ``meshes`` and return (bounds_min, bounds_max)."""
    batches = [m for m in meshes if m.vertices and m.indices]
    if not batches:
        raise F3MError("scene has no renderable geometry")

    if transparent_last:
        batches.sort(key=_draw_order)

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
    texture = (mesh.texture or "").encode("utf-8")
    normal = (getattr(mesh, "normal_texture", None) or "").encode("utf-8")
    r, g, b = getattr(mesh, "material_color", (1.0, 1.0, 1.0))
    alpha = _alpha(mesh)
    f.write(MESH_HEADER.pack(len(mesh.vertices), len(mesh.indices),
                             r, g, b, alpha, _flags(mesh),
                             len(texture), len(normal)))
    f.write(texture)
    f.write(normal)
    tangents = compute_tangents(mesh.vertices, getattr(mesh, "normals", ()),
                                getattr(mesh, "uvs", ()), mesh.indices,
                                flip_v=flip_v)
    for i, p in enumerate(mesh.vertices):
        u, v = mesh.uvs[i] if i < len(mesh.uvs) else (0.0, 0.0)
        if flip_v:
            # Gamebryo NIF V grows downwards (D3D top-left), while the
            # 3DS/tex3ds texture origin is bottom-left (v=0 is the last row).
            v = 1.0 - v
        nx, ny, nz = (mesh.normals[i] if i < len(mesh.normals)
                      else (0.0, 0.0, 1.0))
        tx, ty, tz = tangents[i]
        f.write(struct.pack(VERTEX_FORMAT, p[0], p[1], p[2], u, v,
                            nx, ny, nz, tx, ty, tz))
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
            batches.sort(key=_draw_order)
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


def _draw_order(mesh):
    """Opaque before transparent, and textured before untextured.

    The PICA200 TEV pass behaves best when its first draw has a diffuse
    texture; untextured window-glow batches go last so they cannot leave the
    following lit meshes sampling white.
    """
    transparent = 1 if _alpha(mesh) < 0.999 else 0
    untextured = 0 if getattr(mesh, "texture", None) else 1
    return (transparent, untextured)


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


# ---- reading ----------------------------------------------------------------

def _read_mesh(data: bytes, p: int, index: int,
               version: int = VERSION) -> tuple[F3MMesh, int]:
    mesh = F3MMesh()
    mesh.name = f"mesh{index}"
    if version <= LEGACY_VERSION:
        if p + LEGACY_MESH_HEADER.size > len(data):
            raise F3MError(f"mesh {index}: truncated header")
        vcount, icount, r, g, b, a, tlen = \
            LEGACY_MESH_HEADER.unpack_from(data, p)
        p += LEGACY_MESH_HEADER.size
        texture = data[p:p + tlen].decode("utf-8", "replace")
        p += tlen
        nlen = 0
        normal = ""
        vertex_size = LEGACY_VERTEX_SIZE
        vertex_fmt = LEGACY_VERTEX_FORMAT
    else:
        if p + MESH_HEADER.size > len(data):
            raise F3MError(f"mesh {index}: truncated header")
        (vcount, icount, r, g, b, a, flags, tlen,
         nlen) = MESH_HEADER.unpack_from(data, p)
        p += MESH_HEADER.size
        texture = data[p:p + tlen].decode("utf-8", "replace")
        p += tlen
        normal = data[p:p + nlen].decode("utf-8", "replace")
        p += nlen
        mesh.flags = flags
        vertex_size = VERTEX_SIZE
        vertex_fmt = VERTEX_FORMAT

    expected = vcount * vertex_size + icount * 2
    if p + expected > len(data):
        raise F3MError(f"mesh {index}: truncated vertex/index data")
    mesh.color = (r, g, b, a)
    mesh.texture = texture or None
    mesh.normal_texture = normal or None
    for _ in range(vcount):
        values = struct.unpack_from(vertex_fmt, data, p)
        p += vertex_size
        mesh.vertices.append(values[0:3])
        mesh.uvs.append((values[3], values[4]))
        mesh.normals.append((values[5], values[6], values[7]))
        if version > LEGACY_VERSION:
            mesh.tangents.append((values[8], values[9], values[10]))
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
    if version not in SUPPORTED_VERSIONS:
        raise F3MError(f"unsupported F3M1 version {version}")
    lo, hi = rest[:3], rest[3:]
    p = SCENE_HEADER.size
    meshes = []
    for i in range(count):
        mesh, p = _read_mesh(data, p, i, version)
        meshes.append(mesh)
    return {"bounds_min": lo, "bounds_max": hi, "meshes": meshes,
            "version": version}


def read_f3m2(path: str) -> dict:
    """Read an F3M2 multi-cell container."""
    with open(path, "rb") as f:
        data = f.read()
    if len(data) < 12:
        raise F3MError("file is too short for an F3M2 header")
    magic, version, count = struct.unpack_from("<4sII", data, 0)
    if magic != MAGIC2:
        raise F3MError("not an F3M2 file")
    if version not in SUPPORTED_VERSIONS:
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
            mesh, p = _read_mesh(data, p, mi, version)
            meshes.append(mesh)
        cells.append({
            "name": name,
            "bounds_min": [lo0, lo1, lo2],
            "bounds_max": [hi0, hi1, hi2],
            "camera": {"eye": [eye0, eye1, eye2], "yaw": yaw, "pitch": pitch},
            "meshes": meshes,
        })
    return {"cells": cells, "version": version}
