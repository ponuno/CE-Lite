# CELite Studio (tools/studio)

Application layer for the asset/location optimizer. It owns project, run, task,
event and review state; it calls `tools/niflod`, `tools/assets`,
`tools/converter`, `tools/author` and `tools/locopt` through narrow adapters.

Current capabilities:

* one static NIF: deterministic candidates, same-camera previews, review,
  single-asset export and independent verification;
* asset pack: Data plus ordered mod folders or an explicit MO2 profile, winning
  file resolution, a searchable winning-NIF catalog with explicit selection,
  winning-texture resolution from the same VFS snapshot, batch candidates,
  per-asset and combined transactional overlay export;
* advisory OpenAI Responses API: text/numeric evidence only, strict structured
  output, explicit consent, bounded request/token budgets, memory or Windows
  DPAPI key storage. AI cannot approve or export;
* provider-neutral connections: OpenAI Responses, Anthropic Messages,
  OpenAI-compatible Chat Completions and local endpoints, each with its own
  secret slot and declared capabilities;
* bounded single-asset agent and sequential pack batch agent: typed tools for
  inspect/render/build/measure/compare/budget/propose, real deterministic
  builds, independent re-measurement, optional vision review with separate image
  consent, durable steps/tool calls, pause/resume/cancel and per-asset proposals
  that still need human approval;
* portable Windows x64 desktop shell: a native WebView2 window over the same
  loopback FastAPI app, native file/folder pickers, project switching,
  export-folder access and packaged worker dispatch.

The local UI is English by default and binds to loopback only. M1/M2 are not
formally accepted until a live-key smoke test, a clean-machine run and
real-data/hardware gates are recorded.

Quick start:

```powershell
py -3.13 -m tools.studio capabilities
py -3.13 -m tools.studio init D:\celite\demo --source D:\mods\model.nif
py -3.13 -m tools.studio run D:\celite\demo --wait
py -3.13 -m tools.studio serve D:\celite\demo --port 8765

py -3.13 -m tools.studio init D:\celite\pack --source D:\Game\Data `
    --kind asset_pack --mod D:\mods\A --mod D:\mods\B
py -3.13 -m tools.studio run D:\celite\pack --ratios 0.5 --limit 8 --wait

py -3.13 -m tools.studio connection add D:\celite\demo `
    --provider openai --model <model-id> --images --tools
py -3.13 -m tools.studio connection key D:\celite\demo <connection-id>
py -3.13 -m tools.studio agent run D:\celite\demo `
    --goal "reduce triangles, keep the silhouette" `
    --connection <connection-id> --images-consent

py -3.13 -m tools.studio agent pack D:\celite\pack `
    --goal "reduce triangles for the selected buildings" `
    --connection <connection-id> --images-consent `
    --asset meshes/building_a.nif --asset meshes/building_b.nif
```

Full contract, status vocabulary, security model and current limitations:
[`docs/STUDIO.md`](../../docs/STUDIO.md).

Dependencies: Python 3.13, numpy, Pillow, FastAPI and uvicorn (the same
requirements as the existing locopt dashboard). The deterministic core itself
does not need a network or an AI key.

Desktop build (developer only; pinned versions in
`requirements-desktop.txt`):

```powershell
py -3.13 -m pip install -r tools/studio/requirements-release.txt
py -3.13 tools/studio/build_windows.py
```

The first release is a portable onedir archive under `dist/`, not a single-file
EXE or an installer. Users need Windows 10 1809+ x64/Windows 11 and the
Microsoft Edge WebView2 Runtime; the app checks for it at startup. The build is
unsigned and is not a complete modpack/location optimizer.
