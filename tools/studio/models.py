"""Status vocabularies and DTO validation.

The studio deliberately keeps five independent axes instead of one
``validated`` flag:

* execution: queued/running/paused/cancelled/interrupted/failed/completed
* evidence:   predicted/built/measured-offline/measured-azahar/
              measured-hardware (fixture is a separate non-production marker)
* checks:     passed/failed/not_checked/not_applicable
* review:     pending/approved/rejected/approved_by_policy
* compatibility / hardware acceptance: separate results

A completed task can still produce an unacceptable candidate, and a successful
export can still preserve some source assets.
"""

from __future__ import annotations

from .errors import ValidationError

RUN_STATES = ("queued", "running", "paused", "cancelled", "interrupted",
              "failed", "completed")
TASK_STATES = ("queued", "running", "paused", "cancelled", "interrupted",
               "failed", "completed")
ATTEMPT_STATES = ("running", "completed", "failed", "interrupted", "cancelled")
EVIDENCE_LEVELS = ("predicted", "built", "measured-offline", "measured-azahar",
                   "measured-hardware")
CHECK_STATUSES = ("passed", "failed", "not_checked", "not_applicable")
REVIEW_STATES = ("pending", "approved", "rejected", "approved_by_policy")
DECISION_ACTIONS = ("approve", "reject", "preserve")

TERMINAL_TASK_STATES = ("completed", "failed", "cancelled", "interrupted")
TERMINAL_RUN_STATES = ("completed", "failed", "cancelled")

DEFAULT_POLICY = {
    "name": "safe",
    "version": 1,
    "auto_approve": False,
    "require_review": True,
    "forbid_risky": True,
    "max_candidates": 4,
    "min_triangle_reduction": 0.05,
    "preserve_on": [
        "collision_removed", "gameplay_ref_removed", "hidden_geometry_removed",
        "alpha_sensitive", "unknown_shader", "skinned",
    ],
    "ai": {
        "max_requests": 3,
        "max_tokens": 30000,
        "max_output_tokens": 1200,
    },
}

TARGETS = {
    "new3ds": {
        "id": "new3ds",
        "name": "Nintendo New 3DS",
        "platform": "3DS",
        "supported": True,
        "notes": "PICA200 target; preview is an offline approximation.",
    },
}

KINDS = {
    "single_asset": {
        "id": "single_asset",
        "name": "Single asset",
        "milestone": "M1",
        "supported": True,
    },
    "asset_pack": {
        "id": "asset_pack",
        "name": "Asset overlay (Data / folders / MO2)",
        "milestone": "M2",
        "supported": True,
        "note": "File resolution and batch candidates only; effective plugin "
                "records and scene semantics are not implemented.",
    },
    "location": {
        "id": "location",
        "name": "Resolved location",
        "milestone": "M3",
        "supported": False,
        "reason": "Effective-record resolution is not implemented yet.",
    },
}


def validate_policy(policy: dict | None) -> dict:
    value = dict(DEFAULT_POLICY)
    value.update(policy or {})
    if value.get("name") not in ("safe", "auto-safe"):
        raise ValidationError("policy name must be 'safe' or 'auto-safe'")
    if value["name"] == "safe":
        # A policy named "safe" can never be talked into auto-approval by a
        # caller-supplied flag.
        value["require_review"] = True
        value["auto_approve"] = False
        value["forbid_risky"] = True
    else:
        value["require_review"] = False
        value["auto_approve"] = True
        value["forbid_risky"] = True
    try:
        value["max_candidates"] = int(value["max_candidates"])
    except (TypeError, ValueError) as exc:
        raise ValidationError("policy max_candidates must be an integer") from exc
    value["max_candidates"] = max(1, min(4, value["max_candidates"]))
    value["preserve_on"] = [str(item) for item in
                            (value.get("preserve_on") or [])]
    return value


def validate_target(target: dict | str | None) -> dict:
    if isinstance(target, str):
        target_id = target
    else:
        target_id = (target or {}).get("id", "new3ds")
    entry = TARGETS.get(target_id)
    if entry is None:
        raise ValidationError(f"unknown target {target_id!r}")
    return dict(entry)


def review_satisfied(candidate: dict, policy: dict) -> bool:
    status = (candidate.get("review") or {}).get("status", "pending")
    if status == "approved":
        return True
    if status == "approved_by_policy":
        return True
    if not policy.get("auto_approve") or policy.get("require_review"):
        return False
    if status != "pending":
        return False
    # Auto-safe is a narrow, versioned allowlist: the only operation is a
    # deterministic simplify, every required check ran, render evidence exists
    # and the result is fully measured. An AI decision can never widen this.
    validation = candidate.get("validation") or {}
    if candidate.get("status") != "ready":
        return False
    if validation.get("status") != "passed":
        return False
    if validation.get("acceptance_level") != "full":
        return False
    if validation.get("not_checked"):
        return False
    if candidate.get("evidence") != "built":
        return False
    operations = [op.get("type") for op in
                  (candidate.get("operations") or [])]
    allowed = {"simplify"}
    if not operations or not set(operations) <= allowed:
        return False
    risks = set(candidate.get("risks") or [])
    if risks and policy.get("forbid_risky", True):
        return False
    preserve = set(policy.get("preserve_on") or [])
    if risks & preserve:
        return False
    return True


def check_summary(validation: dict) -> str:
    """Map a validator report onto the studio check axis."""
    status = (validation or {}).get("status")
    if status in ("passed", "failed"):
        return status
    return "not_checked"
