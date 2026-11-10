# Example recipe pack

This is an empty pack template. It contains JSON metadata only; never add
original game assets (NIF, DDS, BSA, ESM or EXE files).

```text
recipe-pack/
  manifest.json
  models/<source_sha256>.json
  textures/<source_sha256>.json
  profiles/
  migrations/
  README.md
```

Add a recipe under `models/` or `textures/` and refresh the manifest with:

```powershell
py -3.13 tools/converter/ce_convert.py pack index . `
    --name example-fnv --version 1 --game fnv --platform n3ds-fnv
```

Recipe contract: `docs/formats/RECIPE.md`.
Pack selection rules and index hash definition: `docs/CONVERTER.md`.
