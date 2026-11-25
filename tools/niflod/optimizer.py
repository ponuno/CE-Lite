"""Attribute-aware QEM edge-collapse simplifier.

Why not a plain decimator: Bethesda meshes are atlased. A collapse that ignores
UV seams tears the atlas, and one that ignores material/hard edges changes the
shading. This implementation welds positions into a topological mesh, keeps UVs
and colours in per-corner wedges (so a seam is two wedges at one topological
vertex), and adds boundary/crease/UV-seam quadrics to the Garland-Heckbert
error. The output is split back into NIF vertices by (position, wedge, normal
group), so seams and hard edges survive exactly.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field

import numpy as np

from .model import MeshData, Model


@dataclass
class SimplifySettings:
    target_triangles: int | None = None
    target_ratio: float | None = None
    target_vertices: int | None = None
    silhouette_weight: float = 10.0
    normal_weight: float = 4.0
    uv_weight: float = 6.0
    material_boundary_weight: float = 100.0
    color_weight: float = 2.0
    preserve_hard_edges: bool = True
    preserve_uv_seams: bool = True
    preserve_material_boundaries: bool = True
    preserve_bbox: bool = True
    remove_hidden_geometry: bool = False
    hidden_samples: int = 64
    hidden_resolution: int = 128
    hidden_cull_backfaces: bool = False
    max_error_ratio: float = 0.05
    crease_angle_deg: float = 35.0
    protect_regions: tuple[str, ...] = ()
    # Model-space X/Y boxes [x0, y0, x1, y1] from AI/human region annotations.
    # Vertices inside a box are locked, so two regions of the same semantic
    # type still protect different parts of the mesh.
    protect_boxes: tuple[tuple[float, float, float, float], ...] = ()
    protect_thin: bool = False
    # Lock every vertex of a connected component with at most this many
    # triangles.  Such a component has nothing worth simplifying, and a collapse
    # can delete it outright.  0 disables the lock; the structural guard below
    # still prevents deletion either way.
    protect_small_components: int = 4
    # Quality gate: after simplifying, check that every original component is
    # still covered by the new surface.  A mesh that fails is returned
    # unchanged, because a component that no longer represents its shape is
    # worse than a mesh that did not reach its target ratio.
    verify_components: bool = True
    # Coverage tolerance as a fraction of the mesh bounding-box diagonal.
    component_tolerance_ratio: float = 0.01

    def to_dict(self) -> dict:
        return {
            "target_triangles": self.target_triangles,
            "target_ratio": self.target_ratio,
            "target_vertices": self.target_vertices,
            "silhouette_weight": self.silhouette_weight,
            "normal_weight": self.normal_weight,
            "uv_weight": self.uv_weight,
            "material_boundary_weight": self.material_boundary_weight,
            "color_weight": self.color_weight,
            "preserve_hard_edges": self.preserve_hard_edges,
            "preserve_uv_seams": self.preserve_uv_seams,
            "preserve_material_boundaries": self.preserve_material_boundaries,
            "preserve_bbox": self.preserve_bbox,
            "remove_hidden_geometry": self.remove_hidden_geometry,
            "hidden_samples": self.hidden_samples,
            "hidden_resolution": self.hidden_resolution,
            "hidden_cull_backfaces": self.hidden_cull_backfaces,
            "max_error_ratio": self.max_error_ratio,
            "crease_angle_deg": self.crease_angle_deg,
            "protect_regions": list(self.protect_regions),
            "protect_boxes": [list(box) for box in self.protect_boxes],
            "protect_thin": self.protect_thin,
            "protect_small_components": self.protect_small_components,
            "verify_components": self.verify_components,
            "component_tolerance_ratio": self.component_tolerance_ratio,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "SimplifySettings":
        known = {f for f in cls.__dataclass_fields__}
        values = {k: v for k, v in (data or {}).items() if k in known}
        if "protect_regions" in values:
            values["protect_regions"] = tuple(values["protect_regions"] or ())
        if "protect_boxes" in values:
            values["protect_boxes"] = tuple(
                tuple(float(v) for v in box)
                for box in (values["protect_boxes"] or ())
                if isinstance(box, (list, tuple)) and len(box) == 4)
        return cls(**values)


@dataclass
class SimplifyResult:
    mesh: MeshData
    stats: dict = field(default_factory=dict)


def _normalize(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-20 else np.zeros_like(v)


def _face_normals(tri: np.ndarray, pos: np.ndarray):
    a = pos[tri[:, 1]] - pos[tri[:, 0]]
    b = pos[tri[:, 2]] - pos[tri[:, 0]]
    n = np.cross(a, b)
    area = np.linalg.norm(n, axis=1)
    safe = np.maximum(area, 1e-20)
    return n / safe[:, None], area * 0.5, safe


def _plane_q(n: np.ndarray, d: float, weight: float) -> np.ndarray:
    v = np.array((n[0], n[1], n[2], d), dtype=np.float64)
    return weight * np.outer(v, v)


def _qerr(q: np.ndarray, p: np.ndarray) -> float:
    h = np.array((p[0], p[1], p[2], 1.0))
    return max(float(h @ q @ h), 0.0)


def _point_triangle_distance(p: np.ndarray, a: np.ndarray, b: np.ndarray,
                             c: np.ndarray) -> np.ndarray:
    """Distance from point p to each triangle (a, b, c), vectorised."""
    ab = b - a
    ac = c - a
    ap = p - a
    d1 = np.einsum("ij,ij->i", ab, ap)
    d2 = np.einsum("ij,ij->i", ac, ap)
    bp = p - b
    d3 = np.einsum("ij,ij->i", ab, bp)
    d4 = np.einsum("ij,ij->i", ac, bp)
    cp = p - c
    d5 = np.einsum("ij,ij->i", ab, cp)
    d6 = np.einsum("ij,ij->i", ac, cp)

    closest = np.empty_like(a)
    done = np.zeros(len(a), dtype=bool)

    m = (d1 <= 0) & (d2 <= 0)
    closest[m] = a[m]
    done |= m
    m = (~done) & (d3 >= 0) & (d4 <= d3)
    closest[m] = b[m]
    done |= m
    m = (~done) & (d6 >= 0) & (d5 <= d6)
    closest[m] = c[m]
    done |= m

    vc = d1 * d4 - d3 * d2
    m = (~done) & (vc <= 0) & (d1 >= 0) & (d3 <= 0)
    if m.any():
        denom = d1[m] - d3[m]
        v = np.where(np.abs(denom) > 1e-30,
                     d1[m] / np.where(denom == 0, 1, denom), 0.0)
        closest[m] = a[m] + v[:, None] * ab[m]
    done |= m

    vb = d5 * d2 - d1 * d6
    m = (~done) & (vb <= 0) & (d2 >= 0) & (d6 <= 0)
    if m.any():
        denom = d2[m] - d6[m]
        w = np.where(np.abs(denom) > 1e-30,
                     d2[m] / np.where(denom == 0, 1, denom), 0.0)
        closest[m] = a[m] + w[:, None] * ac[m]
    done |= m

    va = d3 * d6 - d5 * d4
    m = (~done) & (va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0)
    if m.any():
        denom = (d4[m] - d3[m]) + (d5[m] - d6[m])
        w = np.where(np.abs(denom) > 1e-30,
                     (d4[m] - d3[m]) / np.where(denom == 0, 1, denom), 0.0)
        closest[m] = b[m] + w[:, None] * (c[m] - b[m])
    done |= m

    m = ~done
    if m.any():
        denom = va[m] + vb[m] + vc[m]
        safe = np.where(np.abs(denom) > 1e-30, denom, 1.0)
        v = vb[m] / safe
        w = vc[m] / safe
        closest[m] = a[m] + v[:, None] * ab[m] + w[:, None] * ac[m]

    return np.linalg.norm(p - closest, axis=1)


def _components_lost(triangles: np.ndarray, positions: np.ndarray,
                     tri_comp: np.ndarray, comp_tris: dict[int, int],
                     out_pos: np.ndarray, out_tri: np.ndarray,
                     tolerance: float, samples: int = 3) -> int:
    """Original components with no simplified surface within `tolerance`.

    The structural guard keeps every component alive, but a component can still
    be squashed into a sliver that no longer represents its shape.  This is the
    quality gate: it samples triangle centroids (which lie on the surface) and
    asks whether the simplified mesh still covers them.
    """
    if out_tri.size == 0:
        return len(comp_tris)
    a = out_pos[out_tri[:, 0]]
    b = out_pos[out_tri[:, 1]]
    c = out_pos[out_tri[:, 2]]

    by_comp: dict[int, list[int]] = {}
    for ti in range(len(triangles)):
        by_comp.setdefault(int(tri_comp[ti]), []).append(ti)

    lost = 0
    for root, tris in by_comp.items():
        if len(tris) > samples:
            step = len(tris) / float(samples)
            picked = [tris[int(i * step)] for i in range(samples)]
        else:
            picked = tris
        covered = False
        for ti in picked:
            centre = positions[triangles[ti]].mean(axis=0)
            if float(_point_triangle_distance(centre, a, b, c).min()) <= tolerance:
                covered = True
                break
        if not covered:
            lost += 1
    return lost


def _optimal_point(q: np.ndarray, a: np.ndarray, b: np.ndarray,
                   lo: np.ndarray, hi: np.ndarray) -> np.ndarray:
    A = q[:3, :3].copy()
    rhs = -q[:3, 3]
    scale = max(float(np.trace(A)) * 1e-9, 1e-12)
    A += np.eye(3) * scale
    candidates = [0.5 * (a + b), a, b]
    try:
        x = np.linalg.solve(A, rhs)
        if np.isfinite(x).all():
            candidates.append(x)
    except np.linalg.LinAlgError:
        pass
    best = candidates[0]
    best_err = math.inf
    for p in candidates:
        p = np.clip(p, lo, hi)
        err = _qerr(q, p)
        if err < best_err:
            best_err, best = err, p
    # Keep the merged vertex near the collapsed edge. A free QEM optimum can
    # land far away on thin props and produce visible spikes.
    mid = 0.5 * (a + b)
    edge_len = float(np.linalg.norm(b - a))
    offset = best - mid
    max_offset = max(edge_len * 0.75, 1e-9)
    dist = float(np.linalg.norm(offset))
    if dist > max_offset:
        best = mid + offset * (max_offset / dist)
        best = np.clip(best, lo, hi)
    return best


class _UnionFind:
    def __init__(self, n: int):
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def _build_topology(mesh: MeshData, crease_angle_deg: float):
    pos_in = np.asarray(mesh.positions, dtype=np.float64)
    tri_in = np.asarray(mesh.triangles, dtype=np.int64)
    if pos_in.size == 0 or tri_in.size == 0:
        return None
    uniq, inv = np.unique(pos_in, axis=0, return_inverse=True)
    topo = np.asarray(inv, dtype=np.int64)
    n = uniq.shape[0]
    tri = topo[tri_in]
    keep = ((tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2])
            & (tri[:, 0] != tri[:, 2]))
    tri = tri[keep]
    src_tri = tri_in[keep]
    if tri.shape[0] == 0:
        return None

    # Wedges: one per (topological vertex, UV, colour). A UV seam is two
    # wedges at the same position, so it can never tear.
    uvs = mesh.uvs
    colors = mesh.colors
    wedge_of_src = np.zeros(pos_in.shape[0], dtype=np.int64)
    wedge_uv: list[tuple[float, float]] = []
    wedge_color: list[tuple[float, float, float, float]] = []
    wedge_map: dict = {}
    for i in range(pos_in.shape[0]):
        uv = ((round(float(uvs[i, 0]), 6), round(float(uvs[i, 1]), 6))
              if uvs is not None else (0.0, 0.0))
        col = ((round(float(colors[i, 0]), 5), round(float(colors[i, 1]), 5),
                round(float(colors[i, 2]), 5), round(float(colors[i, 3]), 5))
               if colors is not None else (1.0, 1.0, 1.0, 1.0))
        key = (int(topo[i]), uv, col)
        wid = wedge_map.get(key)
        if wid is None:
            wid = len(wedge_uv)
            wedge_map[key] = wid
            wedge_uv.append(uv)
            wedge_color.append(col)
        wedge_of_src[i] = wid
    W = np.asarray(wedge_uv, dtype=np.float64).reshape(-1, 2)
    CW = np.asarray(wedge_color, dtype=np.float64).reshape(-1, 4)

    # Normal groups: per topological vertex, cluster source normals by angle.
    normals = mesh.normals
    cos_t = math.cos(math.radians(crease_angle_deg))
    group_of_src = np.zeros(pos_in.shape[0], dtype=np.int64)
    group_reps: list[list[tuple[np.ndarray, int]]] = [[] for _ in range(n)]
    next_group = 0
    for i in range(pos_in.shape[0]):
        t = int(topo[i])
        nrm = (np.asarray(normals[i], dtype=np.float64)
               if normals is not None else np.array((0.0, 0.0, 1.0)))
        nrm = _normalize(nrm)
        assigned = -1
        for rep, gid in group_reps[t]:
            if float(np.dot(rep, nrm)) >= cos_t:
                assigned = gid
                break
        if assigned < 0:
            assigned = next_group
            next_group += 1
            group_reps[t].append((nrm, assigned))
        group_of_src[i] = assigned

    corner_wedge = wedge_of_src[src_tri]
    corner_group = group_of_src[src_tri]
    tri_mat = np.full(tri.shape[0], int(mesh.material), dtype=np.int64)

    # Normal charts: connect the per-corner normal groups across each triangle.
    # A hard edge has two different groups at the same vertex; they stay
    # separate because no triangle spans the crease.
    normal_uf = _UnionFind(max(next_group, 1))
    for ti in range(tri.shape[0]):
        cg = corner_group[ti]
        normal_uf.union(int(cg[0]), int(cg[1]))
        normal_uf.union(int(cg[1]), int(cg[2]))
        normal_uf.union(int(cg[2]), int(cg[0]))
    corner_group = np.array([[normal_uf.find(int(g)) for g in row]
                             for row in corner_group], dtype=np.int64)

    # UV charts: connect the two wedges of every triangle edge. Seam edges
    # therefore stay disjoint (each side has its own wedges), while a smooth
    # surface becomes one chart even after vertices are merged.
    chart_uf = _UnionFind(len(wedge_uv))
    for ti in range(tri.shape[0]):
        cw = corner_wedge[ti]
        chart_uf.union(int(cw[0]), int(cw[1]))
        chart_uf.union(int(cw[1]), int(cw[2]))
        chart_uf.union(int(cw[2]), int(cw[0]))
    chart_of_wedge = np.array([chart_uf.find(i) for i in range(len(wedge_uv))],
                              dtype=np.int64)
    corner_chart = chart_of_wedge[corner_wedge]

    return {
        "positions": uniq.copy(),
        "triangles": tri,
        "corner_wedge": corner_wedge,
        "corner_chart": corner_chart,
        "corner_group": corner_group,
        "tri_mat": tri_mat,
        "W": W,
        "CW": CW,
        "wedge_count": len(wedge_uv),
    }


def _simplify_mesh(mesh: MeshData, target: int,
                   settings: SimplifySettings) -> SimplifyResult:
    built = _build_topology(mesh, settings.crease_angle_deg)
    if built is None:
        return SimplifyResult(mesh.clone(), {"error": "no topology"})

    pos = built["positions"]
    T = built["triangles"].copy()
    corner_wedge = built["corner_wedge"]
    corner_chart = built["corner_chart"]
    corner_group = built["corner_group"]
    tri_mat = built["tri_mat"]
    W = built["W"]
    CW = built["CW"]
    n = pos.shape[0]
    m = T.shape[0]
    if m <= target:
        return SimplifyResult(mesh.clone(), {
            "triangle_before": int(mesh.triangle_count),
            "triangle_after": int(mesh.triangle_count),
            "skipped": "already at or below target",
        })

    lo, hi = pos.min(axis=0), pos.max(axis=0)
    diag = max(float(np.linalg.norm(hi - lo)), 1e-9)
    fn, area, _ = _face_normals(T, pos)

    v_tris: list[set[int]] = [set() for _ in range(n)]
    for ti, tri in enumerate(T):
        for v in tri:
            v_tris[int(v)].add(ti)

    # --- edge classification -------------------------------------------
    edges: dict[tuple[int, int], list[int]] = {}
    edge_corners: dict[tuple[int, int], list[tuple[int, int, int]]] = {}
    for ti, tri in enumerate(T):
        cw = corner_wedge[ti]
        for k in range(3):
            a, b = int(tri[k]), int(tri[(k + 1) % 3])
            key = (a, b) if a < b else (b, a)
            edges.setdefault(key, []).append(ti)
            if key == (a, b):
                edge_corners.setdefault(key, []).append((ti, int(cw[k]),
                                                         int(cw[(k + 1) % 3])))
            else:
                edge_corners.setdefault(key, []).append((ti, int(cw[(k + 1) % 3]),
                                                         int(cw[k])))

    boundary_edges = []
    crease_edges = []
    seam_edges = []
    material_edges = []
    cos_crease = math.cos(math.radians(settings.crease_angle_deg))
    for key, tris in edges.items():
        if len(tris) == 1:
            boundary_edges.append(key)
            continue
        f0 = tris[0]
        for f1 in tris[1:]:
            if float(np.dot(fn[f0], fn[f1])) < cos_crease:
                crease_edges.append(key)
                break
        if len(set(int(tri_mat[t]) for t in tris)) > 1:
            material_edges.append(key)
        sides = edge_corners.get(key, [])
        for i in range(len(sides)):
            for j in range(i + 1, len(sides)):
                a0, b0 = sides[i][1], sides[i][2]
                a1, b1 = sides[j][1], sides[j][2]
                if (np.linalg.norm(W[a0] - W[a1]) > 1e-6
                        or np.linalg.norm(W[b0] - W[b1]) > 1e-6):
                    seam_edges.append(key)
                    break
            else:
                continue
            break

    locked = np.zeros(n, dtype=bool)
    if settings.preserve_material_boundaries:
        for a, b in material_edges:
            locked[a] = locked[b] = True
    if settings.preserve_bbox:
        extents = hi - lo
        tol = max(diag * 1e-4, 1e-9)
        for axis in range(3):
            if float(extents[axis]) <= tol:
                continue
            locked[pos[:, axis] <= lo[axis] + tol] = True
            locked[pos[:, axis] >= hi[axis] - tol] = True
    for box in settings.protect_boxes:
        x0, y0, x1, y1 = (float(v) for v in box)
        lo_x, hi_x = min(x0, x1), max(x0, x1)
        lo_y, hi_y = min(y0, y1), max(y0, y1)
        inside = ((pos[:, 0] >= lo_x) & (pos[:, 0] <= hi_x)
                  & (pos[:, 1] >= lo_y) & (pos[:, 1] <= hi_y))
        locked[inside] = True
    protect = set(settings.protect_regions)
    if "silhouette" in protect:
        protect.add("outer_silhouette")
    if "outer_silhouette" in protect:
        for a, b in boundary_edges:
            locked[a] = locked[b] = True
    if "hard_edges" in protect:
        for a, b in crease_edges:
            locked[a] = locked[b] = True
    if "uv_seams" in protect:
        for a, b in seam_edges:
            locked[a] = locked[b] = True
    name_lower = (mesh.name or "").lower()
    if "face" in protect and any(k in name_lower for k in
                                 ("face", "head", "eye", "hair", "skin")):
        # Faces are tiny on screen but very sensitive; keep the full mesh.
        locked[:] = True
    if "weapon_edge" in protect and any(k in name_lower for k in
                                        ("weapon", "gun", "rifle", "pistol",
                                         "sword", "knife")):
        for a, b in crease_edges:
            locked[a] = locked[b] = True
    if "decorative" in protect:
        # Decorative components can be simplified more, but keep small parts
        # from disappearing entirely.
        if "thin_parts" not in protect:
            protect = set(protect) | {"thin_parts"}

    # Thin/small parts: protect tiny connected components and very sharp
    # ridges (wires, antennae, table legs).
    uf = _UnionFind(n)
    for a, b in edges:
        uf.union(a, b)
    comp_tris: dict[int, int] = {}
    for ti, tri in enumerate(T):
        root = uf.find(int(tri[0]))
        comp_tris[root] = comp_tris.get(root, 0) + 1
    if settings.protect_small_components > 0:
        # A component this small has nothing worth simplifying, and a collapse
        # can delete it entirely.  Locking its vertices keeps it alive; the
        # thin-parts rule below only covers components that are also flat.
        comp_verts: dict[int, list[int]] = {}
        for v in range(n):
            comp_verts.setdefault(uf.find(v), []).append(v)
        for root, count in comp_tris.items():
            if count > settings.protect_small_components:
                continue
            for v in comp_verts.get(root, ()):
                locked[v] = True
    if settings.protect_thin or "thin_parts" in protect:
        comp_verts: dict[int, list[int]] = {}
        for v in range(n):
            comp_verts.setdefault(uf.find(v), []).append(v)
        small_limit = max(32, int(0.02 * m))
        for root, count in comp_tris.items():
            if count >= small_limit:
                continue
            verts = comp_verts.get(root, [])
            if not verts:
                continue
            pts = pos[verts]
            extent = pts.max(axis=0) - pts.min(axis=0)
            ordered = np.sort(extent)
            thin_ratio = (float(ordered[1])
                          / max(float(ordered[2]), 1e-9))
            if thin_ratio < 0.15:
                for v in verts:
                    locked[v] = True
        # Sharp vertices with at least three incident faces are thin ridges
        # (wires, table legs). Isolated triangle-soup vertices are skipped.
        valence = np.zeros(n, dtype=np.int64)
        for tri in T:
            for v in tri:
                valence[int(v)] += 1
        angle_sum = np.zeros(n)
        for ti, tri in enumerate(T):
            p = pos[tri]
            for k in range(3):
                a = p[(k + 1) % 3] - p[k]
                b = p[(k + 2) % 3] - p[k]
                denom = max(float(np.linalg.norm(a) * np.linalg.norm(b)), 1e-20)
                angle_sum[int(tri[k])] += math.acos(
                    max(-1.0, min(1.0, float(np.dot(a, b)) / denom)))
        for v in range(n):
            if valence[v] >= 3 and math.pi * 2.0 - angle_sum[v] > math.radians(70.0):
                locked[v] = True

    # --- quadrics -------------------------------------------------------
    Q = np.zeros((n, 4, 4), dtype=np.float64)
    for ti in range(m):
        p0 = pos[T[ti, 0]]
        nrm = fn[ti]
        d = -float(np.dot(nrm, p0))
        q = _plane_q(nrm, d, max(float(area[ti]), 1e-12))
        for v in T[ti]:
            Q[int(v)] += q

    def add_edge_constraint(key, weight):
        a, b = key
        pa, pb = pos[a], pos[b]
        edge = pb - pa
        length = float(np.linalg.norm(edge))
        if length < 1e-12:
            return
        edge /= length
        ti = edges[key][0]
        nrm = np.cross(edge, fn[ti])
        nrm = _normalize(nrm)
        if float(np.linalg.norm(nrm)) < 1e-12:
            return
        d = -float(np.dot(nrm, pa))
        q = _plane_q(nrm, d, weight * length * 0.15)
        Q[a] += q
        Q[b] += q

    for key in boundary_edges:
        add_edge_constraint(key, max(settings.silhouette_weight, 1.0) * 2.0)
    for key in crease_edges:
        add_edge_constraint(key, max(settings.normal_weight, 1.0) * 3.0)
    for key in seam_edges:
        if settings.preserve_uv_seams:
            add_edge_constraint(key, max(settings.uv_weight, 1.0) * 3.0)
    for key in material_edges:
        add_edge_constraint(key, max(settings.material_boundary_weight, 1.0))

    # --- collapse -------------------------------------------------------
    alive_v = np.ones(n, dtype=bool)
    alive_t = np.ones(m, dtype=bool)
    v_ver = np.zeros(n, dtype=np.int64)
    tri_vert = T.copy()
    wedge_sets: list[set[int]] = [set() for _ in range(n)]
    for ti in range(m):
        for k in range(3):
            wedge_sets[int(T[ti, k])].add(int(corner_wedge[ti, k]))

    live_triangles = int(m)
    max_error = settings.max_error_ratio * diag
    uv_tol = 1e-6
    reject = {"locked": 0, "move": 0, "degenerate": 0, "flip": 0,
              "sliver": 0, "linalg": 0, "component": 0}

    # Structural guard: a collapse must never take a connected component to
    # zero triangles.  Without this a fence post or a railing simply disappears,
    # and preserve_bbox hides it -- the bounds and the area stay right while the
    # piece is gone.
    tri_comp = np.empty(m, dtype=np.int64)
    for ti, tri in enumerate(T):
        tri_comp[ti] = uf.find(int(tri[0]))
    comp_alive = dict(comp_tris)

    def edge_cost(u: int, vv: int):
        if not (alive_v[u] and alive_v[vv]):
            return None
        if locked[u] or locked[vv]:
            reject["locked"] += 1
            return None
        combined = Q[u] + Q[vv]
        p = _optimal_point(combined, pos[u], pos[vv], lo, hi)
        move = max(float(np.linalg.norm(p - pos[u])),
                   float(np.linalg.norm(p - pos[vv])))
        edge_len = float(np.linalg.norm(pos[vv] - pos[u]))
        if move > max(max_error, edge_len * 0.75):
            reject["move"] += 1
            return None
        err = _qerr(combined, p)
        uv_err = 0.0
        normal_err = 0.0
        inc = v_tris[u] | v_tris[vv]
        for ti in inc:
            if not alive_t[ti]:
                continue
            tri = tri_vert[ti]
            if u in tri and vv in tri:
                continue  # collapses to a degenerate triangle
            pts = []
            for x in tri:
                pts.append(p if int(x) in (u, vv) else pos[int(x)])
            a = pts[1] - pts[0]
            b = pts[2] - pts[0]
            new_n = np.cross(a, b)
            new_area = float(np.linalg.norm(new_n))
            if new_area < 1e-14:
                reject["degenerate"] += 1
                return None
            old_pts = pos[tri]
            old_area2 = float(np.linalg.norm(np.cross(old_pts[1] - old_pts[0],
                                                     old_pts[2] - old_pts[0])))
            if new_area < old_area2 * 0.02:
                reject["sliver"] += 1
                return None
            new_n = new_n / new_area
            if float(np.dot(new_n, fn[ti])) < 0.0:
                nonlocal_flip[0] += 1
                reject["flip"] += 1
                return None
            normal_err += 1.0 - max(-1.0, min(1.0, float(np.dot(new_n, fn[ti]))))
            if mesh.uvs is not None:
                uvw = [W[int(x)] for x in corner_wedge[ti]]
                ua = uvw[1] - uvw[0]
                ub = uvw[2] - uvw[0]
                uv_area = abs(float(ua[0] * ub[1] - ua[1] * ub[0]))
                if uv_area > uv_tol:
                    old_area = max(float(area[ti]), 1e-14)
                    uv_err += abs(new_area / (2.0 * uv_area)
                                  - old_area / uv_area)
        cost = (err / (diag * diag * max(float(area.sum()), 1e-12))
                + 0.02 * settings.uv_weight * uv_err
                + 0.02 * settings.normal_weight * normal_err)
        return cost, p, combined

    nonlocal_flip = [0]

    heap: list = []
    seq = 0

    def push_edge(a: int, b: int):
        nonlocal seq
        if a > b:
            a, b = b, a
        res = edge_cost(a, b)
        if res is None:
            return
        cost, _p, _q = res
        heapq.heappush(heap, (cost, seq, a, b, int(v_ver[a]), int(v_ver[b])))
        seq += 1

    for key in edges:
        push_edge(key[0], key[1])

    def kill_triangle(ti: int):
        nonlocal live_triangles
        if not alive_t[ti]:
            return
        alive_t[ti] = False
        live_triangles -= 1
        comp_alive[int(tri_comp[ti])] -= 1
        for x in tri_vert[ti]:
            v_tris[int(x)].discard(ti)

    def collapse_kills(u: int, vv: int) -> list[int]:
        """Triangles this collapse would remove."""
        killed = []
        for ti in v_tris[u]:
            if not alive_t[ti]:
                continue
            tri = tri_vert[ti]
            if u in tri and vv in tri:
                killed.append(ti)
                continue
            a = vv if int(tri[0]) == u else int(tri[0])
            b = vv if int(tri[1]) == u else int(tri[1])
            c = vv if int(tri[2]) == u else int(tri[2])
            if a == b or b == c or a == c:
                killed.append(ti)
        return killed

    def collapse_is_safe(u: int, vv: int) -> bool:
        """False when the collapse would empty a connected component."""
        killed = collapse_kills(u, vv)
        if not killed:
            return True
        per_comp: dict[int, int] = {}
        for ti in killed:
            root = int(tri_comp[ti])
            per_comp[root] = per_comp.get(root, 0) + 1
        for root, count in per_comp.items():
            if comp_alive.get(root, 0) - count <= 0:
                return False
        return True

    def collapse(u: int, vv: int, p: np.ndarray, q: np.ndarray):
        nonlocal live_triangles
        for ti in list(v_tris[u]):
            if not alive_t[ti]:
                continue
            tri = tri_vert[ti].copy()
            if u in tri and vv in tri:
                kill_triangle(ti)
                continue
            for k in range(3):
                if int(tri[k]) == u:
                    tri[k] = vv
            if tri[0] == tri[1] or tri[1] == tri[2] or tri[0] == tri[2]:
                kill_triangle(ti)
                continue
            tri_vert[ti] = tri
            v_tris[vv].add(ti)
        v_tris[u].clear()
        wedge_sets[vv] |= wedge_sets[u]
        wedge_sets[u].clear()
        pos[vv] = p
        Q[vv] = q
        alive_v[u] = False
        v_ver[vv] += 1
        for nb in list(v_tris[vv]):
            for x in tri_vert[nb]:
                if int(x) != vv:
                    v_ver[int(x)] += 1

    guard = m * 3
    while live_triangles > target and heap and guard > 0:
        guard -= 1
        cost, _seq, u, vv, ver_u, ver_v = heapq.heappop(heap)
        if not (alive_v[u] and alive_v[vv]):
            continue
        if v_ver[u] != ver_u or v_ver[vv] != ver_v:
            continue
        if v_tris[u] == v_tris[vv] and len(v_tris[u]) == 0:
            continue
        res = edge_cost(u, vv)
        if res is None:
            continue
        if not collapse_is_safe(u, vv):
            reject["component"] += 1
            continue
        _cost, p, q = res
        collapse(u, vv, p, q)
        # Re-evaluate edges around the surviving vertex.
        nbrs = set()
        for ti in v_tris[vv]:
            nbrs.update(int(x) for x in tri_vert[ti])
        nbrs.discard(vv)
        for nb in nbrs:
            push_edge(vv, nb)

    # --- split back into render/NIF vertices ----------------------------
    live = [ti for ti in range(m) if alive_t[ti]]
    if not live:
        return SimplifyResult(mesh.clone(), {"error": "all geometry collapsed"})

    uv_acc: dict[tuple[int, int], np.ndarray] = {}
    uv_count: dict[tuple[int, int], int] = {}
    col_acc: dict[tuple[int, int, int], np.ndarray] = {}
    col_count: dict[tuple[int, int, int], int] = {}
    for ti in live:
        for k in range(3):
            v = int(tri_vert[ti, k])
            chart = int(corner_chart[ti, k])
            gid = int(corner_group[ti, k])
            key = (v, chart)
            wid = int(corner_wedge[ti, k])
            acc = uv_acc.get(key)
            if acc is None:
                uv_acc[key] = np.array(W[wid], copy=True)
            else:
                acc += W[wid]
            uv_count[key] = uv_count.get(key, 0) + 1
            ckey = (v, chart, gid)
            cacc = col_acc.get(ckey)
            if cacc is None:
                col_acc[ckey] = np.array(CW[wid], copy=True)
            else:
                cacc += CW[wid]
            col_count[ckey] = col_count.get(ckey, 0) + 1

    key_map: dict[tuple, int] = {}
    out_pos: list[np.ndarray] = []
    out_uv: list[np.ndarray] = []
    out_col: list[np.ndarray] = []
    out_tri = np.empty((len(live), 3), dtype=np.int64)

    for oi, ti in enumerate(live):
        tri = tri_vert[ti]
        for k in range(3):
            v = int(tri[k])
            chart = int(corner_chart[ti, k])
            gid = int(corner_group[ti, k])
            key = (v, chart, gid)
            idx = key_map.get(key)
            if idx is None:
                idx = len(out_pos)
                key_map[key] = idx
                out_pos.append(pos[v])
                out_uv.append(uv_acc[(v, chart)] / max(uv_count[(v, chart)], 1))
                out_col.append(col_acc[key] / max(col_count[key], 1))
            out_tri[oi, k] = idx

    out_pos_arr = np.asarray(out_pos, dtype=np.float64).reshape(-1, 3)
    out_uv_arr = np.asarray(out_uv, dtype=np.float64).reshape(-1, 2)
    out_col_arr = np.asarray(out_col, dtype=np.float64).reshape(-1, 4)

    # Area-weighted normals per (topological vertex, normal group). Corners in
    # the same group smooth together; corners with different groups stay hard.
    nsum: dict[tuple[int, int], np.ndarray] = {}
    for oi, ti in enumerate(live):
        orig = tri_vert[ti]
        pts = out_pos_arr[out_tri[oi]]
        a = pts[1] - pts[0]
        b = pts[2] - pts[0]
        nrm = np.cross(a, b)
        w = float(np.linalg.norm(nrm))
        if w < 1e-20:
            continue
        nrm = nrm / w
        for k in range(3):
            key = (int(orig[k]), int(corner_group[ti, k]))
            nsum[key] = nsum.get(key, np.zeros(3)) + nrm * w

    out_norm = np.zeros_like(out_pos_arr)
    for oi, ti in enumerate(live):
        for k in range(3):
            key = (int(tri_vert[ti, k]), int(corner_group[ti, k]))
            nrm = nsum.get(key)
            out_norm[out_tri[oi, k]] = (_normalize(nrm) if nrm is not None
                                        else np.array((0.0, 0.0, 1.0)))

    # Tangents from UV derivatives, orthogonalized against the final normals.
    use_uv = mesh.uvs is not None
    if use_uv:
        tsum = np.zeros_like(out_pos_arr)
        bsum = np.zeros_like(out_pos_arr)
        for oi in range(out_tri.shape[0]):
            idx = out_tri[oi]
            p0, p1, p2 = out_pos_arr[idx]
            e1, e2 = p1 - p0, p2 - p0
            q0, q1, q2 = out_uv_arr[idx]
            du1, dv1 = q1 - q0
            du2, dv2 = q2 - q0
            det = du1 * dv2 - du2 * dv1
            if abs(det) < 1e-12:
                continue
            r = 1.0 / det
            t = (e1 * dv2 - e2 * dv1) * r
            bt = (e2 * du1 - e1 * du2) * r
            for idx_v in idx:
                tsum[idx_v] += t
                bsum[idx_v] += bt
        out_tan = np.zeros_like(out_pos_arr)
        out_bit = np.zeros_like(out_pos_arr)
        for i in range(out_pos_arr.shape[0]):
            nrm = out_norm[i]
            t = tsum[i] - nrm * float(np.dot(nrm, tsum[i]))
            if float(np.linalg.norm(t)) < 1e-12:
                # Any vector perpendicular to the normal will do.
                axis = (np.array((1.0, 0.0, 0.0)) if abs(nrm[0]) < 0.9
                        else np.array((0.0, 1.0, 0.0)))
                t = np.cross(nrm, axis)
            t = _normalize(t)
            out_tan[i] = t
            bt = bsum[i] - nrm * float(np.dot(nrm, bsum[i]))
            bt = _normalize(bt)
            if float(np.linalg.norm(bt)) < 1e-12:
                bt = _normalize(np.cross(nrm, t))
            out_bit[i] = bt
    else:
        out_tan = None
        out_bit = None

    result = MeshData(
        name=mesh.name,
        positions=out_pos_arr,
        triangles=out_tri.astype(np.int32),
        material=mesh.material,
        normals=out_norm,
        uvs=out_uv_arr if use_uv else None,
        colors=out_col_arr if mesh.colors is not None else None,
        tangents=out_tan,
        bitangents=out_bit,
        transform=mesh.transform.copy(),
        node_path=mesh.node_path,
        data_index=mesh.data_index,
        data_type=mesh.data_type,
        bs_flags=mesh.bs_flags,
        uv_sets=mesh.uv_sets,
    )
    stats = {
        "triangle_before": int(mesh.triangle_count),
        "triangle_after": int(result.triangle_count),
        "vertex_before": int(mesh.vertex_count),
        "vertex_after": int(result.vertex_count),
        "topological_vertices": int(n),
        "components": len(comp_tris),
        "boundary_edges": len(boundary_edges),
        "crease_edges": len(crease_edges),
        "uv_seam_edges": len(seam_edges),
        "material_edges": len(material_edges),
        "locked_vertices": int(locked.sum()),
        "alive_topological_vertices": int(alive_v.sum()),
        "used_topological_vertices": int(len(set(
            int(x) for ti in range(m) if alive_t[ti] for x in tri_vert[ti]))),
        "collapses": int((alive_v == False).sum()),
        "rejected_flips": int(nonlocal_flip[0]),
        "reject_reasons": dict(reject),
        "max_error_ratio": settings.max_error_ratio,
        "bbox_diagonal": diag,
        "settings": settings.to_dict(),
    }
    if settings.verify_components:
        lost = _components_lost(T, pos, tri_comp, comp_tris,
                                result.positions, result.triangles,
                                tolerance=settings.component_tolerance_ratio * diag)
        stats["components_lost"] = int(lost)
        if lost:
            # A component that no longer represents its shape is worse than a
            # mesh that missed its target ratio.  Fall back to the source.
            fallback = mesh.clone()
            stats["triangle_after"] = int(fallback.triangle_count)
            stats["vertex_after"] = int(fallback.vertex_count)
            stats["fallback"] = "component coverage"
            return SimplifyResult(fallback, stats)
    return SimplifyResult(result, stats)


def simplify_model(model: Model, settings: SimplifySettings) -> tuple[Model, dict]:
    base = model
    hidden_stats = None
    if settings.remove_hidden_geometry:
        from .visibility import remove_hidden_geometry
        base, hidden_stats = remove_hidden_geometry(
            model, samples=settings.hidden_samples,
            resolution=settings.hidden_resolution,
            cull_backfaces=settings.hidden_cull_backfaces)
        if base.triangle_count == 0:
            hidden_stats["warning"] = "all geometry classified hidden; kept source"
            base = model
    total = base.triangle_count
    if settings.target_triangles is not None:
        target_total = max(4, int(settings.target_triangles))
    elif settings.target_vertices is not None:
        # Euler-style estimate: a closed triangle mesh has about 2 triangles
        # per vertex. This is a target, not a hard guarantee.
        target_total = max(4, int(settings.target_vertices) * 2)
    elif settings.target_ratio is not None:
        target_total = max(4, int(round(total * float(settings.target_ratio))))
    else:
        target_total = total
    if target_total >= total:
        return base.clone(), {"skipped": "target >= source triangles",
                              "hidden_geometry": hidden_stats}

    out = base.clone()
    stats = {"mesh_stats": [], "settings": settings.to_dict(),
             "triangle_before": total,
             "triangle_before_original": model.triangle_count,
             "hidden_geometry": hidden_stats,
             "target_triangles": target_total}
    remaining_target = target_total
    remaining_src = total
    for i, mesh in enumerate(base.meshes):
        if mesh.triangle_count <= 1:
            continue
        if i == len(base.meshes) - 1:
            mesh_target = max(1, remaining_target)
        else:
            share = mesh.triangle_count / max(remaining_src, 1)
            mesh_target = max(1, int(round(remaining_target * share)))
            mesh_target = min(mesh_target, mesh.triangle_count - 1) \
                if mesh.triangle_count > 1 else mesh_target
        if base.materials:
            from .material_rules import adjust_settings
            mesh_settings, material_rule = adjust_settings(
                settings, base.materials[mesh.material], mesh.name)
            res = _simplify_mesh(mesh, mesh_target, mesh_settings)
        else:
            material_rule = None
            res = _simplify_mesh(mesh, mesh_target, settings)
        out.meshes[i] = res.mesh
        stats["mesh_stats"].append({"name": mesh.name,
                                    "material_rule": material_rule,
                                    **res.stats})
        remaining_target = max(1, remaining_target - res.mesh.triangle_count)
        remaining_src = max(1, remaining_src - mesh.triangle_count)
    stats["triangle_after"] = out.triangle_count
    stats["vertex_after"] = out.vertex_count
    return out, stats


def optimize_vertex_cache(model: Model, cache_size: int = 16) -> tuple[Model, dict]:
    """Reorder triangles/vertices for a small post-transform cache.

    Uses the repository's Forsyth implementation and remaps every attribute,
    dropping vertices no longer referenced by a triangle.
    """
    import sys
    import os
    assets = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "assets")
    if assets not in sys.path:
        sys.path.insert(0, assets)
    import f3m

    out = model.clone()
    before = 0
    after = 0
    for i, mesh in enumerate(out.meshes):
        before += mesh.vertex_count
        flat = mesh.triangles.reshape(-1).tolist()
        indices, remap = f3m.optimize_vertex_cache(
            flat, mesh.vertex_count, cache_size=cache_size)
        idx = np.asarray(indices, dtype=np.int32).reshape(-1, 3)
        order = np.asarray(remap, dtype=np.int64)
        new_vertices = order.size
        used = np.unique(idx)
        compact = np.full(new_vertices, -1, dtype=np.int64)
        compact[used] = np.arange(used.size)
        sel = order[used]
        mesh.positions = mesh.positions[sel]
        for name in ("normals", "uvs", "colors", "tangents", "bitangents"):
            value = getattr(mesh, name)
            if value is not None:
                setattr(mesh, name, value[sel])
        mesh.triangles = compact[idx].astype(np.int32)
        after += mesh.vertex_count
    return out, {"vertices_before": before, "vertices_after": after,
                 "cache_size": cache_size}
