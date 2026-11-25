"""Quality metrics for simplification candidates.

Numbers follow the spec's report shape: triangle/vertex/material counts,
silhouette/normal/UV/bounding-box errors, visible area and draw-call estimates.
Render-derived metrics use the fixed comparison views.
"""

from __future__ import annotations

import math

import numpy as np

from .model import Model


def _edge_map(mesh):
    """Welded-position adjacency and per-corner UVs (for seam checks)."""
    pos = np.asarray(mesh.positions, dtype=np.float64)
    tri = np.asarray(mesh.triangles, dtype=np.int64)
    if pos.size == 0 or tri.size == 0:
        return {}, 0, 0, 0
    _uniq, inv = np.unique(pos, axis=0, return_inverse=True)
    topo = np.asarray(inv, dtype=np.int64)
    ttopo = topo[tri]
    uvs = mesh.uvs
    edges: dict[tuple[int, int], list] = {}
    boundary = 0
    nonmanifold = 0
    for ti, t in enumerate(ttopo):
        for k in range(3):
            a, b = int(t[k]), int(t[(k + 1) % 3])
            key = (a, b) if a < b else (b, a)
            if key == (a, b):
                ua = tuple(uvs[tri[ti, k]]) if uvs is not None else (0.0, 0.0)
                ub = tuple(uvs[tri[ti, (k + 1) % 3]]) if uvs is not None else (0.0, 0.0)
            else:
                ub = tuple(uvs[tri[ti, k]]) if uvs is not None else (0.0, 0.0)
                ua = tuple(uvs[tri[ti, (k + 1) % 3]]) if uvs is not None else (0.0, 0.0)
            edges.setdefault(key, []).append((ua, ub))
    seams = 0
    for key, sides in edges.items():
        if len(sides) == 1:
            boundary += 1
            continue
        if len(sides) > 2:
            nonmanifold += 1
        base = sides[0]
        for other in sides[1:]:
            if (abs(base[0][0] - other[0][0]) > 1e-6
                    or abs(base[0][1] - other[0][1]) > 1e-6
                    or abs(base[1][0] - other[1][0]) > 1e-6
                    or abs(base[1][1] - other[1][1]) > 1e-6):
                seams += 1
                break
    return edges, boundary, seams, nonmanifold


def mesh_metrics(mesh) -> dict:
    edges, boundary, seams, nonmanifold = _edge_map(mesh)
    return {
        "triangles": mesh.triangle_count,
        "vertices": mesh.vertex_count,
        "degenerate_triangles": mesh.degenerate_triangles(),
        "boundary_edges": boundary,
        "uv_seam_edges": seams,
        "nonmanifold_edges": nonmanifold,
        "vertex_buffer_bytes": mesh.vertex_count * 24 + mesh.triangle_count * 6,
    }


def _triangle_areas(positions, triangles):
    tri = np.asarray(triangles, dtype=np.int64)
    if tri.size == 0:
        return np.zeros(0, dtype=np.float64)
    p = np.asarray(positions, dtype=np.float64)[tri]
    cross = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    return 0.5 * np.linalg.norm(cross, axis=1)


def _uv_areas(uvs, triangles):
    tri = np.asarray(triangles, dtype=np.int64)
    if tri.size == 0:
        return np.zeros(0, dtype=np.float64)
    uv = np.asarray(uvs, dtype=np.float64)[tri][:, :, :2]
    a = uv[:, 1] - uv[:, 0]
    b = uv[:, 2] - uv[:, 0]
    return 0.5 * np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])


def _mesh_uv_density(mesh) -> float | None:
    """UV area per world-space area for one mesh, or None when unmeasurable."""
    if mesh.uvs is None or mesh.triangles.size == 0:
        return None
    world = _triangle_areas(mesh.positions, mesh.triangles)
    uv = _uv_areas(mesh.uvs, mesh.triangles)
    world_area = float(world.sum())
    if world_area <= 1e-12:
        return None
    return float(uv.sum()) / world_area


