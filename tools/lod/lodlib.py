"""Shared helpers for the LOD probes: F3M loading, camera, surface distance.

Kept separate so `optimizer_probe.py` and `quality_probe.py` agree on the
geometry they measure and neither runs the other's main().
"""
import math
import os
import sys

if not os.path.exists(os.path.join("tools", "assets", "f3m.py")):
    sys.exit("run this from the repository root: tools/assets/f3m.py not found")
sys.path.insert(0, "tools/assets")
sys.path.insert(0, "tools")

import numpy as np

from f3m import read_f3m2, FLAG_ALPHA_BLEND, FLAG_ALPHA_TEST, FLAG_WATER
from niflod.model import MeshData, Model

AREA = os.environ.get(
    "FNV_AREA_F3M",
    r"C:\Users\vasya\AppData\Roaming\Azahar\sdmc\3ds\fnvviewer\area.f3m")
# The FULL cells resident at the spawn; the .mid ring is a different tier.
FULL = ["cell_-18_0", "cell_-17_0", "cell_-18_1", "cell_-19_0"]
SPAWN = (-73162.9296875, 1312.434814453125, 8686.4267578125)
EYE_HEIGHT = 108.0
YAW_DEG = math.degrees(1.2707984447479248)
FAR = 60000.0
TAN_V = math.tan(math.radians(55.0) * 0.5)
TAN_H = TAN_V * (400.0 / 240.0)
SCREEN_H = 240.0
# lod_select.c thresholds, in projected pixels.
LEVEL_PX = (100.0, 50.0, 20.0, 8.0)
# Reference object size for the pixel conversion: a building-sized mesh.
REF_WU = 1000.0
# Half the diagonal of a pixel: the margin that makes silhouette coverage
# conservative instead of point-sampled.
PIXEL_MARGIN = 0.7072


def opaque(m):
    if not m.vertices:
        return False
    if m.color[3] < 0.999 and (m.flags & FLAG_ALPHA_BLEND):
        return False
    if m.flags & FLAG_ALPHA_TEST or m.flags & FLAG_WATER:
        return False
    return True


def load_cells(names=None):
    data = read_f3m2(AREA)
    by_name = {c["name"]: c for c in data["cells"]}
    wanted = names or FULL
    return [by_name[n] for n in wanted if n in by_name]


def build_model(cells):
    meshes = []
    for cell in cells:
        for i, m in enumerate(cell["meshes"]):
            if not opaque(m):
                continue
            if len(m.indices) // 3 < 4:
                continue
            meshes.append(MeshData(
                name=f"{cell['name']}/{i}",
                positions=np.asarray(m.vertices, dtype=np.float64),
                triangles=np.asarray(m.indices, dtype=np.int32).reshape(-1, 3),
                normals=np.asarray(m.normals, dtype=np.float64),
                uvs=np.asarray(m.uvs, dtype=np.float64),
            ))
    return Model(source_path=AREA, meshes=meshes)


def point_triangle_distance(p, a, b, c):
    """Distance from point p to triangle (a, b, c), vectorised over triangles."""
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


def surface_error(src, dst, samples=192):
    """One-sided distance from `src` vertices to the `dst` surface.

    Forward (simplified -> original) measures how far the new surface moved.
    Reverse (original -> simplified) is the hole test: a vertex that the
    simplified mesh no longer covers is far from it, which a sum of areas
    cannot detect.
    """
    if src.positions.size == 0 or dst.triangles.size == 0:
        return 0.0, 0.0
    pos = dst.positions
    tri = dst.triangles
    a, b, c = pos[tri[:, 0]], pos[tri[:, 1]], pos[tri[:, 2]]
    pts = src.positions
    if len(pts) > samples:
        step = len(pts) / float(samples)
        pts = pts[[int(i * step) for i in range(samples)]]
    worst = 0.0
    total = 0.0
    for p in pts:
        d = point_triangle_distance(p, a, b, c)
        worst = max(worst, float(d.min()))
        total += float(d.min())
    return worst, total / len(pts)


def px_at(distance, world_error):
    """Projected size of a world-space error at a given view distance."""
    if distance <= 0.0:
        return float("inf")
    return world_error * SCREEN_H / (2.0 * distance * TAN_V)


def switch_distance(px):
    """Distance at which a REF_WU object projects to `px` pixels."""
    return REF_WU * SCREEN_H / (2.0 * TAN_V * px)


def bbox_diag(mesh):
    if mesh.positions.size == 0:
        return 0.0
    lo, hi = mesh.positions.min(axis=0), mesh.positions.max(axis=0)
    return float(np.linalg.norm(hi - lo))


