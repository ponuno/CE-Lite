# Location pipeline (`locopt`)

Status: canonical for the location budget layer.

`locopt` is an offline, deterministic location optimizer for CELite.  It reads a
cell/area/world graph, profiles it against New 3DS budgets, generates auditable
candidate plans, validates them and writes portable location recipes.  It sits
above the asset pipeline: asset recipes simplify individual NIFs/textures;
location recipes decide which refs, models, batches and textures a location
uses, and compose the asset work into a runtime pack.

Implementation: `tools/locopt/`.  Tests: `tools/locopt/tests/` and
`tools/locopt/gui/tests/`.  The dashboard is documented in
`tools/locopt/gui/README.md`.

---

## 1. Two layers

### 1.1 Deterministic core

The core works without an AI and without game data (fixture mode):

```text
scan -> profile -> candidates -> evaluate -> validate -> apply -> verify
      -> rollback / report
```

Every operation:

- consumes explicit inputs and writes to an explicit output directory;
- never edits the source ESM/BSA/NIF/DDS;
- is deterministic for the same inputs and tool version;
- records source/output hashes;
- returns machine-readable JSON with `status`, `errors` and `warnings`;
- keeps a rollback path (`--dry-run`, `--backup`, separate output tree).

The deterministic core alone may choose a candidate under an explicit policy
(`orchestrator.py`).  The choice is recorded with its ranking and explanation.

### 1.2 AI layer

The external AI may only:

- classify a location;
- choose a profile;
- choose or parameterize an existing candidate;
- protect regions;
- request review;
- comment on existing cuts.

The AI may not:

- edit binaries;
- change source/output hashes;
- add or remove candidates;
- bypass hard gates;
- approve a recipe;
- receive game assets by default when using a remote provider.

Applying a finished location recipe never calls an AI.

---

## 2. Location graph

`location_graph.py` resolves:

```text
CELL/REFR -> base form -> MODL -> NIF -> textures / materials / alpha / collision
```

Supported location kinds:

| Kind | Meaning |
|---|---|
| `cell` | one interior or exterior cell |
| `interior` | one interior cell |
| `area` | a grid area around an exterior cell (`--radius`) |
| `world` | exterior cells of one worldspace (bounded) |

Protected refs are marked deterministically: persistent refs, doors, containers,
activators, terminals, actors, quest aliases and scripted refs.  Missing forms,
models and textures are reported, never fatal.  A real scan reuses
`tools/assets/esm.py`, `nif.py` and `gamefs.py`.

Graph output (`location_graph.json`) is JSON-serializable and hashes to
`graph_sha256`.  The graph never contains absolute game paths.

---

## 3. Profiling and budgets

`profile.py` writes `location_report.json`:

- per-location and per-cell measurements;
- budget compliance;
- hotspots;
- rule-based recommendations;
- manual-review queue;
- graph/source hashes.

Budget profiles (New 3DS, `docs/ARCHITECTURE.md` §6 and
`docs/OPTIMIZATION-REPORT.md` §3.2/§7.1):

| Profile | Static tris | NPC tris | Effects | Draws | Lights |
|---|---:|---:|---:|---:|---:|
| 30 FPS | 70,000 | 24,000 | 8,000 | 200 | 0 |
| 20 FPS | 110,000 | 36,000 | 12,000 | 250 | 0 |

The total triangle budget is 102k (30 FPS) and 150k (20 FPS).  The static/NPC/
effects caps are planning caps; the total is binding.  A reviewed location may
raise a cap explicitly in the report (the fixture uses `lights: 2`,
`actors: 20` to model a reviewed lighting/crowd exception).

`cost.py` provides a versioned planning estimate:

```text
GPU: tris * 0.225 us + draws * 28 us + state changes + alpha/overdraw
CPU: update + physics + AI + animation + script + streaming + draw + UI
frame = max(GPU, overlapped CPU) + fixed overhead + stalls
```

Constants are calibrated against the archived Goodsprings hardware sample and
stay within ±20% of it.  **Hardware `perf_report` is final.**  Estimates are
labelled `estimated`.

---

## 4. Candidates, cuts and change logs

`candidates.py` produces 3–5 deterministic candidates from a small grid:

```text
max_refs: 0 / 200 / 300 (fixture: 119)
decimate: 0 / 0.6 / 0.4 (fixture: 0.70)
mesh_bin: 0 / 1024 / 512
hlod: off / 0.3 / 0.2
texture: 256 / 128 / 64
```

