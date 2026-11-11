"""Frozen JSON contracts for the authoring tool.

This module is dependency-light on purpose: the schemas must be importable by
the CLI, the session store, the provider adapters and tests without numpy or
Pillow.  Every validator returns ``{"status", "errors", "warnings"}`` and never
raises for malformed user/provider input.
"""

from __future__ import annotations

import hashlib
import json
import re

from . import DECISION_VERSION, REQUEST_VERSION, RESPONSE_VERSION, \
    SESSION_VERSION

KINDS = ("model", "texture")

CATEGORIES = (
    "static_prop",
    "clutter",
    "building",
    "interior",
    "foliage",
    "weapon",
    "sign_text",
    "ui",
    "character",
    "particle",
    "unknown",
)

DECISIONS = ("select_candidate", "preserve", "request_review")

RECIPE_STATES = ("generated", "validated", "needs_review", "approved", "failed")

REGION_NAMES = (
    "outer_silhouette",
    "thin_parts",
    "wires",
    "hard_edges",
    "uv_seams",
    "sign_text",
    "face",
    "weapon_edge",
    "interactive_part",
    "collision_boundary",
)

REGION_TYPES = ("bbox", "triangles", "vertices", "mask")
REGION_SPACES = ("model", "texture", "screen")
REGION_SOURCES = ("ai", "human", "deterministic")

REVIEW_STATES = ("pending", "validated", "needs_review", "approved", "failed")

VALIDATION_STATUSES = ("passed", "failed", "pending", "unknown")

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ASSET_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_ABS_PATH_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|[\\/]|\\\\)")

# Allowed transitions.  ``validated`` is explicitly not ``approved``.
_STATE_TRANSITIONS = {
    "generated": ("validated", "needs_review", "failed"),
    "validated": ("needs_review", "approved", "failed"),
    "needs_review": ("approved", "failed"),
    "approved": (),
    "failed": (),
}


class AuthorSchemaError(ValueError):
    """A contract was violated and the operation must stop."""


def canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def sha256_json(value) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def is_absolute_path(value) -> bool:
    if not isinstance(value, str) or not value:
        return False
    return bool(_ABS_PATH_RE.match(value))


def is_sha256(value) -> bool:
    return isinstance(value, str) and bool(_SHA256_RE.match(value))


def portable_relative_path(value: str) -> bool:
    if not isinstance(value, str) or not value:
        return False
    text = value.replace("\\", "/")
    if is_absolute_path(text):
        return False
    return ".." not in text.split("/")


