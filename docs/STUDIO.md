# CELite Studio

Status: **AI-2 single-asset agent + AI-3 pack batch agent implemented**,
2026-11-13. P4 advisory, P5 file-layer asset pack and the portable Windows
desktop shell remain implemented. M1 and M2 are **not formally accepted** yet: a
live provider key smoke test, a clean Windows machine run, hardware A/B and
plugin-record/scene semantics are still explicit gaps. This document describes
the actual state of `tools/studio/`, not the target product.

## 1. What works today

A user can:

1. create a project around one static NIF, or an asset pack resolved from
   Data/ordered mod folders/an explicit MO2 profile;
2. scan it and see winning/shadowed files, layer order and warnings;
3. run deterministic analysis and build simplify candidates with identical
   cameras and independent reimport checks;
4. save several provider connections (API key, local endpoint or a documented
   preset), each with its own secret slot and declared capabilities;
5. browse a searchable catalog of winning NIFs in a pack, select explicit
   virtual paths (not just "the first N"), and see textures resolved from the
   same immutable VFS snapshot;
6. start a bounded agent on one static asset or a sequential batch agent over
   selected pack assets: it inspects each asset, renders fixed-camera previews,
   chooses a simplification, runs the real backend, re-measures the output,
   compares candidates, and either runs another experiment or proposes a
   result;
7. send rendered previews to a vision-capable model only after separate image
   consent; a text-only connection cannot sign a visual review;
8. optionally ask OpenAI for a one-shot advisory over numeric evidence; the
   answer is stored as a proposal and cannot approve or export anything;
9. approve, reject or preserve a candidate;
10. export an approved single asset, or a combined approved asset overlay that
    preserves each winning virtual path;
11. run a fresh verification that hashes the published bytes and re-applies the
    recipe(s) in a child process;
12. pause, resume or cancel an active deterministic run or agent run;
13. reconnect to the event journal without losing results.

Both the CLI and the browser UI call the same services. The UI is English by
default. Source game/mod files are never modified, and export writes only under
the project root.

Everything else is explicitly unavailable:

| Area | State |
|---|---|
| AI agent scope | one static asset, or a sequential batch over explicitly selected pack assets; location/scene agent is not implemented. |
| AI auto-approval | impossible by design; an agent can only propose, a human or the explicit `auto-safe` policy approves. |
| AI export | impossible by design; export is a separate human/service action. |
| Effective ESM/ESP records, locations, scene build | not implemented (P6/P7/M3). |
| Plugin-aware/archive load order | not implemented; file-layer VFS only. |
| Interactive model rotation | not implemented; fixed cameras only. |
| Hardware FPS | never measured by studio; reported as `not_checked`. |
| Gameplay preservation proof | not produced. |
| Temporal/motion stability | not implemented; a static preview is not motion evidence. |
| Live provider acceptance | adapters are mock-tested; no live account smoke test is claimed. |
| Subscription login (ChatGPT plan, claude.ai) | blocked; requires registration/approval. |

`cmd_capabilities` / `GET /api/v1/capabilities` is the machine-readable source
of these boundaries. `docs/PROVIDERS.md` is the provider/auth matrix and
`docs/LIVE-MATRIX.md` is the separate live-evidence log.

## 2. Run it

From the repository root:

```powershell
py -3.13 -m tools.studio init D:\celite\my-project `
    --source D:\mods\model.nif --name "My model" --workers 1
py -3.13 -m tools.studio run D:\celite\my-project --wait
py -3.13 -m tools.studio status D:\celite\my-project
py -3.13 -m tools.studio candidates D:\celite\my-project --run <run-id>
py -3.13 -m tools.studio decide D:\celite\my-project <candidate-id> approve `
    --actor me
py -3.13 -m tools.studio export D:\celite\my-project <candidate-id> --wait
py -3.13 -m tools.studio verify D:\celite\my-project <export-id> --wait
py -3.13 -m tools.studio serve D:\celite\my-project --port 8765
```

Asset pack (Data plus ordered mod folders; MO2 is accepted by `init-pack` via
the web UI/API `sources.mo2`, or by the same VFS through converter):

```powershell
py -3.13 -m tools.studio init D:\celite\pack --source D:\Game\Data `
    --kind asset_pack
py -3.13 -m tools.studio run D:\celite\pack --ratios 0.5 --limit 8 --wait
py -3.13 -m tools.studio export-pack D:\celite\pack --run <run-id> --wait
```

Advisory provider:

```powershell
py -3.13 -m tools.studio provider set D:\celite\my-project `
    --model <model-id> --persist
py -3.13 -m tools.studio provider test D:\celite\my-project
py -3.13 -m tools.studio run D:\celite\my-project --ai --ai-consent --wait
```

`provider set` reads the key from a hidden prompt (or `--key-stdin`) and never
prints it. Without `--persist` it is memory-only for that process; the browser
UI keeps it for the server process lifetime. For a separate `run` invocation,
use `--persist` (Windows DPAPI) or use the browser UI after setting the key.

From `tools/`, `py -3.13 -m studio ...` works the same way. The server binds to
loopback only and opens the local UI in the browser.

Bounded agent (CLI and the **Agent** tab use the same services):

