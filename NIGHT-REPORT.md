# Night report — locopt location optimizer

## Completed

- **P0 contract and skeleton** — `docs/LOCATION-PIPELINE.md`,
  `tools/locopt/README.md`, `tools/locopt/gui/README.md`, package skeleton.
- **P1 location graph** — synthetic and real ESM scan, ref/base/model/texture
  resolution, protected-ref classification, DDS header/VRAM facts,
  deterministic graph hash.
- **P2 profile and budget** — 30 FPS / 20 FPS budgets, per-cell measurements,
  hotspots, rule-based recommendations, manual-review queue,
  `location_report.json`.
- **P3 profiling schema/import/store** — `ProfilingSnapshot`, perf lines, CSV,
  JSON frame arrays, full snapshots, Azahar/events logs, source modes,
  deterministic latest/history store, acceptance eligibility.
- **P4 GUI shell/API/jobs** — FastAPI on localhost, CSRF token, path-traversal
  checks, background jobs with progress/cancellation/logs, SSE stream, static
  dashboard, fixture launcher.
- **P5 GUI overview** — simplification summary, operation breakdown, filterable
  cut table, budget bars, 3×3 cell map, hotspots, protected refs.
- **P6 candidates** — deterministic grid, 3–5 candidates, full audit cut log,
  `recipe.json`/`plan.json`/`metrics.json`/`change_log.json`, hard gates,
  stable ids.
- **P7 cost model** — versioned GPU/CPU/memory/streaming estimate, calibrated
  within 3.9% of the archived Goodsprings hardware sample (target ±20%).
- **P8 metrics/validation** — budget/savings, SSIM/MAE/silhouette IoU helpers,
  visibility coverage, OCR hook, protected refs/doors/collision/navmesh/bounds/
  hashes, independent summary reconciliation.
- **P9 recipes/runtime pack** — location recipe schema, apply/verify/rollback,
  dry run, backup, deterministic payload hash, `runtime/world.idx`, optional
  F3M/G5M asset copy.
- **P10 orchestrator** — hard gates, Pareto ranking, deterministic selection,
  manual-review queue, per-location artifacts.
- **P11 agent bridge** — author-compatible request/response, strict validation,
  deterministic fallback, provenance, redaction, `comment_cuts`, provider
  adapters reused from `tools/author/providers.py`.
- **P12 GUI agent/candidates** — timeline (scan → profile → candidates →
  decision → validate → apply), provenance, approve/reject/request review,
  candidate comparison, before/after/diff slider, validation panel, recipe view.
- **P13 profiling charts/import** — frame-time chart, 1% low, worst, GPU/CPU
  breakdown, memory, streaming stalls, source labels, history.
- **P14 fixture end-to-end** — synthetic Goodsprings 3×3 session, 5 candidates,
  selected `c002`, 37 cuts across 5 operations, budget pass, renders, hardware +
  estimated snapshots, mock AI decision/comments, applied pack, passing verify.
- **P16 docs/tests** — 112 new locopt tests; docs and READMEs.

## Fixture

```powershell
py -3.13 tools/locopt/gui.py --fixture --open
```

The dashboard shows:

- Goodsprings 3×3, 61,154 triangles, 283 draw calls, 4.08 MiB texture VRAM,
  18 actors, 2 reviewed lights, 2 doors;
- selected `c002`: 42,516 triangles, 199 draw calls, 1.37 MiB VRAM,
  37 cuts / 5 operations, protected refs touched 0;
- mock agent decision `select_candidate` (`fixture-agent` / `mock-local-1`,
  confidence 0.78) with prompt/response hashes;
- mock AI comments on all 37 cuts, including one deliberately flagged
  `inconsistent`;
- validation `passed`, 14 checks;
- applied pack with `verify: passed`;
- hardware-offline snapshot: 41.2 ms / 24.3 FPS, 1% low 18.1, worst 63 ms.

No game data, absolute game paths or API keys are used.

## Tests

