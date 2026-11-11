"""Shared helpers for the ce-author tests."""

from __future__ import annotations

import os
import sys

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)


def request_payload(*, asset_id: str = "model_crate_00000001") -> dict:
    return {
        "request_version": 1,
        "asset_id": asset_id,
        "kind": "model",
        "source_sha256": "a" * 64,
        "normalized_asset_hash": "b" * 64,
        "target": {"game": "fnv", "platform": "n3ds-fnv"},
        "classification": {"suggested": "clutter", "confidence": 0.7},
        "metrics": {"triangles_before": 100},
        "views": [{"name": "front", "path": "views/front.png",
                   "sha256": "c" * 64}],
        "candidates": [{
            "candidate_id": "c01_r0500_w100",
            "status": "validated",
            "hard_gates": {"validation_passed": True},
            "metrics": {"triangles_after": 50},
        }],
        "constraints": {"policy": {"profile": "clutter"}},
        "allowed_decisions": ["select_candidate", "preserve",
                              "request_review"],
    }


def response_payload(*, request: dict) -> dict:
    return {
        "response_version": 1,
        "asset_id": request["asset_id"],
        "decision": "select_candidate",
        "candidate_id": request["candidates"][0]["candidate_id"],
        "classification": "clutter",
        "protected_regions": ["outer_silhouette", "hard_edges"],
        "parameters": {"target_ratio": 0.5},
        "confidence": 0.88,
        "reasoning_summary": "preserves silhouette and hard edges",
        "requires_human_review": False,
        "provider": "static",
        "model": "fixture-model",
    }


def recipe_payload(*, source_sha256: str = "a" * 64) -> dict:
    return {
        "kind": "model",
        "recipe_version": 1,
        "asset_id": "model_crate_00000001",
        "source": "crate.nif",
        "source_sha256": source_sha256,
        "normalized_asset_hash": "b" * 64,
        "normalized_mesh_hash": "b" * 64,
        "tool_version": "0.1.0",
        "game": "fnv",
        "platform": "n3ds-fnv",
        "profile": "clutter",
        "classification": "clutter",
        "operations": [{"type": "simplify",
                        "settings": {"target_ratio": 0.5}}],
        "validation": {"max_silhouette_error": 0.03},
        "validation_result": {"status": "passed", "errors": []},
        "result": {"output_sha256": "d" * 64},
        "state": "validated",
        "review": {"status": "pending", "author": "", "notes": ""},
    }