```powershell
py -3.13 -m tools.studio connection add D:\celite\my-project `
    --provider openai --model <model-id> --images --tools
py -3.13 -m tools.studio connection key D:\celite\my-project <connection-id> --persist
py -3.13 -m tools.studio connection test D:\celite\my-project <connection-id>
py -3.13 -m tools.studio agent run D:\celite\my-project `
    --goal "reduce triangles, keep the sign and silhouette" `
    --connection <connection-id> --images-consent `
    --steps 8 --tool-calls 12 --candidates 3 --images 8 --requests 8
py -3.13 -m tools.studio agent status D:\celite\my-project <agent-run-id>
py -3.13 -m tools.studio agent events D:\celite\my-project <agent-run-id>
```

The agent proposes a candidate; it never approves or exports. Approve it with
`decide`, then use `export` and `verify` as above. In the browser UI, the
**Agent** tab has the connection form, the goal/budget form, live tool calls,
candidate previews, the proposal and pause/resume/stop controls.

Reproducible scripted demo (no live provider, explicitly marked `mock`):

```powershell
py -3.13 tools/studio/tests/agent_demo.py --workdir C:\temp\agent-demo
```

It creates a synthetic NIF, runs two real simplification experiments whose next
step depends on measured evidence, approves the proposed candidate, exports and
verifies it. The output includes the source/output hashes and the `mock: true`
marker.

### Portable Windows build

The first release is a portable Windows x64 directory, not a single-file EXE and
not an installer. The user unpacks the archive and runs `CELiteStudio.exe`; no
Python, pip, terminal or source checkout is required. The window is a native
WebView2 window, not a browser tab.

Requirements: Windows 10 version 1809 (build 17763) or newer x64, or Windows 11,
and the Microsoft Edge WebView2 Runtime. Windows 11 normally provides it;
Windows 10 may need the official Evergreen Runtime. The application checks for
it before opening the window and shows a message with the official Microsoft
link instead of silently falling back to a browser or an old MSHTML engine.

The build is performed by a developer and is not part of the user flow:

```powershell
py -3.13 -m pip install -r tools/studio/requirements-release.txt
py -3.13 tools/studio/build_windows.py
```

`build_windows.py` checks the pinned build versions, runs the Studio suite,
builds an onedir PyInstaller release, copies the third-party notices and the
portable readme, rejects game files/databases/pycache in the release, and writes
the archive and SHA-256 checksums. Pinned new dependencies are
`pywebview==6.1`, `pythonnet==3.0.5` and `pyinstaller==6.16.0`; the exact
verified runtime/build set is `tools/studio/requirements-release.txt`
(`fastapi==0.162.0`, `uvicorn==0.54.0`, `numpy==2.2.6`, `Pillow==11.2.1`).

Outputs (relative to the repository root):

```text
dist/CELiteStudio-0.1.0-win64-portable.zip
dist/CELiteStudio-0.1.0-SHA256SUMS.txt
dist/studio/CELiteStudio/CELiteStudio.exe
```

The release is not code-signed. Windows SmartScreen may warn about an unknown
publisher; checksums are published and the documentation must not suggest
disabling Windows protection. Single-file packaging and an installer are later
steps, not prerequisites for the portable release.

Tests:

```powershell
py -3.13 -B -m unittest discover -s tools/studio/tests
```

The suite uses synthetic NIF fixtures; no game files are required. It includes
one real child-process run and compares its output hash with the in-process
run.

## 2.1 Windows desktop shell

`tools/studio/desktop_entry.py` is a separate entry point. It does not change
the meaning of the existing CLI commands. The packaged executable uses the same
entry point and dispatches the internal worker mode before importing pywebview,
FastAPI or any window code:

```text
CELiteStudio.exe
  ├─ desktop_entry.py (--studio-worker first)
  ├─ pywebview / WebView2 native window
  ├─ uvicorn on 127.0.0.1:<OS-assigned port>
  └─ child tasks: CELiteStudio.exe --studio-worker ...
```

* The server is started in a background thread; the window and GUI loop stay on
  the main thread. The page is loaded only after uvicorn reports that startup
  completed, using an OS-assigned port (`port=0`), not a timer or a
  pre-probed/closed socket.
* The existing Host/Origin/CSRF checks are unchanged and the server stays on
  loopback. pywebview's built-in file HTTP server is not used; only the Studio
  app is loaded.
* `ProcessRunner` chooses between `python -B worker.py` in a source checkout and
  `CELiteStudio.exe --studio-worker` in a frozen build. The worker protocol
  (payload/result/event journal/staging/cancel marker, exit codes and timeout)
  is unchanged.
* Closing the window stops the server, then stops the project scheduler, waits
  for owned workers and closes the database/lock with bounded timeouts. A crash
  or forced termination leaves the existing recovery path intact: the next open
  marks the attempt interrupted and re-queues it, never completed.
* Forced termination uses only the worker PID tree created by this Studio
  instance. It never kills all `python.exe` or all processes by image name.
* A second launch is an independent instance. Project locks still prevent two
  writers on the same project; the second instance does not attach to a random
  server on a fixed port.
