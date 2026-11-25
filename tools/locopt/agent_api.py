"""Provider-neutral AgentRequest/AgentResponse API for locations.

The frozen authoring contracts in ``tools/author/schemas.py`` remain the source
of truth.  A location request is expressed as a valid author request (one
"asset" per location) with the location report, profiling snapshot and
candidates carried in ``metrics``/``constraints``.  Responses are validated
strictly; an unknown candidate, an invalid decision or a schema violation
rejects the whole response.

The AI may select or parameterize an existing deterministic candidate, preserve
the location or request review.  It may never change hashes, bypass gates or
approve a recipe.
"""

from __future__ import annotations

import os
import sys
from typing import Any

from . import LOCATION_VERSION
from .util import as_float, as_int, canonical_json, normalized_relpath, \
    sha256_json

AGENT_REQUEST_VERSION = 1
AGENT_RESPONSE_VERSION = 1
DECISION_OPERATIONS = ("plan_location", "rank_candidates", "review_validation",
                       "comment_cuts")
DECISIONS = ("select_candidate", "request_review", "preserve")

_DEFAULT_TARGET = {"game": "Fallout: New Vegas", "platform": "Nintendo 3DS"}


def _author_schemas():
    try:
        from author import schemas  # type: ignore
        return schemas
    except Exception:  # noqa: BLE001 - path setup for direct script runs
        tools = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if tools not in sys.path:
            sys.path.insert(0, tools)
        from author import schemas  # type: ignore
        return schemas


def _slug(value: str) -> str:
    text = "".join(ch if ch.isalnum() or ch in "._-" else "-"
                   for ch in str(value).lower())
    text = "-".join(part for part in text.split("-") if part)
    return text[:96] or "location"


def _sha(value: str) -> str:
    text = str(value or "")
    if len(text) == 64 and all(ch in "0123456789abcdef" for ch in text.lower()):
        return text.lower()
    return sha256_json({"value": text})


def _portable(value: Any) -> Any:
    """Recursively strip absolute paths from provider-visible evidence."""
    if isinstance(value, str):
        text = value.replace("\\", "/")
        if len(text) > 1 and text[1] == ":":
            return os.path.basename(text)
        if text.startswith("/") and not text.startswith("//"):
            return text.rsplit("/", 1)[-1]
        return value
    if isinstance(value, dict):
        return {key: _portable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_portable(item) for item in value]
    return value


def _classification_for(report: dict) -> dict:
    kind = str(report.get("kind") or "cell")
    if kind in ("area", "world"):
        category = "building"
    elif kind == "interior":
        category = "interior"
    else:
        category = "unknown"
    return {"suggested": category, "confidence": 0.8,
            "evidence": [f"location kind: {kind}"]}


def build_agent_request(*, location_report: dict, candidates: dict,
                        profiling: dict | None = None,
                        constraints: dict | None = None,
                        target: dict | None = None,
                        views: list[dict] | None = None) -> dict:
    """Build a valid author request plus the richer location view."""
    target = dict(target or _DEFAULT_TARGET)
    candidate_items = []
    for candidate in candidates.get("candidates") or []:
        status = candidate.get("status")
        eligible = status == "validated" and all(
            (candidate.get("hard_gates") or {}).values())
        candidate_items.append({
            "candidate_id": str(candidate.get("candidate_id")),
            "status": "validated" if eligible else (
                "needs_review" if status == "needs_review" else "failed"),
            "metrics": {
                "tris": as_int(candidate.get("metrics", {}).get("tris")),
                "draws": as_int(candidate.get("metrics", {}).get("draws")),
                "texture_vram": as_int(
                    candidate.get("metrics", {}).get("texture_vram")),
                "estimated_fps": as_float(
                    candidate.get("metrics", {}).get("estimated_fps")),
                "visual_error": as_float(
                    candidate.get("metrics", {}).get("visual_error")),
                "cuts_total": as_int(candidate.get("cuts_total")),
            },
            "hard_gates": dict(candidate.get("hard_gates") or {}),
            "evidence": dict(candidate.get("evidence") or {}),
            "validation_status": (
                "passed" if eligible else status or "failed"),
            "views": [],
            "parameters": dict(candidate.get("spec") or {}),
            "by_operation": dict(candidate.get("by_operation") or {}),
        })
    budget = dict(location_report.get("budget") or {})
    measured = dict(location_report.get("measured") or {})
    location_constraints = {
        "target_fps": as_int(budget.get("target_fps"), 20),
        "max_triangles": as_int(budget.get("triangles"), 150000),
        "max_draw_calls": as_int(budget.get("draw_calls"), 250),
        "max_texture_vram": as_int(budget.get("texture_vram")),
        "protected_refs": list(
            (location_report.get("protected_refs")
             or candidates.get("protected_refs") or []))[:128],
        "forbidden_operations": [
            "remove_persistent_refs",
            "remove_doors",
            "edit_binaries",
            "change_hashes",
            "bypass_validation",
            "approve_recipe",
        ],
        "budget": budget,
        "measured": measured,
        "hotspots": list(location_report.get("hotspots") or []),
        "recommendations": list(
            location_report.get("recommendations") or [])[:16],
        "profiling": _portable(profiling) if profiling else None,
        "deterministic_candidates": len(candidate_items),
        "tool_version": LOCATION_VERSION,
    }
    if constraints:
        location_constraints.update(_portable(constraints))
    allowed = []
    if any(item["status"] == "validated" for item in candidate_items):
        allowed.append("select_candidate")
    allowed.extend(["preserve", "request_review"])

    request = {
        "request_version": AGENT_REQUEST_VERSION,
        "asset_id": _slug(str(location_report.get("location") or "location")),
        "kind": "model",
        "source_sha256": _sha(str(
            (location_report.get("source_sha256") or {}).get("esm")
            or location_report.get("graph_sha256") or "")),
        "normalized_asset_hash": _sha(str(
            location_report.get("graph_sha256") or "")),
        "target": _portable(target),
        "classification": _classification_for(location_report),
        "metrics": _portable({
            "location": location_report.get("location"),
            "kind": location_report.get("kind"),
            "status": location_report.get("status"),
            "budget": budget,
            "measured": measured,
            "hotspots": location_report.get("hotspots") or [],
        }),
        "views": _portable(views or []),
        "candidates": candidate_items,
        "constraints": location_constraints,
        "allowed_decisions": allowed,
    }
    view = {
        "operation": "plan_location",
        "schema_version": 1,
        "profiling": _portable(profiling),
        "location_report": _portable({
            "location": location_report.get("location"),
            "kind": location_report.get("kind"),
            "budget": budget,
            "measured": measured,
            "hotspots": location_report.get("hotspots") or [],
            "recommendations": location_report.get("recommendations") or [],
            "protected_refs": location_constraints["protected_refs"],
        }),
        "candidates": candidate_items,
        "constraints": location_constraints,
        "allowed_decisions": allowed,
        "request": request,
    }
    return view


