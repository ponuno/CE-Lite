# CE-Lite converter

Status: **implemented MVP**, converter version `0.1.0`.

The converter is the orchestration layer around `tools/assets` and
`tools/niflod`. It resolves the virtual file system of a game install and its
mods, selects portable recipes by content hash, applies safe fallbacks, validates
every replacement and writes a transactional overlay.

It is usable without a network connection and without an AI after the recipe
pack has been downloaded.

Implementation: `tools/converter/`. Recipe packs can be created by
`tools/author/` (`docs/AUTHOR.md`); the converter only applies approved packs
and never calls an AI.

---

## 1. Scope

Implemented now:

- direct `Data` folders and ordered mod folders (Stage A);
- Mod Organizer 2 profile and `modlist.txt` reading (Stage B);
- optional winning `Data/*.bsa` entries with alphabetical archive priority
  (Stage C, plugin load order not modelled);
- asset graph keyed by virtual path and SHA-256;
- portable recipe packs with manifest, index hash and `models/`/`textures/`
  layout, plus legacy recipe directories;
- approved-recipe selection by exact `source_sha256`;
- safe/balanced/aggressive deterministic fallback profiles;
- transactional build tree and overlay;
- content-addressed output cache;
- validation, deterministic re-application (`verify`), portable reports;
- per-asset F3M/T3X runtime staging (`package`).

Not implemented yet:

- Vortex and other mod-manager adapters;
- plugin-aware BSA/archive load order;
- LOD/W5M area or world packaging;
- skinned, character and particle optimization;
- automatic text/sign OCR validation;
- recipe signing.

The tool never edits the game or mod installation. It never writes an overlay
entry that failed validation.

---

## 2. Commands

Run from the repository root:

```powershell
py -3.13 tools/converter/ce_convert.py --help

# resolve and inspect
py -3.13 tools/converter/ce_convert.py resolve "D:/FNV/Data" `
    --mod "D:/mods/Mod A" --mod "D:/mods/Mod B" --out build/resolved.json
py -3.13 tools/converter/ce_convert.py scan "D:/FNV/Data" `
    --out build/resolved_graph.json --vfs-out build/resolved.json

# plan and build
py -3.13 tools/converter/ce_convert.py plan "D:/FNV/Data" `
    --recipes recipes/ --profile safe --out build/plan.json
py -3.13 tools/converter/ce_convert.py build "D:/FNV/Data" `
    --recipes recipes/ --profile safe --out build
py -3.13 tools/converter/ce_convert.py build "D:/FNV/Data" `
    --recipes recipes/ --profile safe --out build --dry-run

# validate, re-apply, report, rollback
py -3.13 tools/converter/ce_convert.py validate build/build-<id>
py -3.13 tools/converter/ce_convert.py verify build/build-<id>
py -3.13 tools/converter/ce_convert.py report build/build-<id> --open
py -3.13 tools/converter/ce_convert.py rollback build/build-<id>

# runtime staging
py -3.13 tools/converter/ce_convert.py package build/build-<id> `
    --target n3ds-fnv

# recipe packs
py -3.13 tools/converter/ce_convert.py pack validate recipes/
py -3.13 tools/converter/ce_convert.py pack index recipes/ `
    --name community-fnv --version 1 --game fnv --platform n3ds-fnv