* The native bridge exposes only narrow methods: native file/folder pickers for
  the NIF, project/Data/mod/MO2 paths; opening a project-owned export folder;
  opening the log folder; and opening validated http(s) links in the system
  browser. There is no generic shell, arbitrary read/write or Python-eval
  bridge. Native dialogs cancel to an empty result without creating a project.
* Navigation is restricted to the local origin. External links do not replace
  the privileged page; the click guard sends them to the system browser.
* The window title is `CELite Studio`, the initial size is 1280×860 and the
  minimum size is 980×680. Windows DPI scaling is handled by WebView2. There is
  no custom icon yet; the default PyInstaller icon is used.
* Application logs, WebView storage and the suggested new-project folder live
  under `%LOCALAPPDATA%\CELiteStudio`. Read-only bundled resources stay in the
  install/extraction directory. Worker attempts write only to absolute staging
  paths under the chosen project.
* The UI now opens existing projects and switches between opened projects,
  offers recent projects, uses native pickers where available and keeps manual
  path entry as a fallback. `Preview size` is read from the input, clamped to
  128..1024 (the same bounds as `runs.create`), and no longer hardcoded to 384.
  A ready export has an `Open export folder` action that resolves only the
  export id owned by an open project.

The packaged release was built and exercised on Windows 11 26200:
`dist/CELiteStudio-0.1.0-win64-portable.zip` (34.9 MiB, SHA-256
`fc404e6a9d7ce3c22f8adfb23017133a4dc2969231c5d140d123b7518f79aa71`).
The onedir tree is 73.6 MiB and the EXE SHA-256 is
`81c8fe65b5591ec5608ad9f1cf739201a8a99124af1bb72de4e512b9b365da24`. The
archive was unpacked to a path containing spaces and Cyrillic characters and
the packaged smoke tests were run from there. A **clean Windows machine without
Python has not been tested**; that remains an explicit release gap.

Packaged checks performed from the unpacked archive:

| Check | Result |
|---|---|
| single synthetic NIF: create → run → approve → export → verify | passed; output hash reproduced, source unchanged |
| synthetic asset pack with three layers, an override and a BSA-only winner | passed; 4 winning assets including the BSA entry, overlay verify passed |
| packaged AI-2: local OpenAI-compatible endpoint → agent → 2 experiments → images → approve → export → verify | passed; 4 provider calls, 6 image parts, `mock: false`, output hash reproduced, source unchanged |
| packaged AI-3: selected pack assets → batch agent → per-asset proposals → combined overlay → verify | passed; 2 assets, 4 candidates, 2 proposals, winning textures resolved, overlay verify passed |
| close the window while a run is active | no orphan `--studio-worker` processes; project reopens and finishes |
| forced process-tree crash during a run | no false success; attempt recovered and run finished on reopen |
| unicode/space install and work paths | passed |
| UI in a browser against the same server | no console errors; POST body carried `size: 192` after entering 192 |
| missing WebView2 runtime | covered by a unit test of the error path; not tested on a machine that actually lacks it |

## 3. Project contract

```text
project/
  project.json               portable settings, no secrets, no source path
  project.local.json         host-local source path(s), never exported
  studio.sqlite              runs, tasks, attempts, events, artifacts, review,
                             AI proposals, usage, connections and agent runs
  artifacts/<sha-prefix>/<sha>   immutable artifact bytes
  runs/<run-id>/manifest.json    portable run manifest
  exports/<export-id>/           published asset overlay + manifest
  staging/<attempt-id>/          uncommitted worker output
```

`project.json` contains the format/schema version, target, policy, provider
reference (id/model, no key) and worker count. `project.local.json` holds the
absolute source root(s); an asset pack stores Data, ordered mod folders and an
optional MO2 profile there. Export deliberately contains neither.

One process owns a project. A second copy receives `ProjectInUse`; the lock is a
filesystem lock plus an in-process registry, not a "best effort" flag.

## 4. Status axes

The studio does not use one `validated` bit.

| Axis | Values |
|---|---|
| Execution | `queued`, `running`, `paused`, `cancelled`, `interrupted`, `failed`, `completed` |
| Evidence | `predicted`, `built`, `measured-offline`, `measured-azahar`, `measured-hardware` |
| Checks | `passed`, `failed`, `not_checked`, `not_applicable` |
| Review | `pending`, `approved`, `rejected`, `approved_by_policy` |
| Compatibility | separate report with blocking/warning entries |
| AI proposal | `select_candidate`, `preserve`, `request_review` (proposal only; never approval) |
| AI usage | `reserved`, `completed`, `failed`, `unknown`; cost `unknown` |

A completed run can contain a failed candidate. A ready export can still report
`hardware_fps: not_checked` and `gameplay: not_checked`. Missing metrics never
become a favourable zero. An AI proposal is never a validation result.

## 5. Task execution and recovery

* One task is one verifiable step: analyse, build candidates, export, verify.
  Asset-pack runs create one optional analyse/candidate pair per selected
  winning NIF; one bad asset does not hide the others.
* Optional tasks (AI advisory) can fail without failing the deterministic run.
* The scheduler is the only writer of task state. It holds at most `workers`
  child processes (1–4). The advisory provider call runs in the backend process
  with a bounded timeout, never in the HTTP event loop.