def uv_distortion(original: Model, optimized: Model) -> dict:
    """Compare UV texel density before and after simplification.

    A UV seam count is not a texture-mapping error.  The previous ``uv_error``
    metric only counted new seams, so uniformly scaling every UV by 100 still
    reported zero error.  Density (UV area / world area) is invariant under
    translation, rotation and mirroring, but changes immediately when a UV
    mapping is stretched or scaled.  The value is the absolute log ratio so
    both compression and expansion are errors; the allowed limit is small.
    """
    before_meshes = {}
    for index, mesh in enumerate(original.meshes):
        density = _mesh_uv_density(mesh)
        if density is not None:
            before_meshes[f"{index}:{mesh.name or mesh.node_path}"] = density
    after_meshes = {}
    for index, mesh in enumerate(optimized.meshes):
        density = _mesh_uv_density(mesh)
        if density is not None:
            after_meshes[f"{index}:{mesh.name or mesh.node_path}"] = density

    if not before_meshes and not after_meshes:
        return {"uv_error": 0.0, "uv_measured": False,
                "uv_density_before": None, "uv_density_after": None,
                "uv_error_max": 0.0}
    if not before_meshes or not after_meshes:
        # UVs existed on one side only: this is a real mapping regression.
        return {"uv_error": 1.0, "uv_measured": True,
                "uv_density_before": sum(before_meshes.values()) or None,
                "uv_density_after": sum(after_meshes.values()) or None,
                "uv_error_max": 1.0}

    def aggregate(values: dict[str, float]) -> float:
        return float(sum(values.values()))

    before = aggregate(before_meshes)
    after = aggregate(after_meshes)
    if before <= 1e-12:
        return {"uv_error": 0.0, "uv_measured": False,
                "uv_density_before": before, "uv_density_after": after,
                "uv_error_max": 0.0}
    if after <= 1e-12:
        return {"uv_error": 1.0, "uv_measured": True,
                "uv_density_before": before, "uv_density_after": after,
                "uv_error_max": 1.0}
    error = abs(math.log(after / before))
    per_mesh = []
    for name in sorted(set(before_meshes) & set(after_meshes)):
        old = before_meshes[name]
        new = after_meshes[name]
        if old > 1e-12 and new > 1e-12:
            per_mesh.append(abs(math.log(new / old)))
    return {
        "uv_error": float(error),
        "uv_measured": True,
        "uv_density_before": before,
        "uv_density_after": after,
        "uv_error_max": float(max(per_mesh) if per_mesh else error),
    }


def bbox_error(original: Model, optimized: Model) -> float:
    alo, ahi = original.bounds()
    blo, bhi = optimized.bounds()
    diag = max(float(np.linalg.norm(ahi - alo)), 1e-9)
    return float(max(np.max(np.abs(alo - blo)), np.max(np.abs(ahi - bhi))) / diag)


def material_report(original: Model, optimized: Model) -> dict:
    before = [m.triangle_count for m in original.meshes]
    after = [m.triangle_count for m in optimized.meshes]
    materials_before = len(original.materials)
    materials_after = len(optimized.materials)
    # Materials are per mesh and the optimizer never reassigns them.
    reassigned = 0
    texture_changes = 0
    for a, b in zip(original.meshes, optimized.meshes):
        if a.material != b.material:
            reassigned += 1
    for a, b in zip(original.materials, optimized.materials):
        if ((a.texture or "", a.normal_texture or "")
                != (b.texture or "", b.normal_texture or "")):
            texture_changes += 1
    return {
        "materials_before": materials_before,
        "materials_after": materials_after,
        "material_changes": abs(materials_after - materials_before) + reassigned,
        "texture_changes": texture_changes,
        "mesh_triangles_before": before,
        "mesh_triangles_after": after,
    }


