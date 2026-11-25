"""Savings measured on the actual output meshes, after every fallback.

`savings_probe.py` applies an averaged achieved ratio to the source meshes.  That
is an estimate.  This reads the geometry the optimizer actually produced --
including meshes that fell back to their source because the component quality
gate rejected them -- and counts the triangles the runtime would submit.

Run from the repository root, after `quality_probe.py` has cached a run:

    py -3 tools/lod/actual_savings.py [ratio] [protect] [silhouette]
"""
import math
import os
import sys

import numpy as np

import lodlib
from lodlib import build_model, load_cells

CACHE = os.path.join(".tmp", "lod")
SPAWN = lodlib.SPAWN
EYE_HEIGHT = lodlib.EYE_HEIGHT
YAW_DEG = lodlib.YAW_DEG
FAR = lodlib.FAR
TAN_V = lodlib.TAN_V
TAN_H = lodlib.TAN_H
TRACED = ["cell_-18_0", "cell_-17_0", "cell_-18_1", "cell_-19_0",
          "cell_-17_1.mid", "cell_-19_1.mid"]


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


class Cam:
    def __init__(self, yaw_deg, pitch_deg=0.0):
        yaw = math.radians(yaw_deg)
        pitch = math.radians(pitch_deg)
        cp = math.cos(pitch)
        self.eye = (SPAWN[0], SPAWN[1], SPAWN[2] + EYE_HEIGHT)
        self.fwd = (cp * math.cos(yaw), cp * math.sin(yaw), math.sin(pitch))
        self.right = (-math.sin(yaw), math.cos(yaw), 0.0)
        self.up = (-math.sin(pitch) * math.cos(yaw),
                   -math.sin(pitch) * math.sin(yaw), cp)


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


def cache_path(ratio, protect, silhouette):
    tag = f"r{int(round(ratio * 100)):03d}"
    tag += "_safe" if protect is None else f"_p{protect}"
    if silhouette:
        tag += "_sil"
    return os.path.join(CACHE, f"simplified_{tag}.npz")


W, H = 400, 240


def projected_px(cam, lo, hi):
    """Largest screen extent of the box, or None if it crosses the near plane."""
    pts = []
    for x in (lo[0], hi[0]):
        for y in (lo[1], hi[1]):
            for z in (lo[2], hi[2]):
                d = sub((x, y, z), cam.eye)
                depth = dot(d, cam.fwd)
                if depth < 1.0:
                    return None
                nx = dot(d, cam.right) / (depth * TAN_H)
                ny = dot(d, cam.up) / (depth * TAN_V)
                pts.append(((nx * 0.5 + 0.5) * W, (0.5 - ny * 0.5) * H))
    px = max(p[0] for p in pts) - min(p[0] for p in pts)
    py = max(p[1] for p in pts) - min(p[1] for p in pts)
    return max(px, py)