* Workers receive a JSON payload and write only under
  `staging/<attempt-id>/`. They never open SQLite.
* Returned paths must be inside the attempt staging directory. The main process
  re-hashes every file, copies it into the content-addressed store, re-hashes
  the copy and only then records an artifact.
* `pause` stops new claims; active work finishes.
* `cancel` marks queued tasks cancelled, writes a cooperative cancel marker and
  terminates the worker's own process tree after a grace period.
* On startup, `running` attempts become `interrupted`; the task is re-queued if
  attempts remain, otherwise it fails. A crash cannot turn into a success.
  Recovery removes only studio-owned `att_*` staging trees, never arbitrary
  user files under `staging/`.
* Interrupted exports are reconciled on open: a valid published tree becomes
  `ready`; an incomplete one becomes `failed`.
* Runs and exports accept `Idempotency-Key`. Repeating a request returns the
  existing resource.
* Events are append-only in SQLite. SSE supports `Last-Event-ID` and `?after=`,
  sends ids in order and terminates with `stream_end` for a finished run.

## 6. Verification of an export

`exports/<id>/manifest.json` records:

* product kind: `asset-overlay` when the asset has a game-relative virtual path,
  otherwise `single-asset` with `placement: standalone`;
* for a pack overlay: `pack_run_id` and an `assets` array with each virtual
  path, output path, recipe path and source hash;
* source basename/hash/size (no host path);
* output path/hash/size;
* recipe path/hash;
* target, policy and tool versions;
* evidence and check status, including `not_checked`;
* review actor (`human` or `policy:auto-safe`);
* every published file with hash and size;
* compatibility scope (`single static asset overlay only`).

Publishing copies verified artifact bytes into `staging/<attempt>/publish`,
writes the manifest, checks every hash, then renames the directory to
`exports/<id>`. A failed publication does not replace an existing tree.

`verify` runs the verification worker, which:

1. checks the disk manifest against the canonical manifest hash stored in
   SQLite (editing the disk manifest fails verification);
2. requires output and recipe entries for a single asset, or an `assets` array
   for a pack, and rejects unlisted files;
3. checks size and SHA-256 of every listed file;
4. re-applies each exported recipe to the current winning source in a child
   process;
5. compares every reproduced output hash with the published output;
6. fails on a changed source, missing file, extra state or hash mismatch.

A failed verification records `verify.status: failed` but does not change a
ready export into a failed export; the published tree is evidence, not a
mutable build.

## 7. Review policy

* Default `safe`: export requires an approved candidate whose checks passed.
  A caller cannot set `auto_approve` on a policy still named `safe`.
* `auto-safe` is an explicit policy. It can approve only:
  * candidates with status `ready` (`below_policy` never auto-approves);
  * `simplify` operations, no other operation class;
  * checks `passed`;
  * `acceptance_level: full` with no `not_checked` entries;
  * evidence `built`;
  * no risk flags (`skinned`, `alpha_sensitive`, unknown shader properties),
    subject to the policy's `preserve_on` list.
  The audit actor is `policy:auto-safe`, never a human and never an AI model.
* Failed candidates cannot be approved.
* Candidate evidence and metrics are never inferred from AI text.

## 7.1 Advisory AI and budgets

* One real adapter: OpenAI Responses API with a strict JSON schema
  (`select_candidate`/`preserve`/`request_review`). Verified against the current
  official documentation on 2026-11-13.
* No tools, no file paths, no shell and no images are sent. The provider sees
  candidate labels and numeric metrics only.
* Provider output is treated as untrusted data. A selected label must be in the
  allowlist; unexpected output items, invalid JSON, refusals and unknown labels
  are rejected as a whole.
* AI cannot approve, export, widen an allowlist or modify a metric.
* Requests are reserved before sending. Default per-run limits are 3 requests /
  30,000 tokens / 1,200 output tokens; the UI and policy can lower them. Unknown
  outcomes (timeouts) are recorded as `unknown` and are not retried silently.
* Costs are reported as `unknown` unless a tariff is explicitly configured; no
  dollar hard cap is claimed from token counts alone.
* The browser UI requires explicit consent before sending numeric evidence.

## 7.2 Asset packs (M2 file layer)

* Sources are Data plus ordered mod folders, or an explicit MO2 profile. Layers
  and conflicts come from `tools/converter/vfs.py`; later mods win, loose files
  beat BSA entries, and BSA filling is opt-in.
* The scan reports layers, winning files, shadowed files, counts and warnings.
* The catalog is searchable and paginated. A run accepts explicit virtual paths;
  the batch cap (1–32, default 8) is a safety limit, not the user's scope choice.
* A batch run builds one deterministic candidate per selected asset and keeps
  each asset's virtual path.
* Preview textures are resolved from the same winning VFS snapshot: loose
  winners beat BSA entries, and the materialized cache is hash-checked. The
  snapshot records `texture_support: resolved|partial|not_resolved` and the
  winning texture hashes; a per-asset `not_applicable` means the NIF has no
  texture dependency. A missing texture is never reported as preserved.
