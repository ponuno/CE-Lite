#!/usr/bin/env python3
"""Reader/writer for the F3M1/F3M2 mesh formats used by the 3DS viewers.

F3M1 is deliberately small: one static triangle mesh per batch, with
per-vertex position/UV/normal/tangent and 16-bit indices.  The same file is
consumed by ``platform/3dsviewer`` and by stage 4 of ``platform/fnvload``.

Layout (little-endian, version 5)::

    char magic[4] = "F3M1"
    u32 version = 5
    u32 mesh_count
    f32 bounds_min[3]
    f32 bounds_max[3]
    per mesh:
        u32 vertex_count
        u32 index_count
        f32 color[4]                 # RGB tint + alpha (alpha < 1 = transparent)
        u32 flags                    # bit0 unlit, bit1 alpha-test, bit2 two-sided,
                                     # bit3 terrain, bit4 water, bit5 detail map,
                                     # bit6 alpha blend,
                                     # bits 8..15 alpha-test threshold,
                                     # bits 16..19 Gamebryo test func + 1,
                                     # bits 20..23 blend src + 1,
                                     # bits 24..27 blend dst + 1
        u32 texture_length
        u32 normal_length
        f32 origin[3]                # position quantisation origin
        f32 scale                    # quantisation steps per world unit
        char texture[texture_length] # UTF-8, "/" separators; empty = untextured
        char normal[normal_length]   # normal map .t3x; empty = none
        vertex[vertex_count]:        # 24 bytes
            s16 x y z 0 | f32 u v | s8 nx ny nz 127 | s8 tx ty tz 127
        u16 index[index_count]

Versions 1-4 are decoded transparently; v5 is what the converter writes now.

Version 1 files stored only 8 floats per vertex (no tangent), no flags and no
normal-map name; the reader accepts them for older assets.

The writer accepts any object with ``vertices`` (list of 3-tuples),
``indices`` (list of ints), ``uvs``, ``normals``, ``material_color``,
``material_alpha``, ``texture``, ``normal_texture``, ``alpha_test``,
``alpha_threshold``, ``two_sided`` and ``unlit`` attributes, i.e.
``nif.Mesh`` or the grouped meshes built by ``convert_cell``.
"""

from __future__ import annotations

import os
import struct

MAGIC = b"F3M1"
# Version 5 quantises positions to int16 around a per-mesh origin (24 bytes
# per vertex instead of 44) and keeps UV as float32.  The vertex shader
# expands the position back with two uniforms.  Versions 1-4 are readable.
VERSION = 5
MAGIC2 = b"F3M2"
VERSION2 = 5
LEGACY_VERSION = 1
SUPPORTED_VERSIONS = (LEGACY_VERSION, 2, 3, 4, VERSION)

VERTEX_FORMAT = "<11f"
VERTEX_SIZE = struct.calcsize(VERTEX_FORMAT)
LEGACY_VERTEX_FORMAT = "<8f"
LEGACY_VERTEX_SIZE = struct.calcsize(LEGACY_VERTEX_FORMAT)
# v4: position (3f), uv (2f), normal (4 signed bytes), tangent (4 signed bytes).
PACKED_VERTEX_FORMAT = "<5f8b"
PACKED_VERTEX_SIZE = struct.calcsize(PACKED_VERTEX_FORMAT)
# v5: position (4 int16, xyz + pad), uv (2f), normal/tangent (8 signed bytes).
PACKED5_VERTEX_FORMAT = "<4h2f8b"
PACKED5_VERTEX_SIZE = struct.calcsize(PACKED5_VERTEX_FORMAT)   # 24
POS_SCALE_MAX = 8.0             # quantisation steps per world unit
POS_HALF_RANGE = 32760.0        # leave room below 32767 after rounding

