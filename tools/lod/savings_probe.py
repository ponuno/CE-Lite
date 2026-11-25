"""What a measured LOD ratio actually saves in submitted triangles.

The plan's 34% was arithmetic on projected-size bands.  This takes the ratio the
optimizer really achieved on the resident FULL geometry and applies it to the
triangles the runtime really submits, per camera, keeping the .mid ring and the
lod carpet untouched (mesh LOD only inside FULL, per the plan).

Run from the repository root:

    python tools/lod/savings_probe.py
"""
import math
import os
import sys

if not os.path.exists(os.path.join("tools", "assets", "f3m.py")):
    sys.exit("run this from the repository root: tools/assets/f3m.py not found")
sys.path.insert(0, "tools/assets")
from f3m import read_f3m2, FLAG_ALPHA_BLEND, FLAG_ALPHA_TEST, FLAG_WATER

AREA = os.environ.get(
    "FNV_AREA_F3M",
    r"C:\Users\vasya\AppData\Roaming\Azahar\sdmc\3ds\fnvviewer\area.f3m")
SPAWN = (-73162.9296875, 1312.434814453125, 8686.4267578125)
EYE_HEIGHT = 108.0
YAW_DEG = math.degrees(1.2707984447479248)
FAR = 60000.0
TAN_V = math.tan(math.radians(55.0) * 0.5)
TAN_H = TAN_V * (400.0 / 240.0)
TRACED = ["cell_-18_0", "cell_-17_0", "cell_-18_1", "cell_-19_0",
          "cell_-17_1.mid", "cell_-19_1.mid"]
# Measured by tools/lod/optimizer_probe.py on the four FULL cells.
MEASURED = ((0.50, 0.500), (0.30, 0.314), (0.15, 0.282))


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


