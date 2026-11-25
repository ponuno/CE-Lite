"""Analytic occlusion volumes over the Goodsprings spawn view.

Greedy selection of up to N real opaque triangles as occluder proxies, then the
runtime's own test: a render mesh is culled when its AABB lies entirely inside
one proxy's shadow volume.  Reports saved triangles, which is the number the
plan's early-stop criterion is written in.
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
MIN_TRIS = 300
TAN_V = math.tan(math.radians(55.0) * 0.5)
TAN_H = TAN_V * (400.0 / 240.0)
OCC_W, OCC_H = 64, 36
TRACED = ["cell_-18_0", "cell_-17_0", "cell_-18_1", "cell_-19_0",
          "cell_-17_1.mid", "cell_-19_1.mid"]
EPS = 1.0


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


def build_volume(cam, a, b, c):
    n = norm(cross(sub(b, a), sub(c, a)))
    if n is None:
        return None
    if dot(n, sub(cam.eye, a)) < 0.0:
        n = (-n[0], -n[1], -n[2])
    planes = [(n, -dot(n, a), -1.0)]
    for p, q, other in ((a, b, c), (b, c, a), (c, a, b)):
        m = norm(cross(sub(p, cam.eye), sub(q, cam.eye)))
        if m is None:
            return None
        if dot(m, sub(other, cam.eye)) < 0.0:
            m = (-m[0], -m[1], -m[2])
        planes.append((m, -dot(m, cam.eye), 1.0))
    return planes


def box_inside(planes, lo, hi):
    c = ((lo[0] + hi[0]) * 0.5, (lo[1] + hi[1]) * 0.5, (lo[2] + hi[2]) * 0.5)
    e = ((hi[0] - lo[0]) * 0.5, (hi[1] - lo[1]) * 0.5, (hi[2] - lo[2]) * 0.5)
    for n, off, sign in planes:
        s = dot(n, c) + off
        r = abs(n[0]) * e[0] + abs(n[1]) * e[1] + abs(n[2]) * e[2]
        if sign > 0.0:
            if s - r <= EPS:
                return False
        else:
            if s + r >= -EPS:
                return False
    return True


def run(data, yaw_deg, pitch_deg, max_proxies=8, cand_limit=1500):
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
            meshes.append((lo, hi, len(m.indices) // 3,
                           bool(m.flags & FLAG_TERRAIN)))
    submitted = sum(x[2] for x in meshes)

    cands = []
    for name in TRACED:
        for m in by_name[name]["meshes"]:
            if not opaque(m) or (m.flags & FLAG_TERRAIN):
                continue
            two_sided = bool(m.flags & 0x2)
            idx, verts = m.indices, m.vertices
            for t in range(0, len(idx) - 2, 3):
                a, b, c = verts[idx[t]], verts[idx[t + 1]], verts[idx[t + 2]]
                n = norm(cross(sub(b, a), sub(c, a)))
                if n is None or abs(n[2]) > 0.7:
                    continue          # floors and ceilings hide nothing useful
                pa, pb, pc = cam.project(a), cam.project(b), cam.project(c)
                if pa is None or pb is None or pc is None:
                    continue
                area = ((pb[0] - pa[0]) * (pc[1] - pa[1]) -
                        (pb[1] - pa[1]) * (pc[0] - pa[0]))
                if not two_sided and area >= 0.0:
                    continue
                area = abs(area)
                if area < 2.0:
                    continue
                cands.append((area, a, b, c))
    cands.sort(key=lambda x: -x[0])
    cands = cands[:cand_limit]

    cullable = [i for i, x in enumerate(meshes) if not x[3]]
    culled = set()
    chosen = 0
    for _ in range(max_proxies):
        best_gain = 0
        best_set = None
        for area, a, b, c in cands:
            planes = build_volume(cam, a, b, c)
            if planes is None:
                continue
            hit = [i for i in cullable
                   if i not in culled and box_inside(planes, meshes[i][0], meshes[i][1])]
            gain = sum(meshes[i][2] for i in hit)
            if gain > best_gain:
                best_gain = gain
                best_set = hit
        if not best_set:
            break
        chosen += 1
        culled.update(best_set)

    saved = sum(meshes[i][2] for i in culled)
    print(f"yaw {yaw_deg:5.1f} pitch {pitch_deg:5.1f}: meshes {len(meshes):3d} "
          f"tris {submitted:6d}  cands {len(cands):4d}  proxies {chosen}  "
          f"culled {len(culled):2d}  saved {saved:6d} "
          f"({100.0 * saved / submitted:5.2f}%)")


data = read_f3m2(AREA)
for yaw in (0, 45, 90, 135, 180, 225, 270, 315):
    run(data, yaw, 0.0)
