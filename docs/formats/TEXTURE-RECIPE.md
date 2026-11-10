# Texture recipe details

Status: canonical texture-specific contract. The shared envelope is defined in
`docs/formats/RECIPE.md`.

Implementation: `tools/niflod/texture/recipes.py`.

## 1. Additional fields

A texture recipe adds:

| Field | Type | Meaning |
|---|---|---|
| `semantic` | string | `diffuse`, `normal`, `specular`, `gloss`, `glow`, `mask`, `foliage`, `ui`, `sign_text` |
| `source_resolution` | `[width, height]` | decoded source size |
| `source_format` | string | `DXT1`, `DXT5`, `ATI2`, `PNG`, `TGA`, ... |
| `text_regions` | array | protected text rectangles |
| `output_extension` | string | optional output extension override |

Optional aliases:

- `normalized_texture_hash` — same value as `normalized_asset_hash`.
- `result.output_sha256` — exact output file hash.

## 2. Operation vocabulary

| Operation | Parameters | Applied |
|---|---|---|
| `resize` | `width`, `height` or `ratio`; `align`; `filter`; `semantic` | yes |
| `generate_mipmaps` | `min_size`; `semantic` | yes |
| `compress` | `format` / `codec` (`bc1`, `bc3`, `bc5`, `rgba`, `auto`) | yes, at export |
| `set_semantic` | `semantic` | recorded by the session, not a binary edit |
| `alpha` | — | recorded but not applied in v1 |
| `channel_pack` | — | recorded but not applied in v1 |
| `atlas` | — | recorded but not applied in v1; atlas is a separate tool command |

Unknown operations are recorded with a warning and are not applied.

## 3. Text regions

```json
{
  "bbox": [x0, y0, x1, y1],
  "text": "GUNS",
  "minimum_resolution": [512, 256]
}
```

- `bbox` is in source pixels, top-left origin.
- The region must remain at or above `minimum_resolution`.
- `sign_text` requires an OCR result or a human-verified region before
  `review.status` may become `approved`.
- A region without verification is `needs_review`.

## 4. Format rules

- Default output format is the source format unless a recipe/profile
  explicitly permits a change.
- BC1/BC2/BC3/BC5 and uncompressed RGBA are supported.
- Normal maps must remain normal-aware; do not use colour-space resampling.
- Alpha coverage must not collapse. Premultiplied-alpha handling is part of
  the resize operation.
- Mip chains must be complete unless the recipe explicitly disables them.

## 5. Acceptance report

Texture acceptance uses `tools/niflod/texture/metrics.py`. The report has the
shared `status` / `failed` / `errors` / `checks` shape plus:

```json
{
  "pixel_error": 0.0,
  "psnr": 99.0,
  "ssim": 1.0,
  "alpha_error": 0.0,
  "normal_angular_error": null,
  "estimated_vram_saving": 0.0,
  "text": {"status": "verified", "regions": []}
}
```

`status == "failed"` implies at least one entry in `errors`. The texture
report and viewer must not report "failed" with only "No warnings."

## 6. Apply / verify

```powershell
py -3.13 tools/niflod/texture_tool.py apply-recipe `
    texture.dds out/tex/texture_recipe.json --out out/tex_applied
py -3.13 tools/niflod/texture_tool.py verify-recipe `
    texture.dds out/tex/texture_recipe.json
```

- Source SHA-256 mismatch is a hard error.
- Output hash mismatch is a warning requiring revalidation.
- The source texture is never modified.
- Batch `apply-folder` indexes recipes by source hash, never by name alone.
  A name match with a different hash goes to manual review.

## 7. Status policy

| Situation | Status |
|---|---|
| All hard limits pass, no text-risk | `passed` / `approved` if a human accepts |
| Hard limits pass, text or shared-texture risk | `needs_review` |
| Hard limit fails | `failed` |
| Source hash mismatch | hard error, no output |
| Recipe schema invalid | hard error, no output |