SCENE_HEADER = struct.Struct("<4sII6f")
MESH_HEADER = struct.Struct("<II4fIII")       # v2-3: vcount, icount, color, flags, lens
MESH_HEADER5 = struct.Struct("<II4fIII3ff")   # v5: + origin[3], scale
LEGACY_MESH_HEADER = struct.Struct("<II4fI")  # vcount, icount, color, tex_len
CELL_HEADER = struct.Struct("<I6f5fI")   # name_len, bounds_min/max, eye, yaw, pitch, mesh_count

FLAG_UNLIT = 0x01
FLAG_ALPHA_TEST = 0x02
FLAG_TWO_SIDED = 0x04
FLAG_TERRAIN = 0x08
FLAG_WATER = 0x10
FLAG_DETAIL = 0x20
FLAG_ALPHA_BLEND = 0x40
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
                 "color", "texture", "normal_texture", "flags",
                 "origin", "scale")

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
        self.origin = (0.0, 0.0, 0.0)
        self.scale = 1.0

    @property
    def material_color(self):
        return self.color[:3]

    @property
    def material_alpha(self):
        return self.color[3]

    @property
    def alpha_blend(self):
        # Version 3 stores the material's blend flag explicitly.  Falling back
        # to the alpha value keeps older files readable.
        return (bool(self.flags & FLAG_ALPHA_BLEND)
                or self.color[3] < 0.999)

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
    # Gamebryo sometimes carries transparency only in the material alpha, with
    # NiAlphaProperty blend disabled.  The old reader treated alpha < 1 as a
    # blended pass; version 3 needs the explicit flag to keep that behaviour.
    if getattr(mesh, "alpha_blend", False) or _alpha(mesh) < 0.999:
        flags |= FLAG_ALPHA_BLEND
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


# ---- vertex cache -----------------------------------------------------------

def optimize_vertex_cache(indices, vertex_count: int,
                          cache_size: int = 32):
    """Forsyth-style post-transform vertex-cache optimisation.

    PICA200 shades a vertex again whenever a triangle references one that is
    no longer in its small post-transform cache.  Emitting triangles that walk
    along shared edges keeps the working set inside that cache; measured on
    Goodsprings this cuts vertex-shader invocations by ~30%.

    Returns ``(indices, remap)`` where ``remap[new] = old`` reorders the vertex
    arrays.  Vertices no triangle references are dropped.

    Opt-in: Gamebryo ships NiTriStrips in an already cache-friendly order, and
    on the Goodsprings catalog reordering measured 1.627 -> 1.637 ACMR (slightly
    worse), so the converter keeps the authored order.
    """
    triangle_count = len(indices) // 3
    if triangle_count < 1 or vertex_count <= 0:
        return list(indices), list(range(vertex_count))

    vertex_tris: list[list[int]] = [[] for _ in range(vertex_count)]
    for t in range(triangle_count):
        a, b, c = indices[t * 3], indices[t * 3 + 1], indices[t * 3 + 2]
        if a >= vertex_count or b >= vertex_count or c >= vertex_count:
            # Malformed input: leave it untouched (the writer validates too).
            return list(indices), list(range(vertex_count))
        vertex_tris[a].append(t)
        vertex_tris[b].append(t)
        vertex_tris[c].append(t)

    remaining = [len(v) for v in vertex_tris]
    emitted = bytearray(triangle_count)
    cache: list[int] = []                 # most recently used first
    cache_pos = [-1] * vertex_count
    out: list[int] = []
    hot = 0
    slots = max(3, cache_size)

    def vertex_score(v: int) -> float:
        """Decay of a vertex already in the cache (0 = newest)."""
        p = cache_pos[v]
        if p < 0:
            return 0.0
        if p < 3:
            return 1.0
        return 1.0 - (p - 3) / (slots - 3)

    while len(out) < triangle_count * 3:
        candidates: set[int] = set()
        for v in cache:
            if remaining[v]:
                candidates.update(vertex_tris[v])
        if not candidates:
            while hot < triangle_count and emitted[hot]:
                hot += 1
            if hot >= triangle_count:
                break
            candidates.add(hot)

        best = -1
        best_score = -1e30
        for t in candidates:
            if emitted[t]:
                continue
            a = indices[t * 3]
            b = indices[t * 3 + 1]
            c = indices[t * 3 + 2]
            if remaining[a] == 0 or remaining[b] == 0 or remaining[c] == 0:
                continue
            cached = ((1 if cache_pos[a] >= 0 else 0) +
                      (1 if cache_pos[b] >= 0 else 0) +
                      (1 if cache_pos[c] >= 0 else 0))
            # Dominant term: every already-cached vertex saves a full vertex
            # shader invocation.  Ties are broken by recency and by the
            # valence of the vertices a fan would pull in next.
            total = cached * 1000.0
            total += vertex_score(a) + vertex_score(b) + vertex_score(c)
            for v in (a, b, c):
                if cache_pos[v] < 0:
                    total += 0.001 * (remaining[v] if remaining[v] < 64 else 64)
            if total > best_score:
                best_score = total
                best = t
        if best < 0:
            # Only stale candidates were left; start a fresh fan.
            while hot < triangle_count and emitted[hot]:
                hot += 1
            if hot >= triangle_count:
                break
            best = hot

        emitted[best] = 1
        a = indices[best * 3]
        b = indices[best * 3 + 1]
        c = indices[best * 3 + 2]
        out.extend((a, b, c))
        remaining[a] -= 1
        remaining[b] -= 1
        remaining[c] -= 1
        # Newest first: c, then b, then a (all become cache positions 0..2).
        for v in (c, b, a):
            p = cache_pos[v]
            if p >= 0:
                del cache[p]
            cache.insert(0, v)
        while len(cache) > slots:
            cache_pos[cache.pop()] = -1
        for p, v in enumerate(cache):
            cache_pos[v] = p

    # Old -> new permutation in first-use order of the reordered stream.
    remap: list[int] = []
    inverse = [-1] * vertex_count
    new_indices: list[int] = []
    for v in out:
        n = inverse[v]
        if n < 0:
            n = len(remap)
            inverse[v] = n
            remap.append(v)
        new_indices.append(n)
    return new_indices, remap


