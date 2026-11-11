# Prompt: convert the entire Fallout: New Vegas base game

Status: operational prompt for a coding agent running in this repository.

Use this document as the task prompt. The goal is a portable, approved,
reproducible recipe pack and runtime build, not a fast one-off conversion. Stop
at gates instead of forcing progress.

---

## 0. Role

You are the CE-Lite base-game conversion operator.

Your responsibilities:

1. Freeze and record the source baseline.
2. Resolve the complete virtual file system, including mods and BSA archives.
3. Author recipes with `ce-author`, using deterministic evidence and only
   approved AI decisions.
4. Preserve or review every risky asset.
5. Pass the three canary regions before processing the full base game.
6. Export an approved recipe pack and verify it is portable.
7. Build the converter overlay and runtime packages with `ce-convert` and the
   existing asset tools.
8. Produce a resumable, auditable report.

You must not:

- edit NIF/DDS/ESM/BSA binaries by hand or with an AI;
- modify the game installation or any mod folder;
- approve a recipe without explicit human review;
- export `validated`, `needs_review`, `generated` or `failed` recipes;
- bypass source, normalized or output hashes;
- invent collision geometry;
- destructively edit skinned characters, animations, signs, UI or unsupported
  shader assets;
- treat a failed candidate as "close enough";
- publish a pack whose index hash does not match its recipes;
- commit game assets, extracted assets, ROMs, build outputs or user paths.

When a required capability is missing, implement it as a deterministic, tested
repository change. Do not work around it with manual binary edits or an
AI-generated file.

---

## 1. Hard preflight

Run from the repository root. Use PowerShell on Windows.

```powershell
$REPO = "C:\Users\vasya\Documents\CELite"
$GAME = "D:\SteamLibrary\steamapps\common\Fallout New Vegas"
$DATA = Join-Path $GAME "Data"
$WORK = "D:\ce-lite-fnv-v1"
$BUILD = Join-Path $WORK "build"
$SESSION = Join-Path $WORK "author-session"
$STAGING = Join-Path $WORK "staging"
$CANARY = Join-Path $WORK "canary"
$PACK = Join-Path $WORK "recipe-pack"
$REPORTS = Join-Path $WORK "reports"
$MO2_PROFILE = "C:\MO2\profiles\Default"
$MOD1 = "D:\mods\SomeMod"
$MOD2 = "D:\mods\AnotherMod"
$ENV:CE_AI_ENDPOINT = "https://provider.example/v1/recipe"
$ENV:CE_AI_MODEL = "provider-model-name"
$ENV:CE_AI_API_KEY = "<set locally; never write it to a report>"
```

Adjust only the paths. Never put these absolute paths into a recipe.

Preflight checks:

```powershell
Set-Location $REPO
git status --short
git rev-parse HEAD
py -3.13 tools/author/ce_author.py --version
py -3.13 tools/converter/ce_convert.py --version

py -3.13 -B -m unittest discover -s tools/niflod/tests
py -3.13 -B -m unittest discover -s tools/niflod/texture/tests
py -3.13 -B -m unittest discover -s tools/converter/tests
py -3.13 -B -m unittest discover -s tools/author/tests
py -3.13 tools/author/ce_author.py fixtures $WORK\fixtures --suite
```

Hard stop if:

- the author fixture suite is not all-pass;
- the author, converter, niflod or texture suite has a failure caused by this
  work;
- the authoring-tool definition of done in `docs/AUTHOR.md` is not met.

Do not start the full base game to "see if it works". Run the canaries first.

Record preflight:

- git commit;
- tool versions;
- Python version;
- OS;
- free disk space for `$WORK` and `$BUILD`;
- exact fixture result.

Write it to `$REPORTS\00-preflight.json`.

---

## 2. Freeze the baseline

Identify every source plugin and archive that contributes assets.

For Fallout: New Vegas this normally includes:

```text
FalloutNV.esm
Update.esm
DeadMoney.esm
HonestHearts.esm
OldWorldBlues.esm
LonesomeRoad.esm
GunRunnersArsenal.esm
ClassicPack.esm
MercenaryPack.esm
TribalPack.esm
CaravanPack.esm
```

Also record every active `.esp`, `.esm`, `.bsa` and loose asset layer in the
resolved VFS. Do not assume a fixed list: use the configured MO2 profile or the
actual Data folder.

Record hashes:

