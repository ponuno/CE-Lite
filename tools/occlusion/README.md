# Offline occlusion model (Goodsprings spawn)

The harness behind `docs/PLAN-occlusion.md` §4 and `docs/OPTIMIZATION-REPORT.md` §6.17. It reads the converted
`area.f3m` (F3M2 v5, the same `--mesh-bin 1024` build the runtime loads) with `tools/assets/f3m.py`, builds the camera
from the runtime's spawn (`pos [-73162.93, 1312.43, 8686.43]`, yaw 72.8°, eye +108, far 60000, FOV 55°/400:240) and
answers three questions without booting Azahar.

Run everything from the repository root:

```bash
python tools/occlusion/walk_oracle.py     # the runtime's occluder walk, triangle by triangle
python tools/occlusion/ceiling_spawn.py   # the ceiling at the spawn yaw, mesh granularity
python tools/occlusion/ceiling_sweep.py   # the same for eight yaws and pitch -20
python tools/occlusion/volume_sweep.py    # analytic 5-plane volumes from real triangles
python tools/occlusion/merge_sweep.py     # conservative coplanar merge, the 8% gate
python tools/occlusion/merge_sweep.py spawn   # spawn camera only
```

The area file defaults to `%APPDATA%\Azahar\sdmc\3ds\fnvviewer\area.f3m`; override with `FNV_AREA_F3M`.

## Validation against the runtime (2026-11-13)

`walk_oracle.py` mirrors `render_f3m.c` (`mesh_is_occluder`, the bounding-sphere reject, the index walk). Against
`occltrace.txt` from the 1800-frame spawn run:

| quantity | runtime | model | Δ |
|---|---:|---:|---:|
| walked triangles | 104,003 | 104,003 | 0 |
| rasterised triangles | 45,985 | 46,012 | +27 (0.06%) |

The 27 are float32 near-plane/backface cases. That makes the model usable as an oracle, not an approximation.

## Results

- **Ceiling (ideal two-level depth, mesh granularity, candidate excluded):** 13.52% of the spawn's 65,117 triangles
  (8,803), 14.79% at yaw 0, up to 61.85% at yaw 180. Above the 8% gate on the spawn and several times above it looking
  at the houses.
- **Analytic volumes over up to 8 real triangles:** 0% at the spawn, 0.38% at yaw 45, 0 elsewhere. The shadow of one
  triangle is a narrow wedge; a render mesh AABB has a median diagonal of 513 world units (p90 1,331), while the median
  nearest surface over its screen rectangle is made of 18 triangles (p90 47, max 54). A single triangle cannot cover it.
- **Conservative coplanar merge (`merge_sweep.py`): 0.00% at the spawn**, so the plan's 8% gate fails and the occlusion
  direction is closed. 8, 16 and 32 proxies give the same number — the greedy saturates on the first to fifth proxy.
  A full turn at the spawn is 2.85%; the merge only pays when facing the houses (17.5% at yaw 180 against a 61.9%
  ceiling, 24.6% at yaw 225 against 35.1%). Relaxing the constraints does not rescue it: `MIN_HULL_AREA` 25 units² with
  a 5,000-candidate pool gives 0.58%, and a union of 128 volumes gives 0.35%.

## Why the merge cannot reach the ceiling

The ceiling is delivered by *per-pixel unions* of occluders, not by one convex surface. Worked case at the spawn: a
272-triangle mesh with a 34×8 px rectangle is hidden by a single triangle covering x 46–74, while its AABB needs
x 47–82 — the box pokes 8 px past one edge and the rest is covered by other geometry. The merge accepts 674 of 43,597
components (94% rejected as non-convex or holed, because real walls have windows and openings), so the proxy set does
not tile the screen, while the ceiling buffer is built from 45,835 triangles covering 62% of it.

## Merge pipeline

1. Union-find over triangles that share an edge **on welded world positions** (`WELD` = 0.25 units). The F3M meshes
   are batched, so adjacent triangles do not share vertex indices; keying on indices leaves 88% of the components as
   single triangles.
2. Coplanarity: normal dot ≥ 0.9994 and |Δoffset| ≤ 1.0 world unit.
3. Project the component onto its plane, take the 2D convex hull, accept only when `sum(triangle areas)` equals the
   hull area within 0.5% **and** a grid sample of the hull interior lands on real triangles. No hole filling.
4. Volume = the hull plane plus one plane through the camera per hull edge; same AABB test with ε = 1.0.

## Pitfall that must not be repeated

A ceiling estimate must **exclude the candidate mesh from the depth buffer**. Testing a mesh against a depth buffer
that contains its own triangles gives a false zero: the first version reported 0.46% instead of 13.52%. `ceiling_*.py`
tags every depth sample with its owning mesh/triangle for exactly this reason.

## Limits

One camera position per yaw, no street walk, interiors or cell boundaries; LOD cull, the small-prop rule and draw-list
overflow are not modelled. The spawn view here is 65,117 opaque triangles (135,100 with everything), against 160,481 in
the report — a different build/LOD carpet, so compare **percentages**, not absolute counts, across the two.
