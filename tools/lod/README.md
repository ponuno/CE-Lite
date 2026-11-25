# LOD probes

Offline measurements behind `docs/PLAN-lod.md` §3–§4 and
`docs/OPTIMIZATION-REPORT.md` §6.18. They read the converted `area.f3m` with
`tools/assets/f3m.py`; nothing here touches the runtime.

Run everything from the repository root. `FNV_AREA_F3M` overrides the asset
path (default `sdmc/3ds/fnvviewer/area.f3m` under the Azahar profile).

| script | needs | what it answers |
|---|---|---|
| `dedup_probe.py` | `python` | how many vertices exact dedup removes, position-only vs all GPU attributes |
| `bin_probe.py` | `python` | does `--mesh-bin 512` fit `F3M_MAX_MESHES`, and what does it save |
| `soup_probe.py` | `py -3` | how much of the resident geometry is disconnected triangle soup, by both connectivity measures |
| `optimizer_probe.py` | `py -3` | what the real QEM optimizer achieves, and the error it introduces |
| `quality_probe.py` | `py -3` | forward/reverse error, lost components, silhouette IoU, UV stretch |
| `savings_probe.py` | `python` | submitted triangles saved per camera, from an averaged achieved ratio |
| `actual_savings.py` | `py -3` | the same, counted from the geometry the optimizer actually produced |
| `lodlib.py` | — | shared loading, camera, component and silhouette helpers |

`py -3` is the launcher that has numpy; the plain `python` on this machine does
not.

## Results (2026-11-13)

`area.f3m` is the `--mesh-bin 1024` build: 19 entries, 625 meshes, 574,794
triangles. The four FULL cells resident at the spawn hold 179 opaque meshes and
125,137 triangles.

- **Exact dedup: 4.1%.** Position-only merging would remove 44.4%, but a vertex
  with a different normal, tangent or UV is a different vertex to the GPU.
  405 of 625 meshes gain nothing. Dropped.
- **`--mesh-bin 512`: blocked.** `cell_-18_0` needs 261 meshes against
  `F3M_MAX_MESHES` 192. It would save 6.55% of spawn triangles for +94 draws.
  Dropped.
- **Optimizer saturates at ~72%.** Target 0.15 yields 0.282.
- **Soup is 4.8%, not 61.9%.** Render-index connectivity splits a surface at
  every UV and normal seam and reports 61.9%; welded positions, which is what
  `_build_topology()` builds, report 4.8% (8 meshes, 5,982 triangles).
- **The component-deletion defect is fixed.** Structural guard plus quality gate
  plus `protect_small_components=4`: 0 of 2,100 welded components lost at the
  gate's own tolerance, 1 at a strict 5 wu. 37 of 179 meshes stay at full
  geometry.
- **Actual output at ratio 0.50**: 125,137 → 65,035 triangles (−48.0%). Submitted
  triangles over 10 cameras: −48.59% with every FULL mesh simplified, −29.69% at
  a 100 px switch, −20.50% at 50 px, −11.23% at 20 px (spawn −9.33%). The gate
  was 15%.

## Pitfalls

- `quality_probe.py` caches the simplification under `.tmp/lod/` because the
  optimizer needs ~10 minutes per ratio. The cache tag includes the protect
  settings, so changing them re-runs instead of silently reusing stale geometry.
  `actual_savings.py` reads that cache; run `quality_probe.py` first.
- The reverse error (original → simplified) is the hole test. A sum of areas
  cannot detect a deleted component; `preserve_bbox` keeps the bounds right
  while the piece is gone.
- A component counts as lost only when *every* triangle centroid is far from the
  simplified surface. Using the centroid of the component's vertices reports
  false losses for L-shaped pieces.
- **Say which connectivity a component count means.** Render indices and welded
  positions differ by an order of magnitude on this asset, and the optimizer
  works on the welded one.
- **Compare lost components at the gate's tolerance.** The gate uses 1% of the
  mesh diagonal; a fixed 5 wu threshold is stricter and reports borderline cases
  as losses. `quality_probe.py` prints both.
- Silhouette IoU must project both variants in the *source* frame. Normalising
  each by its own bounds lets a shrunken section stretch back to fill the
  preview and hides the defect.
- Silhouette coverage must be conservative — a pixel counts when its square
  touches the triangle. Point sampling at pixel centres rasterises a sliver seen
  edge-on to zero pixels, which then reads as IoU 0.000.
- An axis where the source covers under 2% of the frame is a line, not a
  silhouette; its IoU is noise. `silhouette_iou` skips those axes and returns
  `None` only when no axis is informative.
- `bin_probe.py` must not split `.mid` entries or the `lod` carpet — the
  converter does not bin them, and splitting them inflates the counts by
  thousands.
