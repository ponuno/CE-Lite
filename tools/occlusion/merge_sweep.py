"""Conservative coplanar merge: how much can merged wall polygons cull?

The per-triangle volumes in volume_sweep.py capture 0% of the 13.52% ceiling
because one triangle's shadow is a narrow wedge.  This script builds the proxy
the plan actually needs: a convex polygon merged from a connected coplanar
group of real opaque triangles, accepted only when the group provably covers
its own convex hull.

Pipeline per mesh:
  1. union-find over triangles that share an edge and are coplanar
     (normal dot >= 0.9994, plane offset within 1.0 world unit);
  2. project the component onto its plane, take the 2D convex hull;
  3. accept only if sum(triangle areas) == hull area within 0.5% AND a grid
     sample of the hull interior is covered by the component's triangles;
  4. build the shadow volume from the hull: the polygon plane plus one plane
     through the camera and each hull edge;
  5. cull a render mesh when its AABB lies entirely inside one volume.

Reports saved triangles, which is what the plan's 8% gate is written in.
"""
import math
import os
import sys

# run from the repository root (the harness reads tools/assets/f3m.py and the area below)
if not os.path.exists(os.path.join("tools", "assets", "f3m.py")):
    sys.exit("run this from the repository root: tools/assets/f3m.py not found")
sys.path.insert(0, "tools/assets")
from f3m import read_f3m2, FLAG_ALPHA_BLEND, FLAG_ALPHA_TEST, FLAG_WATER, FLAG_TERRAIN

AREA = os.environ.get("FNV_AREA_F3M", r"C:\Users\vasya\AppData\Roaming\Azahar\sdmc\3ds\fnvviewer\area.f3m")
SPAWN = (-73162.9296875, 1312.434814453125, 8686.4267578125)
EYE_HEIGHT = 108.0
YAW_DEG = math.degrees(1.2707984447479248)
PITCH_DEG = 0.0
FAR = 60000.0
TAN_V = math.tan(math.radians(55.0) * 0.5)
TAN_H = TAN_V * (400.0 / 240.0)
OCC_W, OCC_H = 64, 36
TRACED = ["cell_-18_0", "cell_-17_0", "cell_-18_1", "cell_-19_0",
          "cell_-17_1.mid", "cell_-19_1.mid"]
EPS = 1.0            # world units of safety margin on every volume plane
EPS_NORMAL = 0.9994  # ~2 degrees
EPS_OFFSET = 1.0     # world units
EPS_AREA = 0.005     # 0.5% of the hull area
MIN_HULL_AREA = 400.0  # world units^2; smaller polygons cannot hide a mesh
WELD = 0.25          # world units; vertex welding radius for adjacency


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def norm(a):
    l = math.sqrt(dot(a, a))
    return None if l < 1e-9 else (a[0] / l, a[1] / l, a[2] / l)


class Cam:
    def __init__(self, yaw_deg=YAW_DEG, pitch_deg=PITCH_DEG):
        yaw = math.radians(yaw_deg)
        pitch = math.radians(pitch_deg)
        cp = math.cos(pitch)
        self.eye = (SPAWN[0], SPAWN[1], SPAWN[2] + EYE_HEIGHT)
        self.fwd = (cp * math.cos(yaw), cp * math.sin(yaw), math.sin(pitch))
        self.right = (-math.sin(yaw), math.cos(yaw), 0.0)
        self.up = (-math.sin(pitch) * math.cos(yaw),
                   -math.sin(pitch) * math.sin(yaw), cp)

    def project(self, p):
        d = sub(p, self.eye)
        z = dot(d, self.fwd)
        if z < 1.0:
            return None
        nx = dot(d, self.right) / (z * TAN_H)
        ny = dot(d, self.up) / (z * TAN_V)
        return ((nx * 0.5 + 0.5) * OCC_W, (0.5 - ny * 0.5) * OCC_H, z)


