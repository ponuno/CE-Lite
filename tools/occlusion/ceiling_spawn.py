"""How much occlusion is actually available in the Goodsprings spawn view?

Builds a conservative two-level depth buffer (nearest and second-nearest
surface per pixel, tagged with the owning mesh/triangle so a candidate is never
tested against itself), then asks how many triangles a *perfect* Hi-Z test could
remove at mesh granularity and at triangle granularity.

This is the ceiling for any occlusion-culling scheme, independent of algorithm.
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
W, H = 320, 192
TRACED = ["cell_-18_0", "cell_-17_0", "cell_-18_1", "cell_-19_0",
          "cell_-17_1.mid", "cell_-19_1.mid"]
INF = 1e30


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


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
        return ((nx * 0.5 + 0.5) * W, (0.5 - ny * 0.5) * H, z)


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


def run(data, yaw_deg, pitch_deg):
    by_name = {c["name"]: c for c in data["cells"]}
    cam = Cam(yaw_deg, pitch_deg)

    tris = []       # (a, b, c, mesh_index)
    mesh_info = []  # (name, lo, hi, ntris, terrain)
    for name in TRACED:
        for m in by_name[name]["meshes"]:
            if not opaque(m):
                continue
            lo, hi = bounds(m)
            if not frustum_visible(cam, lo, hi):
                continue
            mi = len(mesh_info)
            mesh_info.append((name, lo, hi, len(m.indices) // 3,
                              bool(m.flags & FLAG_TERRAIN)))
            idx, verts = m.indices, m.vertices
            for t in range(0, len(idx) - 2, 3):
                tris.append((verts[idx[t]], verts[idx[t + 1]],
                             verts[idx[t + 2]], mi))

    submitted = sum(x[3] for x in mesh_info)

    # ---- two-level depth buffer ------------------------------------------
    # d1/p1: nearest depth and its owner; d2/p2: nearest depth from a
    # different owner.  A candidate is tested against d2 when it owns d1.
    d1 = [INF] * (W * H)
    p1 = [-1] * (W * H)
    d2 = [INF] * (W * H)
    p2 = [-1] * (W * H)

    def insert(i, z, owner):
        if z < d1[i]:
            if p1[i] != owner:
                d2[i] = d1[i]
                p2[i] = p1[i]
            d1[i] = z
            p1[i] = owner
        elif p1[i] != owner and z < d2[i]:
            d2[i] = z
            p2[i] = owner

    drawn = 0
    for ti, (a, b, c, _mi) in enumerate(tris):
        pa, pb, pc = cam.project(a), cam.project(b), cam.project(c)
        if pa is None or pb is None or pc is None:
            continue
        zmin = min(pa[2], pb[2], pc[2])
        x0 = max(0, int(math.floor(min(pa[0], pb[0], pc[0]))))
        x1 = min(W - 1, int(math.ceil(max(pa[0], pb[0], pc[0]))))
        y0 = max(0, int(math.floor(min(pa[1], pb[1], pc[1]))))
        y1 = min(H - 1, int(math.ceil(max(pa[1], pb[1], pc[1]))))
        if x0 > x1 or y0 > y1:
            continue
        ax, ay = pa[0], pa[1]
        bx, by = pb[0], pb[1]
        cx, cy = pc[0], pc[1]
        area = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
        if area == 0.0:
            continue
        inv = 1.0 / area
        drawn += 1
        for y in range(y0, y1 + 1):
            py = y + 0.5
            row = y * W
            for x in range(x0, x1 + 1):
                px = x + 0.5
                w0 = ((cx - bx) * (py - by) - (cy - by) * (px - bx)) * inv
                if w0 < 0.0:
                    continue
                w1 = ((ax - cx) * (py - cy) - (ay - cy) * (px - cx)) * inv
                if w1 < 0.0:
                    continue
                if 1.0 - w0 - w1 < 0.0:
                    continue
                insert(row + x, zmin, ti)

    covered = sum(1 for v in d1 if v < INF)

    def hidden(rect, znear, owner):
        x0, x1, y0, y1 = rect
        for y in range(y0, y1 + 1):
            row = y * W
            for x in range(x0, x1 + 1):
                i = row + x
                z = d2[i] if p1[i] == owner else d1[i]
                if z >= znear:
                    return False
        return True

    # ---- ideal Hi-Z at triangle granularity ------------------------------
    hidden_tris = 0
    for ti, (a, b, c, _mi) in enumerate(tris):
        pa, pb, pc = cam.project(a), cam.project(b), cam.project(c)
        if pa is None or pb is None or pc is None:
            continue
        znear = min(pa[2], pb[2], pc[2])
        x0 = max(0, int(math.floor(min(pa[0], pb[0], pc[0]))))
        x1 = min(W - 1, int(math.ceil(max(pa[0], pb[0], pc[0]))))
        y0 = max(0, int(math.floor(min(pa[1], pb[1], pc[1]))))
        y1 = min(H - 1, int(math.ceil(max(pa[1], pb[1], pc[1]))))
        if x0 > x1 or y0 > y1:
            continue
        if hidden((x0, x1, y0, y1), znear, ti):
            hidden_tris += 1

    # ---- ideal Hi-Z at mesh granularity ----------------------------------
    saved = 0
    culled = 0
    owner_counts = []
    for mi, (name, lo, hi, ntris, terrain) in enumerate(mesh_info):
        if terrain:
            continue
        corners = [(lo[0] if i & 1 else hi[0], lo[1] if i & 2 else hi[1],
                    lo[2] if i & 4 else hi[2]) for i in range(8)]
        proj = [cam.project(p) for p in corners]
        if any(p is None for p in proj):
            continue
        znear = min(p[2] for p in proj)
        x0 = max(0, int(math.floor(min(p[0] for p in proj))))
        x1 = min(W - 1, int(math.ceil(max(p[0] for p in proj))))
        y0 = max(0, int(math.floor(min(p[1] for p in proj))))
        y1 = min(H - 1, int(math.ceil(max(p[1] for p in proj))))
        if x0 > x1 or y0 > y1:
            continue
        # owner -1 never matches a triangle id, so the mesh test sees d1.
        if hidden((x0, x1, y0, y1), znear, -1):
            culled += 1
            saved += ntris
            owners = set()
            for y in range(y0, y1 + 1):
                row = y * W
                for x in range(x0, x1 + 1):
                    owners.add(p1[row + x])
            owner_counts.append(len(owners))

    print(f"yaw {yaw_deg:5.1f} pitch {pitch_deg:5.1f}: meshes {len(mesh_info):3d} "
          f"tris {submitted:6d}  cover {100.0 * covered / (W * H):4.1f}%  "
          f"tri-hidden {100.0 * hidden_tris / len(tris):5.2f}%  "
          f"mesh-saved {saved:6d} ({100.0 * saved / submitted:5.2f}%)")
    if owner_counts:
        owner_counts.sort()
        n = len(owner_counts)
        print(f"    occluding triangles per culled mesh: min {owner_counts[0]} "
              f"median {owner_counts[n // 2]} p90 {owner_counts[int(n * 0.9)]} "
              f"max {owner_counts[-1]}")


data = read_f3m2(AREA)
run(data, YAW_DEG, 0.0)
