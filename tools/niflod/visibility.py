"""Conservative hidden-geometry removal by camera sampling.

Triangles that are never visible from any sampled direction are removed before
simplification. The pass is deliberately conservative: it skips alpha-test/blend
meshes, keeps open-boundary triangles, and uses a low-resolution z-buffer only
as a visibility oracle. It is not a replacement for PVS/occlusion culling.
"""

from __future__ import annotations

import math

import numpy as np

from .model import Model, MeshData


def _normalize(v):
    v = np.asarray(v, dtype=np.float64)
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-20 else v


def _directions(samples: int) -> np.ndarray:
    """Spherical Fibonacci directions, plus the six axes."""
    n = max(1, int(samples))
    golden = math.pi * (3.0 - math.sqrt(5.0))
    dirs = []
    for i in range(n):
        z = 1.0 - 2.0 * (i + 0.5) / n
        r = math.sqrt(max(0.0, 1.0 - z * z))
        theta = golden * i
        dirs.append((math.cos(theta) * r, math.sin(theta) * r, z))
    for axis in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0),
                 (0, 0, 1), (0, 0, -1)):
        dirs.append(axis)
    return np.asarray([_normalize(d) for d in dirs], dtype=np.float64)


def _basis(direction: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    up = np.array((0.0, 0.0, 1.0))
    if abs(float(np.dot(up, direction))) > 0.95:
        up = np.array((0.0, 1.0, 0.0))
    right = _normalize(np.cross(up, direction))
    up2 = _normalize(np.cross(direction, right))
    return right, up2


def _raster_project(points: np.ndarray, center: np.ndarray,
                    right: np.ndarray, up: np.ndarray,
                    direction: np.ndarray, size: int, radius: float):
    rel = points - center
    x = rel @ right
    y = rel @ up
    z = rel @ direction
    scale = (size * 0.46) / max(radius, 1e-9)
    sx = size * 0.5 + x * scale
    sy = size * 0.5 - y * scale
    return sx, sy, z


def _face_data(mesh: MeshData):
    hom = np.concatenate([mesh.positions,
                          np.ones((mesh.vertex_count, 1))], axis=1)
    world = (mesh.transform @ hom.T).T[:, :3]
    tri = np.asarray(mesh.triangles, dtype=np.int64)
    if tri.size == 0:
        return world, tri, np.zeros((0, 3)), np.zeros((0, 3))
    p0, p1, p2 = world[tri[:, 0]], world[tri[:, 1]], world[tri[:, 2]]
    n = np.cross(p1 - p0, p2 - p0)
    lengths = np.linalg.norm(n, axis=1)
    n = n / np.maximum(lengths[:, None], 1e-20)
    centers = (p0 + p1 + p2) / 3.0
    return world, tri, n, centers


def visibility_counts(model: Model, samples: int = 64, resolution: int = 128,
                      cull_backfaces: bool = False) -> dict:
    """Return per-mesh per-triangle visibility sample counts and metadata."""
    lo, hi = model.bounds()
    center = (lo + hi) * 0.5
    radius = max(float(np.linalg.norm(hi - lo)) * 0.5, 1e-9)
    dirs = _directions(samples)
    mesh_data = []
    global_ids = []
    total_tris = 0
    for mi, mesh in enumerate(model.meshes):
        world, tri, normals, centers = _face_data(mesh)
        material = model.materials[mesh.material] if model.materials else None
        protected = bool(material and (material.alpha_test or material.alpha_blend))
        ids = np.arange(total_tris, total_tris + tri.shape[0], dtype=np.int64)
        total_tris += tri.shape[0]
        mesh_data.append({
            "mesh": mesh, "world": world, "tri": tri, "normals": normals,
            "centers": centers, "protected": protected, "ids": ids,
        })
        global_ids.append(ids)
    counts = np.zeros(total_tris, dtype=np.int32)
    id_buffer = np.full((resolution, resolution), -1, dtype=np.int64)

    for direction in dirs:
        right, up = _basis(direction)
        zbuf = np.full((resolution, resolution), -np.inf, dtype=np.float32)
        id_buffer.fill(-1)
        for data in mesh_data:
            tri = data["tri"]
            if tri.size == 0:
                continue
            if data["protected"]:
                # Keep fragile cut-out geometry; it is marked after sampling.
                continue
            sx, sy, z = _raster_project(data["world"], center, right, up,
                                        direction, resolution, radius)
            normals = data["normals"]
            centers = data["centers"]
            if cull_backfaces and normals.shape[0]:
                facing = (normals @ direction) > 0.0
            else:
                facing = np.ones(tri.shape[0], dtype=bool)
            for ti in range(tri.shape[0]):
                if not facing[ti]:
                    continue
                a, b, c = tri[ti]
                x0, y0, z0 = sx[a], sy[a], z[a]
                x1, y1, z1 = sx[b], sy[b], z[b]
                x2, y2, z2 = sx[c], sy[c], z[c]
                minx = max(int(math.floor(min(x0, x1, x2))), 0)
                maxx = min(int(math.ceil(max(x0, x1, x2))), resolution - 1)
                miny = max(int(math.floor(min(y0, y1, y2))), 0)
                maxy = min(int(math.ceil(max(y0, y1, y2))), resolution - 1)
                if minx > maxx or miny > maxy:
                    continue
                denom = ((y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2))
                if abs(denom) < 1e-12:
                    continue
                xs = np.arange(minx, maxx + 1, dtype=np.float64) + 0.5
                ys = np.arange(miny, maxy + 1, dtype=np.float64) + 0.5
                X, Y = np.meshgrid(xs, ys)
                w0 = ((y1 - y2) * (X - x2) + (x2 - x1) * (Y - y2)) / denom
                w1 = ((y2 - y0) * (X - x2) + (x0 - x2) * (Y - y2)) / denom
                w2 = 1.0 - w0 - w1
                inside = (w0 >= -1e-6) & (w1 >= -1e-6) & (w2 >= -1e-6)
                if not inside.any():
                    continue
                zz = w0 * z0 + w1 * z1 + w2 * z2
                local_z = zbuf[miny:maxy + 1, minx:maxx + 1]
                local_id = id_buffer[miny:maxy + 1, minx:maxx + 1]
                mask = inside & (zz > local_z)
                if not mask.any():
                    continue
                local_z[mask] = zz[mask]
                local_id[mask] = data["ids"][ti]
        visible = np.unique(id_buffer)
        visible = visible[visible >= 0]
        if visible.size:
            counts[visible] += 1
    result = []
    for data, ids in zip(mesh_data, global_ids):
        if data["protected"]:
            counts[ids] = len(dirs) + 1
        result.append({
            "mesh": data["mesh"],
            "counts": counts[ids],
            "protected": data["protected"],
        })
    return {"meshes": result, "samples": len(dirs),
            "resolution": resolution, "directions": dirs}


def _boundary_vertices(mesh: MeshData) -> set[int]:
    edges: dict[tuple[int, int], int] = {}
    for tri in np.asarray(mesh.triangles, dtype=np.int64):
        for k in range(3):
            a, b = int(tri[k]), int(tri[(k + 1) % 3])
            key = (a, b) if a < b else (b, a)
            edges[key] = edges.get(key, 0) + 1
    boundary = set()
    for (a, b), count in edges.items():
        if count == 1:
            boundary.add(a)
            boundary.add(b)
    return boundary


def _compact(mesh: MeshData, triangles: np.ndarray) -> MeshData:
    if triangles.size == 0:
        return mesh.clone()
    used = np.unique(triangles)
    remap = np.full(mesh.vertex_count, -1, dtype=np.int64)
    remap[used] = np.arange(used.size, dtype=np.int64)
    new = mesh.clone()
    new.positions = mesh.positions[used]
    new.triangles = remap[triangles].astype(np.int32)
    for name in ("normals", "uvs", "colors", "tangents", "bitangents"):
        value = getattr(mesh, name)
        if value is not None:
            setattr(new, name, value[used])
    return new


def remove_hidden_geometry(model: Model, samples: int = 64,
                           resolution: int = 128,
                           cull_backfaces: bool = False,
                           preserve_boundary: bool = False,
                           skip_alpha: bool = True) -> tuple[Model, dict]:
    visibility = visibility_counts(model, samples=samples,
                                   resolution=resolution,
                                   cull_backfaces=cull_backfaces)
    out = model.clone()
    stats = []
    total_before = 0
    total_after = 0
    for mi, info in enumerate(visibility["meshes"]):
        mesh = model.meshes[mi]
        counts = info["counts"]
        total_before += mesh.triangle_count
        if info["protected"] and skip_alpha:
            stats.append({"name": mesh.name, "skipped": "alpha material"})
            total_after += mesh.triangle_count
            continue
        boundary = _boundary_vertices(mesh) if preserve_boundary else set()
        keep = []
        removed = 0
        for ti, tri in enumerate(mesh.triangles):
            if counts[ti] <= 0:
                if preserve_boundary and any(int(v) in boundary for v in tri):
                    keep.append(ti)
                else:
                    removed += 1
            else:
                keep.append(ti)
        if not keep:
            stats.append({"name": mesh.name, "kept_original": "all hidden",
                          "removed_triangles": 0})
            total_after += mesh.triangle_count
            continue
        triangles = np.asarray([mesh.triangles[i] for i in keep], dtype=np.int64)
        compact = _compact(mesh, triangles)
        out.meshes[mi] = compact
        total_after += compact.triangle_count
        stats.append({
            "name": mesh.name,
            "triangles_before": mesh.triangle_count,
            "triangles_after": compact.triangle_count,
            "removed_triangles": removed,
            "removed_vertices": mesh.vertex_count - compact.vertex_count,
            "samples": visibility["samples"],
            "resolution": visibility["resolution"],
        })
    return out, {
        "removed": total_before - total_after,
        "triangles_before": total_before,
        "triangles_after": total_after,
        "samples": visibility["samples"],
        "resolution": visibility["resolution"],
        "meshes": stats,
    }