* One broken asset becomes an optional failed task; other candidates remain
  visible.
* `export` publishes one approved asset at its virtual path. `export-pack`
  publishes all approved winners into one transactional overlay with an
  `assets` array; verification re-applies every recipe against its current
  winning source.
* This is **not** a plugin resolver: ESM/ESP masters, record overrides, deleted
  refs and scene semantics are still M3 work. Disabled MO2 mods are not layers;
  archive/plugin priority rules are the converter's documented file-layer
  behavior, not a full load-order guarantee.

## 7.3 Bounded agent (AI-2)

The agent is a durable orchestrator over the existing deterministic workers. It
does not contain a second optimizer, a second queue or a second exporter.

* One `agent_runs` row is linked to one ordinary `runs` row and one
  `agent_loop` task. The scheduler remains the only writer of task state.
* The state machine is `planning/running/waiting_tool/reviewing/paused/
  waiting_user/completed/failed/cancelled/interrupted`. A model text such as
  "I finished" is never treated as completion; only a tool result or a stop
  condition changes state.
* Allowlisted tools: `list_assets`, `inspect_asset`, `render_preview`,
  `build_candidate`, `measure_candidate`, `compare_candidates`,
  `inspect_budget`, `propose_result`. There is no shell, Python, arbitrary file
  write, download or runtime mutation.
* `build_candidate` calls the same `niflod` QEM backend and writes a real NIF
  plus recipe artifact. `measure_candidate` reimports the output and re-runs the
  validator against the original source.
* Every tool call stores its typed args, idempotency key, result, artifact ids
  and state. Repeating the exact same experiment is rejected unless the
  parameters change.
* Candidate ancestry is stored in `candidates.parent_id`; the agent can refer to
  a parent candidate when it adjusts an experiment.
* Budgets: requests, tokens, output tokens, images, tool calls, candidates,
  steps and wall time. Reservations are atomic in the existing usage ledger.
  Unknown outcomes stay `unknown`; a paid request is not retried silently.
* A stop happens on budget exhaustion, wall time, repeated/invalid actions,
  provider failure, user cancel or a proposal. The last reason is stored in
  `stop_reason`.
* The conversation is bounded: when it exceeds the context guard, the system
  prompt and first user message are kept, older turns are shortened and old
  images are dropped. The model step records `context_compacted`. No hidden
  provider reasoning is stored.
* Images are read from project artifacts and attached only when the connection
  declares image input and the user gave separate image consent. Every model
  step records how many images were in context. If images were not sent, the
  prompt tells the model not to make a visual claim.
* A proposal is stored in `proposals` with `decision`/`candidate_id`/
  `explanation`. It is not an approval. The candidate still needs a human
  decision (or the explicit `auto-safe` policy) before export.
* Pause stops new steps and asks the current tool/provider call to finish or
  cancel. Cancel marks the run and agent cancelled; a late provider response is
  discarded before a tool is scheduled or a proposal is stored.
* On project open, an unfinished agent run becomes `interrupted`, never
  completed. The scheduler's existing crash recovery does not re-run an
  undefined paid request.
* A scripted provider is used by the tests and is marked `mock` in the database.
  It is not offered as a user connection and is not presented as live evidence.

The first tool set deliberately covers geometry simplification only. Texture
resize, LOD generation, material/batching and motion/temporal checks are not
advertised as implemented because no validated backend/evidence contract exists
for them yet.

### 7.4 Pack batch agent (AI-3)

* The pack batch agent is a sequential orchestrator over the same single-asset
  loop. It creates one child `agent_runs` row per selected asset under one parent
  `agent_pack` run and one shared budget ledger.
* Each child gets its own inspect/build/measure/compare/propose loop, its own
  candidate ancestry and its own proposal. A failed asset does not hide the
  others; the parent summary records completed/failed counts.
* Candidates share the parent run id, so the existing transactional
  `export-pack` publishes all approved winners into one overlay. Verification
  re-applies every recipe against its current winning source.
* The parent budget is split into per-asset request/token/image/tool budgets;
  the candidate cap is per asset. The parent `UsageService` ledger enforces the
  aggregate request/token limit.
* The UI catalog lets the user search and select explicit virtual paths. The
  batch agent does not silently fall back to "the first N files".
* Pack previews use the winning textures from the same snapshot. If a texture
  is missing, the snapshot is `partial`/`not_resolved` and a texture-preservation
  claim is not allowed.

## 8. Local security

* Bind is loopback-only in the CLI launcher and in the desktop shell. The
  desktop uses an OS-assigned port instead of a fixed port or a close-then-bind
  race.
* Every request checks `Host`; an `Origin`, when present, must be loopback.
* Mutations require the per-process CSRF token (`X-Studio-Token`), provided in
  the same-origin page. No wildcard CORS, no `OPTIONS` cross-origin support.
* Artifacts are resolved only by project-owned artifact ids, never by paths.
  Paths are normalized and checked with `realpath`/`commonpath`; traversal,
  UNC paths, drive letters and reserved Windows names are rejected.
* Secrets default to backend memory. Optional persistence uses the Windows
  DPAPI user store; there is no plaintext fallback. `GET` returns only
  `configured`/`persisted` booleans and never the value. Keys are not written to
  the project, SQLite, events, logs or exports.