def normalize_agent_response(response: dict, request: dict) -> dict:
    """Accept the compact locopt response and fill author-required fields."""
    if not isinstance(response, dict):
        return {}
    value = dict(response)
    value.setdefault("response_version", AGENT_RESPONSE_VERSION)
    value.setdefault("asset_id", request.get("asset_id"))
    classification = request.get("classification") or {}
    value.setdefault("classification",
                     classification.get("suggested", "unknown"))
    decision = value.get("decision")
    value.setdefault("requires_human_review",
                     decision != "select_candidate")
    provider = value.get("provider")
    if isinstance(provider, dict):
        value["provider"] = str(provider.get("name") or "")
        value.setdefault("model", str(provider.get("model") or ""))
    if "candidate_id" in value and value["candidate_id"] is None:
        value.pop("candidate_id")
    return value


def validate_agent_response(response: dict, request: dict) -> dict:
    schemas = _author_schemas()
    normalized = normalize_agent_response(response, request)
    report = schemas.validate_response(normalized, request, strict=True)
    errors = list(report["errors"])
    decision = normalized.get("decision")
    if decision not in DECISIONS:
        errors.append(f"decision must be one of {DECISIONS}")
    if decision == "select_candidate":
        candidate_id = normalized.get("candidate_id")
        known = {item.get("candidate_id")
                 for item in request.get("candidates") or []}
        if candidate_id not in known:
            errors.append(f"candidate_id {candidate_id!r} is not in the "
                          f"request")
    if schemas.has_absolute_path(normalized):
        errors.append("response contains an absolute path")
    return {
        "status": "passed" if not errors else "failed",
        "errors": errors,
        "warnings": list(report["warnings"]),
        "normalized": normalized,
    }


def decision_record(response: dict, request: dict, *,
                    provider: dict | None = None) -> dict:
    validation = validate_agent_response(response, request)
    normalized = validation["normalized"]
    result = {
        "validator": "author.schemas",
        "validation": {
            "status": validation["status"],
            "errors": validation["errors"],
            "warnings": validation["warnings"],
        },
        "decision": normalized.get("decision"),
        "candidate_id": normalized.get("candidate_id"),
        "parameters": normalized.get("parameters") or {},
        "confidence": normalized.get("confidence"),
        "reasoning_summary": normalized.get("reasoning_summary"),
        "requires_human_review": normalized.get("requires_human_review"),
        "provider": provider or {
            "name": normalized.get("provider"),
            "model": normalized.get("model"),
        },
        "prompt_hash": sha256_json(request),
        "response_hash": sha256_json(response),
    }
    result["record_sha256"] = sha256_json(result)
    return result


def fallback_decision(candidates: dict, *, reason: str) -> dict:
    eligible = [candidate for candidate in candidates.get("candidates") or []
                if candidate.get("status") == "validated"
                and all((candidate.get("hard_gates") or {}).values())]
    eligible.sort(key=lambda item: (
        -as_float(item.get("metrics", {}).get("estimated_fps")),
        as_float(item.get("metrics", {}).get("visual_error")),
        str(item.get("candidate_id"))))
    if eligible:
        best = eligible[0]
        return {
            "decision": "select_candidate",
            "candidate_id": best["candidate_id"],
            "confidence": 0.5,
            "reasoning_summary": reason,
            "provider": {"name": "deterministic", "model": "fallback"},
            "requires_human_review": True,
        }
    return {
        "decision": "request_review",
        "confidence": 0.0,
        "reasoning_summary": reason,
        "provider": {"name": "deterministic", "model": "fallback"},
        "requires_human_review": True,
    }


def comment_cuts_request(summary: dict) -> dict:
    from .changes import comment_request
    cuts = summary.get("cuts") or []
    return {
        "operation": "comment_cuts",
        "schema_version": 1,
        "cuts": comment_request(cuts)["cuts"],
        "summary": summary.get("summary") or {},
        "rules": {
            "existing_ids_only": True,
            "explanatory_only": True,
            "no_recipe_changes": True,
        },
    }


def validate_comments(summary: dict, comments: list[dict]) -> dict:
    from .changes import validate_comment_response_from_cuts
    return validate_comment_response_from_cuts(
        summary.get("cuts") or [], comments)