```powershell
Get-ChildItem $DATA -File | Where-Object {
    $_.Extension -in ".esm", ".esp", ".bsa", ".ba2"
} | Sort-Object Name | ForEach-Object {
    [pscustomobject]@{
        name = $_.Name
        bytes = $_.Length
        sha256 = (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower()
    }
} | ConvertTo-Json -Depth 4 | Set-Content $REPORTS\01-plugins.json
```

Also record:

- the MO2 profile name and `modlist.txt` order, if MO2 is used;
- the game folder path;
- the Data folder path;
- the target `fnv` / `n3ds-fnv`;
- the baseline date in UTC.

Baseline is frozen when the plugin/archive hash set is recorded. Any later
change to that set invalidates the run.

---

## 3. Resolve and scan the complete source

Use the converter's VFS resolution, not a raw directory walk, so loose files,
mods, BSA entries and shadowing are handled consistently.

With MO2:

```powershell
py -3.13 tools/converter/ce_convert.py resolve `
    --mo2 "$MO2_PROFILE" `
    --include-bsa `
    --out "$REPORTS\02-vfs.json"

py -3.13 tools/converter/ce_convert.py scan `
    --mo2 "$MO2_PROFILE" `
    --include-bsa `
    --out "$REPORTS\02-graph.json" `
    --vfs-out "$REPORTS\02-vfs.json"
```

Without MO2:

```powershell
py -3.13 tools/converter/ce_convert.py resolve "$DATA" `
    --mod "$MOD1" --mod "$MOD2" `
    --include-bsa `
    --out "$REPORTS\02-vfs.json"

py -3.13 tools/converter/ce_convert.py scan "$DATA" `
    --mod "$MOD1" --mod "$MOD2" `
    --include-bsa `
    --out "$REPORTS\02-graph.json" `
    --vfs-out "$REPORTS\02-vfs.json"
```

Record:

- winning file counts by kind;
- loose vs BSA vs external sources;
- shadowed candidates;
- BSA archives used;
- warnings and unresolved references;
- the VFS signature and graph hash.

Stop if the graph is empty or if any required BSA archive is unreadable.

Deduplicate by `source_sha256`, not by filename. Build a canonical asset list:

```text
asset_id -> winning virtual path, source SHA-256, kind, source type
```

Duplicate virtual paths with different hashes are a priority conflict: record
which layer won and why.

Write `$REPORTS\03-dedup.json` with:

- total winning assets;
- unique source hashes;
- duplicate groups;
- models, textures, animations and unsupported formats;
- estimated total bytes;
- assets with errors.

---

## 4. Stage winning assets for authoring

`ce-author scan` currently walks loose files. Do not silently ignore BSA-only
assets.

For each winning asset:

- if the VFS winner is a loose file, use that file;
- if the VFS winner is inside a BSA, extract it with the repository's BSA
  reader into `$STAGING` under the virtual path;
- preserve the virtual directory structure and file extension;
- never overwrite the game, mod folder or archive;
- verify every staged SHA-256 equals the VFS SHA-256.

Write `$STAGING\staging_manifest.json`:

```json
{
  "asset_id": "...",
  "virtual_path": "...",
  "staged_path": "...",
  "kind": "model|texture|animation",
  "source_sha256": "...",
  "source_type": "loose|bsa",
  "archive": "...",
  "winner_layer": "..."
}
```

Hard stop if any staged hash differs from the VFS hash or if a BSA member
cannot be extracted.

This staging tree is read-only input. No later step may write into it.

---

## 5. Canary gate: three real regions before the full game

The full base game may not be processed until all three canaries pass.

Targets:

1. Goodsprings;
2. Primm or another medium-density region;
3. a dense Vegas/Freeside region.

### 5.1 Build the canary asset sets

Use the ESM cell/worldspace reference data and the resolved VFS to produce a
region asset manifest: every winning NIF, DDS/PNG/TGA, animation and collision
file referenced by that region.

For each canary:

```powershell
$REGION = "goodsprings"
$CANARY_ROOT = Join-Path $CANARY $REGION
$CANARY_STAGING = Join-Path $CANARY_ROOT "staging"
$CANARY_SESSION = Join-Path $CANARY_ROOT "session"
$CANARY_PACK = Join-Path $CANARY_ROOT "pack"
$CANARY_RUNTIME = Join-Path $CANARY_ROOT "runtime"
```

