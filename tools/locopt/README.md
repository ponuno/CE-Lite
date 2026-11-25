# locopt — location budget optimizer

`locopt` is the deterministic location layer for CELite.  It reads a Fallout:
New Vegas cell/area/world graph, profiles it against New 3DS budgets, generates
auditable candidate plans, estimates cost, validates the result and writes a
portable location recipe plus a runtime pack index.

The AI layer is external and optional.  Applying a finished recipe never calls
an AI.

Canonical contract: `docs/LOCATION-PIPELINE.md`.

## Requirements

- Python 3.13 with standard library only for the core.
- Optional: FastAPI + uvicorn for the dashboard (already used by the repo).
- Optional: Pillow for fixture renders and visual metrics.
- Optional: a legal local game install for real `scan`.
- Optional: `pytesseract` for sign OCR.

No Node/npm and no CDN assets are required.

## Quick start (no game data)

```powershell
py -3.13 tools/locopt/cli.py fixture --out build/locopt-fixture
py -3.13 tools/locopt/gui.py --fixture --open
```

The fixture session contains a synthetic Goodsprings 3x3 location, five
candidates, a 37-cut simplification summary with mock AI comments, renders,
profiling snapshots, validation and an applied pack.

## Real scan

```powershell
py -3.13 tools/locopt/cli.py scan --game "D:/FNV" --cell Goodsprings `
    --kind area --radius 1 --out build/loc/goodsprings
```

`--kind` is `cell`, `area` or `world`.  Missing forms/models/textures are
reported in `location_graph.json` and `location_report.json`; they never abort
the scan.  The source ESM/BSA/NIF/DDS are read-only.

```powershell
py -3.13 tools/locopt/cli.py profile `
    --graph build/loc/goodsprings/location_graph.json `
    --out build/loc/goodsprings/location_report.json --target-fps 20

py -3.13 tools/locopt/cli.py candidates `
    --graph build/loc/goodsprings/location_graph.json `
    --report build/loc/goodsprings/location_report.json `
    --out build/loc/goodsprings/candidates
```

Each candidate directory has `recipe.json`, `plan.json`, `metrics.json` and
`change_log.json`.

```powershell
py -3.13 tools/locopt/cli.py evaluate `
    --graph build/loc/goodsprings/location_graph.json `
    --report build/loc/goodsprings/location_report.json `
    --candidates build/loc/goodsprings/candidates/candidates.json `
    --candidate c002 --out build/loc/goodsprings/c002

py -3.13 tools/locopt/cli.py validate `
    --graph build/loc/goodsprings/location_graph.json `
    --candidate-dir build/loc/goodsprings/c002

py -3.13 tools/locopt/cli.py orchestrate `
    --graph build/loc/goodsprings/location_graph.json `
    --out build/loc/goodsprings/orchestrated
```

## Recipes and runtime pack

```powershell
py -3.13 tools/locopt/cli.py apply --recipe build/loc/goodsprings/c002/recipe.json `
    --out build/loc/goodsprings/pack --backup
py -3.13 tools/locopt/cli.py verify --recipe build/loc/goodsprings/c002/recipe.json `
    --out build/loc/goodsprings/pack
py -3.13 tools/locopt/cli.py rollback --out build/loc/goodsprings/pack
```

`apply` writes a separate tree.  `--dry-run` writes nothing.  `--backup`
preserves the previous tree so `rollback` can restore it.  `runtime/world.idx`
marks cells `external` until F3M/G5M payloads are produced by
`tools/converter/ce_convert.py`; pass `--assets <dir>` to copy them.

A pack without a validation record is written with `status: unvalidated`, never
`validated`.  `verify` checks the pack that is actually on disk (file hashes and
payload hash) and then re-applies the recipe to a temporary tree to prove
determinism.  Corrupting `runtime/world.idx`, removing a payload or editing the
stored recipe makes verification fail.  Verification also returns a
`measurement` block read back from the built F3M payloads; missing payloads are
reported as `unmeasured`, not as zero geometry.

## Evidence levels

The tool deliberately distinguishes three things that used to share the word
"validated":

| Level | Meaning | What can be claimed |
|---|---|---|
| `predicted` | deterministic plan and cost model | budget fit, expected cuts, protected refs |
| `built` | payloads exist and hashes were measured | bytes/triangles read from the built F3M |
| `hardware` | hardware-offline `perf_report` | frame time, 1% low, memory acceptance |

Candidate JSON carries `evidence.stage = "predicted"` and
`metrics_measured = false`.  `validate_candidate` reports
`accepted_for_apply = false` until a built measurement is supplied, and the
collision-payload check is `not_checked`, not `passed`.  Synthetic profiling
snapshots carry `identity.synthetic = true`, default to `source = "fixture"`,
and are never acceptance-eligible.  Missing or zero free-memory measurements
also block acceptance.

## Simplification summary

`evaluate` writes `simplification_summary.json` and `.md`:

- total cuts and cuts per operation;
- before/after/delta for triangles, draws, VRAM, lights and actors;
- one row per cut with scope, before/after, reason and evidence;
- per-cut comments (AI or deterministic) with provider/model/confidence and
  consistency status;
- `protected_refs_touched: 0` and reconciliation status.

AI comments are explanatory only.  Counts and validation are deterministic.

## Dashboard

```powershell
py -3.13 tools/locopt/gui.py --fixture --open
py -3.13 tools/locopt/gui.py --session build/loc/goodsprings --open
```

The dashboard binds to `127.0.0.1` only and uses a per-process CSRF token for
mutations.  It shows Overview (simplification summary, budget bars, cell map,
hotspots, protected refs), Candidates (cards, compare, before/after/diff
slider), Profiling (frame history, 1% low, memory, import), Agent (timeline,
decision, provenance, approve/reject), Validation, Runtime and Recipe.

Every long action is a background job; logs stream over SSE.

## Tests

```powershell
py -3.13 -B -m unittest discover -s tools/locopt/tests
py -3.13 -B -m unittest discover -s tools/locopt/gui/tests
```

Tests use synthetic graphs and the fixture session; no game data or hardware is
required.

## Layout

```text
tools/locopt/
  location_graph.py  ESM/synthetic graph, protected refs, DDS facts
  profile.py         budgets, hotspots, recommendations
  cameras.py         routes, transitions, worst-case views
  candidates.py      deterministic candidates and auditable cuts
  cost.py            versioned GPU/CPU/memory estimate
  metrics.py         savings, reconciliation, visual metrics, Markdown
  validate.py        protected refs, doors, collision, navmesh, hashes
  recipes.py         location recipe apply/verify/rollback
  orchestrator.py    hard gates, Pareto ranking, manual review
  agent_api.py       author-compatible request/response contract
  changes.py         change log -> simplification summary
  fixture.py         synthetic Goodsprings session
  cli.py             CLI entry point
  gui.py             dashboard launcher
  gui/               FastAPI server, jobs, profiling store, bridge, UI
  tests/             core tests
```

## Scope

The deterministic core models location candidates and writes portable recipes.
Per-location NIF decimation uses the same attribute-aware `niflod` optimizer in
both the asset tool and the production cell/area/world converter through
`tools/niflod/nif_adapter.py`; the converter no longer substitutes a
geometry-only simplifier.  Candidate geometry/texture numbers are still a
reproducible budget plan, not a claim of measured hardware performance.
Hardware `perf_report` remains the final acceptance input.  See
`docs/LOCATION-PIPELINE.md` §12.