def has_absolute_path(value) -> bool:
    """Recursively detect an absolute path anywhere in a JSON value."""
    if isinstance(value, str):
        return is_absolute_path(value)
    if isinstance(value, dict):
        return any(has_absolute_path(item) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(has_absolute_path(item) for item in value)
    return False


def _report(errors: list[str], warnings: list[str] | None = None) -> dict:
    return {
        "status": "passed" if not errors else "failed",
        "errors": errors,
        "warnings": list(warnings or []),
    }


def _require_object(value, name: str, errors: list[str]) -> dict:
    if not isinstance(value, dict):
        errors.append(f"{name} must be an object")
        return {}
    return value


def _require_keys(value: dict, name: str, keys, errors: list[str]) -> None:
    for key in keys:
        if key not in value:
            errors.append(f"{name} is missing {key!r}")


def can_transition(current: str, target: str) -> bool:
    return target in _STATE_TRANSITIONS.get(current, ())


def transition_recipe_state(current: str, target: str) -> str:
    if current not in RECIPE_STATES:
        raise AuthorSchemaError(f"unknown recipe state {current!r}")
    if target not in RECIPE_STATES:
        raise AuthorSchemaError(f"unknown recipe state {target!r}")
    if not can_transition(current, target):
        raise AuthorSchemaError(
            f"illegal recipe state transition {current!r} -> {target!r}")
    return target


def validate_region(region: dict) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(region, dict):
        return _report(["region must be an object"])
    name = region.get("name")
    if name not in REGION_NAMES:
        errors.append(f"region name must be one of {REGION_NAMES}")
    kind = region.get("type", "bbox")
    if kind not in REGION_TYPES:
        errors.append(f"region type must be one of {REGION_TYPES}")
    space = region.get("space", "model")
    if space not in REGION_SPACES:
        errors.append(f"region space must be one of {REGION_SPACES}")
    source = region.get("source", "deterministic")
    if source not in REGION_SOURCES:
        errors.append(f"region source must be one of {REGION_SOURCES}")
    confidence = region.get("confidence", 1.0)
    if not isinstance(confidence, (int, float)) or isinstance(confidence, bool) \
            or not 0.0 <= float(confidence) <= 1.0:
        errors.append("region confidence must be a number in [0, 1]")
    if kind == "bbox" and not region.get("constraint_only"):
        bbox = region.get("bbox")
        if not isinstance(bbox, (list, tuple)) or len(bbox) != 4 or not all(
                isinstance(v, (int, float)) and not isinstance(v, bool)
                for v in bbox):
            errors.append("bbox regions need four numeric coordinates")
        elif not (float(bbox[0]) < float(bbox[2])
                  and float(bbox[1]) < float(bbox[3])):
            errors.append("bbox must be ordered [x0, y0, x1, y1]")
    if not isinstance(region.get("requires_review", False), bool):
        errors.append("region requires_review must be a boolean")
    if source == "ai" and confidence < 0.5:
        warnings.append("low-confidence AI region should require review")
    return _report(errors, warnings)


def normalize_region(region: dict) -> dict:
    report = validate_region(region)
    if report["errors"]:
        raise AuthorSchemaError("invalid region: " + "; ".join(report["errors"]))
    value = dict(region)
    value.setdefault("type", "bbox")
    value.setdefault("space", "model")
    value.setdefault("source", "deterministic")
    value.setdefault("confidence", 1.0)
    value.setdefault("requires_review", False)
    return value


def validate_request(request: dict) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    request = _require_object(request, "request", errors)
    _require_keys(request, "request", (
        "request_version", "asset_id", "kind", "source_sha256",
        "normalized_asset_hash", "target", "classification", "metrics",
        "views", "candidates", "constraints", "allowed_decisions",
    ), errors)
    if request.get("request_version") != REQUEST_VERSION:
        errors.append(f"request_version must be {REQUEST_VERSION}")
    asset_id = request.get("asset_id")
    if not isinstance(asset_id, str) or not _ASSET_ID_RE.match(asset_id):
        errors.append("asset_id must be a portable identifier")
    if request.get("kind") not in KINDS:
        errors.append(f"kind must be one of {KINDS}")
    if not is_sha256(request.get("source_sha256")):
        errors.append("source_sha256 must be 64 lowercase hex characters")
    if not is_sha256(request.get("normalized_asset_hash")):
        errors.append(
            "normalized_asset_hash must be 64 lowercase hex characters")

    target = _require_object(request.get("target"), "target", errors)
    for key in ("game", "platform"):
        if not str(target.get(key) or "").strip():
            errors.append(f"target.{key} must be non-empty")

    classification = _require_object(
        request.get("classification"), "classification", errors)
    if classification.get("suggested") not in CATEGORIES:
        errors.append(f"classification.suggested must be one of {CATEGORIES}")
    confidence = classification.get("confidence", 0.0)
    if not isinstance(confidence, (int, float)) or isinstance(confidence, bool) \
            or not 0.0 <= float(confidence) <= 1.0:
        errors.append("classification.confidence must be in [0, 1]")

    if not isinstance(request.get("metrics"), dict):
        errors.append("metrics must be an object")
    if not isinstance(request.get("constraints"), dict):
        errors.append("constraints must be an object")

    views = request.get("views")
    if not isinstance(views, list):
        errors.append("views must be a list")
    else:
        for index, view in enumerate(views):
            if not isinstance(view, dict):
                errors.append(f"view {index} is not an object")
                continue
            if not str(view.get("name") or "").strip():
                errors.append(f"view {index} has no name")
            path = view.get("path")
            if path and not portable_relative_path(str(path)):
                errors.append(f"view {index} path must be relative")

    candidates = request.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        errors.append("candidates must be a non-empty list")
        candidates = []
    seen: set[str] = set()
    for index, candidate in enumerate(candidates):
        if not isinstance(candidate, dict):
            errors.append(f"candidate {index} is not an object")
            continue
        cid = candidate.get("candidate_id")
        if not isinstance(cid, str) or not cid:
            errors.append(f"candidate {index} has no candidate_id")
            continue
        if cid in seen:
            errors.append(f"duplicate candidate_id {cid!r}")
        seen.add(cid)
        if candidate.get("status") not in (
                "candidate", "validated", "eligible", "failed", "needs_review"):
            warnings.append(f"candidate {cid!r} has an unrecognized status")

    allowed = request.get("allowed_decisions")
    if not isinstance(allowed, list) or not allowed:
        errors.append("allowed_decisions must be a non-empty list")
    else:
        for decision in allowed:
            if decision not in DECISIONS:
                errors.append(f"unknown allowed decision {decision!r}")
        if "select_candidate" in allowed and not candidates:
            errors.append("select_candidate requires at least one candidate")

    if request.get("metrics") and has_absolute_path(request["metrics"]):
        warnings.append("request metrics contain an absolute path; providers "
                        "should receive portable evidence only")
    return _report(errors, warnings)


def validate_response(response: dict, request: dict | None = None,
                      strict: bool = True) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    response = _require_object(response, "response", errors)
    required = (
        "response_version", "asset_id", "decision", "classification",
        "confidence", "reasoning_summary", "requires_human_review",
        "provider", "model",
    )
    _require_keys(response, "response", required, errors)
    if strict:
        known = set(required) | {"candidate_id", "protected_regions",
                                 "parameters", "regions"}
        unknown = sorted(set(response) - known)
        if unknown:
            errors.append("response has unknown keys: " + ", ".join(unknown))
    if response.get("response_version") != RESPONSE_VERSION:
        errors.append(f"response_version must be {RESPONSE_VERSION}")
    if not isinstance(response.get("asset_id"), str) or \
            not response.get("asset_id"):
        errors.append("response asset_id must be non-empty")
    decision = response.get("decision")
    if decision not in DECISIONS:
        errors.append(f"decision must be one of {DECISIONS}")
    if response.get("classification") not in CATEGORIES:
        errors.append(f"classification must be one of {CATEGORIES}")
    confidence = response.get("confidence")
    if not isinstance(confidence, (int, float)) or isinstance(confidence, bool) \
            or not 0.0 <= float(confidence) <= 1.0:
        errors.append("confidence must be a number in [0, 1]")
    if not isinstance(response.get("reasoning_summary"), str):
        errors.append("reasoning_summary must be a string")
    if not isinstance(response.get("requires_human_review"), bool):
        errors.append("requires_human_review must be a boolean")
    for key in ("provider", "model"):
        if not str(response.get(key) or "").strip():
            errors.append(f"{key} must be non-empty")
    if "parameters" in response and not isinstance(response["parameters"], dict):
        errors.append("parameters must be an object")

    allowed = (request or {}).get("allowed_decisions")
    if request is not None:
        if response.get("asset_id") != request.get("asset_id"):
            errors.append("response asset_id does not match the request")
        if isinstance(allowed, list) and decision not in allowed:
            errors.append(f"decision {decision!r} was not allowed for this "
                          f"asset")
        candidate_ids = {
            candidate.get("candidate_id")
            for candidate in request.get("candidates") or []
            if isinstance(candidate, dict)
        }
        if decision == "select_candidate":
            cid = response.get("candidate_id")
            if not isinstance(cid, str) or not cid:
                errors.append("select_candidate requires candidate_id")
            elif cid not in candidate_ids:
                errors.append(f"candidate_id {cid!r} is not in the request")
        elif response.get("candidate_id") is not None:
            errors.append(f"{decision!r} must not carry a candidate_id")

    regions = list(response.get("protected_regions") or [])
    if not isinstance(regions, list):
        errors.append("protected_regions must be a list")
    else:
        for region in regions:
            if isinstance(region, str):
                if region not in REGION_NAMES:
                    errors.append(f"unknown protected region {region!r}")
            else:
                report = validate_region(region)
                errors.extend(report["errors"])
    for region in response.get("regions") or []:
        errors.extend(validate_region(region)["errors"])
    return _report(errors, warnings)


def validate_session_meta(meta: dict) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    meta = _require_object(meta, "session", errors)
    _require_keys(meta, "session", (
        "session_version", "session_id", "created", "target", "config",
        "assets",
    ), errors)
    if meta.get("session_version") != SESSION_VERSION:
        errors.append(f"session_version must be {SESSION_VERSION}")
    if not isinstance(meta.get("session_id"), str) or \
            not _ASSET_ID_RE.match(str(meta.get("session_id"))):
        errors.append("session_id must be a portable identifier")
    target = meta.get("target")
    if not isinstance(target, dict) or not target.get("game") or \
            not target.get("platform"):
        errors.append("session target needs game and platform")
    if not isinstance(meta.get("config"), dict):
        errors.append("session config must be an object")
    if not isinstance(meta.get("assets"), list):
        errors.append("session assets must be a list")
    if not str(meta.get("created") or "").strip():
        warnings.append("session has no created timestamp")
    return _report(errors, warnings)


def decision_record(asset_id: str, state: str, payload: dict,
                    actor: str = "") -> dict:
    """Build an append-only decision record for ``decisions.jsonl``."""
    if state not in RECIPE_STATES:
        raise AuthorSchemaError(f"unknown decision state {state!r}")
    record = {
        "decision_version": DECISION_VERSION,
        "asset_id": asset_id,
        "state": state,
        "actor": actor,
        "payload": payload,
    }
    record["record_sha256"] = sha256_json(record)
    return record
