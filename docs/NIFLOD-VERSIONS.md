# niflod versions, recipes and migration

## Version fields

| Field | Where | Meaning |
| --- | --- | --- |
| `__version__` / `TOOL_VERSION` | `niflod/__init__.py` | optimizer/tool implementation version |
| `RECIPE_VERSION` | `niflod/__init__.py` | model recipe schema |
| `TEXTURE_RECIPE_VERSION` | `texture/__init__.py` | texture recipe schema |
| `recipe_version` | recipe JSON | schema used to write the recipe |
| `tool_version` | recipe JSON | tool that produced it |
| `profile_version` | recipe JSON | shared profile revision |

`converter.py --version` prints the tool version. `verify-recipe` and
`apply-recipe` emit a warning when a recipe was written by another
`recipe_version`/`tool_version`; they do not silently accept it.

## Hard gates

- A recipe contains `source_sha256` and optionally `normalized_mesh_hash`.
  A mismatch stops with:
  `Source asset does not match recipe.` and requires re-analysis or manual
  review.
- Texture recipes enforce `source_sha256` the same way.
- Output hashes (`result.output_sha256`) are recorded after export. A different
  output is reported as `output_match: false`, and the orchestrator reuses a
  recipe only when both source and output hashes match.

## Migration procedure

1. Run `verify-recipe` on a representative sample.
2. Read `warnings`; if the tool/recipe version changed, re-export to a scratch
   directory and compare metrics.
3. Review `validation_result` and `manual_review` from `asset-tool pipeline`.
4. Only then replace recipes. Keep the old JSON under version control.

## Recipe schema notes

- Recipe version 1 supports `simplify`, `optimize_vertex_cache`, `atlas_uv`,
  `merge_materials`, `simplify_collision`, `protect_region`, `texture_lod`,
  `remove_hidden_geometry` (logged as skipped by the v1 executor) and
  `character_lod`.
- Unknown operations are logged with `status: "skipped"`; they are never
  ignored silently.
- All paths in examples are inner game paths or placeholders; generated
  artifacts live under `variants/`/`outputs/` and are not committed.

## Package

```powershell
py -3.13 -m pip install -r tools/niflod/requirements.txt
py -3.13 tools/niflod/converter.py --version
```

`requirements.txt` pins the minimum numpy/Pillow versions; scikit-image is
optional (SSIM falls back to PSNR/pixel error). OCR is optional and never
required for deterministic export.