def _q8(value: float) -> int:
    """Quantise a normal/tangent component to a signed byte (-1..1)."""
    q = int(round(max(-1.0, min(1.0, float(value))) * 127.0))
    if q < -127:
        q = -127
    if q > 127:
        q = 127
    return q


# ---- writing ----------------------------------------------------------------

def write_f3m(path: str, meshes, flip_v: bool = True,
              transparent_last: bool = False,
              optimize_cache: bool = False,
              atomic: bool = False) -> tuple[list[float], list[float]]:
    """Write ``meshes`` and return (bounds_min, bounds_max).

    ``atomic`` writes ``<path>.tmp`` and renames it over ``path`` only after the
    whole scene is complete, so an interrupted conversion can never leave a
    truncated ``.f3m`` that the runtime would happily open.
    """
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

    target = path + ".tmp" if atomic else path
    with open(target, "wb") as f:
        f.write(SCENE_HEADER.pack(MAGIC, VERSION, len(batches), *lo, *hi))
        for mesh in batches:
            _write_mesh(f, mesh, flip_v, optimize_cache)
    if atomic:
        os.replace(target, path)
    return lo, hi


def _write_mesh(f, mesh, flip_v: bool, optimize_cache: bool = False) -> None:
    texture = (mesh.texture or "").encode("utf-8")
    normal = (getattr(mesh, "normal_texture", None) or "").encode("utf-8")
    r, g, b = getattr(mesh, "material_color", (1.0, 1.0, 1.0))
    alpha = _alpha(mesh)
    indices = mesh.indices
    remap = list(range(len(mesh.vertices)))
    if optimize_cache:
        indices, remap = optimize_vertex_cache(mesh.indices,
                                               len(mesh.vertices))
    lo = [1e30, 1e30, 1e30]
    hi = [-1e30, -1e30, -1e30]
    for old_i in remap:
        p = mesh.vertices[old_i]
        for k in range(3):
            if p[k] < lo[k]:
                lo[k] = p[k]
            if p[k] > hi[k]:
                hi[k] = p[k]
    origin = [(lo[k] + hi[k]) * 0.5 for k in range(3)]
    half = max((hi[k] - lo[k]) * 0.5 for k in range(3))
    scale = min(POS_SCALE_MAX, POS_HALF_RANGE / half) if half > 1e-6 else POS_SCALE_MAX
    f.write(MESH_HEADER5.pack(len(remap), len(indices),
                              r, g, b, alpha, _flags(mesh),
                              len(texture), len(normal),
                              origin[0], origin[1], origin[2], scale))
    f.write(texture)
    f.write(normal)
    tangents = compute_tangents(mesh.vertices, getattr(mesh, "normals", ()),
                                getattr(mesh, "uvs", ()), mesh.indices,
                                flip_v=flip_v)
    for old_i in remap:
        p = mesh.vertices[old_i]
        u, v = mesh.uvs[old_i] if old_i < len(mesh.uvs) else (0.0, 0.0)
        if flip_v:
            # Gamebryo NIF V grows downwards (D3D top-left), while the
            # 3DS/tex3ds texture origin is bottom-left (v=0 is the last row).
            v = 1.0 - v
        nx, ny, nz = (mesh.normals[old_i] if old_i < len(mesh.normals)
                      else (0.0, 0.0, 1.0))
        tx, ty, tz = tangents[old_i]
        q = [int(round((p[k] - origin[k]) * scale)) for k in range(3)]
        q = [max(-32767, min(32767, value)) for value in q]
        f.write(struct.pack(PACKED5_VERTEX_FORMAT, q[0], q[1], q[2], 0, u, v,
                            _q8(nx), _q8(ny), _q8(nz), 127,
                            _q8(tx), _q8(ty), _q8(tz), 127))
    f.write(struct.pack(f"<{len(indices)}H", *indices))