```

`--mo2 <instance-or-profile>` replaces `--mod` for a Mod Organizer 2 profile.
`--data` can supply the game Data folder when MO2's `ModOrganizer.ini` does not
contain `gamePath`.

Exit code is `0` for `passed`/`ok`/`needs_review` builds and `1` for hard
failures. `needs_review` is intentionally not an error: the overlay contains
only validated replacements and the review queue is in the report.

---

## 3. Build tree

```text
build/
  .ce-convert-cache/                  content-addressed cache (optional)
  build-<12 hex>/
    build_manifest.json
    resolved_vfs.json
    resolved_graph.json
    profile.json
    plan.json
    recipe_pack.json
    recipes_used.json
    recipes_used/
      model/<source_sha256>.json
      texture/<source_sha256>.json
    candidates/
    optimized/
    validation/
      build_validation.json
      validation_report.json         (validate command)
      verification_report.json       (verify command)
    overlay/
      manifest.json
      meshes/... textures/...
      runtime/manifest.json
      reports/conversion_report.json
    runtime/
      manifest.json
      meshes/.../*.f3m
      textures/.../*.t3x
    report/
      conversion_report.json
      index.html
```

The build id is deterministic:

```text
sha256(vfs signature, plan hash, profile, target, converter version, pack index)
```

The build is written to a temporary sibling directory and renamed into place
only after the overlay manifest, validation and report exist. A failed build is
removed. `--force` moves the previous directory to `<build>.previous` before
committing the new one. `rollback` moves the whole build aside; it never deletes
source assets.

`--dry-run` writes nothing and prints the plan summary.

---

## 4. Virtual file system

Resolution rules:

1. `Data` is the lowest-priority layer.
2. User mod folders are layered in the order given; a later folder wins.
3. Paths are compared case-insensitively, but the winning spelling is preserved.
4. Loose files always beat archive entries.
5. `--include-bsa` fills paths that no loose file provides. Archive entries use
   alphabetical archive name priority until plugin load order is implemented.
6. Every winner records virtual path, source type, source mod/layer, local
   source path, archive, priority, size and SHA-256.

Invalid virtual paths (absolute, drive-letter, UNC, `..`, Windows-invalid
characters) are rejected before they can reach an output tree.

MO2 priority follows `modlist.txt`: the top entry has the highest priority.
Disabled (`-`) and separator entries are skipped. `plugins.txt` is not used for
loose-file selection yet.

---

## 5. Recipe packs

Layout:

```text
recipe-pack/
  manifest.json
  models/<source_sha256>.json
  textures/<source_sha256>.json
  profiles/
  migrations/
  README.md
```

Required manifest fields:

```json
{
  "name": "community-fnv",
  "version": "1",
  "pack_version": 1,
  "target_game": "fnv",
  "target_platform": "n3ds-fnv",
  "min_converter_version": "0.1.0",
  "supported_source_formats": ["nif", "dds", "png", "tga"],
  "recipe_count": 0,
  "index_hash": "e3b0c442...",
  "created": "1970-01-01T00:00:00Z",
  "author": "",
  "license": ""
}
```

`index_hash` is SHA-256 over the sorted lines:

```text
<relative posix recipe path>\0<sha256 of recipe file bytes>
```

Only `manifest.json`, `profiles/` and non-JSON files are excluded. The converter
refuses to build if the index hash or recipe count does not match. `pack index`
recomputes the manifest deterministically.

Selection rules:

1. exact `source_sha256`;
2. recipe kind must match the asset kind;
3. `review.status` must be `approved`;
4. `result.output_sha256` must be present;
5. recipe and manifest target game/platform must be compatible;
6. conflicting approved recipes for one source hash require review;
7. filename matches are never auto-applied. They become a hash-mismatch entry.

`pending` and `needs_review` recipes are reported but do not replace an asset.
Invalid recipe contracts are reported separately and are never applied.

---

## 6. Fallback profiles

The fallback is explicit. It is not an opaque "best effort" mode.

| Rule | safe | balanced | aggressive |
|---|---|---|---|
| static mesh QEM | yes | yes | yes |
| skinned mesh | preserve | preserve | preserve |
| alpha test | preserve | allow + review | allow + review |
| alpha blend | preserve | preserve | allow + review |
| text/sign textures | preserve | preserve | preserve |
| unknown collision | preserve | preserve | preserve |
| texture resize | 0.75 diffuse, 1.0 normal | 0.5 diffuse, 0.75 normal | 0.25 diffuse, 0.5 normal |
| review required | no | yes | yes |

Safety gates always preserve an asset when:

- the NIF/texture cannot be imported;
- unsupported shader properties or collision structures are present;
- the mesh is too small to gain anything;
- the texture is already below the useful size;
- a text/sign semantic lacks text-region validation;
- the recipe output hash differs from the re-applied output.

Fallback results are written as `pending` recipes under
`recipes_used/` and the build cache. They are not automatically shared as
approved knowledge.

---

## 7. Validation and verification

`validate` re-hashes the overlay and checks:

- every manifest entry exists and matches size/SHA-256;
- no absolute path or traversal escapes the overlay;
- NIF health and texture decode;
- source assets still match the recorded hashes;
- BSA entries can still be read by archive and inner path.

`verify` performs `validate` and then re-applies every used recipe from the
source, comparing the output SHA-256. Same source + recipe + tool version must
produce the same bytes.

A failed validation keeps the original asset: the overlay simply does not
contain a replacement for that path, and the report lists the failure and the
manual-review reason.

---

## 8. Reporting

`report/conversion_report.json` and `index.html` are portable. They contain
virtual paths, hashes, recipe ids, savings, preserved assets, failed assets,
manual-review items, stale recipes, invalid recipes and hash mismatches. Local
absolute paths are stripped.

The overlay also contains `reports/conversion_report.json` so a shared overlay
carries its own audit trail.

---

## 9. Runtime staging

`package` builds per-asset `F3M` and `T3X` files and a runtime manifest with:

- virtual source path;
- optimized output path;
- source/output hashes;
- texture rewrites;
- recipe id;
- validation status;
- memory-adjacent metadata.

This is deliberate staging, not full world packaging. `W5M` area/world output
and CE-Lite loader integration remain a later phase. If `tex3ds` is missing, the
manifest is `partial` and lists the skipped textures.

---

## 10. Tests

```powershell
py -3.13 -B -m unittest discover -s tools/converter/tests -v
```

The suite covers:

- mod priority, case-insensitive identity, shadow provenance and MO2;
- path traversal / absolute-path rejection;
- recipe manifest, index tamper, approved-only selection and legacy packs;
- approved recipe application, hash mismatch, needs-review and skinned safety;
- dry-run, transactional builds, source integrity, deterministic output hashes,
  cache reuse, failed-validation preservation;
- BSA entry resolution/materialization;
- validate/verify and runtime-manifest staging.
