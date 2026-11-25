# AI recipe authoring tool (`ce-author`)

Status: canonical for the recipe authoring loop.

`ce-author` creates reviewable, portable recipes. `ce-convert` applies them and
builds runtime assets. The authoring tool may use an AI provider; the converter
and every approved recipe must not.

Implementation: `tools/author/`.

---

## 1. Contract and responsibility split

```text
asset
  -> deterministic inspection
  -> deterministic classification + policy
  -> deterministic candidates + hard gates
  -> optional AI decision
  -> recipe writer + provenance
  -> deterministic re-apply check
  -> human review / approval
  -> portable recipe pack
  -> ce-convert build
```

The AI layer is outside the deterministic core. It may classify, choose a
candidate, set parameters and protect regions. It may not:

- edit NIF/DDS bytes;
- add or remove candidates;
- promote a failed candidate;
- bypass source, normalized or output hashes;
- approve a recipe.

When a provider fails, times out or returns an invalid response, the
deterministic candidates remain, the asset becomes `needs_review`, and no part
of the response is applied. The session is resumable.

## 2. Frozen contracts

`tools/author/schemas.py` defines:

- **request v1** — provider-neutral asset evidence, candidates, constraints and
  allowed decisions;
- **response v1** — decision, candidate id, classification, protected regions,
  parameters, confidence, reasoning summary and provider/model identity;
- **region v1** — `bbox`, `triangles`, `vertices` or `mask`, in model, texture or
  screen space;
- **session v1** — target, config, portable asset ids and counts;
- **recipe state** — `generated`, `validated`, `needs_review`, `approved`,
  `failed`.

`validated` is not `approved`. Approval is a separate, explicit transition.
Legal transitions are encoded in `schemas._STATE_TRANSITIONS`.

Responses are validated strictly: unknown top-level keys, wrong versions, a
candidate id that is absent from the request, a decision outside
`allowed_decisions`, or an object where a list is required all reject the whole
response.

## 3. Evidence package

Every asset gets `assets/<asset-id>/evidence/`:

```text
source.json       portable source name, source hash, bytes, game
metrics.json      structural, texture, alpha, collision and VRAM metrics
evidence.json     source + metrics + view hashes + normalized hash
views/front.png
views/three_quarter.png
views/wireframe.png
views/silhouette.png
views/uv.png
views/materials.png
views/normals.png
```

Textures get `views/source.png` and `views/alpha.png`. Model metrics include
sibling LOD links, animation references, collision shape types, unsupported
shader properties, duplicate-geometry indicators and a screen-space estimate.

Evidence is reproducible from the source hash and tool version. The inspector
never edits the source and never calls a provider. Models with skinned geometry
are imported read-only (`allow_skinned=True`) for analysis.

## 4. Classification and policy

Categories: `static_prop`, `clutter`, `building`, `interior`, `foliage`,
`weapon`, `sign_text`, `ui`, `character`, `particle`, `unknown`.

Deterministic evidence drives the suggestion: skinning, alpha-test materials,
material count, texture semantics, text regions, unsupported shader properties
and filename keywords. Filename keywords are an initial hint only.

The policy planner maps a category to a profile, allowed/forbidden operations,
validation limits and a review requirement. Examples:

| Category | Policy |
|---|---|
| `clutter` | conservative QEM, conservative texture resize |
| `building` | stricter silhouette/bbox limits, stronger distant LOD |
| `foliage` | alpha-aware candidates and coverage validation |
| `sign_text` | preserve resolution; no resize/simplify; review |
| `character` | inspect only; no destructive recipe |
| `unknown` | preserve; request review |

An AI classification may refine a non-risky category. For `character`,
`sign_text` and `unknown`, the deterministic category wins and review is
mandatory. A category change that forbids simplification downgrades a
`select_candidate` decision to `request_review`.

## 5. Candidates and hard gates

Candidate generation is deterministic and bounded by:

- maximum candidates per asset;
- maximum runtime;
- maximum output size;
- maximum AI requests and retries;
- stable candidate ids.

Model candidates are a ratio x weight-scale grid. Texture candidates are
semantic resize/mip variants. Every candidate records metrics, validation,
export hash, view paths and hard gates.

A candidate is eligible only if **all** gates pass:

```text
policy_operation_allowed
validation_passed          (deterministic validator)
export_passed              (written file parses and matches)
source_hash_unchanged
output_size_ok
output_hash_present
material_changes_zero
```

Failed candidates never rank. Eligible candidates are scored with documented
weights: triangle reduction 40%, silhouette 30%, normal fidelity 15%, UV
fidelity 10%, draw calls 5%. Triangle count alone never decides. Ties break on
candidate id.

Protected regions are converted to optimizer constraints
(`outer_silhouette`, `thin_parts`, `hard_edges`, `uv_seams`, `face`,
`weapon_edge`). AI regions can add constraints but cannot remove deterministic
ones.

## 6. Providers

`RecipeAgent` exposes:

```text
classify(request)
rank_candidates(request)
annotate_regions(request)
review_validation(request)
```

Adapters:

| Kind | Use |
|---|---|
| `null` | deterministic-only mode |
| `static` | tests, fixture suite, offline recorded decisions |
| `jsonl` | local process, one JSON line in/out |
| `http` | provider-neutral HTTP JSON |

Every call records provider, model, prompt/template version, request hash,
response hash, attempts and errors in `logs/ai_calls.jsonl`. The request carries
portable evidence only. A request containing an absolute path is refused before
it reaches the adapter. Source binaries are never sent unless a caller builds
such a request explicitly; the default authoring engine never does.

## 7. Sessions and cache