def frustum_visible(cam, lo, hi):
    c = ((lo[0] + hi[0]) * 0.5, (lo[1] + hi[1]) * 0.5, (lo[2] + hi[2]) * 0.5)
    d = sub(c, cam.eye)
    e = ((hi[0] - lo[0]) * 0.5, (hi[1] - lo[1]) * 0.5, (hi[2] - lo[2]) * 0.5)
    radius = math.sqrt(dot(e, e))
    depth = dot(d, cam.fwd)
    if depth + radius < 0.0 or depth - radius > FAR:
        return False
    if depth < radius:
        return True
    if abs(dot(d, cam.right)) > depth * TAN_H + radius:
        return False
    if abs(dot(d, cam.up)) > depth * TAN_V + radius:
        return False
    return True


def bounds(m):
    xs = [v[0] for v in m.vertices]
    ys = [v[1] for v in m.vertices]
    zs = [v[2] for v in m.vertices]
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def opaque(m):
    if not m.vertices:
        return False
    if m.color[3] < 0.999 and (m.flags & FLAG_ALPHA_BLEND):
        return False
    if m.flags & FLAG_ALPHA_TEST or m.flags & FLAG_WATER:
        return False
    return True


# ---- coplanar merge -------------------------------------------------------

def coplanar_components(verts, idx):
    """Connected coplanar triangle groups, by union-find over shared edges.

    The F3M meshes are batched: adjacent triangles do not share vertex indices,
    so adjacency has to be found on welded world positions.  Keying on indices
    leaves 88% of the components as single triangles.
    """
    ntris = len(idx) // 3
    if ntris == 0:
        return []
    tri = [(idx[3 * t], idx[3 * t + 1], idx[3 * t + 2]) for t in range(ntris)]
    weld = {}
    welded = []
    for a, b, c in tri:
        w = []
        for v in (a, b, c):
            p = verts[v]
            key = (round(p[0] / WELD), round(p[1] / WELD), round(p[2] / WELD))
            w.append(weld.setdefault(key, len(weld)))
        welded.append((w[0], w[1], w[2]))
    nrm = []
    off = []
    for a, b, c in tri:
        n = norm(cross(sub(verts[b], verts[a]), sub(verts[c], verts[a])))
        nrm.append(n)
        off.append(dot(n, verts[a]) if n else 0.0)

    parent = list(range(ntris))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x, y):
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[ry] = rx

    edges = {}
    for t, (a, b, c) in enumerate(welded):
        for u, v in ((a, b), (b, c), (c, a)):
            key = (u, v) if u < v else (v, u)
            edges.setdefault(key, []).append(t)

    for key, owners in edges.items():
        if len(owners) != 2:
            continue
        t0, t1 = owners
        n0, n1 = nrm[t0], nrm[t1]
        if n0 is None or n1 is None:
            continue
        if dot(n0, n1) < EPS_NORMAL:
            continue
        if abs(off[t0] - off[t1]) > EPS_OFFSET:
            continue
        union(t0, t1)

    groups = {}
    for t in range(ntris):
        groups.setdefault(find(t), []).append(t)
    return [tri, nrm, off, list(groups.values())]


def hull_2d(points):
    """Andrew's monotone chain, counter-clockwise."""
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts

    def turn(o, a, b):
        return ((a[0] - o[0]) * (b[1] - o[1]) -
                (a[1] - o[1]) * (b[0] - o[0]))

    lower = []
    for p in pts:
        while len(lower) >= 2 and turn(lower[-2], lower[-1], p) <= 0.0:
            lower.pop()
        lower.append(p)
    upper = []
    for p in reversed(pts):
        while len(upper) >= 2 and turn(upper[-2], upper[-1], p) <= 0.0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def poly_area(pts):
    s = 0.0
    for i in range(len(pts)):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % len(pts)]
        s += x0 * y1 - x1 * y0
    return abs(s) * 0.5