| Command | Result |
|---|---|
| `py -3.13 -B -m unittest discover -s tools/locopt/tests` | **86 passed** |
| `py -3.13 -B -m unittest discover -s tools/locopt/gui/tests` | **26 passed** |
| `py -3.13 -B -m unittest discover -s tools/niflod/tests` | 90 passed |
| `py -3.13 -B -m unittest discover -s tools/niflod/texture/tests` | 19 passed |
| `python -B -m unittest discover -s tools/assets` | 184 passed |
| `py -3.13 -B -m unittest discover -s tools/author/tests` | 58 passed |
| `py -3.13 -B -m unittest discover -s tools/converter/tests` | 31 passed |
| `py -3.13 -m compileall -q tools/locopt` | clean |
| `node --check tools/locopt/gui/static/app.js` | clean |

Additional smoke checks:

- `py -3.13 tools/locopt/cli.py fixture --out build/locopt-fixture`;
- CLI `profile → candidates → evaluate → validate`;
- CLI `apply → verify` (passed);
- live `gui.py --fixture --port 8766`, `/api/health`, `/api/state`, static
  assets, all seven tabs, zero console errors;
- `/api/artifacts/../state.json` returns 404;
- POST without the CSRF token returns 403.

## What is real vs fixture

Real / deterministic:

- location graph schema and real ESM scan path (`tools/assets` reuse);
- profiling and budgets;
- candidate operations, cut accounting and hard gates;
- cost model (calibrated, versioned);
- validation and summary reconciliation;
- location recipe apply/verify/rollback and payload hashing;
- orchestrator ranking/selection;
- author-compatible agent contract and provider adapters;
- profiling import/store;
- dashboard, jobs, SSE, CSRF, artifact safety.

Fixture-only:

- the Goodsprings numbers and renders;
- the mock AI decision and comments;
- the applied pack's cell payloads are marked `external` (no F3M/G5M bytes).

Planned but not executed per location:

- per-location NIF decimation itself is delegated to `niflod`/`ce-convert`;
  `locopt` plans and audits the budget, then composes the asset run;
- source ESM is never rewritten; the runtime pack is a separate tree;
- NAVM/LIGH/ACHR quest aliases are not fully parsed yet; NAVM is never edited
  and is reported untouched.

## Pending / blockers

See `BLOCKERS.md`. In short:

- real Goodsprings acceptance needs a legal local game install;
- hardware acceptance needs `perf_report` from a New 3DS;
- Azahar runtime pack load and Strip/Hoover Dam stress are hardware-phase work;
- no AI provider is configured for live commentary; deterministic comments and
  the mock provider exercise the full path.

## Files added

```text
docs/LOCATION-PIPELINE.md
NIGHT-REPORT.md
BLOCKERS.md
tools/locopt/__init__.py
tools/locopt/__main__.py
tools/locopt/cli.py
tools/locopt/commands.py
tools/locopt/gui.py
tools/locopt/location_graph.py
tools/locopt/profile.py
tools/locopt/cameras.py
tools/locopt/candidates.py
tools/locopt/cost.py
tools/locopt/metrics.py
tools/locopt/validate.py
tools/locopt/recipes.py
tools/locopt/orchestrator.py
tools/locopt/agent_api.py
tools/locopt/changes.py
tools/locopt/fixture.py
tools/locopt/util.py
tools/locopt/README.md
tools/locopt/requirements.txt
tools/locopt/gui/__init__.py
tools/locopt/gui/main.py
tools/locopt/gui/server.py
tools/locopt/gui/jobs.py
tools/locopt/gui/profiling.py
tools/locopt/gui/agent_bridge.py
tools/locopt/gui/README.md
tools/locopt/gui/static/index.html
tools/locopt/gui/static/app.js
tools/locopt/gui/static/style.css
tools/locopt/tests/... (10 test modules + helpers)
tools/locopt/gui/tests/... (3 test modules)
```

No unrelated user modifications were staged or committed.

## Next steps

1. Run a real scan against `FalloutNV.esm` and compare counts with
   `cell_probe.py` for `Goodsprings` and `RanchHouseInterior03`.
2. Wire the selected location recipe into `ce-convert` to produce F3M/G5M
   payloads, then `apply --assets` and load the pack in Azahar.
3. Calibrate cost constants from the first real `perf_report` and archive the
   baseline.
4. Add LIGH/ACHR/quest-alias parsing and `bake_light`/`cap_actors` policies.
5. Add the optional live AI commentary provider (env key only) and verify the
   remote redaction path with recorded responses.
6. Extend to Strip/Hoover Dam stress and the 30-minute soak.