def render_metrics(original_renders: dict, optimized_renders: dict) -> dict:
    """Silhouette/visible-area/normal errors over matching views."""
    silhouette_errors = []
    area_diffs = []
    normal_errors = []
    for view, a in original_renders.items():
        b = optimized_renders.get(view)
        if b is None:
            continue
        ca = a["coverage"]
        cb = b["coverage"]
        union = ca | cb
        if union.any():
            silhouette_errors.append(float(np.logical_xor(ca, cb).sum()
                                           / union.sum()))
            area_diffs.append(abs(float(ca.sum()) - float(cb.sum()))
                              / max(float(ca.sum()), 1.0))
        else:
            silhouette_errors.append(0.0)
            area_diffs.append(0.0)
        # Normal error only where both renders cover the same pixel.
        common = ca & cb
        if common.any():
            na = a["render"]["normals"][common]
            nb = b["render"]["normals"][common]
            dot = np.clip((na * nb).sum(axis=1), -1.0, 1.0)
            normal_errors.append(float(np.degrees(np.arccos(dot)).mean()) / 90.0)
        else:
            normal_errors.append(0.0)
    return {
        "silhouette_error": float(np.mean(silhouette_errors))
        if silhouette_errors else 0.0,
        "silhouette_error_max": float(np.max(silhouette_errors))
        if silhouette_errors else 0.0,
        "visible_area_difference": float(np.mean(area_diffs))
        if area_diffs else 0.0,
        "normal_error": float(np.mean(normal_errors))
        if normal_errors else 0.0,
        "views": len(silhouette_errors),
    }


def overdraw_estimate(model: Model, view_camera: dict) -> float:
    """Rough projected triangle area / screen area for one camera."""
    size = float(view_camera.get("size", 512))
    total = 0.0
    # Projection is inside renderer; this is a cheap world-space proxy.
    lo, hi = model.bounds()
    diag = max(float(np.linalg.norm(hi - lo)), 1e-9)
    total = model.triangle_count * 0.5 * (diag / 10.0) ** 2
    return float(total / max(size * size, 1.0))


def estimate_draw_calls(model: Model) -> int:
    # One draw per mesh; material batching can merge identical textures later.
    return len([m for m in model.meshes if m.triangle_count])


def metrics_report(original: Model, optimized: Model,
                   settings: dict | None = None) -> dict:
    before = sum(mesh_metrics(m)["triangles"] for m in original.meshes)
    after = sum(mesh_metrics(m)["triangles"] for m in optimized.meshes)
    mesh_metrics_list = {
        "before": [mesh_metrics(m) for m in original.meshes],
        "after": [mesh_metrics(m) for m in optimized.meshes],
    }
    original_boundary = sum(x["boundary_edges"] for x in mesh_metrics_list["before"])
    optimized_boundary = sum(x["boundary_edges"] for x in mesh_metrics_list["after"])
    original_seams = sum(x["uv_seam_edges"] for x in mesh_metrics_list["before"])
    optimized_seams = sum(x["uv_seam_edges"] for x in mesh_metrics_list["after"])
    new_seams = max(0, optimized_seams - original_seams)
    mats = material_report(original, optimized)
    uv = uv_distortion(original, optimized)
    return {
        "triangles_before": before,
        "triangles_after": after,
        "triangle_reduction": (1.0 - after / before) if before else 0.0,
        "vertices_before": original.vertex_count,
        "vertices_after": optimized.vertex_count,
        "material_count": mats["materials_after"],
        "material_changes": mats["material_changes"],
        "texture_changes": mats["texture_changes"],
        "vertex_buffer_bytes_before": original.vertex_count * 24 + before * 6,
        "vertex_buffer_bytes_after": optimized.vertex_count * 24 + after * 6,
        "boundary_edges_before": original_boundary,
        "boundary_edges_after": optimized_boundary,
        "hole_edges_delta": max(0, optimized_boundary - original_boundary),
        "uv_seams_before": original_seams,
        "uv_seams_after": optimized_seams,
        "new_uv_seams": new_seams,
        # UV distortion is measured from texel density; new seam count is kept
        # as a separate diagnostic and is not called an error.
        **uv,
        "bounding_box_error": bbox_error(original, optimized),
        "draw_calls_estimate": estimate_draw_calls(optimized),
        "material_report": mats,
        "meshes": mesh_metrics_list,
        "settings": settings or {},
    }
