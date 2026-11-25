#!/usr/bin/env python3
"""Build one Fallout: New Vegas cell into a static 3DS scene.

Interior cells use the placed REFR list; exterior cells can additionally get
the LAND heightmap (``--include-land``), the XCLW water plane
(``--include-water``) and a frame radius filter.  Pipeline::

    FalloutNV.esm -> CELL/REFR -> base form MODL -> NIF -> REFR transform
                  -> batches grouped by texture/material -> cell.f3m
                  -> textures/**/*.t3x -> camera.txt + cell.json

The converter is offline and read-only with respect to the game: every NIF and
DDS comes from ``Data`` or its BSA archives, and all output goes to ``--out``.
The result is consumed by stage 4 of ``platform/fnvload`` (or 3dsviewer).

Example::

    python tools/assets/convert_cell.py \
        --game "D:/SteamLibrary/steamapps/common/Fallout New Vegas enplczru" \
        --cell RanchHouseInterior03 --out D:/fnv-cell --max-texture 256
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))
_TOOLS_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _TOOLS_ROOT not in sys.path:
    sys.path.insert(0, _TOOLS_ROOT)

import convert_textures
import dynamic_objects
import esm as esm_mod
import f3m
import nif as nif_mod
import prop_models
import ref_transform
import terrain_bake
from gamefs import GameFiles

try:
    import numpy as np
    # The production decimator is the same attribute-aware optimizer used by
    # niflod/ce-convert.  There is intentionally no geometry-only fallback.
    from niflod.nif_adapter import simplify_nif_meshes
    HAVE_NIFLOD = True
except Exception:      # converter still runs without decimation
    np = None
    simplify_nif_meshes = None
    HAVE_NIFLOD = False

HAVE_DECIMATOR = HAVE_NIFLOD

# Report thresholds, not hard caps.  They describe what one resident cell may
# cost the runtime linear heap (20 MiB) and VRAM pool (6 MiB) while the ring of
# five cells plus textures is loaded.  The previous 2.5/4/6 MiB numbers predate
# the v5 24-byte vertex and the 20 MiB heap, so every Goodsprings cell warned
# "budget exceeded" on valid output.  A cell over these numbers is reported, not
# trimmed: object budgets are 0 (unlimited) in the full-detail layer.
MAX_F3M_BYTES = int(8 * 1024 * 1024)
MAX_TEXTURE_BYTES = 8 * 1024 * 1024       # diffuse + normal maps together
MAX_TOTAL_BYTES = 16 * 1024 * 1024        # one cell's share of 20 MiB linear


def host_path(value: str | None) -> str | None:
    if value and os.sep == "/":
        return value.replace("\\", "/")
    return value


# ---- REFR transform ---------------------------------------------------------

def _mat3_mul(a, b):
    return ref_transform.mat3_mul(a, b)


def _euler_matrix(rx: float, ry: float, rz: float):
    """Accepted engine rotation ``Rx(-x) * Ry(-y) * Rz(-z)``.

    Kept as a named helper because the old converter exposed it; the versioned
    resolver and all candidates live in :mod:`ref_transform`.
    """
    return ref_transform.rotation_matrix((rx, ry, rz))


def ref_matrix(ref) -> list[list[float]]:
    """Engine REFR placement: ``T * Rx(-x) * Ry(-y) * Rz(-z) * S``.

    Column vectors, Z up.  The reference replaces the model root transform;
    the caller must pass meshes read with ``NifFile.scene(strip_root=True)``.
    """
    return ref_transform.ref_matrix(ref)


def ref_matrix_candidate(ref, candidate_name: str) -> list[list[float]]:
    """One of the 12 candidate conventions, for the audit lab and tests."""
    candidate = next((c for c in ref_transform.ALL
                      if c.name() == candidate_name), None)
    if candidate is None:
        raise ValueError(f"unknown Euler candidate {candidate_name!r}")
    rotation = ref_transform.euler_matrix(
        candidate, (ref.rx, ref.ry, ref.rz))
    scale = float(ref.scale) if getattr(ref, "scale", None) else 1.0
    m = [[rotation[i][j] * scale for j in range(3)] + [0.0]
         for i in range(3)]
    m.append([0.0, 0.0, 0.0, 1.0])
    m[0][3], m[1][3], m[2][3] = float(ref.x), float(ref.y), float(ref.z)
    return m


def transform_mesh(mesh, matrix):
    out = nif_mod.Mesh()
    out.name = mesh.name
    out.texture = mesh.texture
    out.normal_texture = mesh.normal_texture
    out.detail_texture = getattr(mesh, "detail_texture", None)
    out.detail = getattr(mesh, "detail", False)
    out.material_alpha = mesh.material_alpha
    out.material_color = mesh.material_color
    out.material_emissive = mesh.material_emissive
    out.alpha_blend = mesh.alpha_blend
    out.alpha_test = mesh.alpha_test
    out.alpha_threshold = mesh.alpha_threshold
    out.alpha_func = mesh.alpha_func
    out.blend_src = mesh.blend_src
    out.blend_dst = mesh.blend_dst
    out.two_sided = mesh.two_sided
    out.unlit = mesh.unlit
    out.terrain = getattr(mesh, "terrain", False)
    out.water = getattr(mesh, "water", False)
    out.lod = getattr(mesh, "lod", False)
    for v in mesh.vertices:
        out.vertices.append(nif_mod.transform_point(matrix, v))
    for n in mesh.normals:
        out.normals.append(nif_mod.normalize(nif_mod.transform_normal(matrix, n)))
    out.uvs.extend(mesh.uvs)
    out.indices.extend(mesh.indices)
    return out


# ---- grouping ---------------------------------------------------------------

def mesh_key(mesh) -> tuple:
    texture = (mesh.texture or "").replace("\\", "/").lower()
    normal = (mesh.normal_texture or "").replace("\\", "/").lower()
    detail = (getattr(mesh, "detail_texture", None) or "").replace(
        "\\", "/").lower()
    if mesh.alpha_blend or mesh.material_alpha < 0.999:
        alpha_mode = "blend"
    elif mesh.alpha_test:
        alpha_mode = "test"
    else:
        alpha_mode = "opaque"
    # Alpha-test flags survive a blend material (test + blend is legal), so
    # they are part of the key instead of replacing ``alpha_mode``.
    test = (bool(mesh.alpha_test), int(mesh.alpha_threshold),
            int(mesh.alpha_func)) if mesh.alpha_test else (False, 0, 4)
    color = tuple(round(c, 3) for c in mesh.material_color)
    alpha = round(out_alpha(mesh), 3)
    blend = (int(mesh.blend_src), int(mesh.blend_dst))
    return (texture, alpha_mode, test, normal, detail, bool(mesh.unlit),
            bool(getattr(mesh, "terrain", False)),
            bool(getattr(mesh, "water", False)), alpha, blend, color)


def water_alpha(water, override: float | None = None) -> float:
    """WATR.ANAM is the surface opacity in percent (50 = half transparent)."""
    if override is not None:
        return max(0.05, min(1.0, float(override)))
    if water is not None and 0 < water.opacity <= 100:
        return max(0.05, min(1.0, water.opacity / 100.0))
    if water is not None and water.opacity > 100:
        return max(0.05, min(1.0, water.opacity / 255.0))
    return 0.55


def water_color(water):
    """Shallow water colour from WATR.DNAM, lifted for the simple lit pass."""
    if water is not None and any(water.shallow_color):
        r, g, b = water.shallow_color
        return tuple(min(1.0, (channel / 255.0) * 1.35 + 0.04)
                     for channel in (r, g, b))
    return (0.32, 0.48, 0.52)


def water_mesh(cell, water, uv_scale: float = 4.0,
               alpha: float | None = None):
    """A flat water plane for one exterior cell (XCLW height).

    The plane covers the whole cell; terrain above the water line occludes
    it through the depth buffer, exactly like the game's water plane.  The
    WATR.NNAM map is a ripple normal map, not a diffuse texture, so the
    surface colour comes from DNAM.
    """
    if cell.water_height is None or not cell.has_grid:
        return None
    x0, y0, x1, y1 = cell.bounds()
    z = float(cell.water_height)
    mesh = nif_mod.Mesh()
    mesh.name = f"water_{cell.grid_x}_{cell.grid_y}"
    mesh.texture = None
    # WATR.NNAM is a normal/noise map for the game's water shader.  The
    # simple lit pass has no water shader: using it as a bump map turns the
    # surface into a red/brown noise pattern, so the plane is flat-coloured
    # from DNAM for now (the NNAM path stays in water.json for later).
    mesh.normal_texture = None
    mesh.material_color = water_color(water)
    mesh.material_alpha = water_alpha(water, alpha)
    mesh.alpha_blend = mesh.material_alpha < 0.999
    mesh.two_sided = True
    mesh.water = True
    mesh.vertices = [(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)]
    mesh.uvs = [(0.0, 0.0), (uv_scale, 0.0),
                (uv_scale, uv_scale), (0.0, uv_scale)]
    mesh.normals = [(0.0, 0.0, 1.0)] * 4
    mesh.indices = [0, 1, 2, 0, 2, 3]
    return mesh


def land_mesh(land, cell, uv_scale: float = 16.0,
              baked_texture: str | None = None):
    """Build the 33x33 terrain mesh for one exterior cell.

    ``land.heights`` are world-space Z values; the VHGT grid is row-major
    (y * 33 + x) and spans exactly one 4096-unit cell.

    When ``baked_texture`` is given, the mesh uses the pre-composited
    per-cell LAND texture (base quadrants + alpha layers + VCLR) with UVs
    spanning the whole cell.  Otherwise the old single base texture tiles
    ``uv_scale`` times, which cannot show roads or multi-layer blending.
    The VNML normals from the record are used when present: they are the
    normals the original engine shades the terrain with.
    """
    grid = esm_mod.LAND_GRID
    if not land.has_heights or not cell.has_grid:
        return None
    step = esm_mod.CELL_SIZE / (grid - 1)
    ox = cell.grid_x * esm_mod.CELL_SIZE
    oy = cell.grid_y * esm_mod.CELL_SIZE
    mesh = nif_mod.Mesh()
    mesh.name = f"land_{cell.grid_x}_{cell.grid_y}"
    mesh.texture = baked_texture or land.texture
    mesh.material_color = ((1.0, 1.0, 1.0)
                           if mesh.texture else (0.45, 0.38, 0.30))
    mesh.material_alpha = 1.0
    mesh.unlit = False
    mesh.terrain = True
    if baked_texture:
        # The baked map carries large-scale layer blending; overlay one tiled
        # base texture for close-up grain (runtime tiles unit 1 eight times).
        detail = next((layer.texture for layer in land.base_layers
                       if layer.texture), None)
        if detail:
            mesh.detail_texture = detail
            mesh.detail = True
    record_normals = land.normals if land.normals else None

    def height(ix, iy):
        ix = max(0, min(grid - 1, ix))
        iy = max(0, min(grid - 1, iy))
        return land.heights[iy * grid + ix]

    for iy in range(grid):
        for ix in range(grid):
            x = ox + ix * step
            y = oy + iy * step
            z = height(ix, iy)
            mesh.vertices.append((x, y, z))
            if baked_texture:
                mesh.uvs.append((ix / (grid - 1), iy / (grid - 1)))
            else:
                mesh.uvs.append((ix / (grid - 1) * uv_scale,
                                 iy / (grid - 1) * uv_scale))
            if record_normals is not None:
                nx, ny, nz = record_normals[iy * grid + ix]
                normal = nif_mod.normalize((nx, ny, nz))
                if normal == (0.0, 0.0, 0.0):
                    normal = (0.0, 0.0, 1.0)
                mesh.normals.append(normal)
                continue
            x0, x1 = max(ix - 1, 0), min(ix + 1, grid - 1)
            y0, y1 = max(iy - 1, 0), min(iy + 1, grid - 1)
            dx = (x1 - x0) * step
            dy = (y1 - y0) * step
            nx = -(height(x1, iy) - height(x0, iy)) / dx if dx else 0.0
            ny = -(height(ix, y1) - height(ix, y0)) / dy if dy else 0.0
            mesh.normals.append(nif_mod.normalize((nx, ny, 1.0)))
    for iy in range(grid - 1):
        for ix in range(grid - 1):
            i0 = iy * grid + ix
            i1 = i0 + 1
            i2 = i0 + grid
            i3 = i2 + 1
            mesh.indices.extend((i0, i1, i2, i1, i3, i2))
    return mesh


TREE_BILLBOARD_DIR = "textures/trees/billboards"


def tree_billboard_mesh(form, ref):
    """Approximate a SpeedTree (``.spt``) with crossed alpha-tested quads.

    Fallout stores the TREE base form's model as ``\\Name.spt``; the SPT
    itself is a SpeedTree binary and cannot be rendered by the static NIF
    path.  Every tree ships a pre-rendered billboard in
    ``textures/trees/billboards/<edid>.dds`` (used by the engine's own tree
    impostors), and ``OBND`` gives its local extents, so two crossed quads
    reproduce the silhouette and colours instead of dropping the object.
    """
    stem = (form.edid or "").lower()
    bounds = form.bounds
    if not stem or not bounds:
        return None
    x1, y1, z1, x2, y2, z2 = bounds
    if x2 <= x1 or z2 <= z1:
        return None
    cx = (x1 + x2) * 0.5
    cy = (y1 + y2) * 0.5
    mesh = nif_mod.Mesh()
    mesh.name = f"tree_{stem}_{ref.form_id:08X}"
    mesh.texture = f"{TREE_BILLBOARD_DIR}/{stem}.dds"
    mesh.normal_texture = None
    mesh.material_color = (1.0, 1.0, 1.0)
    mesh.material_alpha = 1.0
    mesh.material_emissive = (0.0, 0.0, 0.0)
    mesh.alpha_blend = False
    mesh.alpha_test = True
    mesh.alpha_threshold = 128
    mesh.alpha_func = 4          # GREATER
    mesh.blend_src = 6
    mesh.blend_dst = 7
    mesh.two_sided = True
    mesh.unlit = False
    # Two vertical planes.  UV v=0 is the top of the image (Gamebryo/D3D);
    # the F3M writer flips it for PICA200.
    planes = (
        (((x1, cy, z1), (x2, cy, z1), (x2, cy, z2), (x1, cy, z2)),
         (0.0, 1.0, 0.0)),
        (((cx, y1, z1), (cx, y2, z1), (cx, y2, z2), (cx, y1, z2)),
         (-1.0, 0.0, 0.0)),
    )
    for corners, normal in planes:
        base = len(mesh.vertices)
        mesh.vertices.extend(corners)
        mesh.normals.extend([normal] * 4)
        mesh.uvs.extend(((0.0, 1.0), (1.0, 1.0), (1.0, 0.0), (0.0, 0.0)))
        mesh.indices.extend((base, base + 1, base + 2,
                             base, base + 2, base + 3))
    return mesh


def unlit_textureless_glow(mesh) -> bool:
    """True for an unlit mesh that should be kept as a solid emissive plane.

    Fallout's window panes are often ``BSShaderNoLightingProperty`` quads with
    no glow map: the emissive colour in ``NiMaterialProperty`` is the whole
    material.  Editor markers also have no texture, but their names identify
    them and they must not become white walls.
    """
    if "marker" in (mesh.name or "").lower():
        return False
    return max(mesh.material_emissive) >= 0.01


def out_alpha(mesh) -> float:
    if mesh.alpha_blend or mesh.material_alpha < 0.999:
        return min(mesh.material_alpha, 0.99)
    return 1.0


def group_meshes(meshes) -> list[nif_mod.Mesh]:
    """Merge triangles by material key; split batches at 65535 vertices."""
    groups: dict[tuple, list[nif_mod.Mesh]] = {}
    for mesh in meshes:
        if not mesh.vertices or not mesh.indices:
            continue
        key = mesh_key(mesh)
        chunks = groups.setdefault(key, [])
        if not chunks or len(chunks[-1].vertices) + len(mesh.vertices) > 0xFFFF:
            chunk = nif_mod.Mesh()
            chunk.name = mesh.name
            chunk.texture = mesh.texture
            chunk.normal_texture = mesh.normal_texture
            chunk.detail_texture = getattr(mesh, "detail_texture", None)
            chunk.detail = getattr(mesh, "detail", False)
            chunk.material_alpha = out_alpha(mesh)
            chunk.material_color = mesh.material_color
            chunk.alpha_blend = mesh.alpha_blend
            chunk.alpha_test = mesh.alpha_test
            chunk.alpha_threshold = mesh.alpha_threshold
            chunk.alpha_func = mesh.alpha_func
            chunk.blend_src = mesh.blend_src
            chunk.blend_dst = mesh.blend_dst
            chunk.two_sided = mesh.two_sided
            chunk.unlit = mesh.unlit
            chunk.terrain = getattr(mesh, "terrain", False)
            chunk.water = getattr(mesh, "water", False)
            chunk.lod = getattr(mesh, "lod", False)
            chunks.append(chunk)
        chunk = chunks[-1]
        base = len(chunk.vertices)
        chunk.vertices.extend(mesh.vertices)
        chunk.normals.extend(mesh.normals)
        chunk.uvs.extend(mesh.uvs)
        chunk.indices.extend(base + i for i in mesh.indices)
    result = []
    for key in sorted(groups):
        result.extend(groups[key])
    return result


def split_batches(meshes, bin_size: float) -> list[nif_mod.Mesh]:
    """Split merged material batches into spatial bins.

    Merging by material makes a batch's AABB span the whole cell, so the
    runtime's per-mesh frustum test can never reject it.  Cut each large
    batch into ``bin_size`` squares (triangles assigned by centroid) and
    rebuild only the vertices each bin references.  Terrain and water are
    left alone: the ground is wanted everywhere and its edges must stay
    welded to the neighbouring cells.
    """
    if bin_size <= 0.0:
        return meshes
    out: list[nif_mod.Mesh] = []
    for mesh in meshes:
        if (getattr(mesh, "terrain", False) or getattr(mesh, "water", False)
                or len(mesh.indices) < 3 * 32):
            out.append(mesh)
            continue
        tris = len(mesh.indices) // 3
        buckets: dict[tuple[int, int], list[int]] = {}
        for t in range(tris):
            i0, i1, i2 = mesh.indices[t * 3:t * 3 + 3]
            cx = (mesh.vertices[i0][0] + mesh.vertices[i1][0] +
                  mesh.vertices[i2][0]) / 3.0
            cy = (mesh.vertices[i0][1] + mesh.vertices[i1][1] +
                  mesh.vertices[i2][1]) / 3.0
            key = (int(cx // bin_size), int(cy // bin_size))
            buckets.setdefault(key, []).append(t)
        if len(buckets) <= 1:
            out.append(mesh)
            continue
        for key in sorted(buckets):
            sub = nif_mod.Mesh()
            sub.name = f"{mesh.name}#{key[0]}_{key[1]}"
            sub.texture = mesh.texture
            sub.normal_texture = mesh.normal_texture
            sub.detail_texture = getattr(mesh, "detail_texture", None)
            sub.detail = getattr(mesh, "detail", False)
            sub.material_alpha = mesh.material_alpha
            sub.material_color = mesh.material_color
            sub.alpha_blend = mesh.alpha_blend
            sub.alpha_test = mesh.alpha_test
            sub.alpha_threshold = mesh.alpha_threshold
            sub.alpha_func = mesh.alpha_func
            sub.blend_src = mesh.blend_src
            sub.blend_dst = mesh.blend_dst
            sub.two_sided = mesh.two_sided
            sub.unlit = mesh.unlit
            sub.terrain = False
            sub.water = False
            sub.lod = getattr(mesh, "lod", False)
            remap: dict[int, int] = {}
            for t in buckets[key]:
                for old in mesh.indices[t * 3:t * 3 + 3]:
                    new = remap.get(old)
                    if new is None:
                        new = len(remap)
                        remap[old] = new
                        sub.vertices.append(mesh.vertices[old])
                        sub.normals.append(
                            mesh.normals[old] if old < len(mesh.normals)
                            else (0.0, 0.0, 1.0))
                        sub.uvs.append(mesh.uvs[old] if old < len(mesh.uvs)
                                       else (0.0, 0.0))
                    sub.indices.append(new)
            out.append(sub)
    return out


def decimate_batches(meshes, keep: float, *,
                     stats: dict | None = None,
                     max_triangles: int = 0) -> list[nif_mod.Mesh]:
    """Simplify each material batch with the niflod attribute-aware optimizer.

    ``keep`` is the fraction of triangles to retain.  This is the production
    path used by the cell/area/world converters: it is the same QEM optimizer
    as ``tools/niflod``, so UV seams, hard edges and material boundaries are
    part of the error metric instead of being reconstructed from the nearest
    source vertex later.

    Terrain/water batches and batches below the detail threshold are preserved.
    A requested decimation fails loudly when numpy/niflod is unavailable rather
    than silently producing full-resolution geometry or switching algorithms.
    """
    if not keep or keep >= 0.999:
        if stats is not None:
            stats.update({
                "decimator": "none",
                "requested_ratio": float(keep or 0.0),
                "batches": len(meshes),
                "decimated": 0,
                "skipped": len(meshes),
                "triangles_before": sum(len(m.indices) // 3 for m in meshes),
                "triangles_after": sum(len(m.indices) // 3 for m in meshes),
            })
        return meshes
    if not HAVE_NIFLOD or simplify_nif_meshes is None:
        raise CellConversionError(
            "--decimate requires numpy and the niflod optimizer; "
            "the converter will not substitute a geometry-only decimator")
    if max_triangles and max_triangles > 0:
        # Per-batch ceiling for distant variants.  One material batch can be a
        # whole maize field; ratio-only decimation still leaves tens of
        # thousands of transparent triangles in a single ring mesh.  Small
        # props keep the requested ratio, oversized batches get the stricter
        # of ratio and ceiling.
        out = []
        before = after = 0
        decimated = skipped = 0
        for mesh in meshes:
            triangles = len(mesh.indices) // 3
            before += triangles
            if (triangles < 64 or getattr(mesh, "terrain", False)
                    or getattr(mesh, "water", False)):
                out.append(mesh)
                after += triangles
                skipped += 1
                continue
            ratio = float(keep)
            if triangles > max_triangles:
                ratio = min(ratio, max_triangles / float(triangles))
            ratio = max(0.02, min(0.99, ratio))
            result, _report = simplify_nif_meshes([mesh], ratio)
            out.extend(result)
            after += sum(len(item.indices) // 3 for item in result)
            decimated += 1
        if stats is not None:
            stats.update({
                "decimator": "niflod+ceiling",
                "requested_ratio": float(keep),
                "max_batch_triangles": int(max_triangles),
                "batches": len(meshes),
                "decimated": decimated,
                "skipped": skipped,
                "triangles_before": before,
                "triangles_after": after,
            })
        return out
    out, report = simplify_nif_meshes(meshes, keep)
    if stats is not None:
        stats.update(report)
    return out


def scene_stats(meshes) -> dict:
    return {
        "batches": len(meshes),
        "vertices": sum(len(m.vertices) for m in meshes),
        "triangles": sum(len(m.indices) // 3 for m in meshes),
        "textures": len({(m.texture or "").lower() for m in meshes if m.texture}),
        "normal_maps": len({(m.normal_texture or "").lower()
                            for m in meshes if m.normal_texture}),
        "detail_maps": len({(getattr(m, "detail_texture", None) or "").lower()
                            for m in meshes
                            if getattr(m, "detail_texture", None)}),
        "transparent": sum(1 for m in meshes if m.material_alpha < 0.999),
        "alpha_test": sum(1 for m in meshes if m.alpha_test),
        "unlit": sum(1 for m in meshes if m.unlit),
        "water": sum(1 for m in meshes if getattr(m, "water", False)),
        "lod": sum(1 for m in meshes if getattr(m, "lod", False)),
    }


# ---- camera -----------------------------------------------------------------

def auto_camera(bounds_min, bounds_max) -> tuple[list[float], float, float]:
    center = [(bounds_min[i] + bounds_max[i]) * 0.5 for i in range(3)]
    height = bounds_max[2] - bounds_min[2]
    eye_z = center[2] + 128.0
    if height > 1.0 and eye_z > bounds_max[2] - 8.0:
        eye_z = center[2] + height * 0.25
    eye = [center[0], center[1], eye_z]
    dx = bounds_max[0] - bounds_min[0]
    dy = bounds_max[1] - bounds_min[1]
    yaw = 0.0 if dx >= dy else 90.0
    pitch = 0.0
    return eye, yaw, pitch


def parse_camera(value: str, bounds_min, bounds_max):
    if value == "auto":
        return auto_camera(bounds_min, bounds_max)
    parts = [p for p in value.replace(",", " ").split() if p]
    if len(parts) != 5:
        raise ValueError("--camera must be 'auto' or x,y,z,yaw,pitch")
    x, y, z, yaw, pitch = (float(p) for p in parts)
    return [x, y, z], yaw, pitch


def camera_text(eye, yaw, pitch) -> str:
    return (f"{eye[0]:.3f} {eye[1]:.3f} {eye[2]:.3f} "
            f"{yaw:.3f} {pitch:.3f}\n")


# ---- main -------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Convert one Fallout: NV interior cell for the 3DS viewer.")
    ap.add_argument("--game", required=True,
                    help="game root (contains Data/) or the Data folder")
    ap.add_argument("--esm", default=None,
                    help="master file (default: <game>/Data/FalloutNV.esm)")
    ap.add_argument("--cell", required=True, help="cell EDID or form ID")
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--max-texture", type=int, default=256,
                    help="largest diffuse texture side (default 256)")
    ap.add_argument("--max-normal", type=int, default=64,
                    help="largest normal-map side (default 64; RGB8)")
    ap.add_argument("--max-detail", type=int, default=256,
                    help="largest terrain detail-map side (default 256; the "
                         "detail map is tiled 8x per cell, so 256 is 2 "
                         "units/texel against the bake's 8)")
    ap.add_argument("--max-refs", type=int, default=0,
                    help="use at most N placed references")
    ap.add_argument("--max-model-triangles", type=int, default=0,
                    help="skip single models above this triangle count "
                         "(0 = no limit)")
    ap.add_argument("--max-cell-triangles", type=int, default=0,
                    help="stop adding references after this many model "
                         "triangles (0 = no limit)")
    ap.add_argument("--include-ref", action="append", default=[],
                    help="force-include a REFR form ID (repeatable) even if "
                         "it is outside --radius/--max-refs or persistent")
    ap.add_argument("--signatures", default=None,
                    help="comma-separated base-form signatures to keep, "
                         "e.g. STAT,FURN,DOOR,ACTI,CONT,TERM")
    ap.add_argument("--radius", type=float, default=0.0,
                    help="keep references within this distance of the centre")
    ap.add_argument("--center", default=None,
                    help="radius centre x,y[,z]; default is the REFR centroid")
    ap.add_argument("--camera", default="auto",
                    help="'auto' or x,y,z,yaw,pitch (degrees)")
    ap.add_argument("--skip-transparent", action="store_true",
                    help="leave out alpha-blended materials (glass)")
    ap.add_argument("--include-land", action="store_true",
                    help="add the exterior LAND heightmap as a terrain mesh")
    ap.add_argument("--land-uv", type=float, default=16.0,
                    help="terrain texture repeats per cell (default 16)")
    ap.add_argument("--mesh-bin", type=float, default=0.0,
                    help="split merged props into this many world units per "
                         "bin so per-mesh culling can reject them (0 = off)")
    ap.add_argument("--decimate", type=float, default=0.0,
                    help="keep this fraction of each prop's triangles "
                         "(0 = off, 0.45 = 55%% reduction)")
    ap.add_argument("--use-lod", action="store_true",
                    help="convert the authored _lod.nif variant of each model "
                         "instead of the full one (mid/far cell tiers)")
    ap.add_argument("--lod-drop-size", type=float, default=96.0,
                    help="skip props smaller than this (world units) when "
                         "converting an authored LOD cell")
    ap.add_argument("--bake-terrain", dest="bake_terrain",
                    action="store_true", default=True,
                    help="composite LAND base/alpha layers into one per-cell "
                         "texture (default)")
    ap.add_argument("--no-bake-terrain", dest="bake_terrain",
                    action="store_false",
                    help="use only the first base texture, tiled")
    ap.add_argument("--terrain-bake-size", type=int, default=128,
                    help="baked terrain texture side in pixels (default 128; "
                         "512 costs 170 KiB per cell and misses the "
                         "slow-texture budget on hardware)")
    ap.add_argument("--terrain-tiling", type=float, default=2.0,
                    help="texture repeats per cell quadrant (default 2.0, "
                         "matches Fallout.ini fLandTextureTilingMult)")
    ap.add_argument("--terrain-texture-size", type=int, default=128,
                    help="largest source LAND texture side while baking "
                         "(default 128)")
    ap.add_argument("--keep-terrain-tga", action="store_true",
                    help="keep the baked terrain TGA next to the .t3x")
    ap.add_argument("--rebuild-terrain", action="store_true",
                    help="rebake terrain even if the .t3x already exists")
    ap.add_argument("--include-water", action="store_true",
                    help="add the exterior XCLW water plane")
    ap.add_argument("--water-uv", type=float, default=4.0,
                    help="water normal-map repeats per cell (default 4)")
    ap.add_argument("--water-alpha", type=float, default=None,
                    help="override water opacity (0..1; default: WATR.ANAM)")
    ap.add_argument("--skip-unlit", action="store_true",
                    help="leave out BSShaderNoLighting geometry")
    ap.add_argument("--include-unlit", action="store_true",
                    help="deprecated no-op; unlit geometry is included by default")
    ap.add_argument("--no-normal-maps", action="store_true",
                    help="do not convert or reference normal maps")
    ap.add_argument("--no-textures", action="store_true",
                    help="write the mesh without converting textures")
    ap.add_argument("--dynamic-visuals", action="store_true",
                    help="write props/<base>.f3m for dynamic references and "
                         "keep them out of the static batch (requires "
                         "--game-data at the area/world level)")
    ap.add_argument("--prop-dir", default=None,
                    help="asset root for props/ and textures/ (default: --out)")
    ap.add_argument("--no-flip-v", action="store_true",
                    help="keep NIF texture V coordinates (debugging; V is "
                         "flipped by default)")
    ap.add_argument("--flip-v", action="store_true",
                    help="deprecated no-op; V is flipped by default")
    ap.add_argument("--dry-run", action="store_true",
                    help="parse and report, but write nothing")
    args = ap.parse_args(argv)
    game_dir = host_path(args.game)
    esm_path = host_path(args.esm) if args.esm else os.path.join(
        game_dir, "Data", "FalloutNV.esm")
    out_dir = host_path(args.out)
    if not os.path.isfile(esm_path):
        ap.error(f"ESM not found: {esm_path}")

    print(f"ESM: {esm_path}")
    esm = esm_mod.EsmFile(esm_path)
    cell = esm.find_cell(args.cell)
    if cell is None:
        print(f"error: cell {args.cell!r} not found", file=sys.stderr)
        return 1
    print(f"cell: {cell.edid} (0x{cell.form_id:08X}), interior={cell.is_interior}")

    game = GameFiles(game_dir)
    for warning in game.warnings:
        print(f"warning: {warning}", file=sys.stderr)

    args.write_scene = True
    args.scene_path = os.path.join(out_dir, "cell.f3m")
    args.camera_path = os.path.join(out_dir, "camera.txt")
    args.report_path = os.path.join(out_dir, "cell.json")
    try:
        convert_cell_core(esm, game, cell, out_dir, esm_path, args)
    except CellConversionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        ap.error(str(exc))
    return 0


class CellConversionError(ValueError):
    """One cell cannot be converted (no geometry, bad option, ...)."""


def is_tree_model(model: str | None) -> bool:
    """True for SpeedTree billboards and the static tree/plant models.

    Trees define the Mojave silhouette at any distance, so the LOD and horizon
    variants never drop them for a bottle cap even when they are small.
    """
    path = (model or "").lower().replace("\\", "/")
    return path.endswith(".spt") or "/trees/" in path or path.startswith("trees/")


class CellConversion:
    """Meshes and report returned by convert_cell_core()."""

    __slots__ = ("report", "batches")

    def __init__(self, report: dict, batches):
        self.report = report
        self.batches = batches


def convert_cell_core(esm, game, cell, out_dir: str, esm_path: str, args):
    """Convert one cell and return ``CellConversion``.

    ``args`` is the parsed command line plus the optional per-cell fields used
    by ``convert_world.py``: ``write_scene``, ``scene_path``, ``camera_path``,
    ``report_path``, ``model_cache`` and ``texture_cache``.
    """
    use_lod = bool(getattr(args, "use_lod", False))
    lod_drop_size = float(getattr(args, "lod_drop_size", 0.0) or 0.0)
    signatures = None
    if getattr(args, "signatures", None):
        signatures = {s.strip().upper() for s in args.signatures.split(",")
                      if s.strip()}

    refs = getattr(args, "refs_override", None)
    if refs is None:
        refs = esm.refs(cell)
    skipped = {"missing form": 0, "actor": 0, "marker": 0, "no model": 0,
               "outside radius": 0, "limit": 0, "signature": 0,
               "model budget": 0, "cell budget": 0, "lod small": 0,
               "deleted": 0, "primitive": 0, "no renderable mesh": 0}
    candidates = []
    for ref in refs:
        if getattr(ref, "deleted", False):
            skipped["deleted"] += 1
            continue
        # A REFR with XPRM is a primitive (trigger volume, room/portal or an
        # invisible CollisionMarker).  The game never draws its base model,
        # even for the trigger activators that kept a copied model.
        if getattr(ref, "primitive", None) is not None:
            skipped["primitive"] += 1
            continue
        form = esm.form(ref.base_id)
        if form is None:
            skipped["missing form"] += 1
            continue
        if signatures is not None and form.signature not in signatures:
            skipped["signature"] += 1
            continue
        if form.is_actor:
            skipped["actor"] += 1
            continue
        edid = (form.edid or "").lower()
        if edid.startswith("marker") or "audiomarker" in edid:
            skipped["marker"] += 1
            continue
        render_model = getattr(form, "render_model", None) or form.model
        if not render_model:
            skipped["no model"] += 1
            continue
        if (use_lod and lod_drop_size > 0 and
                not is_tree_model(render_model) and
                form.bounds):
            x0, y0, z0, x1, y1, z1 = form.bounds
            size = math.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2 +
                             (z1 - z0) ** 2)
            if size < lod_drop_size:
                skipped["lod small"] += 1
                continue
        candidates.append((ref, form))

    center = None
    if args.center:
        parts = [p for p in args.center.replace(",", " ").split() if p]
        if len(parts) not in (2, 3):
            raise ValueError("--center must be x,y or x,y,z")
        center = (float(parts[0]), float(parts[1]),
                  float(parts[2]) if len(parts) == 3 else None)

    def ref_distance(ref, c):
        cx, cy, cz = c
        if cz is None:
            return math.hypot(ref.x - cx, ref.y - cy)
        return math.dist((ref.x, ref.y, ref.z), (cx, cy, cz))

    if args.radius > 0 and candidates:
        if center is None:
            center = (sum(r.x for r, _f in candidates) / len(candidates),
                      sum(r.y for r, _f in candidates) / len(candidates),
                      sum(r.z for r, _f in candidates) / len(candidates))
        kept = []
        for ref, form in candidates:
            if ref_distance(ref, center) <= args.radius:
                kept.append((ref, form))
            else:
                skipped["outside radius"] += 1
        candidates = kept
    if args.max_refs and len(candidates) > args.max_refs:
        if center is None:
            center = (sum(r.x for r, _f in candidates) / len(candidates),
                      sum(r.y for r, _f in candidates) / len(candidates),
                      sum(r.z for r, _f in candidates) / len(candidates))
        # Keep the nearest references, not the first ones in ESM order.
        candidates.sort(key=lambda item: ref_distance(item[0], center))
        skipped["limit"] = len(candidates) - args.max_refs
        candidates = candidates[:args.max_refs]

    include_ids = set()
    for value in args.include_ref:
        try:
            include_ids.add(int(value, 0))
        except ValueError:
            raise ValueError(f"--include-ref {value!r} is not a form ID")
    if include_ids:
        have = {ref.form_id for ref, _form in candidates}
        for ref in esm.refs_by_id.values():
            if ref.form_id not in include_ids or ref.form_id in have:
                continue
            if cell.has_grid:
                x0, y0, x1, y1 = cell.bounds()
                if not (x0 <= ref.x <= x1 and y0 <= ref.y <= y1):
                    continue
            elif ref.cell_id != cell.form_id:
                continue
            if getattr(ref, "primitive", None) is not None:
                continue
            form = esm.form(ref.base_id)
            if (form is None or form.is_actor or
                    not (getattr(form, "render_model", None) or form.model)):
                continue
            candidates.append((ref, form))
            have.add(ref.form_id)

    if not candidates and not (args.include_land or args.include_water):
        raise CellConversionError("no renderable references after filtering")

    # A dynamic reference must not also be baked into the static batch: the
    # runtime draws it from props/<base>.f3m at the body transform.  LOD/far
    # cells keep the static copy because no body is simulated there.
    dynamic_visuals = (bool(getattr(args, "dynamic_visuals", False))
                       and not use_lod)
    prop_root = getattr(args, "prop_dir", None) or out_dir
    prop_stats = getattr(args, "prop_stats", None)

    # Load each NIF once.  convert_world.py shares this dict between cells
    # and bounds it so a whole-world conversion cannot grow without limit.
    model_cache = getattr(args, "model_cache", None)
    if model_cache is None:
        model_cache = {}

    def model_for(form) -> str:
        """Authored ``_lod.nif`` variant for far-cell conversion.

        ``form.render_model`` is MODL for most records, ARMO MOD2 / WEAP MOD4
        for loose items: the game draws the ground model for an item lying in
        the world, not the worn or in-hand model.
        """
        raw = (getattr(form, "render_model", None) or
               getattr(form, "world_model", None) or form.model or "")
        if use_lod and not raw.lower().endswith(".spt"):
            lod = game.lod_model(raw)
            if lod:
                return lod
        return raw

    errors: list[str] = []
    unsupported: dict[str, int] = {}
    for _ref, form in candidates:
        key = model_for(form).replace("\\", "/").lower()
        if key.endswith(".spt"):
            # SpeedTree: a crossed billboard is built from OBND and the
            # pre-rendered billboard texture at REFR time.
            continue
        if key in model_cache:
            continue
        try:
            data, archive, resolved = game.read_model(model_for(form))
            nif = nif_mod.NifFile(data)
            # A placed reference replaces the model's root transform.
            niche = nif.scene(strip_root=True)
            model_cache[key] = {"scene": niche, "archive": archive,
                                "resolved": resolved,
                                "shapes": (nif.collision_shapes(strip_root=True)
                                           if dynamic_visuals else None)}
            for name, count in niche.unsupported_properties.items():
                unsupported[name] = unsupported.get(name, 0) + count
        except Exception as exc:
            model_cache[key] = {"error": f"{type(exc).__name__}: {exc}"}
            errors.append(f"{model_for(form)}: {model_cache[key]['error']}")

    def model_triangles(form) -> int:
        if model_for(form).lower().endswith(".spt"):
            return 4            # two crossed quads
        info = model_cache.get(model_for(form).replace("\\", "/").lower())
        scene = (info or {}).get("scene")
        if scene is None:
            return 0
        return sum(len(mesh.indices) // 3 for mesh in scene.meshes)

    max_model = getattr(args, "max_model_triangles", 0)
    if max_model:
        kept = []
        for ref, form in candidates:
            triangles = model_triangles(form)
            if triangles > max_model:
                skipped["model budget"] += 1
                continue
            kept.append((ref, form))
        candidates = kept

    max_cell = getattr(args, "max_cell_triangles", 0)
    if max_cell and candidates:
        # Keep buildings and other large placed objects before small clutter:
        # sorting by triangle count alone would erase every house from a dense
        # cell once the budget runs out.
        def ref_priority(form) -> tuple[int, int]:
            model = model_for(form).lower()
            if form.signature == "SCOL" or "architecture" in model:
                # Largest first: a town's houses matter more than its road
                # segments, and the model cap already removed giant corn/fence
                # collections.
                return (0, -model_triangles(form))
            # Crossed SpeedTree billboards are 4 triangles each and define the
            # Mojave silhouette; never drop them for a bottle cap.
            if model.endswith(".spt"):
                return (1, model_triangles(form))
            # Landscape rocks/shrubs are the second strongest visual cue after
            # buildings.  Small decor fills the remaining budget.
            if ("rock" in model or "landscape\\trees" in model or
                    "landscape/trees" in model or "creosote" in model or
                    "yucca" in model):
                return (2, model_triangles(form))
            if form.signature in ("ACTI", "CONT", "TERM", "FURN"):
                return (3, model_triangles(form))
            return (4, model_triangles(form))

        candidates.sort(key=lambda item: ref_priority(item[1]))
        kept = []
        total = 0
        for ref, form in candidates:
            triangles = model_triangles(form)
            if kept and total + triangles > max_cell:
                skipped["cell budget"] += 1
                continue
            kept.append((ref, form))
            total += triangles
        candidates = kept
        if not candidates:
            raise CellConversionError("cell triangle budget left no references")

    transformed: list[nif_mod.Mesh] = []
    used_refs = 0
    model_counts: dict[str, dict] = {}
    skipped_mesh = {"no geometry": 0, "transparent": 0, "unlit": 0,
                    "unlit without texture": 0}
    for ref, form in candidates:
        matrix = ref_matrix(ref)
        if dynamic_visuals and not model_for(form).lower().endswith(".spt"):
            info = model_cache.get(
                model_for(form).replace("\\", "/").lower())
            shapes = (info or {}).get("shapes")
            if shapes is not None and dynamic_objects.is_dynamic_form(form,
                                                                      shapes):
                prop_models.ensure_prop(game, form, shapes, prop_root, args,
                                        prop_stats)
                # The body owns the only visible copy now.
                continue
        if model_for(form).lower().endswith(".spt"):
            billboard = tree_billboard_mesh(form, ref)
            if billboard is None or game.read_texture_source(
                    billboard.texture) is None:
                skipped_mesh["tree billboard"] = \
                    skipped_mesh.get("tree billboard", 0) + 1
                skipped["no renderable mesh"] += 1
                continue
            transformed.append(transform_mesh(billboard, matrix))
            used_refs += 1
            item = model_counts.setdefault(
                model_for(form), {"model": model_for(form), "refs": 0,
                                  "meshes": 0, "triangles": 0})
            item["refs"] += 1
            item["meshes"] += 1
            item["triangles"] += 4
            continue
        resolved_model = model_for(form)
        info = model_cache.get(resolved_model.replace("\\", "/").lower())
        if not info or "scene" not in info:
            skipped["no renderable mesh"] += 1
            continue
        used = 0
        for mesh in info["scene"].meshes:
            if not mesh.vertices or not mesh.indices:
                skipped_mesh["no geometry"] += 1
                continue
            if args.skip_transparent and (mesh.alpha_blend or
                                          mesh.material_alpha < 0.999):
                skipped_mesh["transparent"] += 1
                continue
            if mesh.unlit and args.skip_unlit:
                skipped_mesh["unlit"] += 1
                continue
            if mesh.unlit and not mesh.texture:
                if not unlit_textureless_glow(mesh):
                    # Editor markers and helper planes: unlit without a glow
                    # map and without an emissive colour.
                    skipped_mesh["unlit without texture"] += 1
                    continue
                # Window panes: use the emissive colour as the solid colour.
                mesh.material_color = tuple(mesh.material_emissive)
            if args.no_normal_maps:
                mesh.normal_texture = None
            transformed.append(transform_mesh(mesh, matrix))
            used += 1
        if used:
            used_refs += 1
            item = model_counts.setdefault(
                resolved_model, {"model": resolved_model, "refs": 0,
                                 "meshes": 0, "triangles": 0})
            item["refs"] += 1
            item["meshes"] += used
            item["triangles"] += sum(len(m.indices) // 3
                                     for m in info["scene"].meshes)
        else:
            # The model exists but every mesh was empty, skipped or unlit
            # without a texture: the reference has no visual representation.
            skipped["no renderable mesh"] += 1

    baked_textures = getattr(args, "baked_textures", None)
    if baked_textures is None:
        baked_textures = {}
        try:
            args.baked_textures = baked_textures
        except AttributeError:
            pass

    land_report = None
    if args.include_land and not cell.is_interior:
        land = esm.land(cell)
        if land is None:
            print("  land: no LAND record for this cell", file=sys.stderr)
        else:
            baked = None
            if getattr(args, "bake_terrain", False) and land.base_layers:
                tiles = getattr(args, "terrain_tiles", None)
                baked = terrain_bake.bake_land_texture(
                    esm, game, land, cell, out_dir,
                    size=int(getattr(args, "terrain_bake_size", 512)),
                    tiling=float(getattr(args, "terrain_tiling", 2.0)),
                    texture_size=int(getattr(args, "terrain_texture_size",
                                             128)),
                    cache=tiles,
                    rebuild=bool(getattr(args, "rebuild_terrain", False)),
                    keep_tga=bool(getattr(args, "keep_terrain_tga", False)))
                if baked.get("texture"):
                    baked_textures[baked["texture"]] = {
                        "output": baked["texture"],
                        "output_size": baked["output_size"],
                        "gpu_bytes": baked["gpu_bytes"],
                        "width": baked["size"],
                        "height": baked["size"],
                        "source": "baked terrain",
                    }
                    print(f"  land bake: {baked['base_layers']} base + "
                          f"{baked['alpha_layers']} alpha layers -> "
                          f"{baked['texture']} ({baked['output_size']} bytes)")
                else:
                    print(f"  land bake: skipped ({baked.get('reason')})",
                          file=sys.stderr)
            mesh = land_mesh(land, cell, args.land_uv,
                             baked_texture=(baked or {}).get("texture"))
            if mesh:
                transformed.append(mesh)
                land_report = {
                    "texture": mesh.texture,
                    "source_texture": land.texture,
                    "ltex": f"0x{land.base_texture_id:08X}"
                            if land.base_texture_id else None,
                    "txst": f"0x{land.texture_set_id:08X}"
                            if land.texture_set_id else None,
                    "baked": baked,
                    "base_layers": len(land.base_layers),
                    "alpha_layers": len(land.alpha_layers),
                    "vertex_colors": bool(land.colors),
                    "record_normals": bool(land.normals),
                    "min_height": round(land.min_height(), 2),
                    "max_height": round(land.max_height(), 2),
                    "vertices": len(mesh.vertices),
                    "triangles": len(mesh.indices) // 3,
                }
                print(f"  land: {land.min_height():.0f}..{land.max_height():.0f}, "
                      f"texture={mesh.texture!r}")

    water_report = None
    if args.include_water and not cell.is_interior and cell.water_height is not None:
        water = esm.water_type(cell)
        mesh = water_mesh(cell, water, args.water_uv, args.water_alpha)
        if mesh:
            transformed.append(mesh)
            water_report = {
                "height": round(cell.water_height, 2),
                "type": (f"0x{water.form_id:08X}" if water else None),
                "type_edid": water.edid if water else None,
                "normal_map": water.texture if water else None,
                "color": [round(c, 3) for c in mesh.material_color],
                "alpha": round(mesh.material_alpha, 3),
                "vertices": len(mesh.vertices),
                "triangles": len(mesh.indices) // 3,
            }
            print(f"  water: {cell.water_height:.0f}, "
                  f"color={mesh.material_color!r}, "
                  f"alpha={mesh.material_alpha:.2f}")

    if not transformed:
        raise CellConversionError("no geometry after filtering")

    batches = group_meshes(transformed)
    # Triangle budget: simplify merged material batches before the spatial
    # split, so bins share identical simplified vertices at their borders.
    decimation: dict = {}
    batches = decimate_batches(
        batches, float(getattr(args, "decimate", 0) or 0),
        stats=decimation,
        max_triangles=int(getattr(args, "max_batch_triangles", 0) or 0))
    # Merged batches span the cell; spatial bins let the runtime reject
    # meshes outside the camera frustum (per-mesh culling).
    batches = split_batches(batches, float(getattr(args, "mesh_bin", 0) or 0))
    hook = getattr(args, "mesh_filter", None)
    if hook is not None:
        hook(batches)
    stats = scene_stats(batches)
    print(f"refs: {len(refs)}, used: {used_refs}, batches: {stats['batches']}, "
          f"vertices: {stats['vertices']}, triangles: {stats['triangles']}")
    if decimation.get("decimated"):
        print(f"  decimation: {decimation.get('decimator')} "
              f"{decimation.get('triangles_before')} -> "
              f"{decimation.get('triangles_after')} triangles "
              f"({decimation.get('decimated')} batches)")
    for name, count in sorted(skipped.items()):
        if count:
            print(f"  skipped {name}: {count}")
    for name, count in sorted(skipped_mesh.items()):
        if count:
            print(f"  meshes {name}: {count}")
    if errors:
        for error in errors:
            print(f"  model error: {error}", file=sys.stderr)

    texture_report: dict[str, dict] = {}
    normal_report: dict[str, dict] = {}
    detail_report: dict[str, dict] = {}
    missing_textures: list[str] = []
    missing_normals: list[str] = []
    texture_bytes = 0
    normal_bytes = 0
    texture_gpu = 0
    normal_gpu = 0
    tex3ds = None

    all_sources: dict | None = None

    def texture_source(raw: str):
        nonlocal all_sources
        if all_sources is None:
            all_sources = game.all_texture_sources()
        return all_sources.get(raw) or game.read_texture_source(raw)

    texture_cache = getattr(args, "texture_cache", None)

    # Textures used by an alpha-tested/blended mesh must keep their alpha;
    # everything else is encoded opaque (see convert_textures.convert_one:
    # ETC1 turns alpha=0 atlas gaps black and bilinear filtering smears them
    # into the visible surface).
    cutout_textures: set[str] = set()
    for batch in batches:
        if (getattr(batch, "alpha_test", False) or
                getattr(batch, "alpha_blend", False) or
                getattr(batch, "material_alpha", 1.0) < 0.999):
            raw = (getattr(batch, "texture", "") or "").replace("\\", "/").lower()
            if raw:
                cutout_textures.add(raw)

    # convert_world reuses one args object across cells; a texture that is a
    # cut-out in *any* cell must be encoded with alpha everywhere, because the
    # .t3x path is shared.  Never downgrade it back to opaque ETC1 later (that
    # would make the cut-out cells render solid).
    seen_cutouts = getattr(args, "cutout_textures_seen", None)
    if seen_cutouts is None:
        seen_cutouts = set()
        args.cutout_textures_seen = seen_cutouts
    seen_cutouts.update(cutout_textures)
    cutout_textures = seen_cutouts

    def texture_output_exists(info: dict) -> bool:
        rel = info.get("output")
        return bool(rel and os.path.isfile(
            os.path.join(out_dir, *rel.split("/"))))

    def convert_set(attr: str, max_side: int, fmt: str,
                    report: dict[str, dict], missing: list[str],
                    label: str) -> tuple[int, int]:
        total = 0
        gpu_total = 0
        for batch in batches:
            raw = (getattr(batch, attr) or "").replace("\\", "/").lower()
            if not raw or raw in report or raw in missing:
                continue
            # Terrain bakes are already .t3x files produced by terrain_bake;
            # they are not raw game textures and must not be reconverted.
            external = baked_textures.get(raw)
            if external is not None:
                report[raw] = external
                total += external.get("output_size", 0)
                gpu_total += external.get("gpu_bytes", 0)
                continue
            force_opaque = not (attr == "texture" and raw in cutout_textures)
            # Diffuse atlases (DXT1) mark unused space as pure black; dilate
            # it before downscaling so the generated mip chain stays clean.
            fill_padding = (attr == "texture")
            if texture_cache is not None:
                cached = texture_cache.get(
                    (attr, raw, force_opaque, fill_padding))
                if cached is not None and texture_output_exists(cached):
                    report[raw] = cached
                    total += cached["output_size"]
                    gpu_total += cached.get("gpu_bytes", cached["output_size"])
                    print(f"  {label} {raw}: cached {cached['output']}")
                    continue
            source = texture_source(raw)
            if source is None:
                missing.append(raw)
                continue
            try:
                # Opaque world textures are encoded without mips: the GPU's
                # filtered mip levels of these atlases are what turned into
                # the black specks seen on distant walls (level 0 is clean,
                # which is why they vanished up close).  Cut-outs keep mips.
                mipmaps = not (attr == "texture" and force_opaque)
                info = convert_textures.convert_one(
                    source, out_dir, max_side, fmt, mipmaps, False, tex3ds, [],
                    force_opaque=force_opaque, fill_padding=fill_padding)
                report[raw] = info
                if texture_cache is not None:
                    texture_cache[(attr, raw, force_opaque, fill_padding)] = info
                total += info["output_size"]
                gpu_total += info.get("gpu_bytes", info["output_size"])
                print(f"  {label} {raw}: {info['width']}x{info['height']} -> "
                      f"{info['output']} ({info['output_size']} bytes, "
                      f"{info.get('gpu_bytes', 0)} GPU)")
            except Exception as exc:
                missing.append(raw)
                errors.append(f"{label} {raw}: {type(exc).__name__}: {exc}")
        for batch in batches:
            raw = (getattr(batch, attr) or "").replace("\\", "/").lower()
            info = report.get(raw)
            setattr(batch, attr, info["output"] if info else None)
        return total, gpu_total

    detail_bytes = 0
    detail_gpu = 0
    if not args.no_textures and not args.dry_run and (
            stats["textures"] or stats["normal_maps"] or
            stats["detail_maps"]):
        tex3ds = convert_textures.find_tex3ds()
        if stats["textures"]:
            texture_bytes, texture_gpu = convert_set(
                "texture", args.max_texture, "auto-etc1",
                texture_report, missing_textures, "texture")
        if stats["normal_maps"] and not args.no_normal_maps:
            # Normal maps must not go through block compression: RGB8 keeps
            # the vector precise enough for the PICA200 bump unit.
            normal_bytes, normal_gpu = convert_set(
                "normal_texture", args.max_normal, "rgb",
                normal_report, missing_normals, "normal")
        if stats["detail_maps"]:
            detail_bytes, detail_gpu = convert_set(
                "detail_texture", getattr(args, "max_detail", 256),
                "auto-etc1", detail_report, missing_textures, "detail")
            by_output = {info["output"].lower(): info
                         for info in detail_report.values()}
            for batch in batches:
                raw = (getattr(batch, "detail_texture", None) or "")
                info = by_output.get(raw.replace("\\", "/").lower())
                if info:
                    batch.normal_texture = info["output"]
                    batch.detail = True
                else:
                    batch.detail = False
    elif args.no_textures:
        for batch in batches:
            batch.texture = None
            batch.normal_texture = None
            batch.detail = False

    bounds_min, bounds_max = f3m.compute_bounds(batches)
    try:
        eye, yaw, pitch = parse_camera(args.camera, bounds_min, bounds_max)
    except ValueError as exc:
        raise ValueError(str(exc))

    f3m_size = 0
    f3m_path = getattr(args, "scene_path", None)
    if not args.dry_run and getattr(args, "write_scene", True) and f3m_path:
        os.makedirs(os.path.dirname(os.path.abspath(f3m_path)), exist_ok=True)
        f3m.write_f3m(f3m_path, batches, flip_v=not args.no_flip_v,
                      transparent_last=True,
                      atomic=bool(getattr(args, "atomic_writes", False)))
        f3m_size = os.path.getsize(f3m_path)
        camera_path = getattr(args, "camera_path", None)
        if camera_path:
            os.makedirs(os.path.dirname(os.path.abspath(camera_path)),
                        exist_ok=True)
            with open(camera_path, "w", encoding="utf-8") as f:
                f.write(camera_text(eye, yaw, pitch))

    total_texture_bytes = texture_bytes + normal_bytes + detail_bytes
    estimate = (stats["vertices"] * 44 + sum(
        len(m.indices) * 2 for m in batches) + texture_gpu + normal_gpu +
        detail_gpu)
    budget = {
        "f3m_bytes": f3m_size,
        "f3m_limit": MAX_F3M_BYTES,
        "texture_bytes": texture_bytes,
        "normal_bytes": normal_bytes,
        "detail_bytes": detail_bytes,
        "texture_gpu_bytes": texture_gpu,
        "normal_gpu_bytes": normal_gpu,
        "detail_gpu_bytes": detail_gpu,
        "texture_limit": MAX_TEXTURE_BYTES,
        "estimated_gpu_bytes": estimate,
        "total_limit": MAX_TOTAL_BYTES,
        "ok": (f3m_size <= MAX_F3M_BYTES and
               total_texture_bytes <= MAX_TEXTURE_BYTES and
               estimate <= MAX_TOTAL_BYTES),
    }

    report = {
        "cell": cell.edid,
        "form_id": f"0x{cell.form_id:08X}",
        "interior": cell.is_interior,
        "esm": esm_path,
        "out": os.path.abspath(out_dir),
        "refs_total": len(refs),
        "refs_used": used_refs,
        "skipped_refs": skipped,
        "skipped_meshes": skipped_mesh,
        "models": sorted(model_counts.values(), key=lambda m: m["model"].lower()),
        "batches": [
            {
                "texture": (m.texture or ""),
                "normal_texture": (m.normal_texture or ""),
                "vertices": len(m.vertices),
                "triangles": len(m.indices) // 3,
                "alpha": m.material_alpha,
                "alpha_test": m.alpha_test,
                "alpha_threshold": m.alpha_threshold,
                "alpha_func": m.alpha_func,
                "blend_src": m.blend_src,
                "blend_dst": m.blend_dst,
                "two_sided": m.two_sided,
                "unlit": m.unlit,
            }
            for m in batches
        ],
        "scene": stats,
        "decimation": decimation,
        "land": land_report,
        "water": water_report,
        "bounds_min": bounds_min,
        "bounds_max": bounds_max,
        "camera": {"eye": eye, "yaw": yaw, "pitch": pitch},
        "textures": texture_report,
        "normal_maps": normal_report,
        "detail_maps": detail_report,
        "missing_textures": missing_textures,
        "missing_normals": missing_normals,
        "unsupported_properties": unsupported,
        "errors": errors,
        "budget": budget,
        "files": {
            "scene": os.path.basename(f3m_path) if f3m_path else None,
            "camera": (os.path.basename(args.camera_path)
                       if getattr(args, "camera_path", None) else None),
        },
    }

    if not args.dry_run:
        report_path = getattr(args, "report_path", None)
        if report_path:
            os.makedirs(os.path.dirname(os.path.abspath(report_path)),
                        exist_ok=True)
            with open(report_path, "w", encoding="utf-8") as f:
                json.dump(report, f, indent=1, sort_keys=True)
        if getattr(args, "write_scene", True) and f3m_path:
            print(f"wrote {f3m_path}: {f3m_size} bytes, "
                  f"{texture_bytes} bytes of textures, "
                  f"{normal_bytes} bytes of normal maps")
            print(f"camera: eye {eye}, yaw {yaw}, pitch {pitch}")
        if not budget["ok"]:
            print(f"warning: budget exceeded: {budget}", file=sys.stderr)
    else:
        print(json.dumps({k: report[k] for k in
                          ("cell", "form_id", "refs_total", "refs_used",
                           "scene", "camera", "budget")}, indent=1))
        print("dry run: nothing written")
    if errors:
        print(f"warning: {len(errors)} non-fatal errors; see cell.json",
              file=sys.stderr)
    return CellConversion(report=report, batches=batches)


if __name__ == "__main__":
    raise SystemExit(main())