* Each connection profile has its own secret slot. Two accounts of the same
  provider never share a key. Deleting a connection removes its local secret.
* Provider endpoints are validated: TLS by default, plain HTTP only for an
  explicitly allowed loopback/LAN endpoint, no credentials in the URL, no
  secret-looking query parameters, no cloud metadata/link-local addresses and
  no redirects. `Authorization` cannot be forwarded to another origin.
* The agent receives only allowlisted typed tools and artifact ids. It cannot
  call a shell, Python, arbitrary file reads/writes, downloads or the exporter.
  Tool policy is checked by the backend independently of the prompt text.
* Asset names, metadata, mod descriptions and provider output are treated as
  untrusted data. A tool call is validated against a schema and bounds before
  it runs.
* Images are sent only with separate consent and only to a connection that
  declares image input. Every model step records the image count and artifact
  ids. A text-only model cannot sign a visual acceptance.
* A proposal is not an approval. Export still requires a human decision or the
  explicit `auto-safe` policy; an AI model cannot widen that policy.
* Model ids and provider capabilities are user configuration, not hardcoded in
  the frontend. Capabilities are never inferred from a model name.
* Artifact and body size limits are enforced (512 MiB artifact, 2 MiB request
  body). PDFs/images are not uploaded anywhere unless the agent image consent is
  given.
* The desktop native bridge is not a general Python bridge. It exposes only the
  fixed dialog methods, `open_export_folder(export_id)` (validated under
  `<project>/exports`), `open_log_folder()` and `open_external(http(s) URL)`
  (system browser, credentials in the URL rejected). It cannot execute shell
  commands or read arbitrary files.
* Desktop navigation is limited to the local origin. External links are
  intercepted and passed to the system browser, so they cannot replace the
  trusted page in the privileged window.
* `open_directory` resolves a project-owned export id to a real directory under
  `exports/`; it does not accept a caller-supplied path. `os.startfile` is used
  only for that validated directory.
* The EXE is unsigned. Documentation must describe the SmartScreen warning and
  checksum verification, never suggest disabling Windows security.

## 8.1 API surface

```text
GET/POST  /api/v1/projects
POST      /api/v1/projects/open          open an existing project folder
GET/PATCH /api/v1/projects/{id}
POST      /api/v1/projects/{id}/scan
GET       /api/v1/projects/{id}/catalog     searchable winning-NIF catalog
POST      /api/v1/projects/{id}/runs
POST      /api/v1/projects/{id}/provider/test
GET       /api/v1/projects/{id}/usage
GET       /api/v1/runs/{id}
POST      /api/v1/runs/{id}/pause|resume|cancel
GET       /api/v1/runs/{id}/events        SSE + Last-Event-ID
GET       /api/v1/runs/{id}/candidates
GET       /api/v1/runs/{id}/proposals
GET       /api/v1/runs/{id}/usage
POST      /api/v1/runs/{id}/exports       candidate_id or {"pack": true}
POST      /api/v1/candidates/{id}/decision
GET       /api/v1/exports/{id}
POST      /api/v1/exports/{id}/verify
POST      /api/v1/exports/{id}/open-folder  validated project-owned directory
GET       /api/v1/artifacts/{id}
GET/POST/DELETE /api/v1/providers/{id}[/credentials]
GET       /api/v1/providers/catalog       honest provider/capability matrix
GET/POST  /api/v1/projects/{id}/connections
GET/PATCH/DELETE /api/v1/connections/{id}
POST/DELETE /api/v1/connections/{id}/credentials
POST      /api/v1/connections/{id}/test
POST      /api/v1/projects/{id}/agent-runs
POST      /api/v1/projects/{id}/agent-pack-runs
GET       /api/v1/projects/{id}/agent-runs
GET       /api/v1/agent-runs/{id}
GET       /api/v1/agent-runs/{id}/steps
POST      /api/v1/agent-runs/{id}/pause|resume|cancel
GET       /api/v1/agent-runs/{id}/events  SSE + Last-Event-ID
```

Mutations require `X-Studio-Token`; long operations return `202` with a run or
export id.

## 9. Determinism and preview limits

* Candidates come from the shared `tools/niflod` QEM backend; studio does not
  implement another simplifier.
* Before/after previews pass an explicit camera to the shared renderer, so
  bounds changes cannot re-frame one side independently.
* Preview is an offline raster approximation of a PICA200 target, not an
  emulator or hardware capture.
* Silhouette/normal numbers are render proxies; UV, topology, material,
  bounding-box and reimport checks are measured offline.
* The recipe is stored as an artifact and re-applied during verification.

## 10. Known limitations

* Skinned meshes are inspected and marked blocking; they are not optimized.
* Textures are not rewritten yet. Previews use the winning textures from the
  same VFS snapshot for packs, and game textures when a game root is inferred
  for a single asset; otherwise material colours are used.
* Only static NIF geometry is accepted. Plugins and non-NIF sources are rejected
  with a compatibility message; BSA entries can fill loose-file gaps only when
  explicitly enabled.