Operations: `cap_refs`, `drop_small`, `decimate_props`, `merge_batches`, `hlod`,
`impostor`, `atlas_textures`, `texture_lod`, `remove_hidden`, `split_cell`,
`collision_lod`, `disable_lights`, `cap_actors`.

A **cut** is one discrete, auditable change to one scope:

- one REFR removed by `cap_refs`;
- one prop decimated from N to M triangles;
- one material group merged;
- one texture resized;
- one light disabled;
- one actor downgraded;
- one collision proxy simplified.

Every candidate writes:

```text
candidates/<id>/
  recipe.json       candidate location recipe
  plan.json         operations + parameters + protected refs
  metrics.json      before/after/delta + estimate + budget compliance
  change_log.json   one entry per cut
```

Totals are recomputed from the cuts, never trusted from an operation estimate.
Hard gates:

```text
protected_refs_untouched
totals_reconcile
totals_non_negative
source_unchanged
operations_known
```

Candidate status:

- `validated` — all hard gates pass and the budget passes;
- `needs_review` — hard gates pass but the budget or a warning needs review;
- `failed` — a hard gate fails (protected ref, bad totals, unknown operation).

---

## 5. Metrics, validation and the simplification summary

`metrics.py` reports budget compliance, savings, visual metrics when renders are
available (SSIM, MAE, silhouette IoU, OCR when pytesseract exists), visibility
coverage and a per-object changed/removed report.

`validate.py` checks:

- protected refs present and untouched;
- doors present and destinations resolve;
- collision remains for modified static refs;
- navmesh untouched (location recipes never edit NAVM);
- cell bounds/transitions intact;
- form IDs stable;
- no missing models/textures;
- recipe source/output hashes match;
- candidate baseline matches `location_report.json`;
- `simplification_summary.json` totals reconcile independently from the
  summary's own claim;
- budget compliance.

A failed validation always lists failed checks.

### 5.1 `simplification_summary.json`

Written next to the recipe and metrics.  The GUI never aggregates cuts itself.

```json
{
  "schema_version": 1,
  "tool_version": "1",
  "location": "Goodsprings",
  "candidate_id": "c002",
  "budget": {"target_fps": 20, "status": "passed", "checks": []},
  "summary": {
    "cuts_total": 37,
    "operations_total": 5,
    "by_operation": {"cap_refs": 8, "decimate_props": 12,
                     "merge_batches": 6, "texture_lod": 9,
                     "disable_lights": 2},
    "before": {"triangles": 61154, "draw_calls": 283},
    "after": {"triangles": 42516, "draw_calls": 199},
    "delta": {"triangles": -18638, "triangles_pct": -30.48,
              "draw_calls": -84, "texture_vram": -2839888, "lights": -2},
    "estimated_fps_before": 29.2,
    "estimated_fps_after": 33.1,
    "visual_error": 0.0106,
    "protected_refs_touched": 0
  },
  "reconciliation": {"status": "passed", "mismatches": {}},
  "cuts": [{
    "cut_id": "cut-0001",
    "operation": "cap_refs",
    "scope": {"cell": "Goodsprings", "ref": "0x00100008"},
    "before": {"refs": 1, "triangles": 120, "draw_calls": 3},
    "after": {"refs": 0, "triangles": 0, "draw_calls": 0},
    "delta": {"refs": -1, "triangles": -120, "draw_calls": -3},
    "reason": "location ref cap exceeded; disposable non-protected ref removed",
    "evidence": ["location_report.json#cells/Goodsprings"],
    "comment": {"text": "...", "source": "deterministic",
                "confidence": 1.0, "status": "consistent"}
  }],
  "ai_commentary": {
    "enabled": true,
    "summary": "...",
    "comments_total": 37,
    "comments_deterministic": 0,
    "comments_flagged_inconsistent": 1
  }
}
```

Rules:

- `cut_id` is stable for the same candidate and operation order;
- `scope` uses relative IDs only;
- `before`/`after`/`delta` reconcile with `metrics.json` and the location report;
- every cut has operation, scope, before/after, reason and evidence;
- an AI comment may only reference an existing `cut_id`; unknown ids reject the
  whole comment response;
- a comment with numbers that contradict a cut is retained but flagged
  `inconsistent`;
- no provider means deterministic template comments are used;
- AI comments never change counts, recipe or validation.

Export: `simplification_summary.md` and `simplification_summary.json`.