def median_component(m):
    """Median triangle count of the mesh's connected components.

    Connectivity is measured on *welded* positions, because that is what
    `_build_topology()` in the optimizer builds: it merges coincident vertices
    before it looks for edges.  Counting by render index instead splits the
    surface at every UV and normal seam and overstates the soup by an order of
    magnitude (61.9% against 4.8% on this asset).
    """
    weld = {}
    remap = []
    for p in m.vertices:
        key = (round(p[0], 4), round(p[1], 4), round(p[2], 4))
        idx = weld.get(key)
        if idx is None:
            idx = len(weld)
            weld[key] = idx
        remap.append(idx)
    n = len(weld)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    idx = m.indices
    for t in range(0, len(idx) - 2, 3):
        a, b, c = remap[idx[t]], remap[idx[t + 1]], remap[idx[t + 2]]
        for u, v in ((a, b), (b, c)):
            ru, rv = find(u), find(v)
            if ru != rv:
                parent[ru] = rv
    counts = {}
    for t in range(0, len(idx) - 2, 3):
        root = find(remap[idx[t]])
        counts[root] = counts.get(root, 0) + 1
    if not counts:
        return 0
    sizes = sorted(counts.values())
    return sizes[len(sizes) // 2]


W, H = 400, 240


def projected_px(cam, lo, hi):
    """Largest screen extent of the box, or None if it crosses the near plane."""
    xs = (lo[0], hi[0])
    ys = (lo[1], hi[1])
    zs = (lo[2], hi[2])
    pts = []
    for x in xs:
        for y in ys:
            for z in zs:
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
    data = read_f3m2(AREA)
    by_name = {c["name"]: c for c in data["cells"]}
    traced = [by_name[n] for n in TRACED if n in by_name]

    # Precompute per-mesh bounds once; the sweep only re-tests them.
    prepared = []
    soup_tris = solid_tris = 0
    for cell in traced:
        full = not cell["name"].endswith(".mid")
        for m in cell["meshes"]:
            if not opaque(m):
                continue
            lo, hi = bounds(m)
            tris = len(m.indices) // 3
            # Only FULL meshes are candidates for mesh LOD, and only the ones
            # with real surfaces: a soup batch loses whole pieces.
            solid = full and median_component(m) > 4
            if full:
                if solid:
                    solid_tris += tris
                else:
                    soup_tris += tris
            prepared.append((full, solid, lo, hi, tris))

    print(f"{AREA}")
    print(f"traced cells {[c['name'] for c in traced]}")
    print(f"FULL geometry: solid {solid_tris} triangles, "
          f"soup {soup_tris} triangles "
          f"({100.0 * soup_tris / max(solid_tris + soup_tris, 1):.1f}% soup)")
    print(f"measured FULL ratios: "
          + ", ".join(f"target {t:.2f} -> {a:.3f}" for t, a in MEASURED))
    print()

    cams = [(f"yaw {y:3.0f}", y, 0.0) for y in range(0, 360, 45)]
    cams.append(("yaw 0 pitch -20", 0.0, -20.0))
    cams.append((f"spawn yaw {YAW_DEG:.1f}", YAW_DEG, 0.0))

    # Upper bound: every FULL mesh uses the simplified geometry.
    print("upper bound -- every FULL mesh simplified:")
    header = f"  {'camera':<16} {'full':>8} {'mid':>8} {'total':>8}"
    for target, _ in MEASURED:
        header += f" {'r%.2f' % target:>9}"
    print(header)
    sums = {t: [0, 0] for t, _ in MEASURED}
    for label, yaw, pitch in cams:
        cam = Cam(yaw, pitch)
        full = mid = 0
        for is_full, solid, lo, hi, tris in prepared:
            if not frustum_visible(cam, lo, hi):
                continue
            if is_full:
                full += tris
            else:
                mid += tris
        total = full + mid
        line = f"  {label:<16} {full:8d} {mid:8d} {total:8d}"
        for target, achieved in MEASURED:
            new = int(round(full * achieved)) + mid
            sums[target][0] += total
            sums[target][1] += new
            line += f" {100.0 * (new - total) / total:+8.2f}%"
        print(line)
    print()
    for target, achieved in MEASURED:
        base, new = sums[target]
        print(f"  target {target:.2f} (achieved {achieved:.3f}): "
              f"{base} -> {new} triangles over 10 cameras, "
              f"{100.0 * (new - base) / base:+.2f}%")

    # Safe: only the solid meshes are simplified; soup keeps its full geometry
    # because a quadric collapse deletes its pieces outright.
    print("\nsafe -- only solid FULL meshes simplified, soup stays full:")
    for target, achieved in MEASURED:
        print(f"\n  target {target:.2f} (achieved {achieved:.3f})")
        print(f"    {'camera':<16} {'total':>8} {'lod tris':>9} {'saved':>8}")
        base_sum = new_sum = 0
        for label, yaw, pitch in cams:
            cam = Cam(yaw, pitch)
            total = new = 0
            for is_full, solid, lo, hi, tris in prepared:
                if not frustum_visible(cam, lo, hi):
                    continue
                total += tris
                new += int(round(tris * achieved)) if solid else tris
            base_sum += total
            new_sum += new
            print(f"    {label:<16} {total:8d} {new:9d} "
                  f"{100.0 * (new - total) / total:+7.2f}%")
        print(f"    {'sum':<16} {base_sum:8d} {new_sum:9d} "
              f"{100.0 * (new_sum - base_sum) / base_sum:+7.2f}%")

    # Realistic: a mesh keeps its full geometry until it is small on screen.
    print("\nwith a switch threshold -- FULL meshes above it stay full:")
    for target, achieved in MEASURED:
        print(f"\n  target {target:.2f} (achieved {achieved:.3f})")
        for threshold in (100.0, 50.0, 20.0):
            base_sum = new_sum = 0
            switched_sum = 0
            for label, yaw, pitch in cams:
                cam = Cam(yaw, pitch)
                total = new = switched = 0
                for is_full, solid, lo, hi, tris in prepared:
                    if not frustum_visible(cam, lo, hi):
                        continue
                    total += tris
                    if not solid:
                        new += tris
                        continue
                    px = projected_px(cam, lo, hi)
                    if px is not None and px < threshold:
                        new += int(round(tris * achieved))
                        switched += 1
                    else:
                        new += tris
                base_sum += total
                new_sum += new
                switched_sum += switched
            print(f"    {threshold:5.0f}px switch: {base_sum:8d} -> "
                  f"{new_sum:8d} ({100.0 * (new_sum - base_sum) / base_sum:+.2f}%), "
                  f"{switched_sum} mesh-camera switches")

main()
