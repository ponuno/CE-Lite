"""Packaged-binary smoke test, run from outside the source checkout.

This drives the real Studio services and exports while forcing every task
attempt through ``CELiteStudio.exe --studio-worker``.  It therefore proves that
the frozen executable contains the asset readers, niflod, renderer, recipes and
export/verify code, not merely that a window can open.

Example:

    py -3.13 tools/studio/tests/packaged_smoke.py \
        --exe dist/studio/CELiteStudio/CELiteStudio.exe \
        --workdir %TEMP%\\celite-packaged-smoke
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import helpers  # noqa: E402
from studio.jobs.runner import ProcessRunner  # noqa: E402
from studio.services.projects import ProjectService  # noqa: E402
from studio.services.secrets import SecretStore  # noqa: E402


def sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True)
    parser.add_argument("--workdir", default=None)
    parser.add_argument("--mode", choices=("single", "pack"), default="single")
    args = parser.parse_args(argv)
    exe = os.path.abspath(args.exe)
    if not os.path.isfile(exe):
        raise SystemExit(f"executable not found: {exe}")
    if args.workdir:
        work = os.path.abspath(args.workdir)
        if os.path.isdir(work):
            shutil.rmtree(work)
        os.makedirs(work)
        cleanup = None
    else:
        cleanup = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        work = cleanup.name
    started = time.time()
    source = None
    sources = None
    source_hashes = {}
    if args.mode == "pack":
        data = os.path.join(work, "Game", "Data")
        mod_a = os.path.join(work, "mods", "A")
        mod_b = os.path.join(work, "mods", "B")
        paths = [
            helpers.make_nif(os.path.join(data, "meshes"), "base.nif"),
            helpers.make_nif(os.path.join(data, "meshes"), "shared.nif"),
            helpers.make_nif(os.path.join(mod_a, "meshes"), "shared.nif"),
            helpers.make_nif(os.path.join(mod_a, "meshes"), "extra.nif"),
            helpers.make_nif(os.path.join(mod_b, "meshes"), "shared.nif"),
        ]
        helpers.nif_helpers.write_bsa(
            os.path.join(data, "test.bsa"),
            {"meshes/from_bsa.nif": helpers.nif_helpers.make_nif()})
        sources = {"data": data, "mods": [mod_a, mod_b],
                   "include_bsa": True}
        source_hashes = {path: sha256(path) for path in paths}
    else:
        source = helpers.make_nif(os.path.join(work, "source"), "smoke.nif")
        source_hashes[source] = sha256(source)
    project_root = os.path.join(work, "project")
    project = ProjectService.create(
        project_root, name="Packaged smoke", source_path=source,
        kind="asset_pack" if args.mode == "pack" else "single_asset",
        sources=sources, profile="static_prop",
        policy={"name": "safe"}, workers=1,
        secrets=SecretStore(os.path.join(work, "secrets")))
    try:
        project.scheduler.runner_factory = lambda **kwargs: ProcessRunner(
            **kwargs, executable=exe, frozen=True)
        run = project.runs.create(
            ratios=[0.5], weight_scales=[1.0], size=128, limit=8)
        if not project.scheduler.wait_idle(300):
            raise SystemExit("packaged run did not finish")
        run = project.runs.detail(run["id"])
        if run["state"] != "completed":
            raise SystemExit(f"run state: {run['state']} {run.get('error')}")
        candidates = [c for c in run["candidates"]
                      if c["validation"]["status"] == "passed"]
        if not candidates:
            raise SystemExit("no candidate passed validation")
        if args.mode == "pack":
            for candidate in candidates:
                project.candidates.decide(candidate["id"], "approve",
                                          actor="packaged-smoke")
            export = project.builds.export_pack(run["id"])
        else:
            project.candidates.decide(candidates[0]["id"], "approve",
                                      actor="packaged-smoke")
            export = project.builds.export(candidates[0]["id"])
        if not project.scheduler.wait_idle(300):
            raise SystemExit("packaged export did not finish")
        export = project.builds.get(export["id"])
        if export["state"] != "ready":
            raise SystemExit(f"export state: {export['state']} "
                             f"{export.get('error')}")
        outputs = [item for item in export["manifest"]["files"]
                   if item["kind"] == "output"]
        if args.mode == "pack":
            if len(outputs) != len(candidates):
                raise SystemExit("pack overlay does not contain every "
                                 "approved winner")
            expected_assets = {c["virtual_path"] for c in candidates}
            actual_assets = {a["virtual_path"]
                             for a in export["manifest"].get("assets") or []}
            if expected_assets != actual_assets:
                raise SystemExit("pack overlay lost a winning virtual path")
        for output in outputs:
            output_path = os.path.join(
                project_root, *export["path"].split("/"),
                *output["path"].split("/"))
            if sha256(output_path) != output["sha256"]:
                raise SystemExit("published output hash does not match")
        for path, digest in source_hashes.items():
            if sha256(path) != digest:
                raise SystemExit(f"source bytes changed: {path}")
        project.builds.verify(export["id"])
        if not project.scheduler.wait_idle(300):
            raise SystemExit("packaged verify did not finish")
        export = project.builds.get(export["id"])
        verify = export.get("verify") or {}
        if verify.get("status") != "passed":
            raise SystemExit(f"verification failed: {verify}")
        result = {
            "ok": True,
            "mode": args.mode,
            "exe": exe,
            "run_id": run["id"],
            "candidate_ids": [candidate["id"] for candidate in candidates],
            "export_id": export["id"],
            "outputs": [
                {"path": item["path"], "sha256": item["sha256"],
                 "size": item["size"]} for item in outputs],
            "source_unchanged": True,
            "verify": verify.get("status"),
            "elapsed_s": round(time.time() - started, 2),
        }
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    finally:
        project.close()
        if cleanup is not None:
            cleanup.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
