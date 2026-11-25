"""Reproducible scripted agent demo (not a live provider).

Creates a synthetic NIF project, runs the bounded agent with the scripted
provider, approves the proposed candidate, exports and verifies it.  The run is
marked ``mock`` in the database and the output says so explicitly.

    py -3.13 tools/studio/tests/agent_demo.py
    py -3.13 tools/studio/tests/agent_demo.py --workdir C:\\temp\\agent-demo
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
_TESTS = os.path.dirname(os.path.abspath(__file__))
if _TESTS not in sys.path:
    sys.path.insert(0, _TESTS)

import helpers  # noqa: E402
from studio.providers.mock import ScriptedProvider, iterative_policy  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", default=None)
    args = parser.parse_args(argv)
    root = args.workdir or tempfile.mkdtemp(prefix="celite-agent-demo-")
    os.makedirs(root, exist_ok=True)
    project = helpers.make_project(root)
    try:
        project.secrets.set("openai", "sk-demo-only")
        project.agent_loop.provider_factory = \
            lambda profile: ScriptedProvider(profile, iterative_policy)
        run = project.agent_loop.create_run({
            "goal": "reduce triangles, keep the silhouette and sign",
            "consent": True,
            "images_consent": True,
            "provider": "openai",
            "model": "mock-vision-1",
            "budget": {
                "max_steps": 8, "max_tool_calls": 12, "max_candidates": 3,
                "max_requests": 8, "max_tokens": 50_000,
                "max_output_tokens": 500, "max_images": 8,
                "max_wall_seconds": 300,
            },
        })
        if not helpers.wait(project, 180):
            print("the agent did not finish", file=sys.stderr)
            return 1
        detail = project.agent_loop.detail(run["id"])
        if not detail["proposals"]:
            print("the agent produced no proposal", file=sys.stderr)
            return 1
        proposal = detail["proposals"][0]
        candidate = next(
            item for item in detail["candidates"]
            if item["id"] == proposal["candidate_id"])
        project.candidates.decide(candidate["id"], "approve",
                                  actor="demo-user")
        export = project.builds.export(candidate["id"])
        if not helpers.wait(project, 180):
            print("the export did not finish", file=sys.stderr)
            return 1
        export = project.builds.get(export["id"])
        summary = {
            "project_root": project.root,
            "mock": detail["mock"],
            "agent_state": detail["state"],
            "stop_reason": detail["stop_reason"],
            "tool_calls": [call["tool"] for call in detail["tool_calls"]],
            "candidates": [
                {"label": item["label"],
                 "triangle_reduction": item["metrics"]["triangle_reduction"],
                 "checks": item["validation"]["status"]}
                for item in detail["candidates"]],
            "proposal": {"decision": proposal["decision"],
                         "candidate_id": proposal["candidate_id"]},
            "usage": {"requests": detail["usage"]["requests"],
                      "total_tokens": detail["usage"]["total_tokens"],
                      "images": detail["usage"]["images"],
                      "cost_status": detail["usage"]["cost_status"]},
            "export_state": export["state"],
            "verify": (export.get("verify") or {}).get("status"),
            "output_sha256": (export.get("manifest") or {}).get(
                "output", {}).get("sha256"),
            "source_sha256": (export.get("manifest") or {}).get(
                "source", {}).get("sha256"),
            "note": "scripted provider; this is not live evidence",
        }
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0
    finally:
        project.close()


if __name__ == "__main__":
    raise SystemExit(main())