* Asset packs resolve the winning **loose/BSA file**. Effective ESM/ESP records,
  plugin load order, record overrides, deleted refs and scene semantics are not
  implemented.
* No per-instance variants, no location budgets, no scene semantics.
* The agent supports one static asset or a sequential batch over explicitly
  selected pack assets. Location/scene agent, aggregate scene budgets and
  per-instance variants are not implemented.
* The agent's only transform is geometry simplification. Texture resize,
  recompression, LOD generation, material/batching and motion/temporal checks
  are not implemented and are not offered as tools.
* AI is bounded and tool-driven; no dollar cost ledger exists without a verified
  tariff. Remote images require explicit consent and a vision-capable
  connection. The legacy one-shot advisory remains text-only.
* Provider adapters (OpenAI Responses, Anthropic Messages, OpenAI-compatible
  Chat Completions, local endpoints) are mock-tested. No live account smoke test
  is claimed. OpenCode Go is a preset that needs service confirmation for an
  asset/vision workload; subscription login for ChatGPT plan or claude.ai is
  blocked.
* There is no provider token streaming, mid-stream cancellation, OAuth
  state/PKCE/refresh/revoke flow or native Gemini adapter.
* Agent transcripts (goal text, model explanations, tool args/results and
  artifact ids) are stored in `studio.sqlite`.  There is no automatic retention
  window or per-field log control yet; deleting the project deletes them.
* Asset-pack dependency changes are detected at export/verify time (the winning
  source hash must match), but candidates are not automatically rebuilt and
  content-deduplicated transforms are not implemented yet.
* Desktop packaging exists only as a portable onedir Windows x64 build. There is
  no installer, no single-file EXE, no automatic update and no code signature.
  WebView2 is an external OS/Microsoft component and is not bundled.
* Clean-machine validation without Python, a live provider key smoke test and
  hardware/new-3DS validation remain unverified. The window opening is not
  treated as proof that the packaged worker path works; the packaged smoke
  exercises real worker tasks from the distribution.
* UI language is English. Native dialogs are Windows-only; browser mode keeps
  manual path entry.
* Export product is either `asset-overlay` (game-relative virtual path known)
  or `single-asset` (standalone placement), never a playable game or world.

## 11. Baseline checks

The P0 inventory was recorded against the uncommitted working tree. At the time
of writing:

| Suite | Result |
|---|---|
| `tools/assets` | 299 tests, OK |
| `tools/niflod/tests` | 101 tests, OK |
| `tools/niflod/texture/tests` | 19 tests, OK |
| `tools/converter/tests` | 31 tests, OK |
| `tools/author/tests` | 59 tests, OK |
| `tools/locopt/tests` | 96 tests, OK |
| `tools/locopt/gui/tests` | 26 tests, OK |
| `tools/studio/tests` | 131 tests, OK (last run; count is not an acceptance criterion) |

The tree is shared with another agent; counts are not an acceptance criterion.
The studio suite covers the new false-success cases:

* tampered export byte detected by verify;
* manifest edits, missing output/recipe entries and unlisted files detected;
* missing validation maps to `not_checked`, not success;
* capability report never claims hardware/gameplay evidence;
* a failed candidate cannot be approved;
* a changed source invalidates export;
* cancelled work publishes no candidate and leaves no staging tree;
* interrupted attempts are re-queued, not marked complete;
* interrupted exports are reconciled from the published tree;
* exported bytes and manifest hashes match;
* recipe/report JSON contains no absolute host paths;
* previews share one camera;
* path traversal, hostile `Host`/`Origin`, missing CSRF token, headerless
  oversized bodies and unlisted files are rejected;
* a key is never stored or echoed by the provider endpoints;
* mock HTTP adapter validates structured output, rejects tool calls, refusals,
  invalid JSON, unknown labels, 401/429/timeout and records unknown usage;
* a provider failure is an optional task failure and the deterministic run
  still completes;
* two mods overriding one NIF select the winning layer; the winner is exported
  at its original virtual path;
* a combined pack overlay contains only approved winners and verifies every
  asset independently;
* source worker commands use `-B worker.py`, frozen worker commands use
  `CELiteStudio.exe --studio-worker`, and the dispatcher reaches worker mode
  without importing webview;
* the local server binds an OS-assigned loopback port and becomes ready before
  the page is loaded;
* a missing WebView2 runtime produces a short message with the official link
  and log path;
* export-folder opening is limited to a project-owned, existing directory;
* existing projects can be opened and switched through the API and UI;
* native dialog cancellation returns an empty path without creating a project;
* the UI reads `Preview size` from the input and clamps it to the backend
  bounds;
* a scripted agent performs two real experiments whose next action depends on
  measured tool evidence, then proposes the better passing candidate;
* the scripted agent actually sends preview images to the vision-capable
  provider and the usage ledger counts them;
* images are not sent without separate consent;
* invalid tool arguments and repeated identical experiments are rejected;
* the tool-call budget stops the loop;
* cancel during a model call stores no proposal;
* an approved agent candidate exports and verifies with the original source
  hash unchanged;
* an asset pack is not silently treated as one asset by the agent;
* OpenAI, Anthropic and OpenAI-compatible adapters send native tools/images and
  parse tool-call ids from fixtures;