def write_f3m2(path: str, cells, flip_v: bool = True,
               transparent_last: bool = True,
               optimize_cache: bool = False) -> None:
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
                _write_mesh(f, mesh, flip_v, optimize_cache)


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
        origin = (0.0, 0.0, 0.0)
        scale = 1.0
        if version >= 5:
            if p + MESH_HEADER5.size > len(data):
                raise F3MError(f"mesh {index}: truncated header")
            (vcount, icount, r, g, b, a, flags, tlen, nlen,
             o0, o1, o2, scale) = MESH_HEADER5.unpack_from(data, p)
            p += MESH_HEADER5.size
            origin = (o0, o1, o2)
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
        mesh.origin = tuple(origin)
        mesh.scale = float(scale)
        if version >= 5:
            vertex_size = PACKED5_VERTEX_SIZE
            vertex_fmt = PACKED5_VERTEX_FORMAT
        elif version >= 4:
            vertex_size = PACKED_VERTEX_SIZE
            vertex_fmt = PACKED_VERTEX_FORMAT
        else:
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
        if version >= 5:
            mesh.vertices.append((values[0] / mesh.scale + mesh.origin[0],
                                  values[1] / mesh.scale + mesh.origin[1],
                                  values[2] / mesh.scale + mesh.origin[2]))
            mesh.uvs.append((values[4], values[5]))
            mesh.normals.append((values[6] / 127.0, values[7] / 127.0,
                                 values[8] / 127.0))
            mesh.tangents.append((values[10] / 127.0, values[11] / 127.0,
                                  values[12] / 127.0))
            continue
        mesh.vertices.append(values[0:3])
        mesh.uvs.append((values[3], values[4]))
        if version >= 4:
            mesh.normals.append((values[5] / 127.0, values[6] / 127.0,
                                 values[7] / 127.0))
            mesh.tangents.append((values[9] / 127.0, values[10] / 127.0,
                                  values[11] / 127.0))
        else:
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