```text
session/<session-id>/
  session.json
  queue.json
  decisions.jsonl        append-only, hash-chained records
  assets/<asset-id>/
    evidence/
    candidates/
    classification.json
    policy.json
    regions.json
    request.json
    decision.json
    candidates.json
  recipes/
  review/
  logs/
  cache/
```

Writes are atomic (`*.tmp` + replace). The queue is ordered by estimated cost,
then asset id. `run_batch` skips terminal states unless forced and stops
cleanly on provider or process failure. Session writes are locked for the batch
controller's worker threads; one process should own a session directory at a
time.

AI decisions use a content-addressed cache key that includes source and
normalized hashes, candidate settings, profile version, tool version, target
platform, prompt/template version and model id. A cached decision is reused only
when the request hash also matches. A result is never reused for another target
without an explicit migration.

## 8. Recipe writing and provenance

The writer rejects:

- absolute paths anywhere in the recipe;
- missing source or normalized hash;
- unknown operation types in strict mode;
- output hashes that do not match the produced file;
- failed hard checks;
- destructive operations on skinned sources;
- an `approved` state without a passed validation and approved review.

Every recipe records source and normalized hashes, target, profile/version,
ordered operations, protected regions, validation limits and result,
candidate id, evidence hash, AI request/response hashes and provider/model,
author/reviewer, review state and output hash.

The engine re-applies each generated recipe from the source and compares output
bytes before writing it. A mismatch prevents `validated`; the asset stays
`needs_review` or `failed`.

Migration (`ce-author migrate`) changes the target and resets the recipe to
`needs_review`; it never changes the source hash or output hash silently.

## 9. Review and export

`ce-author review <session>` writes a portable `review/index.html` plus
`review.json`. It shows source evidence, candidates, metrics, failed checks,
protected regions and the full recipe, and distinguishes:

```text
validation passed
human review pending
approved for automatic use
preserved as-is
```

The page also carries the asset capability report: skinned inspection and C3M
conversion are shown as supported, while verified deformation-preserving
simplification is marked as not supported. A preserved unsupported asset shows
its reason instead of an empty candidate table; it does not require every
optimizer to be available before the asset can stay in the build.

Approval is explicit:

```powershell
ce-author approve <session> <asset-id> --actor <name>
ce-author reject <session> <asset-id> --reason "..."
```

`export-recipes` copies only recipes whose job state, recipe state and review
are all `approved` and whose validation passed. It writes `manifest.json` and
the index hash, then validates the pack.

## 10. Commands

```powershell
# session setup and deterministic evidence
py -3.13 tools/author/ce_author.py init <session> <source>
py -3.13 tools/author/ce_author.py scan <source> --session <session>
py -3.13 tools/author/ce_author.py profile <session|graph> --out <json>
py -3.13 tools/author/ce_author.py candidates <session> --limit 20

# deterministic or AI-assisted analysis
py -3.13 tools/author/ce_author.py analyze <session> --no-ai
py -3.13 tools/author/ce_author.py analyze <session> --provider static `
    --responses decisions.json
py -3.13 tools/author/ce_author.py analyze <session> --provider jsonl `
    --command "python agent.py" --model local-model
py -3.13 tools/author/ce_author.py analyze <session> --provider http `
    --endpoint https://provider.example/v1/recipe

# review and approval
py -3.13 tools/author/ce_author.py review <session> --open
py -3.13 tools/author/ce_author.py approve <session> <asset-id> --actor me
py -3.13 tools/author/ce_author.py reject <session> <asset-id> --reason "..."

# portable pack
py -3.13 tools/author/ce_author.py export-recipes <session> `
    --out recipe-pack/ --name ce-lite-fnv --version 1
py -3.13 tools/author/ce_author.py verify recipe-pack/

# fixtures
py -3.13 tools/author/ce_author.py fixtures .tmp/author-fixtures --suite
```

Batch options include `--limit`, `--jobs`, `--dry-run`, `--no-ai`,
`--human-only`, `--max-ai-requests`, `--rate-limit`, `--timeout-per-asset`,
`--force` and resume by default.

## 11. Fixture acceptance suite

`fixtures --suite` generates and processes:

- simple static prop and a duplicate;
- high-poly building;
- alpha foliage;
- thin wires;
- readable sign texture;
- normal map;
- packed collision;
- skinned character;
- unsupported shader descriptor;
- wrong-hash recipe;
- failed candidate descriptor;
- BSA asset;
- MO2 priority conflict;
- provider failure.

It asserts that risky assets are preserved or reviewed, duplicates share an
output hash, wrong-hash recipes are refused, failed candidates cannot be
promoted, provider failure is contained, only approved recipes export, and the
exported pack validates.

## 12. Current scope and limits

Implemented: contracts, inspection, classification/policy, candidates, hard
gates, ranking, provider adapters, regions, sessions, decisions, cache,
provenance, recipe writing, re-apply verification, migration, review UI, batch
controller, fixture suite, analysis engine.

Not yet implemented (deliberately outside this change):

- processing the base-game recipe pack;
- Goodsprings/Primm/Vegas canaries and New 3DS hardware measurements;
- full MO2 UI integration (the fixture suite only verifies VFS priority);
- generative texture repainting;
- destructive skinned-character edits;
- automatic approval of any candidate;
- optional candidate families (hidden-geometry, HLOD/impostor, collision and
  AI-upscale variants) beyond the ratio/weight and resize grids;
- populating texture `used_by_models` from the converter graph (the evidence
  package leaves it empty until a graph is supplied).

Hardware, canary and base-game work remains gated on the fixture suite passing
and on an explicit human approval step.

For the operational, end-to-end base-game runbook, see
`docs/PROMPT-fnv-full-conversion.md`.
