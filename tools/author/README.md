# ce-author

AI-assisted, deterministic recipe authoring for CE-Lite.

```powershell
py -3.13 tools/author/ce_author.py init build/session extracted/
py -3.13 tools/author/ce_author.py analyze build/session --no-ai
py -3.13 tools/author/ce_author.py review build/session --open
py -3.13 tools/author/ce_author.py approve build/session <asset-id> --actor me
py -3.13 tools/author/ce_author.py export-recipes build/session `
    --out build/recipe-pack --name ce-lite-fnv --version 1
```

`ce-author` creates evidence, candidates and reviewable recipes. `ce-convert`
applies approved packs. Applying a recipe never needs an AI.

Canonical contract: `docs/AUTHOR.md`.
Tests: `py -3.13 -B -m unittest discover -s tools/author/tests`.
Fixture gate: `py -3.13 tools/author/ce_author.py fixtures .tmp/author-fixtures --suite`.