def point_in_tri(p, a, b, c):
    d1 = (p[0] - b[0]) * (a[1] - b[1]) - (a[0] - b[0]) * (p[1] - b[1])
    d2 = (p[0] - c[0]) * (b[1] - c[1]) - (b[0] - c[0]) * (p[1] - c[1])
    d3 = (p[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (p[1] - a[1])
    neg = d1 < 0.0 or d2 < 0.0 or d3 < 0.0
    pos = d1 > 0.0 or d2 > 0.0 or d3 > 0.0
    return not (neg and pos)


def build_polygon(verts, tri, nrm, off, group):
    """Convex hull of a coplanar group, or None when it is not provably solid."""
    n = nrm[group[0]]
    if n is None:
        return None
    # 2D basis on the plane
    ax = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
    u = norm(cross(n, ax))
    if u is None:
        return None
    v = cross(n, u)

    origin = verts[tri[group[0]][0]]
    pts2 = []
    tris2 = []
    area_sum = 0.0
    for t in group:
        a, b, c = tri[t]
        pa = (dot(sub(verts[a], origin), u), dot(sub(verts[a], origin), v))
        pb = (dot(sub(verts[b], origin), u), dot(sub(verts[b], origin), v))
        pc = (dot(sub(verts[c], origin), u), dot(sub(verts[c], origin), v))
        tris2.append((pa, pb, pc))
        area_sum += abs((pb[0] - pa[0]) * (pc[1] - pa[1]) -
                        (pb[1] - pa[1]) * (pc[0] - pa[0])) * 0.5
        pts2.extend((pa, pb, pc))

    hull = hull_2d(pts2)
    if len(hull) < 3:
        return None
    harea = poly_area(hull)
    if harea < MIN_HULL_AREA:
        return None
    # The union must be the hull: no holes, no concavity, no overlap.
    if abs(area_sum - harea) > EPS_AREA * harea:
        return None
    # Sampling guard: the area test alone cannot see a hole paired with an
    # overlap, so every interior sample must land on a real triangle.
    x0 = min(p[0] for p in hull)
    x1 = max(p[0] for p in hull)
    y0 = min(p[1] for p in hull)
    y1 = max(p[1] for p in hull)
    step = max(1.0, math.sqrt(harea) / 48.0)
    y = y0 + step * 0.5
    while y < y1:
        x = x0 + step * 0.5
        while x < x1:
            p = (x, y)
            if point_in_poly(p, hull):
                if not any(point_in_tri(p, a, b, c) for a, b, c in tris2):
                    return None
            x += step
        y += step

    world = []
    for (hx, hy) in hull:
        world.append((origin[0] + u[0] * hx + v[0] * hy,
                      origin[1] + u[1] * hx + v[1] * hy,
                      origin[2] + u[2] * hx + v[2] * hy))
    return world, n, harea


def point_in_poly(p, poly):
    inside = False
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        if (y0 > p[1]) != (y1 > p[1]):
            xi = x0 + (p[1] - y0) * (x1 - x0) / (y1 - y0)
            if p[0] < xi:
                inside = not inside
    return inside


def build_volume(cam, poly, n):
    """Shadow volume of a convex polygon: its plane plus one plane per edge."""
    if dot(n, sub(cam.eye, poly[0])) < 0.0:
        n = (-n[0], -n[1], -n[2])
    planes = [(n, -dot(n, poly[0]), -1.0)]
    k = len(poly)
    for i in range(k):
        p = poly[i]
        q = poly[(i + 1) % k]
        m = norm(cross(sub(p, cam.eye), sub(q, cam.eye)))
        if m is None:
            return None
        # The polygon interior must be on the positive side of every edge plane.
        if dot(m, sub(poly[(i + 2) % k], cam.eye)) < 0.0:
            m = (-m[0], -m[1], -m[2])
        planes.append((m, -dot(m, cam.eye), 1.0))
    return planes


def box_inside(planes, c, e):
    for n, off, sign in planes:
        s = n[0] * c[0] + n[1] * c[1] + n[2] * c[2] + off
        r = abs(n[0]) * e[0] + abs(n[1]) * e[1] + abs(n[2]) * e[2]
        if sign > 0.0:
            if s - r <= EPS:
                return False
        else:
            if s + r >= -EPS:
                return False
    return True


def run(data, yaw_deg, pitch_deg, budgets=(8, 16, 32), cand_limit=600):
    by_name = {c["name"]: c for c in data["cells"]}
    cam = Cam(yaw_deg, pitch_deg)

    meshes = []
    for name in TRACED:
        for m in by_name[name]["meshes"]:
            if not opaque(m):
                continue
            lo, hi = bounds(m)
            if not frustum_visible(cam, lo, hi):
                continue
            c = ((lo[0] + hi[0]) * 0.5, (lo[1] + hi[1]) * 0.5,
                 (lo[2] + hi[2]) * 0.5)
            e = ((hi[0] - lo[0]) * 0.5, (hi[1] - lo[1]) * 0.5,
                 (hi[2] - lo[2]) * 0.5)
            meshes.append((c, e, len(m.indices) // 3,
                           bool(m.flags & FLAG_TERRAIN)))
    submitted = sum(x[2] for x in meshes)

    # ---- merged polygons --------------------------------------------------
    polys = []
    stats = {"components": 0, "rejected_area": 0, "rejected_sample": 0,
             "rejected_small": 0, "accepted": 0}
    for name in TRACED:
        for m in by_name[name]["meshes"]:
            if not opaque(m) or (m.flags & FLAG_TERRAIN):
                continue
            lo, hi = bounds(m)
            if not frustum_visible(cam, lo, hi):
                continue
            two_sided = bool(m.flags & 0x2)
            verts, idx = m.vertices, m.indices
            merged = coplanar_components(verts, idx)
            if not merged:
                continue
            tri, nrm, off, groups = merged
            for g in groups:
                stats["components"] += 1
                built = build_polygon(verts, tri, nrm, off, g)
                if built is None:
                    stats["rejected_area"] += 1
                    continue
                world, n, harea = built
                if dot(n, sub(cam.eye, world[0])) < 0.0 and not two_sided:
                    continue                      # back face, cannot occlude
                proj = [cam.project(p) for p in world]
                if any(p is None for p in proj):
                    continue
                sarea = 0.0
                for i in range(len(proj)):
                    x0, y0 = proj[i][0], proj[i][1]
                    x1, y1 = proj[(i + 1) % len(proj)][0], proj[(i + 1) % len(proj)][1]
                    sarea += x0 * y1 - x1 * y0
                sarea = abs(sarea) * 0.5
                if sarea < 4.0:
                    stats["rejected_small"] += 1
                    continue
                stats["accepted"] += 1
                polys.append((sarea, world, n, len(g), harea))

    polys.sort(key=lambda x: -x[0])
    polys = polys[:cand_limit]

    cullable = [i for i, x in enumerate(meshes) if not x[3]]
    results = {}
    for budget in budgets:
        culled = set()
        chosen = 0
        planes_used = 0
        for _ in range(budget):
            best_gain = 0
            best_set = None
            best_planes = 0
            for sarea, world, n, ntris, harea in polys:
                planes = build_volume(cam, world, n)
                if planes is None:
                    continue
                hit = [i for i in cullable
                       if i not in culled and
                       box_inside(planes, meshes[i][0], meshes[i][1])]
                gain = sum(meshes[i][2] for i in hit)
                if gain > best_gain:
                    best_gain = gain
                    best_set = hit
                    best_planes = len(planes)
            if not best_set:
                break
            chosen += 1
            planes_used += best_planes
            culled.update(best_set)
        saved = sum(meshes[i][2] for i in culled)
        results[budget] = (chosen, len(culled), saved, planes_used)

    print(f"yaw {yaw_deg:5.1f} pitch {pitch_deg:5.1f}: meshes {len(meshes):3d} "
          f"tris {submitted:6d}  components {stats['components']:5d} "
          f"accepted {stats['accepted']:4d}  "
          f"(area-rej {stats['rejected_area']}, small {stats['rejected_small']})")
    for budget in budgets:
        chosen, nculled, saved, planes_used = results[budget]
        print(f"    budget {budget:2d}: proxies {chosen:2d}  culled {nculled:2d}  "
              f"saved {saved:6d} ({100.0 * saved / submitted:5.2f}%)  "
              f"planes/proxy {planes_used / chosen if chosen else 0:.1f}")


data = read_f3m2(AREA)
if len(sys.argv) > 1 and sys.argv[1] == "spawn":
    run(data, YAW_DEG, 0.0)
else:
    for yaw in (0, 45, 90, 135, 180, 225, 270, 315):
        run(data, yaw, 0.0)
    run(data, YAW_DEG, 0.0)
