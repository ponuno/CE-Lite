"""Exact vertex dedup potential of the converted Goodsprings area.

Merges only vertices whose *entire* GPU attribute tuple is identical: position,
normal, tangent and UV.  Merging on position alone overstates the win, because
a shared position with a different normal or UV is a different vertex to the
GPU and cannot be collapsed.

Dedup does not reduce triangles.  It reduces the vertex buffer and the vertex
fetch work, which is what the report's §6.11 says the GPU is bound on.

Run from the repository root:

    python tools/lod/dedup_probe.py
"""
import os
import sys

if not os.path.exists(os.path.join("tools", "assets", "f3m.py")):
    sys.exit("run this from the repository root: tools/assets/f3m.py not found")
sys.path.insert(0, "tools/assets")
from f3m import read_f3m2

AREA = os.environ.get(
    "FNV_AREA_F3M",
    r"C:\Users\vasya\AppData\Roaming\Azahar\sdmc\3ds\fnvviewer\area.f3m")

# F3M v5 vertex: s16[4] position, f32[2] uv, s8[4] normal, s8[4] tangent.
VERTEX_BYTES = 24


def key_full(m, i):
    """Every attribute the GPU reads."""
    p = m.vertices[i]
    n = m.normals[i] if i < len(m.normals) else (0.0, 0.0, 0.0)
    t = m.tangents[i] if i < len(m.tangents) else (0.0, 0.0, 0.0)
    uv = m.uvs[i] if i < len(m.uvs) else (0.0, 0.0)
    return (p, n, t, uv)


def key_position(m, i):
    return m.vertices[i]


def measure(meshes, keyfn):
    total = 0
    unique = 0
    for m in meshes:
        n = len(m.vertices)
        if n == 0:
            continue
        total += n
        unique += len({keyfn(m, i) for i in range(n)})
    return total, unique


def main():
    data = read_f3m2(AREA)
    cells = data["cells"]
    print(f"{AREA}")
    print(f"version {data['version']}, {len(cells)} entries")

    all_meshes = [m for c in cells for m in c["meshes"]]
    tris = sum(len(m.indices) // 3 for m in all_meshes)
    verts = sum(len(m.vertices) for m in all_meshes)
    print(f"meshes {len(all_meshes)}, vertices {verts}, triangles {tris}, "
          f"verts/tri {verts / tris:.3f}")

    for label, keyfn in (("position only", key_position),
                         ("all GPU attributes", key_full)):
        total, unique = measure(all_meshes, keyfn)
        saved = total - unique
        print(f"\n{label}:")
        print(f"  vertices {total} -> {unique}  saved {saved} "
              f"({100.0 * saved / total:.1f}%)")
        print(f"  vertex buffer {total * VERTEX_BYTES / 1048576.0:.2f} MiB -> "
              f"{unique * VERTEX_BYTES / 1048576.0:.2f} MiB")
        print(f"  verts/tri {unique / tris:.3f}")

    # Per-mesh distribution: a mesh that is already unique gains nothing, and
    # the converter would pay the rebuild cost for no reason.
    gains = []
    for m in all_meshes:
        n = len(m.vertices)
        if n == 0:
            continue
        u = len({key_full(m, i) for i in range(n)})
        gains.append((n - u) / n)
    gains.sort()
    n = len(gains)
    print("\nper-mesh dedup ratio (all attributes):")
    for p in (10, 25, 50, 75, 90, 100):
        print(f"  p{p:<3d} {100.0 * gains[min(n - 1, int(n * p / 100))]:5.1f}%")
    print(f"  meshes with no gain: {sum(1 for g in gains if g == 0.0)} of {n}")


main()
