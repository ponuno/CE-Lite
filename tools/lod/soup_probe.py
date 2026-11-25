"""How much of the resident geometry is triangle soup?

The optimizer deletes whole connected components, and the reason is structural:
the merged material batches are collections of tiny disconnected pieces (fence
posts, railings, debris, grass tufts) rather than solid surfaces.  A quadric
collapse on a 2-triangle component has nowhere to go.

Two connectivity measures are reported, because they disagree and a claim about
"components" has to say which one it means:

  * render-index connectivity -- what the GPU sees; a UV or normal seam splits
    the surface into separate pieces;
  * welded connectivity -- what `_build_topology()` in the optimizer builds
    after merging coincident positions.

Run from the repository root:

    py -3 tools/lod/soup_probe.py
"""
import lodlib
from lodlib import build_model, component_sizes, load_cells


def classify(mesh, weld):
    sizes = component_sizes(mesh, weld=weld)
    if not sizes:
        return None
    return {
        "tris": mesh.triangle_count,
        "comps": len(sizes),
        "median": sizes[len(sizes) // 2],
        "largest": sizes[-1],
        "tiny_share": sum(1 for s in sizes if s <= 4) / len(sizes),
    }


def main():
    cells = load_cells()
    model = build_model(cells)
    total = model.triangle_count
    print(f"{lodlib.AREA}")
    print(f"FULL cells {[c['name'] for c in cells]}")
    print(f"opaque meshes {len(model.meshes)}, triangles {total}\n")

    for weld, label in ((False, "render-index connectivity"),
                        (True, "welded connectivity")):
        rows = []
        for m in model.meshes:
            info = classify(m, weld)
            if info:
                info["name"] = m.name
                rows.append(info)
        soup = [r for r in rows if r["median"] <= 4]
        solid = [r for r in rows if r["median"] > 4]
        soup_tris = sum(r["tris"] for r in soup)
        solid_tris = sum(r["tris"] for r in solid)
        print(f"{label}:")
        print(f"  soup (median component <= 4 tris): {len(soup)} meshes, "
              f"{soup_tris} triangles ({100.0 * soup_tris / total:.1f}%)")
        print(f"  solid (median component > 4):      {len(solid)} meshes, "
              f"{solid_tris} triangles ({100.0 * solid_tris / total:.1f}%)")
        print(f"  components total: {sum(r['comps'] for r in rows)}")
        print(f"  if only solid is simplified at ratio 0.50: {total} -> "
              f"{int(round(solid_tris * 0.5)) + soup_tris} triangles "
              f"({100.0 * (int(round(solid_tris * 0.5)) + soup_tris - total) / total:+.1f}%)")
        print("  largest soup meshes:")
        print(f"    {'mesh':<22} {'tris':>7} {'comps':>7} {'median':>7} "
              f"{'largest':>8} {'tiny':>7}")
        for r in sorted(soup, key=lambda x: -x["tris"])[:6]:
            print(f"    {r['name']:<22} {r['tris']:7d} {r['comps']:7d} "
                  f"{r['median']:7d} {r['largest']:8d} "
                  f"{100.0 * r['tiny_share']:6.1f}%")
        print()


main()
