"""Quality validation for a simplified LOD level.

The plan requires the error to be *defined*, not named as a percentage, and it
requires the checks the second review asked for:

  * forward error  -- how far the new surface moved (simplified -> original);
  * reverse error  -- the hole test (original -> simplified).  A vertex the
    simplified mesh no longer covers is far from it; a sum of areas cannot see
    that, which is why "no holes because the area did not grow" is invalid;
  * silhouette IoU -- orthographic coverage along the three axes, both variants
    projected in the source frame, so a collapsed outline is caught even when
    the surface error is small;
  * lost components -- original components with no simplified surface near them,
    reported by both connectivity measures and at the gate's own tolerance;
  * UV stretch     -- per-triangle UV area over 3D area, original vs simplified.

Results are cached under .tmp/lod/ because the optimizer needs ~10 minutes per
ratio.  Run with the launcher that has numpy:

    py -3 tools/lod/quality_probe.py [ratio]
"""
import os
import sys

import numpy as np

import lodlib
from lodlib import (LEVEL_PX, REF_WU, bbox_diag, build_model, components,
                    load_cells, median_component, point_triangle_distance,
                    px_at, silhouette_iou, surface_error, switch_distance)
from niflod.optimizer import SimplifySettings, simplify_model

CACHE = os.path.join(".tmp", "lod")
WORST_SHOWN = 8
# SimplifySettings.component_tolerance_ratio: the gate's own tolerance.
GATE_TOLERANCE_RATIO = 0.01


def simplify_cached(model, ratio, protect=None, silhouette=False):
    """Simplify once and keep the geometry, so re-runs are cheap.

    `protect=None` uses the optimizer's safe default (4 triangles) together with
    the structural guard and the component quality gate.
    """
    os.makedirs(CACHE, exist_ok=True)
    tag = f"r{int(round(ratio * 100)):03d}"
    if protect is None:
        tag += "_safe"
    else:
        tag += f"_p{protect}"
    if silhouette:
        tag += "_sil"
    path = os.path.join(CACHE, f"simplified_{tag}.npz")
    if os.path.exists(path):
        data = np.load(path, allow_pickle=False)
        out = model.clone()
        for i, m in enumerate(out.meshes):
            m.positions = data[f"p{i}"]
            m.triangles = data[f"t{i}"].reshape(-1, 3)
            m.uvs = data[f"u{i}"]
        print(f"loaded cached simplification {path}")
        return out
    settings = SimplifySettings(
        target_ratio=ratio,
        remove_hidden_geometry=False,
        preserve_hard_edges=True,
        preserve_uv_seams=True,
        preserve_material_boundaries=True,
        preserve_bbox=True,
        protect_regions=("outer_silhouette",) if silhouette else (),
        **({} if protect is None
           else {"protect_small_components": protect}),
    )
    out, _ = simplify_model(model, settings)
    arrays = {}
    for i, m in enumerate(out.meshes):
        arrays[f"p{i}"] = m.positions
        arrays[f"t{i}"] = m.triangles
        arrays[f"u{i}"] = m.uvs if m.uvs is not None else np.zeros((0, 2))
    np.savez_compressed(path, **arrays)
    print(f"simplified and cached to {path}")
    return out


def lost_components(src, dst, tolerance=5.0, weld=False):
    """Original components with no simplified surface within `tolerance` wu.

    This is the check that catches geometry the optimizer deleted outright.
    `preserve_bbox` keeps the bounding box, so a vanished fence post or railing
    leaves the mesh looking correct by bounds and by area while the piece is
    simply gone.

    A component counts as lost only when *every* one of its triangle centroids
    is far from the simplified surface.  Centroids lie on the surface; a
    centroid of the component's vertices can sit in empty space for an L-shaped
    piece and would report a false loss.

    `weld` selects the connectivity: render indices (what the GPU sees, split at
    every UV seam) or welded positions (what the optimizer's topology sees).
    Both are reported, because they disagree by an order of magnitude here.
    """
    groups = components(src, weld=weld)
    if dst.triangles.size == 0:
        return len(groups), len(groups)
    dp = dst.positions
    dt = dst.triangles
    a, b, c = dp[dt[:, 0]], dp[dt[:, 1]], dp[dt[:, 2]]
    lost = 0
    for idx in groups:
        centres = src.positions[src.triangles[idx]].mean(axis=1)
        covered = False
        for centre in centres:
            if float(point_triangle_distance(centre, a, b, c).min()) <= tolerance:
                covered = True
                break
        if not covered:
            lost += 1
    return lost, len(groups)