---

## 6. Location recipe, apply, verify, rollback

```json
{
  "kind": "location",
  "schema_version": 1,
  "tool_version": "1",
  "location": "Goodsprings",
  "candidate_id": "c002",
  "source_sha256": {"esm": "...", "cell": "..."},
  "budget": {"target_fps": 20, "triangles": 150000, "draw_calls": 250,
             "texture_vram": 4194304, "stream_bytes": 4000000,
             "actors": 20, "lights": 2},
  "protected_refs": ["0x..."],
  "operations": [
    {"type": "cap_refs", "parameters": {"max_refs": 119}},
    {"type": "decimate_props", "parameters": {"ratio": 0.7}},
    {"type": "merge_batches", "parameters": {"mesh_bin": 1024}},
    {"type": "texture_lod", "parameters": {"max_side": 256}},
    {"type": "disable_lights", "parameters": {"keep": 0}}
  ],
  "result": {
    "triangles": 42516,
    "draw_calls": 199,
    "texture_vram": 1441782,
    "validation": "passed",
    "output_sha256": "..."
  }
}
```

- `apply` validates the schema, refuses absolute paths, and writes a separate
  output tree.  Existing output is replaced; `--backup` preserves it first.
- `--dry-run` writes nothing.
- `verify` re-applies from scratch and compares the payload hash.
- `rollback` restores the last backup.
- The payload hash excludes `location_recipe.json`, `manifest.json` and
  `validation.json` because they record the hash.
- `runtime/world.idx` lists cells and marks payloads `external` until
  `ce-convert` provides F3M/G5M bytes.  `--assets <dir>` copies those payloads.

Location recipes compose asset recipes:

1. asset recipes simplify NIF/texture sources by source hash;
2. the location recipe selects which assets/refs/textures are used and to what
   cap;
3. `ce-convert` applies the asset pack and writes F3M/G5M/world.idx;
4. `locopt apply --assets <converted>` assembles the runtime pack and records
   hashes.

The original ESM/BSA/NIF/DDS are never modified.

---

## 7. Orchestrator

`orchestrator.py` runs a deterministic search without an AI:

1. hard gates first;
2. Pareto ranking on triangles, draws, texture VRAM, streaming bytes, visual
   error and estimated FPS;
3. policy selection: budget pass, visual-error threshold, highest FPS, lowest
   visual error, fewest cuts, candidate id;
4. manual-review queue: missing assets, hard-gate failures, over-budget
   candidates, visual-error threshold, no budget candidate, no eligible
   candidate.

Same inputs produce the same ranking and decision.  The explanation records the
chosen metrics and the top candidates.

---

## 8. Agent bridge

`agent_api.py` builds a request that is valid under
`tools/author/schemas.py`.  A location is represented as one author "asset";
the location report, profiling snapshot and location constraints are carried in
`metrics`/`constraints`.  Candidate entries carry status, metrics, hard gates
and parameters.

Request constraints include:

```json
{
  "target_fps": 20,
  "max_triangles": 150000,
  "protected_refs": ["0x..."],
  "forbidden_operations": ["remove_persistent_refs", "remove_doors",
                            "edit_binaries", "change_hashes",
                            "bypass_validation", "approve_recipe"],
  "profiling": {"...": "ProfilingSnapshot"},
  "deterministic_candidates": 5
}
```

Allowed decisions: `select_candidate`, `preserve`, `request_review`.

Responses are normalized to the author shape and validated strictly.  Unknown
candidate ids, decisions outside `allowed_decisions`, schema violations and
absolute paths reject the whole response.  Selection of a candidate that did not
pass the deterministic hard gates is rejected; the AI cannot promote it.

`gui/agent_bridge.py` reuses `tools/author/providers.py` (`null`, `static`,
`jsonl`, `http`).  It records provider, model, prompt hash, response hash,
confidence and validation result in `logs/ai_calls.jsonl` and the agent
provenance file.  On failure the deterministic fallback remains available, the
location becomes `needs_review`, and nothing is applied.

Redaction:

- no absolute paths in provider-visible JSON;
- remote providers receive metrics and relative IDs only;
- renders/views are stripped for remote providers by default;
- API keys come from the environment, never from the browser or the repo;
- local providers/human review may receive renders.

---

## 9. Profiling modes

`gui/profiling.py` stores snapshots with a source label:

| Mode | Source | Acceptance |
|---|---|---|
| `hardware-offline` | SD `perf:` / `events.log` / `perf_report` | yes |
| `azahar` | Azahar logs | regression only |
| `estimated` | `cost.py` | planning only |
| `live-dev` | optional network telemetry | never |

Import supports `perf:` lines, CSV, JSON frame arrays, full snapshots, Azahar
logs and `events.log`.  Incomplete snapshots are rejected; suspicious memory or
missing fields are warnings.  `live-dev` and `azahar` are never used for
acceptance gates.

---

## 10. Commands

```powershell
# scan a real cell / 3x3 area
py -3.13 tools/locopt/cli.py scan --game "D:/FNV" --cell Goodsprings `
    --kind area --radius 1 --out build/loc/goodsprings

# profile
py -3.13 tools/locopt/cli.py profile --graph build/loc/goodsprings/location_graph.json `
    --out build/loc/goodsprings/location_report.json --target-fps 20

# deterministic candidates
py -3.13 tools/locopt/cli.py candidates --graph build/loc/goodsprings/location_graph.json `
    --report build/loc/goodsprings/location_report.json `
    --out build/loc/goodsprings/candidates

# evaluate one candidate (writes metrics, change log, summary)
py -3.13 tools/locopt/cli.py evaluate --graph build/loc/goodsprings/location_graph.json `
    --report build/loc/goodsprings/location_report.json `
    --candidates build/loc/goodsprings/candidates/candidates.json `
    --candidate c002 --out build/loc/goodsprings/c002

# validate / orchestrate
py -3.13 tools/locopt/cli.py validate --graph build/loc/goodsprings/location_graph.json `
    --candidate-dir build/loc/goodsprings/c002
py -3.13 tools/locopt/cli.py orchestrate --graph build/loc/goodsprings/location_graph.json `
    --out build/loc/goodsprings/orchestrated

# apply / verify / rollback
py -3.13 tools/locopt/cli.py apply --recipe build/loc/goodsprings/c002/recipe.json `
    --out build/loc/goodsprings/pack --backup
py -3.13 tools/locopt/cli.py verify --recipe build/loc/goodsprings/c002/recipe.json `
    --out build/loc/goodsprings/pack
py -3.13 tools/locopt/cli.py rollback --out build/loc/goodsprings/pack

# export summary
py -3.13 tools/locopt/cli.py summary `
    --summary build/loc/goodsprings/c002/simplification_summary.json `
    --out build/loc/goodsprings/c002/simplification_summary.md

# synthetic GUI session (no game data)
py -3.13 tools/locopt/cli.py fixture --out build/locopt-fixture
py -3.13 tools/locopt/gui.py --fixture --open
```

---

## 11. Fixture

`fixture.py` builds a synthetic Goodsprings 3x3 session:

- 9 cells, 147 refs, 19 models, 29 textures;
- 61,154 triangles, 283 draw calls, 5.3 MiB texture data (before);
- 18 actors, 2 reviewed lights, 2 doors;
- 5 deterministic candidates;
- selected `c002`: 37 cuts across 5 operations, budget pass;
- before/after/diff renders for three views;
- hardware-offline + estimated profiling snapshots;
- mock AI decision with provider/model/confidence/rationale;
- mock AI comments on every cut, including one flagged inconsistent;
- applied pack and a passing verify result.

No game assets, absolute game paths or API keys are in the session.

---

## 12. Current scope and limits

Implemented:

- synthetic and real ESM scan (real scan requires game data);
- profiling, budgets, hotspots, recommendations;
- deterministic candidates and auditable cuts;
- cost model calibrated to the archived Goodsprings sample;
- validation and summary reconciliation;
- location recipes, apply/verify/rollback, runtime index;
- deterministic orchestrator;
- provider-neutral agent bridge with strict validation/redaction;
- profiling import/store and the local dashboard.

Deliberately deferred:

- rewriting the source ESM to move/remove refs (the recipe describes the plan;
  the runtime pack is written separately);
- per-location NIF decimation itself (delegated to `niflod`/`ce-convert`;
  candidates model deterministic geometry/texture budgets);
- full NAVM/LIGH/ACHR quest-alias parsing (`NAVM` is never edited, so it is
  reported as untouched);
- Strip/Hoover Dam stress scenes and 30-minute soak (hardware phase);
- automatic approval of any candidate.

Acceptance still requires a hardware `perf_report`; static analysis and
`estimated` snapshots are planning evidence only.
