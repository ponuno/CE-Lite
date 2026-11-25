"""Declared capabilities of the current studio build.

The UI must never offer a scenario that the backend cannot complete.  This
module is the single place where release boundaries are stated.
"""

from __future__ import annotations

from . import __version__
from .models import KINDS, TARGETS, DEFAULT_POLICY
from .providers.registry import descriptors


def _provider_entries() -> list[dict]:
    entries = [{
        "id": "none", "label": "No AI", "kind": "null", "supported": True,
        "available": True, "vision": False, "protocol": "none",
        "capabilities": {"images": False, "tool_calls": False,
                         "structured_output": False, "streaming": False},
        "status": "implemented", "notes": "Offline deterministic mode.",
    }]
    for item in descriptors():
        entry = dict(item)
        entry["supported"] = bool(item["available"])
        entry["vision"] = bool((item.get("capabilities") or {}).get("images"))
        entry["kind"] = ("local" if item["id"] == "local"
                         else "public-api" if item["available"]
                         else "unavailable")
        entries.append(entry)
    return entries


def capabilities() -> dict:
    return {
        "schema_version": 1,
        "studio_version": __version__,
        "release": "AI-2",
        "milestone": "M1",
        "milestone_complete": False,
        "milestone_note": "A bounded single-asset agent can inspect, render, "
                          "build real candidates, re-measure, compare images "
                          "and propose a result. Live provider calls and a "
                          "clean-machine packaged run are not accepted yet.",
        "kinds": list(KINDS.values()),
        "targets": list(TARGETS.values()),
        "policies": [
            {"id": "safe", "default": True, "reviews": True},
            {"id": "auto-safe", "default": False,
             "reviews": False,
             "note": "Only predefined, fully checked operations may be "
                     "approved by policy; AI cannot extend the allowlist."},
        ],
        "providers": _provider_entries(),
        "ai": {
            "mode": "bounded-agent",
            "auto_approval": False,
            "export_by_ai": False,
            "vision": True,
            "vision_policy": "only when the connection declares image input "
                             "and the user gives separate image consent",
            "tools": [
                "list_assets", "inspect_asset", "render_preview",
                "build_candidate", "measure_candidate", "compare_candidates",
                "inspect_budget", "propose_result",
            ],
            "data": "goal, asset metadata, numeric metrics, tool results and "
                    "(with separate consent) offline preview images; no source "
                    "NIF/BSA/ESM or whole folders",
            "key_storage": "backend memory by default; optional Windows DPAPI",
            "usage": "reported tokens/images; unknown outcomes are counted "
                     "separately; dollar cost unknown without a verified tariff",
            "retry": "no silent retry after an unknown outcome",
            "json_action_protocol": "available only with explicit consent for "
                                    "models without native tool calls",
        },
        "operations": [
            {"id": "simplify", "supported": True,
             "evidence": "built", "review": "required"},
            {"id": "optimize_vertex_cache", "supported": False},
            {"id": "texture_resize", "supported": False},
            {"id": "lod_generation", "supported": False},
        ],
        "limits": {
            "max_candidates_per_asset": DEFAULT_POLICY["max_candidates"],
            "max_agent_steps": 12,
            "max_agent_tool_calls": 20,
            "max_agent_images": 12,
            "max_ai_iterations_per_asset": 3,
            "max_workers": 4,
            "max_artifact_bytes": 512 * 1024 * 1024,
        },
        "checks": {
            "geometry": "measured offline",
            "silhouette": "deterministic render proxy",
            "normal": "deterministic render proxy",
            "uv": "measured offline",
            "nif_reimport": "measured offline",
            "hardware_fps": "not measured",
            "gameplay": "not checked",
            "temporal_stability": "not implemented",
        },
        "scope": {
            "agent": "one static asset",
            "asset_pack_agent": "not implemented",
            "locations": "not implemented; no plugin resolver or scene build",
        },
        "privacy": {
            "bind": "loopback only",
            "secrets": "backend memory or OS secret store; never in project, "
                       "SQLite transcripts, events, exports or logs",
            "telemetry": False,
            "remote_upload": "disabled until a connection is configured and "
                             "the user gives explicit consent",
        },
    }
