# Portable recipe contract

Status: canonical contract for model and texture recipes, version 1.

A recipe is the deterministic, portable record of an asset operation. It is
written by the tooling or by an external agent and applied by a user who does
not have the agent. Applying a recipe must never require guessing, searching
for a similar asset, or editing a binary by hand.

The implementation lives in `tools/niflod/recipe_schema.py`; model recipes are
built in `tools/niflod/recipes.py`, texture recipes in
`tools/niflod/texture/recipes.py`.

---

## 1. Unified envelope

Both recipe kinds share the same top-level envelope.

| Field | Type | Required | Meaning |
|---|---|---|---|
| `kind` | string | yes for new recipes | `model` or `texture`; inferred for legacy recipes |
| `recipe_version` | integer | yes | current `1` |
| `asset_id` | string | yes | stable id, usually `<stem>_<source hash prefix>` |
| `source` | string | yes | relative source name only; never absolute |
| `source_sha256` | string | yes | 64 lowercase hex characters |
| `normalized_asset_hash` | string | yes | hash of decoded/normalized source |
| `tool_version` | string | yes | tool that created the recipe |
| `operations` | array | yes | ordered deterministic operations |
| `validation` | object | yes | validation limits |
| `result` | object | yes | output hashes and measured result |
| `review` | object | yes | review state |
| `created` | ISO-8601 string | recommended | creation timestamp |

Kind-specific aliases are kept for compatibility:

- model: `normalized_mesh_hash` (same value as `normalized_asset_hash`);
- texture: `normalized_texture_hash` (same value as
  `normalized_asset_hash`).

New code writes both the unified field and the kind-specific alias. Readers
accept the unified field or the alias.

## 2. Review status

`review` is an object:

```json
{"status": "pending", "author": "", "notes": ""}
```

Allowed `review.status` values:

| Value | Meaning |
|---|---|
| `pending` | not reviewed yet |
| `approved` | hard checks passed and a human/orchestrator accepted it |
| `needs_review` | usable candidate but requires manual/game validation |
| `failed` | rejected; do not apply as an approved result |

The legacy value `auto` is accepted on read and normalized to `approved`.
Writers must not emit `auto`.

Candidate lists use a related enum:

| Value | Meaning |
|---|---|
| `candidate` | generated, not chosen |
| `approved` | chosen and accepted |
| `needs_review` | chosen for manual review |
| `failed` | failed a hard check |

An agent may choose among candidates, but the choice must be recorded as a
status plus a recipe. A candidate is never silently promoted to `approved`.

## 3. Operations

`operations` is an ordered array. Each entry is an object with a non-empty
`type` and optional `settings`:

```json
{
  "type": "simplify",
  "settings": {"target_ratio": 0.5, "silhouette_weight": 10}
}
```

Rules:

- Unknown operation types are recorded with a `skipped` status, never applied
  silently.
- `protect_region` applies to the following simplify operation until consumed.
- Operation order is part of the recipe identity.
- A recipe with an empty operations array is invalid for new work.
- The tool must reject a recipe that would mutate a skinned asset
  destructively when the operation set is not supported.

## 4. Validation limits

`validation` is an object of numeric limits. It is not a validation result;
it defines the thresholds the result must satisfy.

Model defaults (from the selected profile):

```json
{
  "max_silhouette_error": 0.03,
  "max_normal_error": 0.08,
  "max_uv_error": 0.001,
  "max_material_changes": 0,
  "max_bbox_error": 0.005,
  "max_hole_edges": 0,
  "min_triangle_reduction": 0.0,
  "require_game_test": true
}
```

Texture defaults:

```json
{
  "max_pixel_error": 0.04,
  "max_alpha_error": 0.01,
  "max_normal_error": 0.08,
  "min_ssim": 0.85,
  "min_ocr_confidence": 0.85,
  "max_vram_increase": 0
}
```

## 5. Result object

`result` records what the recipe produced:

| Field | Meaning |
|---|---|
| `output_sha256` | SHA-256 of the exact output file; may be empty only while a recipe is being authored |
| model: `triangles_before`, `triangles_after`, `triangle_reduction` | geometry accounting |
| model: `vertices_after` | final vertex count |
| model: silhouette/normal/UV/material/bbox errors | measured quality |
| texture: `source_bytes`, `output_bytes`, `status` | size and acceptance |
| texture: pixel/SSIM/PSNR/alpha/normal/VRAM | measured quality |

`verify-recipe` recomputes the output and compares hashes. A mismatch is a
warning that requires revalidation, not a silent pass.

## 6. Validation report contract

Validation reports are separate from recipes. Both model and texture reports
use:

```json
{
  "status": "passed",
  "failed": [],
  "errors": [],
  "warnings": [],
  "checks": [
    {"name": "uv_seams", "ok": true, "value": 0.0, "limit": 0.001}
  ]
}
```

Hard invariants:

1. `status == "failed"` implies `errors` is non-empty.
2. `errors` explain failed checks; `warnings` are non-fatal.
3. A viewer must not present "failed" together with only "No warnings." as the
   complete diagnostic. It must show errors or the failed check names.
4. `status == "passed"` may have warnings, but no errors.
5. `failed` lists the check names that produced errors.

## 7. Determinism and rollback

- The same source bytes, recipe and tool version must produce the same output
  SHA-256.
- `apply-recipe` checks `source_sha256` before reading geometry. A mismatch is
  a hard `RecipeMismatch` error with the message:
  `Source asset does not match recipe.`
- `apply-recipe` also checks the normalized hash when present.
- The source file is never modified. Output goes to a separate directory.
- Session tools keep a rollback history (`history/`, `current.npz`) so an
  agent can discard a bad candidate.
- Batch tools support `--dry-run` and `--backup`.
- Re-applying a recipe after a failed export must not leave a half-written
  file. `export_model` writes to a temporary path and replaces the destination
  only on success.

## 8. Portable path rules

- `source` is a relative name. Absolute Windows paths, UNC paths and paths with
  `..` are rejected.
- Recipes must not contain user-specific root directories, drive letters or
  machine names.
- References inside operations (atlas textures, output names) are relative to
  the recipe's working directory.

## 9. Compatibility

- `recipe_version` is the envelope version. Current: `1`.
- `tool_version` records the implementation version. A version mismatch is a
  warning requiring revalidation.
- Readers infer `kind` for legacy recipes:
  - a recipe with `semantic` or `source_resolution` is a texture recipe;
  - otherwise it is a model recipe.
- Legacy recipes missing `tool_version`, `normalized_asset_hash` or
  `result.output_sha256` still load, but produce warnings. New recipes must
  include them.
- Adding a required field requires a `recipe_version` bump and a migration
  note.

## 10. Authoring state and provenance

Recipes created by `ce-author` add two optional top-level fields:

| Field | Meaning |
|---|---|
| `state` | authoring state: `generated`, `validated`, `needs_review`, `approved` or `failed` |
| `authoring` | provenance block |
| `candidate_id` | selected deterministic candidate |
| `protected_regions` | semantic region constraints |
| `deterministic_reapply` | result of re-applying the recipe from source |

`state` is stricter than `review.status`: `validated` means deterministic checks
passed but human approval is still required. `review.status` remains the
converter-facing approval flag (`approved` only after explicit approval).

The `authoring` block records source and normalized hashes, target, profile,
category, candidate id, evidence hash, protected regions, the advisory AI
decision and the AI provider/model/prompt/request/response hashes. It must not
contain absolute paths.

Readers that do not know these fields ignore them; the converter still selects
recipes by `source_sha256`, kind and `review.status == "approved"`.
