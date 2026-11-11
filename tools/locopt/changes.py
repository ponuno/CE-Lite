"""Change logs and the auditable simplification summary.

Operations emit one raw cut per affected scope into ``change_log.json``.  This
module aggregates those cuts into ``simplification_summary.json`` with
deterministic totals, per-cut comments and an optional AI commentary pass.

The AI may only annotate existing ``cut_id`` values.  Unknown ids reject the
whole comment response; a comment whose numbers contradict the cut is retained
but flagged ``inconsistent``.  AI comments never change counts, recipes or
validation status.
"""

from __future__ import annotations

import os
from typing import Any

from . import SUMMARY_SCHEMA_VERSION, LOCATION_VERSION
from .metrics import (build_simplification_summary, summary_markdown)
from .util import sha256_json, write_json, write_text

COMMENT_STATUSES = ("consistent", "inconsistent", "unchecked")


class CommentError(RuntimeError):
    pass


def build_summary(graph, candidate: dict, report: dict, *,
                  comments: list[dict] | None = None,
                  ai_commentary: dict | None = None,
                  validate_comments: bool = True) -> dict:
    if validate_comments and comments:
        report_value = validate_comment_response_from_cuts(
            candidate.get("cuts") or [], comments)
        if report_value["errors"]:
            raise CommentError("; ".join(report_value["errors"]))
    return build_simplification_summary(
        graph=graph, candidate=candidate, report=report, comments=comments,
        ai_commentary=ai_commentary)


def validate_comment_response_from_cuts(cuts: list[dict],
                                        comments: list[dict]) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(comments, list):
        return {"status": "failed", "errors": ["comments must be a list"],
                "warnings": []}
    known = {str(cut.get("cut_id")) for cut in cuts}
    seen: set[str] = set()
    for index, comment in enumerate(comments):
        if not isinstance(comment, dict):
            errors.append(f"comment {index} is not an object")
            continue
        cut_id = comment.get("cut_id")
        if not isinstance(cut_id, str) or not cut_id:
            errors.append(f"comment {index} has no cut_id")
            continue
        if cut_id not in known:
            errors.append(f"comment {index} references unknown cut {cut_id!r}")
        if cut_id in seen:
            errors.append(f"duplicate comment for {cut_id!r}")
        seen.add(cut_id)
        if not str(comment.get("text") or "").strip():
            errors.append(f"comment {cut_id!r} has no text")
        confidence = comment.get("confidence", 0.5)
        if not isinstance(confidence, (int, float)) or isinstance(
                confidence, bool) or not 0.0 <= float(confidence) <= 1.0:
            errors.append(f"comment {cut_id!r} confidence must be in [0, 1]")
        numbers = comment.get("numbers")
        if numbers is not None and not isinstance(numbers, dict):
            errors.append(f"comment {cut_id!r} numbers must be an object")
    return {
        "status": "passed" if not errors else "failed",
        "errors": errors,
        "warnings": warnings,
    }


def write_summary(summary: dict, out_dir: str) -> dict:
    """Write JSON and Markdown next to the candidate artifacts."""
    os.makedirs(out_dir, exist_ok=True)
    json_path = os.path.join(out_dir, "simplification_summary.json")
    md_path = os.path.join(out_dir, "simplification_summary.md")
    write_json(summary, json_path, indent=2)
    write_text(summary_markdown(summary), md_path)
    return {"json": json_path, "markdown": md_path,
            "json_sha256": sha256_json(summary)}


def summary_export(summary: dict) -> dict:
    """Portable export payload used by the GUI download endpoints."""
    return {
        "schema_version": SUMMARY_SCHEMA_VERSION,
        "tool_version": LOCATION_VERSION,
        "json": summary,
        "markdown": summary_markdown(summary),
    }


def comment_request(cuts: list[dict]) -> dict:
    """Compact digest sent to a provider; metrics and relative ids only."""
    digest = []
    for cut in cuts:
        digest.append({
            "cut_id": cut.get("cut_id"),
            "operation": cut.get("operation"),
            "scope": {
                key: value for key, value in (cut.get("scope") or {}).items()
                if key in ("cell", "ref", "model", "texture", "ref_count")
            },
            "before": cut.get("before") or {},
            "after": cut.get("after") or {},
            "delta": {key: value for key, value in
                      (cut.get("delta") or {}).items()
                      if not key.endswith("_pct")},
            "reason": cut.get("reason"),
        })
    return {
        "operation": "comment_cuts",
        "schema_version": 1,
        "cuts": digest,
        "rules": {
            "may": ["explain existing cuts", "reference actual numbers",
                    "flag visual risk"],
            "may_not": ["invent cuts", "change counts", "change recipes",
                        "claim protected objects were untouched"],
        },
    }
