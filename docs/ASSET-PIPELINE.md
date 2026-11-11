# Asset pipeline contract

Status: canonical for the deterministic asset pipeline.

This document defines the boundary between the deterministic tools and the
external AI agent, the required pipeline operations, and the guarantees every
operation must provide.

Implementation:

- `tools/assets/` — game-data conversion and binary format writers.
- `tools/niflod/` — NIF/texture optimization, metrics, validation, recipes.
- `tools/niflod/recipe_schema.py` — shared portable recipe contract.
- `tools/converter/` — VFS resolver, recipe-pack selection, transactional build.
- `tools/author/` — deterministic evidence, candidate gates, provider-neutral AI
  adapter, resumable sessions, review/approval and portable pack export.
- `docs/formats/` — binary and recipe format contracts.
- `docs/CONVERTER.md` — converter CLI, overlay and fallback-profile contract.
- `docs/AUTHOR.md` — authoring loop, request/response contracts and provider
  boundary.

---

## 1. Two layers

### 1.1 Deterministic core

The core must provide these operations and must be usable without an AI:

```text
scan
profile
generate-candidates
simplify
apply-recipe
verify-recipe
export-lods
validate
report
```

Each operation:

- consumes explicit inputs and writes to an explicit output directory;
- never edits the source;
- is deterministic for the same inputs and tool version;
- records source and output hashes;
- returns machine-readable JSON with `status`, `errors` and `warnings`;
- leaves a rollback path (`--dry-run`, `--backup`, session history or a
  separate output tree).

### 1.2 AI layer

The AI layer may only:

- classify assets;
- select a profile;
- choose parameters;
- protect regions;
- choose among candidates;
- write recipes;
- request validation.

The AI may not:

- edit binary NIF/DDS files;
- bypass source hash checks;
- promote a candidate to `approved` without the documented checks;
- write absolute paths into recipes;
- silently change materials, texture paths or collision.

The AI is optional. Applying a finished recipe must not call an AI.

---

## 2. Pipeline stages

```text
scan ─► profile ─► generate-candidates ─► (agent/human chooses)
     ─► write recipe ─► apply-recipe ─► validate ─► export-lods ─► report
```

### 2.1 Scan

- Reads loose files and optionally BSA archives.
- Computes SHA-256 unless `--no-hash`.
- Builds the asset graph: models, textures, animations, materials, collision,
  LOD links and `used_by`.
- Caches by `mtime + size` plus the hash when hashing is enabled.
- Output order is deterministic even with `--jobs`.

### 2.2 Profile

- Reports triangles, vertices, draw calls, texture VRAM, animation, collision
  and estimated streaming size.
- Produces hotspots and a manual-review queue.
- Never modifies assets.

### 2.3 Generate candidates

- Produces a parameter grid and metrics/view images.
- Does not choose a winner.
- Each candidate has an explicit status (`candidate`, `needs_review`,
  `failed`) and a stable directory.
- The agent may choose; the deterministic core may also choose under an
  explicit policy, but the choice must be recorded in the recipe/report.

### 2.4 Simplify

- Attribute-aware QEM with UV charts, normal charts, hard edges, vertex
  colours, tangents and material boundaries.
- Protects `thin_parts`, `outer_silhouette`, `hard_edges`, `uv_seams`, bbox.
- Never changes materials or texture references.
- Skinned assets are read-only in v1 unless a future skin-aware operation is
  explicitly enabled.

### 2.5 Apply recipe

- Validates the shared recipe schema.
- Checks `source_sha256`; mismatch is a hard error.
- Checks `normalized_asset_hash` when present; mismatch is a hard error.
- Applies operations in order.
- Writes output to a separate directory.
- Validates the exported file and reports `status`, `failed`, `errors`,
  `warnings`.
- Compares the output hash with the recipe when the recipe carries one; a
  mismatch requires revalidation.

### 2.6 Verify recipe

- Re-applies the recipe from the source.
- Must produce the same output hash as apply when source, recipe and tool
  version match.
- Reports source match, output match and export validation.
- Does not write the source.

### 2.7 Export LODs

- LOD0 is a byte copy of the source.
- Higher LODs apply the recipe at the profile's LOD ratios.
- Every LOD is validated independently.
- The runtime LOD policy is exported as JSON and an optional C header, not
  hard-coded into the converter.

