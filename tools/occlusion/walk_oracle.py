"""Reproduce the runtime's occlusion walked-triangle count offline.

Mirrors render_f3m.c:
  mesh_is_occluder()      -> predicate
  f3m_occlusion_add_cell() -> bounding-sphere reject + index walk
  f3m_camera_setup()      -> eye/fwd basis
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

# Cells the runtime actually passed to f3m_occlusion_add_cell at spawn
# (from occltrace.txt).
TRACED = ["cell_-18_0", "cell_-17_0", "cell_-18_1", "cell_-19_0",
          "cell_-17_1.mid", "cell_-19_1.mid"]


def is_occluder(m):
    if not m.vertices:
        return False
    alpha = m.color[3]
    transparent = alpha < 0.999 and bool(m.flags & FLAG_ALPHA_BLEND)
    if transparent or (m.flags & FLAG_ALPHA_TEST):
        return False
    if m.flags & FLAG_WATER:
        return False
    if m.flags & FLAG_TERRAIN:
        return True
    return len(m.indices) // 3 >= MIN_TRIS


def bounds(m):
    xs = [v[0] for v in m.vertices]
    ys = [v[1] for v in m.vertices]
    zs = [v[2] for v in m.vertices]
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


OCC_W, OCC_H = 64, 36
TAN_V = math.tan(math.radians(55.0) * 0.5)
TAN_H = TAN_V * (400.0 / 240.0)


def project(eye, fwd, right, up, p):
    dx, dy, dz = p[0] - eye[0], p[1] - eye[1], p[2] - eye[2]
    z = dx * fwd[0] + dy * fwd[1] + dz * fwd[2]
    if z < 1.0:
        return None
    sx = dx * right[0] + dy * right[1] + dz * right[2]
    sy = dx * up[0] + dy * up[1] + dz * up[2]
    nx = sx / (z * TAN_H)
    ny = sy / (z * TAN_V)
    return ((nx * 0.5 + 0.5) * OCC_W, (0.5 - ny * 0.5) * OCC_H, z)


def rasterisable(m, eye, fwd, right, up):
    """Count triangles occ_add_triangle() would accept (project + backface)."""
    n = 0
    idx = m.indices
    two_sided = bool(m.flags & 0x2)  # FLAG_TWO_SIDED
    for t in range(0, len(idx) - 2, 3):
        a = project(eye, fwd, right, up, m.vertices[idx[t]])
        if a is None:
            continue
        b = project(eye, fwd, right, up, m.vertices[idx[t + 1]])
        if b is None:
            continue
        c = project(eye, fwd, right, up, m.vertices[idx[t + 2]])
        if c is None:
            continue
        area = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
        if not two_sided and area >= 0.0:
            continue
        n += 1
    return n


def main():
    data = read_f3m2(AREA)
    print("version", data["version"], "cells", len(data["cells"]))

    yaw = math.radians(YAW_DEG)
    pitch = math.radians(PITCH_DEG)
    cp = math.cos(pitch)
    fwd = (cp * math.cos(yaw), cp * math.sin(yaw), math.sin(pitch))
    right = (-math.sin(yaw), math.cos(yaw), 0.0)
    up = (-math.sin(pitch) * math.cos(yaw), -math.sin(pitch) * math.sin(yaw), cp)
    eye = (SPAWN[0], SPAWN[1], SPAWN[2] + EYE_HEIGHT)

    by_name = {c["name"]: c for c in data["cells"]}
    total_walk = 0
    total_raster = 0
    for name in TRACED:
        c = by_name[name]
        walk = 0
        raster = 0
        kept = 0
        rejected = 0
        for m in c["meshes"]:
            if not is_occluder(m):
                continue
            lo, hi = bounds(m)
            cx = (lo[0] + hi[0]) * 0.5 - eye[0]
            cy = (lo[1] + hi[1]) * 0.5 - eye[1]
            cz = (lo[2] + hi[2]) * 0.5 - eye[2]
            depth = cx * fwd[0] + cy * fwd[1] + cz * fwd[2]
            ex = (hi[0] - lo[0]) * 0.5
            ey = (hi[1] - lo[1]) * 0.5
            ez = (hi[2] - lo[2]) * 0.5
            radius = math.sqrt(ex * ex + ey * ey + ez * ez)
            if depth + radius < 0.0 or depth - radius > FAR:
                rejected += 1
                continue
            kept += 1
            walk += len(m.indices) // 3
            raster += rasterisable(m, eye, fwd, right, up)
        total_walk += walk
        total_raster += raster
        print(f"{name:18s} meshes_kept={kept:4d} rejected={rejected:3d} "
              f"walked={walk:7d} raster={raster:7d}")
    print("total walked", total_walk, "target 104003", "delta", total_walk - 104003)
    print("total raster", total_raster, "target 45985", "delta", total_raster - 45985)


main()
