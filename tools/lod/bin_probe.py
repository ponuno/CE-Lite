"""Does `--mesh-bin 512` fit the runtime, and does it submit fewer triangles?

The converter merges batches by material and then cuts them into a centroid
grid of `--mesh-bin` squares (`split_batches` in convert_cell.py).  A 1024 bin
is exactly four 512 bins, so re-splitting the shipped 1024 build at 512
reproduces the 512 build's mesh set exactly -- no re-conversion, no game data.

Reports, for 1024 vs 512:
  * meshes per cell against F3M_MAX_MESHES (192) -- the hard blocker;
  * triangles submitted at the spawn and over the 9-camera sweep, which is the
    number the frame time actually depends on.

Run from the repository root:

    python tools/lod/bin_probe.py
"""
import math
import os
import sys

if not os.path.exists(os.path.join("tools", "assets", "f3m.py")):
    sys.exit("run this from the repository root: tools/assets/f3m.py not found")
sys.path.insert(0, "tools/assets")
from f3m import read_f3m2, FLAG_ALPHA_BLEND, FLAG_ALPHA_TEST, FLAG_WATER, FLAG_TERRAIN

AREA = os.environ.get(
    "FNV_AREA_F3M",
    r"C:\Users\vasya\AppData\Roaming\Azahar\sdmc\3ds\fnvviewer\area.f3m")
SPAWN = (-73162.9296875, 1312.434814453125, 8686.4267578125)
EYE_HEIGHT = 108.0
YAW_DEG = math.degrees(1.2707984447479248)
FAR = 60000.0
TAN_V = math.tan(math.radians(55.0) * 0.5)
TAN_H = TAN_V * (400.0 / 240.0)
MAX_CELL_MESHES = 192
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


def bounds(verts):
    xs = [v[0] for v in verts]
    ys = [v[1] for v in verts]
    zs = [v[2] for v in verts]
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


class Bin:
    """One drawable: a mesh, or one 512 bin of a mesh."""

    __slots__ = ("lo", "hi", "tris", "terrain")

    def __init__(self, lo, hi, tris, terrain):
        self.lo = lo
        self.hi = hi
        self.tris = tris
        self.terrain = terrain


def split(mesh, bin_size):
    """Reproduce split_batches() at `bin_size` for an already-split mesh."""
    tris = len(mesh.indices) // 3
    if (mesh.flags & FLAG_TERRAIN or mesh.flags & FLAG_WATER or tris < 32):
        lo, hi = bounds(mesh.vertices)
        return [Bin(lo, hi, tris, bool(mesh.flags & FLAG_TERRAIN))]
    buckets = {}
    for t in range(tris):
        i0, i1, i2 = mesh.indices[t * 3:t * 3 + 3]
        cx = (mesh.vertices[i0][0] + mesh.vertices[i1][0] +
              mesh.vertices[i2][0]) / 3.0
        cy = (mesh.vertices[i0][1] + mesh.vertices[i1][1] +
              mesh.vertices[i2][1]) / 3.0
        buckets.setdefault((int(cx // bin_size), int(cy // bin_size)),
                           []).append(t)
    if len(buckets) <= 1:
        lo, hi = bounds(mesh.vertices)
        return [Bin(lo, hi, tris, False)]
    out = []
    for key in sorted(buckets):
        verts = []
        for t in buckets[key]:
            for i in mesh.indices[t * 3:t * 3 + 3]:
                verts.append(mesh.vertices[i])
        lo, hi = bounds(verts)
        out.append(Bin(lo, hi, len(buckets[key]), False))
    return out


def submitted(cells, cam):
    """Triangles and draws the runtime would submit for this camera."""
    tris = draws = 0
    for cell in cells:
        for b in cell:
            if frustum_visible(cam, b.lo, b.hi):
                tris += b.tris
                draws += 1
    return tris, draws


def binned(name):
    """Only full cell entries go through split_batches().

    The `.mid` entries come from the decimation path and the `lod` carpet is
    appended after splitting, so neither is affected by --mesh-bin.
    """
    return name.startswith("cell_") and not name.endswith(".mid")


def main():
    data = read_f3m2(AREA)
    cells = data["cells"]
    print(f"{AREA}\nversion {data['version']}, {len(cells)} entries")

    total_tris = sum(len(m.indices) // 3 for c in cells for m in c["meshes"])
    print(f"triangles {total_tris} (unchanged by binning)\n")

    variants = {}
    for bin_size in (1024.0, 512.0):
        per_cell = []
        for c in cells:
            bins = []
            for m in c["meshes"]:
                if binned(c["name"]):
                    bins.extend(split(m, bin_size))
                else:
                    lo, hi = bounds(m.vertices)
                    bins.append(Bin(lo, hi, len(m.indices) // 3,
                                    bool(m.flags & FLAG_TERRAIN)))
            per_cell.append(bins)
        variants[bin_size] = per_cell

    print("meshes per cell:")
    print(f"  {'cell':<18} {'1024':>6} {'512':>6} {'delta':>7}")
    worst = (0, "")
    for i, c in enumerate(cells):
        a = len(variants[1024.0][i])
        b = len(variants[512.0][i])
        flag = "  OVER 192" if b > MAX_CELL_MESHES else ""
        print(f"  {c['name']:<18} {a:6d} {b:6d} {b - a:+7d}{flag}")
        if b > worst[0]:
            worst = (b, c["name"])
    for bin_size in (1024.0, 512.0):
        counts = [len(v) for v in variants[bin_size]]
        print(f"  total {bin_size:.0f}: {sum(counts)} meshes, "
              f"max cell {max(counts)}")
    print(f"  worst at 512: {worst[1]} with {worst[0]} meshes "
          f"(limit {MAX_CELL_MESHES})")

    traced = [c["name"] for c in cells if c["name"] in TRACED]
    traced_idx = [i for i, c in enumerate(cells) if c["name"] in TRACED]
    print(f"\nsubmitted triangles, traced cells {traced}:")
    print(f"  {'camera':<16} {'1024 tris':>10} {'512 tris':>9} {'delta':>8} "
          f"{'1024 draws':>11} {'512 draws':>10}")
    cams = [(f"yaw {y:3.0f}", y, 0.0) for y in range(0, 360, 45)]
    cams.append(("yaw 0 pitch -20", 0.0, -20.0))
    cams.append((f"spawn yaw {YAW_DEG:.1f}", YAW_DEG, 0.0))
    base_sum = new_sum = 0
    for label, yaw, pitch in cams:
        cam = Cam(yaw, pitch)
        a_tris, a_draws = submitted([variants[1024.0][i] for i in traced_idx], cam)
        b_tris, b_draws = submitted([variants[512.0][i] for i in traced_idx], cam)
        base_sum += a_tris
        new_sum += b_tris
        pct = 100.0 * (b_tris - a_tris) / a_tris if a_tris else 0.0
        print(f"  {label:<16} {a_tris:10d} {b_tris:9d} {pct:+7.2f}% "
              f"{a_draws:11d} {b_draws:10d}")
    pct = 100.0 * (new_sum - base_sum) / base_sum if base_sum else 0.0
    print(f"  {'sum':<16} {base_sum:10d} {new_sum:9d} {pct:+7.2f}%")


main()