* unsupported capabilities raise an error instead of silently downgrading;
* two connections of the same provider have separate secret slots;
* endpoint policy rejects plain HTTP outside local/LAN, credentials in URLs,
  secret query parameters and cloud metadata addresses;
* the OpenCode Go preset carries its own User-Agent/session header and is marked
  not live-tested;
* a pack catalog supports search/pagination and explicit virtual-path
  selection;
* a loose mod texture wins over a BSA texture and is materialized into the
  preview cache with a matching hash;
* a deterministic pack run records `texture_support: resolved` and per-candidate
  texture support;
* the batch agent produces per-asset candidates/proposals and a combined
  overlay export that verifies with both original source hashes unchanged.

Reproducible packaged checks (not part of unit discovery):

```powershell
py -3.13 tools/studio/tests/packaged_smoke.py `
    --exe dist/studio/CELiteStudio/CELiteStudio.exe --workdir C:\temp\smoke
py -3.13 tools/studio/tests/packaged_smoke.py `
    --exe dist/studio/CELiteStudio/CELiteStudio.exe --mode pack `
    --workdir C:\temp\pack-smoke
py -3.13 tools/studio/tests/packaged_agent_smoke.py `
    --exe dist/studio/CELiteStudio/CELiteStudio.exe --workdir C:\temp\agent-smoke
py -3.13 tools/studio/tests/packaged_agent_smoke.py `
    --exe dist/studio/CELiteStudio/CELiteStudio.exe --mode pack `
    --workdir C:\temp\agent-pack-smoke
py -3.13 tools/studio/tests/desktop_lifecycle_smoke.py `
    --exe dist/studio/CELiteStudio/CELiteStudio.exe --workdir C:\temp\lifecycle
py -3.13 tools/studio/tests/desktop_lifecycle_smoke.py `
    --exe dist/studio/CELiteStudio/CELiteStudio.exe --crash `
    --workdir C:\temp\crash
```

`desktop_lifecycle_smoke.py` needs an interactive Windows desktop session. It
closes the real window during a run, checks for orphan workers, reopens the
project, and in `--crash` mode kills the application process tree and verifies
that recovery does not report a false success.

P0 regression map (verified against the current tree, not assumed from the
previous audit):

| P0 scenario | Current evidence |
|---|---|
| Pack tamper/deletion | `tools/converter/tests/test_recipe_pack.py`; studio verify |
| No validation is not `validated` | `tools/locopt/tests/test_recipes.py`; studio `test_models` |
| Synthetic/hardware separation | `tools/locopt/tests/test_profiling.py`; studio capabilities |
| UV change with unchanged seams | `tools/niflod/tests` validator/metrics suite |
| Protected ref in cuts | `tools/locopt/tests/test_validate.py` |
| Collision parse failure is not zero | `tools/locopt/tests/test_location_graph.py` |
| Predicted/proxy not acceptance | `tools/locopt/tests/test_candidates.py`; studio evidence |
| Region protection execution | `tools/author/tests` region/policy tests |
| Write failure keeps previous export | studio atomic publish + reconciliation tests |
| Artifacts match published bytes | studio export/verify/tamper tests |

## 12. AI stage status

| Stage | Status | Evidence / blocker |
|---|---|---|
| AI-0 | Done | `docs/PROVIDERS.md` matrix, sources, endpoint policy, threat model, DB migration 6. |
| AI-1 | Implemented, mock-tested | OpenAI Responses, Anthropic Messages, OpenAI-compatible Chat Completions and local endpoints; multiple connections; per-connection secrets; model discovery/manual id; normalized errors/usage. Live accounts are not tested. |
| AI-2 | Implemented, mock-tested | Durable single-asset agent with typed tools, real builds, independent re-measurement, image consent, proposals, pause/resume/cancel, idempotency and export/verify. The scripted test performs two experiments whose next action depends on measured evidence. |
| AI-3 | Implemented, mock-tested | Searchable pack catalog, explicit virtual-path selection, winning-texture resolution from the same VFS snapshot, sequential per-asset agent with per-asset proposals and combined verified overlay export. Live pack data and a real BSA/modpack were not exercised. |
| AI-4 | Blocked | ChatGPT-plan and claude.ai subscription login require registration/approval; no OAuth flow is implemented. API keys are the fallback. OpenCode Go is a preset and needs service confirmation for an asset/vision workload. |
| AI-5 | Not implemented | No plugin-record resolver, effective load order, scene build or location agent. The product is an asset agent, not a world optimizer. |
| AI-6 | Partially done | Portable build rebuilt with the new adapters/agent/pack code (`dist/CELiteStudio-0.1.0-win64-portable.zip`, SHA-256 `fc404e6a9d7ce3c22f8adfb23017133a4dc2969231c5d140d123b7518f79aa71`). Packaged AI-2 and AI-3 smokes, deterministic single/pack smokes, window-close recovery and forced-crash recovery passed from an unpacked path with spaces/Cyrillic. Clean Windows without Python, missing WebView2 on a real machine and a live subscription run remain untested. |

The live matrix is intentionally separate from the mock evidence: no provider,
model or account is marked live-tested in this build.