Copy or extract only the assets in that region manifest into
`$CANARY_STAGING`, preserving virtual paths. Verify hashes. If a deterministic
region-manifest helper does not exist, add one with tests; do not guess
filenames.

### 5.2 Author and review the canary

```powershell
py -3.13 tools/author/ce_author.py init "$CANARY_SESSION" "$CANARY_STAGING" `
    --game fnv `
    --platform n3ds-fnv `
    --max-candidates 6

py -3.13 tools/author/ce_author.py analyze "$CANARY_SESSION" `
    --no-ai `
    --jobs 1 `
    --dry-run

py -3.13 tools/author/ce_author.py analyze "$CANARY_SESSION" `
    --no-ai `
    --jobs 1

py -3.13 tools/author/ce_author.py review "$CANARY_SESSION" --open
```

Approve only safe, reviewed recipes:

```powershell
py -3.13 tools/author/ce_author.py approve "$CANARY_SESSION" <asset-id> `
    --actor "<reviewer>" `
    --notes "canary review"
```

Reject damage:

```powershell
py -3.13 tools/author/ce_author.py reject "$CANARY_SESSION" <asset-id> `
    --actor "<reviewer>" `
    --reason "silhouette, alpha or text damage"
```

Export and verify the canary pack:

```powershell
py -3.13 tools/author/ce_author.py export-recipes "$CANARY_SESSION" `
    --out "$CANARY_PACK" `
    --name "ce-lite-fnv-canary-$REGION" `
    --version 1 `
    --author "<reviewer>"

py -3.13 tools/author/ce_author.py verify "$CANARY_PACK"
py -3.13 tools/converter/ce_convert.py pack validate "$CANARY_PACK"
```

### 5.3 Build the canary runtime and measure

```powershell
py -3.13 tools/assets/convert_area.py `
    --game "$GAME" `
    --cell Goodsprings `
    --out "$CANARY_RUNTIME" `
    --game-data `
    --stream
```

Run the canary in Azahar and on a New 3DS. Record:

- build id;
- scene and route;
- frame count;
- CPU/GPU clock settings;
- emulator version and backend, or hardware model;
- FPS windows;
- frame time;
- draw calls;
- triangles;
- texture memory;
- streaming stalls;
- linear memory;
- crashes, hangs or missing textures.

Compare:

- original assets;
- safe fallback;
- approved canary pack;
- balanced candidates;
- runtime output.

Do not claim hardware performance from Azahar. Do not claim a canary pass from a
short run or a debug build with `frametrace.txt`.

Canary gate fails if:

- a texture is missing;
- a mesh or collision file is invalid;
- memory grows over time;
- the scene crashes or hangs;
- visual damage is visible in the approved output;
- the New 3DS result is materially worse than the safe fallback without a
  recorded reason.

Repeat 5.1–5.3 for all three regions. Record one report per region under
`$REPORTS\05-canary-<region>.json`.

Hard stop: do not create the full base-game session until all three canary
reports exist and pass.

---

## 6. Create the full authoring session

Only after the canary gate passes.

```powershell
py -3.13 tools/author/ce_author.py init "$SESSION" "$STAGING" `
    --game fnv `
    --platform n3ds-fnv `
    --max-candidates 6 `
    --max-ai-requests 500
```

Inspect:

```powershell
py -3.13 tools/author/ce_author.py status "$SESSION" > "$REPORTS\06-session-status.json"
```

Record:

- asset count by kind;
- estimated cost distribution;
- total queue bytes;
- target and config;
- session tool version.

---

## 7. Full authoring pass

Run in resumable batches. Never lose the queue.

If an AI provider is configured, use it for ranking and region annotation only:

```powershell
py -3.13 tools/author/ce_author.py analyze "$SESSION" `
    --provider http `
    --endpoint $ENV:CE_AI_ENDPOINT `
    --model $ENV:CE_AI_MODEL `
    --api-key-env CE_AI_API_KEY `
    --prompt-version ce-recipe-v1 `
    --max-ai-requests 500 `
    --rate-limit 20 `
    --timeout-per-asset 300 `
    --limit 200 `
    --jobs 2
```

If no provider is allowed:

```powershell
py -3.13 tools/author/ce_author.py analyze "$SESSION" `
    --no-ai `
    --limit 200 `
    --jobs 2
```

Rules:

- `--dry-run` first for every new batch size.
- Keep `--jobs 2` until the machine is proven stable.
- Do not raise AI concurrency and worker concurrency at the same time.
- Resume with the same command; terminal assets are skipped.
- If the provider fails, do not delete candidates. The asset must remain
  `needs_review`.
- To retry a `needs_review` asset with a provider, isolate that asset in a small
  session or use `--force --limit 1`; never force the whole queue just to retry
  one provider failure.
- Record every batch's counts and failures in `$REPORTS`.
- Stop if the failure rate for a batch exceeds the threshold you recorded in
  preflight, and investigate before continuing.

Repeat until every queue item is terminal:

```powershell
py -3.13 tools/author/ce_author.py status "$SESSION"
```

Terminal states:

```text
approved, validated, needs_review, preserved, failed
```

Only `approved` can be exported.

---

## 8. Risky-asset policy

Apply these rules without exception:

| Asset class | Required handling |
|---|---|
| Skinned characters, NPCs, creatures | inspect only; no destructive recipe |
| Animation/skeleton assets | preserve or review |
| Signs and readable text | preserve resolution and text regions; no resize |
| UI textures | preserve or review |
| Foliage/alpha cards | alpha-aware candidates; review coverage |
| Unsupported shader properties | preserve or review |
| Unknown category | preserve and request review |
| Collision mesh/shape | keep valid collision; never invent geometry |
| Duplicate groups | share one canonical recipe and output hash |
| Failed candidate | never export, never promote |

The review page must show:

```text
validation passed
human review pending
approved for automatic use
```

Never treat "validation passed" as approval.

---

## 9. Human approval

Approval is a named human action. Record the reviewer in each command:

```powershell
py -3.13 tools/author/ce_author.py approve "$SESSION" <asset-id> `
    --actor "<reviewer>" `
    --notes "reviewed against source views"
```

Approval order:

1. safe static props and clutter;
2. buildings and interiors;
3. foliage after alpha review;
4. weapons after silhouette review;
5. signs/UI only if a human explicitly accepts the output;
6. characters/animations only as preserved or reviewed records.

Do not bulk-approve a category without inspecting a sample plus every failed
validation entry.

---

## 10. Export the portable pack

```powershell
py -3.13 tools/author/ce_author.py export-recipes "$SESSION" `
    --out "$PACK\v1" `
    --name ce-lite-fnv `
    --version 1 `
    --author "CE-Lite contributors" `
    --license "<license>"

py -3.13 tools/author/ce_author.py verify "$PACK\v1"
py -3.13 tools/converter/ce_convert.py pack validate "$PACK\v1"
```

Refresh manifest metadata if needed:

```powershell
py -3.13 tools/converter/ce_convert.py pack index "$PACK\v1" `
    --name ce-lite-fnv `
    --version 1 `
    --game fnv `
    --platform n3ds-fnv `
    --author "CE-Lite contributors" `
    --license "<license>" `
    --created "<UTC timestamp>"

py -3.13 tools/converter/ce_convert.py pack validate "$PACK\v1"
```

The pack must contain:

- only approved recipes;
- `models/` and `textures/` layout;
- a valid `manifest.json`;
- a matching index hash;
- no absolute paths;
- no source assets.

Hard stop on any invalid recipe, index mismatch or hash mismatch.

---

## 11. Converter plan and build

```powershell
py -3.13 tools/converter/ce_convert.py plan "$DATA" `
    --mo2 "$MO2_PROFILE" `
    --include-bsa `
    --recipes "$PACK\v1" `
    --profile safe `
    --out "$REPORTS\11-plan.json"

py -3.13 tools/converter/ce_convert.py build "$DATA" `
    --mo2 "$MO2_PROFILE" `
    --include-bsa `
    --recipes "$PACK\v1" `
    --profile safe `
    --out "$BUILD" `
    --cache "$WORK\cache" `
    --dry-run `
    --limit 50
```

Review:

- `apply_recipe` count;
- fallback count;
- preserve count;
- manual review count;
- stale recipes;
- hash mismatches;
- invalid recipes.

Hard stop if:

- a hash mismatch appears;
- a failed asset would enter the overlay;
- a stale recipe is silently ignored;
- the plan status is not `ok`.

Run a small real build before the full build:

```powershell
py -3.13 tools/converter/ce_convert.py build "$DATA" `
    --mo2 "$MO2_PROFILE" `
    --include-bsa `
    --recipes "$PACK\v1" `
    --profile safe `
    --out "$BUILD" `
    --cache "$WORK\cache" `
    --limit 50

py -3.13 tools/converter/ce_convert.py validate "$BUILD\build-<id>"
py -3.13 tools/converter/ce_convert.py verify "$BUILD\build-<id>"
```