def components(mesh, weld=False):
    """Connected components of the triangle graph, as lists of triangles.

    `weld=False` uses render-index connectivity: two triangles are connected
    only when they share an index.  That is what the GPU sees, and it splits a
    surface at every UV or normal seam.

    `weld=True` merges vertices that share a position first, which is what
    `_build_topology()` in the optimizer does before it builds topology.  The
    two counts differ by a lot on this asset, so a claim about "components"
    has to say which one it means.
    """
    if mesh.triangles.size == 0:
        return []
    tri = mesh.triangles
    if weld:
        keys = {}
        remap = np.empty(len(mesh.positions), dtype=np.int64)
        for i, p in enumerate(mesh.positions):
            key = (round(float(p[0]), 4), round(float(p[1]), 4),
                   round(float(p[2]), 4))
            idx = keys.get(key)
            if idx is None:
                idx = len(keys)
                keys[key] = idx
            remap[i] = idx
        tri = remap[tri]
    n = int(tri.max()) + 1
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for t in tri:
        a, b, c = int(t[0]), int(t[1]), int(t[2])
        for u, v in ((a, b), (b, c)):
            ru, rv = find(u), find(v)
            if ru != rv:
                parent[ru] = rv
    groups = {}
    for i, t in enumerate(tri):
        groups.setdefault(find(int(t[0])), []).append(i)
    return list(groups.values())


def component_sizes(mesh, weld=False):
    return sorted(len(g) for g in components(mesh, weld=weld))


def median_component(mesh, weld=False):
    sizes = component_sizes(mesh, weld=weld)
    if not sizes:
        return 0
    return sizes[len(sizes) // 2]


def silhouette(mesh, axis, lo, hi, side=64):
    """Coverage mask of `mesh` projected along `axis` into a fixed frame.

    `lo`/`hi` come from the *source* mesh and are used for both variants, so a
    section that shrank cannot stretch back to fill the preview.  Returns None
    only when the frame itself is degenerate, which the caller must treat as a
    failure rather than as "no measurement".

    Coverage is conservative: a pixel counts when its square touches the
    triangle, not only when the triangle covers the pixel centre.  Point
    sampling made a sliver seen edge-on rasterize to zero pixels, which then
    read as an IoU of 0.000 -- a resolution artifact reported as a defect.
    """
    if mesh.triangles.size == 0:
        return np.zeros((side, side), dtype=bool)
    keep = [a for a in (0, 1, 2) if a != axis]
    span = hi[keep] - lo[keep]
    if float(span.min()) < 1e-6:
        return None
    scale = (side - 1) / span
    xy = (mesh.positions[:, keep] - lo[keep]) * scale
    mask = np.zeros((side, side), dtype=bool)
    for tri in mesh.triangles:
        a, b, c = xy[tri[0]], xy[tri[1]], xy[tri[2]]
        x0 = max(0, int(np.floor(min(a[0], b[0], c[0]))))
        x1 = min(side - 1, int(np.ceil(max(a[0], b[0], c[0]))))
        y0 = max(0, int(np.floor(min(a[1], b[1], c[1]))))
        y1 = min(side - 1, int(np.ceil(max(a[1], b[1], c[1]))))
        if x0 > x1 or y0 > y1:
            continue
        area2 = ((b[0] - a[0]) * (c[1] - a[1]) -
                 (c[0] - a[0]) * (b[1] - a[1]))
        if abs(area2) < 1e-12:
            continue
        sign = 1.0 if area2 > 0 else -1.0
        planes = []
        for p, q in ((a, b), (b, c), (c, a)):
            ex, ey = q[0] - p[0], q[1] - p[1]
            length = math.hypot(ex, ey)
            if length < 1e-12:
                planes = None
                break
            planes.append((p[0], p[1], sign * -ey / length, sign * ex / length))
        if planes is None:
            continue
        for y in range(y0, y1 + 1):
            py = y + 0.5
            for x in range(x0, x1 + 1):
                px = x + 0.5
                for ox, oy, nx, ny in planes:
                    if (px - ox) * nx + (py - oy) * ny < -PIXEL_MARGIN:
                        break
                else:
                    mask[y, x] = True
    return mask


def silhouette_iou(src, dst, side=64, min_coverage=0.02):
    """Worst IoU over the axes whose source projection is informative.

    Both variants are projected in the source frame.  An axis where the source
    covers less than `min_coverage` of the frame is a line, not a silhouette:
    a flat wall seen edge-on rasterizes to a one-pixel stripe whose IoU is
    noise, and taking the worst over all three axes let that stripe decide the
    verdict.  Returns None when no axis is informative, which the caller must
    report as a failure.
    """
    lo, hi = src.positions.min(axis=0), src.positions.max(axis=0)
    floor = min_coverage * side * side
    worst = None
    for axis in (0, 1, 2):
        a = silhouette(src, axis, lo, hi, side)
        b = silhouette(dst, axis, lo, hi, side)
        if a is None or b is None:
            continue
        if float(a.sum()) < floor:
            continue
        union = np.logical_or(a, b).sum()
        if union == 0:
            continue
        iou = float(np.logical_and(a, b).sum()) / float(union)
        worst = iou if worst is None else min(worst, iou)
    return worst
