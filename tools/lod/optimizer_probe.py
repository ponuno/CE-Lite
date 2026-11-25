"""Run the real QEM optimizer on the geometry the runtime actually draws.

The plan's 34% ladder was arithmetic on projected-size bands, not a measurement.
This runs `tools/niflod/optimizer.py` on the FULL-cell meshes resident at the
spawn and reports what the optimizer actually achieves, plus the geometric
error it introduces, converted to pixels at the distance where a level would
take over.

`remove_hidden_geometry` stays off: the first stage must not delete geometry
that the runtime might still draw.

Needs numpy, so run it with the launcher that has it:

    py -3 tools/lod/optimizer_probe.py
"""
import sys

import lodlib
from lodlib import (LEVEL_PX, REF_WU, bbox_diag, build_model, load_cells,
                    px_at, surface_error, switch_distance)
from niflod.optimizer import SimplifySettings, simplify_model

RATIOS = (0.5, 0.3, 0.15)


def main():
    cells = load_cells()
    model = build_model(cells)
    base_tris = model.triangle_count
    print(f"{lodlib.AREA}")
    print(f"FULL cells {[c['name'] for c in cells]}")
    print(f"opaque meshes {len(model.meshes)}, triangles {base_tris}")
    print(f"pixel conversion: a {REF_WU:.0f} wu object at the switch distance\n")

    for ratio in RATIOS:
        settings = SimplifySettings(
            target_ratio=ratio,
            remove_hidden_geometry=False,
            preserve_hard_edges=True,
            preserve_uv_seams=True,
            preserve_material_boundaries=True,
            preserve_bbox=True,
        )
        out, stats = simplify_model(model, settings)
        after = stats.get("triangle_after", out.triangle_count)
        achieved = after / base_tris if base_tris else 0.0
        skipped = sum(1 for s in stats.get("mesh_stats", [])
                      if "skipped" in s or "error" in s)
        print(f"target ratio {ratio:.2f}: {base_tris} -> {after} triangles "
              f"({100.0 * (1.0 - achieved):.1f}% removed, "
              f"achieved {achieved:.3f})")
        print(f"  meshes that could not be reduced: {skipped} of "
              f"{len(stats.get('mesh_stats', []))}")

        worst_all = 0.0
        mean_all = 0.0
        counted = 0
        worst_mesh = None
        for src, dst in zip(model.meshes, out.meshes):
            if dst.triangle_count == 0 or dst.triangle_count >= src.triangle_count:
                continue
            worst, mean = surface_error(dst, src)
            mean_all += mean
            counted += 1
            if worst > worst_all:
                worst_all = worst
                worst_mesh = (src.name, src.triangle_count, dst.triangle_count,
                              bbox_diag(src))
        if counted:
            mean_all /= counted
            print(f"  forward error over {counted} reduced meshes: "
                  f"mean {mean_all:.2f} wu, worst {worst_all:.2f} wu")
            if worst_mesh:
                name, tb, ta, diag = worst_mesh
                print(f"    worst mesh {name}: {tb} -> {ta} tris, "
                      f"bbox diag {diag:.0f} wu, "
                      f"error {100.0 * worst_all / diag:.1f}% of diagonal")
            for px in LEVEL_PX:
                dist = switch_distance(px)
                print(f"    at {px:5.0f} px switch (~{dist:7.0f} wu): "
                      f"mean {px_at(dist, mean_all):5.2f} px, "
                      f"worst {px_at(dist, worst_all):5.2f} px")
        print()


main()