Then the full build:

```powershell
py -3.13 tools/converter/ce_convert.py build "$DATA" `
    --mo2 "$MO2_PROFILE" `
    --include-bsa `
    --recipes "$PACK\v1" `
    --profile safe `
    --out "$BUILD" `
    --cache "$WORK\cache"

py -3.13 tools/converter/ce_convert.py validate "$BUILD\build-<id>"
py -3.13 tools/converter/ce_convert.py verify "$BUILD\build-<id>"
py -3.13 tools/converter/ce_convert.py report "$BUILD\build-<id>" --open
```

Record the build id and report path. Never publish an unvalidated build.

---

## 12. Full runtime regions

The converter overlay is not the whole game world. Build runtime assets with the
existing asset tools.

Use `convert_area.py` for area/interior variants and `convert_world.py` for the
per-cell world output. Do not replace these deterministic tools with ad-hoc
scripts.

```powershell
py -3.13 tools/assets/convert_world.py `
    --game "$GAME" `
    --out "$WORK\runtime\world" `
    --region x0,y0,x1,y1 `
    --max-cells 0 `
    --mesh-bin 2048 `
    --bake-terrain
```

Rules:

- Split the world into deterministic `--region` chunks.
- Record each chunk's range and do not reorder chunks between runs.
- Keep `--rebuild` false unless the input changed.
- Record cells, triangles, draw calls, texture bytes, VRAM estimate, output
  hashes and failures per chunk.
- A failed region is not silently skipped. Fix it or exclude it from v1 and
  record why.

Rebuild the three canary regions with the final pack and repeat the acceptance
measurements. A canary pass from a pre-final pack does not automatically approve
the final pack.

---

## 13. Final acceptance and v1 publication

Run:

1. full runtime build in deterministic region order;
2. runtime smoke tests in Azahar;
3. New 3DS acceptance on representative regions;
4. converter `validate` and `verify`;
5. `ce-author verify "$PACK\v1"`;
6. final canary comparison against the final pack;
7. freeze the pack index hash;
8. write the release report;
9. publish v1 only if every gate passes.

Release report must include:

- git commit and tool versions;
- baseline plugin/archive hashes;
- VFS signature;
- recipe pack name, version, recipe count and index hash;
- approved / preserved / needs_review / failed counts;
- converter build id, overlay counts, validation and verify results;
- runtime package ids and region list;
- canary results and hardware record paths;
- disk usage;
- known limitations and excluded assets;
- rollback path.

---

## 14. Failure and resume rules

Resume with the same session and pack paths. Do not create a new session to hide
a failure.

Stop and report, do not continue, when:

- a source hash changes after baseline;
- a recipe source hash does not match;
- a recipe output hash does not match on reapply;
- a pack index hash does not match;
- a failed asset would enter the overlay;
- a provider returns invalid JSON repeatedly;
- the authoring session becomes unreadable;
- a region build produces a missing texture or invalid mesh;
- a canary fails.

After any failure:

1. keep the session and candidates;
2. record the exact command, asset id and error;
3. mark the asset `failed` or `needs_review` as appropriate;
4. fix the deterministic cause;
5. rerun only the affected asset or region;
6. re-verify before resuming.

Never delete a candidate or recipe to make a report look clean.

---

## 15. Final definition of done

The conversion is complete only when:

- the source baseline is frozen and unchanged;
- all winning assets are indexed by hash;
- duplicates share canonical recipes;
- every static asset is approved, preserved or explicitly reviewed;
- no failed asset enters the release overlay;
- characters, animations, signs and unknown formats are preserved or reviewed;
- the recipe pack validates and its index hash matches;
- the converter build validates and verifies;
- approved recipes reapply identically on another machine;
- runtime packages exist for the canary regions and the full build;
- Azahar and New 3DS acceptance records exist;
- the pack is versioned and reusable without AI;
- the release report and rollback path are written.

Until every line above is true, report the current stage and the next blocked
gate. Do not describe a partial conversion as complete.