def main():
    ratio = float(sys.argv[1]) if len(sys.argv) > 1 else 0.5
    protect = int(sys.argv[2]) if len(sys.argv) > 2 else None
    silhouette = len(sys.argv) > 3 and sys.argv[3] == "silhouette"
    path = cache_path(ratio, protect, silhouette)
    if not os.path.exists(path):
        sys.exit(f"no cached run at {path}; run quality_probe.py first")

    cells = load_cells()
    model = build_model(cells)
    data = np.load(path, allow_pickle=False)

    # Actual output triangle count per mesh, after any fallback.  The cache
    # stores `triangles` as an (n, 3) index array, so its length is already the
    # triangle count.
    actual = []
    fell_back = 0
    for i, m in enumerate(model.meshes):
        tri = data[f"t{i}"]
        after = len(tri) if tri.ndim == 2 else len(tri) // 3
        if after >= m.triangle_count:
            fell_back += 1
        actual.append(after)

    by_name = {c["name"]: c for c in cells}
    traced = [by_name[n] for n in TRACED if n in by_name]

    # Map each traced mesh to its index in the model, so the sweep can use the
    # real output count instead of a ratio.
    index_of = {}
    k = 0
    for cell in cells:
        for i, m in enumerate(cell["meshes"]):
            if not lodlib.opaque(m) or len(m.indices) // 3 < 4:
                continue
            index_of[(cell["name"], i)] = k
            k += 1

    prepared = []
    for cell in traced:
        full = not cell["name"].endswith(".mid")
        for i, m in enumerate(cell["meshes"]):
            if not lodlib.opaque(m):
                continue
            lo = tuple(min(v[a] for v in m.vertices) for a in range(3))
            hi = tuple(max(v[a] for v in m.vertices) for a in range(3))
            src = len(m.indices) // 3
            idx = index_of.get((cell["name"], i))
            dst = actual[idx] if (full and idx is not None) else src
            prepared.append((full, lo, hi, src, dst))

    base_total = sum(p[3] for p in prepared)
    new_total = sum(p[4] for p in prepared)
    print(f"{lodlib.AREA}")
    print(f"cached run {path}")
    print(f"FULL cells {[c['name'] for c in cells]}")
    print(f"meshes {len(model.meshes)}, triangles {model.triangle_count} -> "
          f"{sum(actual)} ({100.0 * (sum(actual) - model.triangle_count) / model.triangle_count:+.1f}%)")
    print(f"meshes that fell back to their source: {fell_back} of "
          f"{len(model.meshes)}")
    print(f"traced geometry: {base_total} -> {new_total} triangles "
          f"({100.0 * (new_total - base_total) / base_total:+.2f}%)\n")

    cams = [(f"yaw {y:3.0f}", y, 0.0) for y in range(0, 360, 45)]
    cams.append(("yaw 0 pitch -20", 0.0, -20.0))
    cams.append((f"spawn yaw {YAW_DEG:.1f}", YAW_DEG, 0.0))

    print(f"  {'camera':<16} {'base':>8} {'lod':>8} {'saved':>8}")
    base_sum = new_sum = 0
    for label, yaw, pitch in cams:
        cam = Cam(yaw, pitch)
        base = new = 0
        for _full, lo, hi, src, dst in prepared:
            if not frustum_visible(cam, lo, hi):
                continue
            base += src
            new += dst
        base_sum += base
        new_sum += new
        print(f"  {label:<16} {base:8d} {new:8d} "
              f"{100.0 * (new - base) / base:+7.2f}%")
    print(f"  {'sum':<16} {base_sum:8d} {new_sum:8d} "
          f"{100.0 * (new_sum - base_sum) / base_sum:+7.2f}%")

    # The realistic policy: a mesh keeps its full geometry until it is small on
    # screen.  Still counted from the actual output meshes, so a mesh the gate
    # rejected contributes nothing even when it is below the threshold.
    print("\nwith a switch threshold -- FULL meshes above it stay full:")
    for threshold in (100.0, 50.0, 20.0):
        print(f"\n  {threshold:.0f}px switch")
        print(f"    {'camera':<16} {'base':>8} {'lod':>8} {'saved':>8} "
              f"{'switched':>9}")
        base_sum = new_sum = switched_sum = 0
        for label, yaw, pitch in cams:
            cam = Cam(yaw, pitch)
            base = new = switched = 0
            for full, lo, hi, src, dst in prepared:
                if not frustum_visible(cam, lo, hi):
                    continue
                base += src
                if not full:
                    new += src
                    continue
                px = projected_px(cam, lo, hi)
                if px is not None and px < threshold:
                    new += dst
                    switched += 1
                else:
                    new += src
            base_sum += base
            new_sum += new
            switched_sum += switched
            print(f"    {label:<16} {base:8d} {new:8d} "
                  f"{100.0 * (new - base) / base:+7.2f}% {switched:9d}")
        print(f"    {'sum':<16} {base_sum:8d} {new_sum:8d} "
              f"{100.0 * (new_sum - base_sum) / base_sum:+7.2f}% "
              f"{switched_sum:9d}")


main()