def uv_stretch(mesh):
    """Per-triangle UV area over 3D area; a proxy for texture distortion."""
    if mesh.uvs is None or mesh.uvs.size == 0 or mesh.triangles.size == 0:
        return None
    tri = mesh.triangles
    p = mesh.positions[tri]
    uv = mesh.uvs[tri]
    area3 = 0.5 * np.linalg.norm(
        np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]), axis=1)
    area2 = 0.5 * np.abs(
        (uv[:, 1, 0] - uv[:, 0, 0]) * (uv[:, 2, 1] - uv[:, 0, 1]) -
        (uv[:, 2, 0] - uv[:, 0, 0]) * (uv[:, 1, 1] - uv[:, 0, 1]))
    ok = area3 > 1e-12
    if not ok.any():
        return None
    return area2[ok] / area3[ok]


def main():
    ratio = float(sys.argv[1]) if len(sys.argv) > 1 else 0.5
    protect = int(sys.argv[2]) if len(sys.argv) > 2 else None
    silhouette = len(sys.argv) > 3 and sys.argv[3] == "silhouette"
    cells = load_cells()
    model = build_model(cells)
    base_tris = model.triangle_count
    print(f"{lodlib.AREA}")
    print(f"FULL cells {[c['name'] for c in cells]}")
    print(f"opaque meshes {len(model.meshes)}, triangles {base_tris}, "
          f"ratio {ratio}\n")

    out = simplify_cached(model, ratio, protect, silhouette)
    after = out.triangle_count
    print(f"triangles {base_tris} -> {after} "
          f"({100.0 * (1.0 - after / base_tris):.1f}% removed)\n")

    # A mesh that came back at full size either was not simplifiable or was
    # rejected by the component quality gate.  Both are legitimate outcomes and
    # both must be visible, otherwise the fallbacks look like savings.
    unchanged = sum(1 for src, dst in zip(model.meshes, out.meshes)
                    if dst.triangle_count >= src.triangle_count)
    print(f"meshes left at full geometry: {unchanged} of {len(model.meshes)}")

    rows = []
    lost_total = 0
    comp_total = 0
    lost_weld = 0
    comp_weld = 0
    lost_gate = 0
    for src, dst in zip(model.meshes, out.meshes):
        if dst.triangle_count == 0 or dst.triangle_count >= src.triangle_count:
            continue
        fwd_worst, fwd_mean = surface_error(dst, src)
        rev_worst, rev_mean = surface_error(src, dst)
        diag = bbox_diag(src)
        # The gate inside the optimizer uses 1% of the mesh diagonal, so the
        # same tolerance is the one that answers "did the gate hold?".  The
        # fixed 5 wu figure is a stricter, absolute second opinion.
        gate_tol = GATE_TOLERANCE_RATIO * diag
        lost_g, _ = lost_components(src, dst, tolerance=gate_tol, weld=True)
        lost_gate += lost_g
        lost, comps = lost_components(src, dst)
        lost_total += lost
        comp_total += comps
        lost_w, comps_w = lost_components(src, dst, weld=True)
        lost_weld += lost_w
        comp_weld += comps_w
        rows.append({
            "name": src.name,
            "tb": src.triangle_count,
            "ta": dst.triangle_count,
            "diag": diag,
            "fwd": fwd_worst,
            "fwd_mean": fwd_mean,
            "rev": rev_worst,
            "rev_mean": rev_mean,
            "lost": lost,
            "comps": comps,
            "lost_w": lost_w,
            "comps_w": comps_w,
            "lost_g": lost_g,
            "soup": median_component(src, weld=True) <= 4,
            "src": src,
            "dst": dst,
        })

    n = len(rows)
    fwd = sorted(r["fwd"] for r in rows)
    rev = sorted(r["rev"] for r in rows)

    # Silhouette IoU, both variants projected in the source frame.  A None
    # result means every axis was degenerate: the surface collapsed to a line or
    # a point.  That is a defect, not a missing measurement, so it is counted.
    for r in rows:
        r["iou"] = silhouette_iou(r["src"], r["dst"])
    degenerate = [r for r in rows if r["iou"] is None]
    ious = sorted(r["iou"] for r in rows if r["iou"] is not None)

    print(f"reduced meshes {n}")
    print(f"  forward error  p50 {fwd[n // 2]:6.2f}  p90 {fwd[int(n * 0.9)]:6.2f}"
          f"  max {fwd[-1]:6.2f} wu")
    print(f"  reverse error  p50 {rev[n // 2]:6.2f}  p90 {rev[int(n * 0.9)]:6.2f}"
          f"  max {rev[-1]:6.2f} wu")

    # The hole test: a reverse error larger than the forward error means the
    # simplified surface stopped covering part of the original.
    holes = [r for r in rows if r["rev"] > max(2.0 * r["fwd"], 1.0)]
    print(f"  meshes where reverse > 2x forward (possible holes): "
          f"{len(holes)} of {n}")
    print(f"  components lost, welded connectivity, gate tolerance "
          f"({GATE_TOLERANCE_RATIO:.0%} of diag): {lost_gate} of {comp_weld}")
    print(f"  components lost, welded connectivity, strict 5 wu: "
          f"{lost_weld} of {comp_weld}")
    print(f"  components lost, render-index connectivity, strict 5 wu: "
          f"{lost_total} of {comp_total}")
    if lost_gate:
        print("  ** the component gate did not hold; this blocks the level **")
    elif lost_weld:
        print("  note: the strict 5 wu count is above the gate's own tolerance, "
              "so it is a borderline case, not a gate failure")
    if lost_total:
        print("  note: render-index connectivity splits a surface at every UV "
              "seam, so most of these are sub-parts of a welded component that "
              "survived; the optimizer's topology is the welded one")
    if ious:
        print(f"  silhouette IoU  p50 {ious[len(ious) // 2]:.3f}  "
              f"p10 {ious[int(len(ious) * 0.1)]:.3f}  min {ious[0]:.3f}")
    print(f"  meshes whose silhouette collapsed on every axis: "
          f"{len(degenerate)} of {n}")
    if degenerate:
        print("  ** a collapsed silhouette is a defect, not a missing "
              "measurement; this blocks the level **")

    # Split by class: the soup batches are not simplifiable, so the question is
    # whether the solid meshes alone are clean.
    for label, want_soup in (("triangle soup", True), ("solid", False)):
        group = [r for r in rows if r["soup"] == want_soup]
        if not group:
            continue
        g_lost = sum(r["lost"] for r in group)
        g_comps = sum(r["comps"] for r in group)
        g_lost_w = sum(r["lost_w"] for r in group)
        g_comps_w = sum(r["comps_w"] for r in group)
        g_lost_g = sum(r["lost_g"] for r in group)
        g_fwd = sorted(r["fwd"] for r in group)
        g_rev = sorted(r["rev"] for r in group)
        print(f"\n  {label}: {len(group)} meshes, "
              f"{sum(r['tb'] for r in group)} -> {sum(r['ta'] for r in group)} tris")
        print(f"    forward p50 {g_fwd[len(g_fwd) // 2]:6.2f} "
              f"p90 {g_fwd[int(len(g_fwd) * 0.9)]:6.2f} max {g_fwd[-1]:6.2f} wu")
        print(f"    reverse p50 {g_rev[len(g_rev) // 2]:6.2f} "
              f"p90 {g_rev[int(len(g_rev) * 0.9)]:6.2f} max {g_rev[-1]:6.2f} wu")
        print(f"    components lost {g_lost_g} of {g_comps_w} "
              f"(gate tolerance)  |  {g_lost_w} of {g_comps_w} (strict 5 wu, "
              f"welded)  |  {g_lost} of {g_comps} (strict 5 wu, render indices)")

    print(f"\nworst {WORST_SHOWN} by reverse error:")
    print(f"  {'mesh':<22} {'tris':>12} {'diag':>7} {'fwd':>7} {'rev':>7} "
          f"{'rev/diag':>9} {'lost idx':>9} {'lost weld':>10} {'IoU':>6}")
    for r in sorted(rows, key=lambda x: -x["rev"])[:WORST_SHOWN]:
        iou_s = "  n/a" if r["iou"] is None else f"{r['iou']:6.3f}"
        print(f"  {r['name']:<22} {r['tb']:5d}->{r['ta']:<6d} "
              f"{r['diag']:7.0f} {r['fwd']:7.2f} {r['rev']:7.2f} "
              f"{100.0 * r['rev'] / max(r['diag'], 1e-9):8.2f}% "
              f"{r['lost']:4d}/{r['comps']:<4d} "
              f"{r['lost_w']:5d}/{r['comps_w']:<4d} {iou_s}")

    print(f"\nworst {WORST_SHOWN} by forward error:")
    print(f"  {'mesh':<22} {'tris':>12} {'diag':>7} {'fwd':>7} {'rev':>7} "
          f"{'fwd/diag':>9} {'lost idx':>9} {'lost weld':>10} {'IoU':>6}")
    for r in sorted(rows, key=lambda x: -x["fwd"])[:WORST_SHOWN]:
        iou_s = "  n/a" if r["iou"] is None else f"{r['iou']:6.3f}"
        print(f"  {r['name']:<22} {r['tb']:5d}->{r['ta']:<6d} "
              f"{r['diag']:7.0f} {r['fwd']:7.2f} {r['rev']:7.2f} "
              f"{100.0 * r['fwd'] / max(r['diag'], 1e-9):8.2f}% "
              f"{r['lost']:4d}/{r['comps']:<4d} "
              f"{r['lost_w']:5d}/{r['comps_w']:<4d} {iou_s}")

    # UV distortion, over the meshes that have UVs.
    src_stretch = []
    dst_stretch = []
    for r in rows:
        a = uv_stretch(r["src"])
        b = uv_stretch(r["dst"])
        if a is None or b is None:
            continue
        src_stretch.append(np.median(a))
        dst_stretch.append(np.median(b))
    if src_stretch:
        src_stretch = np.asarray(src_stretch)
        dst_stretch = np.asarray(dst_stretch)
        ratio_med = np.median(dst_stretch / np.maximum(src_stretch, 1e-12))
        print(f"\nUV stretch (median per mesh, {len(src_stretch)} meshes): "
              f"simplified/original median {ratio_med:.3f}, "
              f"p90 {np.percentile(dst_stretch / np.maximum(src_stretch, 1e-12), 90):.3f}")

    # Pixel budget at each switch distance, using the worst mesh.
    print(f"\npixel budget (a {REF_WU:.0f} wu object at the switch distance):")
    print(f"  {'switch':>8} {'distance':>10} {'p90 fwd':>9} {'max fwd':>9} "
          f"{'max rev':>9}")
    for px in LEVEL_PX:
        dist = switch_distance(px)
        print(f"  {px:6.0f}px {dist:9.0f}wu {px_at(dist, fwd[int(n * 0.9)]):8.2f}px "
              f"{px_at(dist, fwd[-1]):8.2f}px {px_at(dist, rev[-1]):8.2f}px")


main()
