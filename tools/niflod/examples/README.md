# niflod examples

These files are templates, not generated artifacts. They use inner asset paths
(relative to `Data/`) or placeholders, never absolute machine paths.

- `static_prop.recipe.template.json` — a minimal recipe for one static mesh.
- `character_policy.template.json` — runtime character budget example.
- `ingame_log.example.csv` — frame-log columns accepted by `ingame-report`.

Replace `ASSET_ID`, `SOURCE_SHA256`, and `OUTPUT_SHA256` with values from
`converter.py analyze` and the deterministic export. The source hash is a hard
gate: a recipe never applies to a different file.