### 2.8 Validate

- NIF health and re-import.
- Mesh count, triangle count, material count, texture references.
- UV seams, holes, degenerate triangles, bbox.
- Collision shape presence and degeneracy when collision LOD was requested.
- Skinning presence/weights/partitions when the source is skinned.
- Texture acceptance limits and text regions.
- A failed validation must list failed checks. Failure without an error list
  is a report bug.

### 2.9 Report

- One `report.json` plus `index.html`.
- Sections: asset graph, hotspots, savings, candidates, manual review,
  artifacts, stale recipes.
- Links are relative so the report folder is portable.
- No user-specific absolute paths in the report.

---

## 3. Required guarantees

### 3.1 Source integrity

- Original NIF/DDS/ESM/BSA files are never modified.
- A recipe applies only to the exact source hash.
- A normalized-hash mismatch is also a hard error.
- Batch tools index by source hash, never by filename alone.

### 3.2 Determinism

- Same inputs + same tool version + same recipe = same output bytes.
- Candidate order is stable.
- Report order is stable.
- No timestamps or random IDs in content hashes.

### 3.3 Paths

- Recipes use relative source names.
- Absolute paths, drive letters, UNC paths and `..` are rejected.
- Reports may include absolute paths only as diagnostic input metadata, never
  as recipe identity.

### 3.4 Rollback

- `--dry-run` must not create the output tree.
- `--backup` must preserve the previous output tree.
- Session APIs keep a history and support `rollback`.
- A failed export must not leave a partially written destination.

### 3.5 Status reporting

Allowed operation/candidate/review statuses:

```text
candidate, approved, needs_review, failed, pending
```

Report invariants:

1. `status == "failed"` implies `errors` is non-empty.
2. `warnings` are non-fatal and do not replace errors.
3. "No warnings" is only a complete statement for a passed report.
4. A report with stale recipes must list them separately from applied assets.
5. A hash mismatch is not "no recipe"; it is a manual-review entry.

---

## 4. Current command surface

```powershell
# authoring: sessions, evidence, candidates, review, approved pack
py -3.13 tools/author/ce_author.py init build/session extracted/
py -3.13 tools/author/ce_author.py analyze build/session --no-ai
py -3.13 tools/author/ce_author.py review build/session --open
py -3.13 tools/author/ce_author.py export-recipes build/session `
    --out build/recipe-pack --name ce-lite-fnv --version 1

# scan/profile/candidates
py -3.13 tools/niflod/asset_tool_entry.py scan extracted/ --out build/asset_graph.json
py -3.13 tools/niflod/asset_tool_entry.py profile --graph build/asset_graph.json --out build/profile.json
py -3.13 tools/niflod/asset_tool_entry.py generate-candidates extracted/ --out build/candidates --limit 5

# recipes
py -3.13 tools/niflod/asset_tool_entry.py optimize extracted/ --recipes build/recipes --out build/optimized --dry-run
py -3.13 tools/niflod/asset_tool_entry.py optimize extracted/ --recipes build/recipes --out build/optimized --backup
py -3.13 tools/niflod/asset_tool_entry.py validate build/optimized --out build/validation --recipes build/recipes

# one asset
py -3.13 tools/niflod/converter.py apply-recipe model.nif recipe.json --out out/applied
py -3.13 tools/niflod/converter.py verify-recipe model.nif recipe.json
py -3.13 tools/niflod/converter.py export-lods model.nif recipe.json --out out/lods

# report
py -3.13 tools/niflod/asset_tool_entry.py report build --out build/report
```

The exact CLI help is authoritative; this list is the supported pipeline
surface, not a replacement for `--help`.

---

## 5. Adding an operation

Before adding a deterministic operation:

1. Define its input and output.
2. Define its status values.
3. Define its failure modes and whether they are hard errors or warnings.
4. Add it to the recipe schema/docs.
5. Add a round-trip or determinism test.
6. Add a validation check if it can change geometry, materials or textures.
7. Keep the source untouched.
8. Record a rollback path.

Do not add an operation that only the AI can use. Every operation must be
reproducible by a user from a recipe.
