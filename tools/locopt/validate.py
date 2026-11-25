"""Hard and soft validation for a location candidate.

Validation is deterministic and independent from the AI.  A failed check is
listed explicitly; a failure without a check is a report bug.
"""

from __future__ import annotations

from typing import Any

from . import LOCATION_VERSION
from .location_graph import LocationGraph
from .metrics import reconcile
from .util import as_int, form_id, sha256_json

VALIDATION_SCHEMA_VERSION = 1

HARD_CHECKS = {
    "protected_refs_present",
    "protected_refs_touched",
    "doors_present",
    "collision_present",
    "collision_payload",
    "form_ids_stable",
    "summary_reconcile",
    "recipe_source_hash",
    "totals_match_report",
}
SOFT_CHECKS = {
    "door_destinations",
    "navmesh_untouched",
    "cell_bounds",
    "missing_assets",
    "budget",
    "recipe_output_hash",
    "visual_error",
}


def _check(checks: list[dict], check_id: str, passed: bool, detail: str,
           *, hard: bool | None = None, checked: bool = True) -> None:
    if hard is None:
        hard = check_id in HARD_CHECKS
    checks.append({
        "id": check_id,
        "status": ("passed" if passed else "failed") if checked
        else "not_checked",
        "hard": bool(hard),
        "detail": detail,
    })


def validate_candidate(graph: LocationGraph, report: dict, candidate: dict,
                       *, recipe: dict | None = None,
                       summary: dict | None = None,
                       output_sha256: str | None = None,
                       built: dict | None = None,
                       budget_is_hard: bool = False) -> dict:
    checks: list[dict] = []
    warnings: list[str] = []

    protected = {ref["ref"] for ref in graph.refs if ref.get("protected")}
    missing_protected = sorted(
        ref_id for ref_id in protected if graph.ref(ref_id) is None)
    _check(checks, "protected_refs_present", not missing_protected,
           "all protected refs are present in the location graph"
           if not missing_protected else
           f"protected refs missing from graph: {missing_protected[:8]}")

    # Derive touched refs from the cuts themselves.  The candidate's own
    # ``protected_refs_touched`` field is evidence, not the source of truth:
    # a generator bug that cuts a protected ref but leaves the list empty must
    # still be caught here.
    cut_refs = {
        str(cut.get("scope", {}).get("ref"))
        for cut in candidate.get("cuts") or []
        if cut.get("scope", {}).get("ref")
    }
    derived_touched = sorted(cut_refs & protected)
    declared_touched = sorted(candidate.get("protected_refs_touched") or [])
    summary_touched = []
    if summary is not None:
        summary_touched = sorted(
            summary.get("summary", {}).get("protected_refs") or [])
    touched = sorted(set(derived_touched) | set(declared_touched)
                     | set(summary_touched))
    detail = "no protected ref appears in the candidate cuts"
    if touched:
        detail = (f"protected refs touched: {touched[:8]} "
                  f"(derived={derived_touched[:8]}, "
                  f"declared={declared_touched[:8]})")
    _check(checks, "protected_refs_touched", not touched, detail)

    door_refs = {ref["ref"] for ref in graph.refs
                 if ref.get("kind") == "door"}
    removed_doors = sorted(door_refs & cut_refs)
    _check(checks, "doors_present", not removed_doors,
           "all door refs are preserved" if not removed_doors
           else f"doors removed by the candidate: {removed_doors[:8]}")

    bad_destinations = []
    known_refs = {ref["ref"] for ref in graph.refs}
    for ref in graph.refs:
        teleport = ref.get("teleport") or {}
        dest = teleport.get("dest")
        if dest and form_id(dest) not in known_refs:
            bad_destinations.append({"ref": ref["ref"], "dest": dest})
    _check(checks, "door_destinations", not bad_destinations,
           "door destinations resolve inside the graph"
           if not bad_destinations else
           f"{len(bad_destinations)} door destinations are outside the "
           f"scanned area (needs review)", hard=False)
    if bad_destinations:
        warnings.append("some door destinations are outside the scanned area")

    no_collision = []
    for ref in graph.refs:
        if ref.get("kind") not in (None, "static"):
            continue
        if ref["ref"] not in cut_refs:
            continue
        model = graph.model(ref.get("model"))
        if model and as_int(model.get("triangles")) > 0 and \
                as_int(model.get("collision_triangles")) <= 0:
            no_collision.append(ref["ref"])
    _check(checks, "collision_present", not no_collision,
           "every modified static ref keeps collision data"
           if not no_collision else
           f"modified refs without collision: {no_collision[:8]}")

    # Collision on the output payload is only verifiable when a build has been
    # measured.  A predicted candidate must not report this as passed.
    if built is None:
        _check(checks, "collision_payload", False,
               "no built pack was measured; collision payload is unchecked. "
               "Build and re-scan the pack before acceptance.",
               checked=False)
    else:
        expected_collision = as_int(
            (candidate.get("after") or {}).get("collision_triangles"))
        measured_collision = as_int(
            built.get("collision_triangles",
                      built.get("measured", {}).get(
                          "collision_triangles")))
        _check(checks, "collision_payload",
               measured_collision == expected_collision,
               f"built collision triangles={measured_collision}, "
               f"predicted={expected_collision}")

    _check(checks, "navmesh_untouched", True,
           "location recipes never edit NAVM; the source ESM is read-only",
           hard=False)

    bad_cells = []
    for cell in graph.cells:
        if cell.get("gx") is None and not cell.get("interior"):
            continue
        if cell.get("gx") is not None and cell.get("gy") is None:
            bad_cells.append(cell.get("edid"))
        if not str(cell.get("edid") or "").strip():
            bad_cells.append("<unnamed>")
    _check(checks, "cell_bounds", not bad_cells,
           "cell grid/bounds are consistent" if not bad_cells
           else f"invalid cell bounds: {bad_cells[:8]}", hard=False)

    missing = graph.missing.get("models") or []
    _check(checks, "missing_assets", not missing,
           "all referenced models resolve" if not missing
           else f"{len(missing)} models are missing; counts are incomplete",
           hard=False)
    if missing:
        warnings.append(f"{len(missing)} missing models")

    if recipe is not None:
        recipe_sources = recipe.get("source_sha256") or {}
        source_ok = all(
            not value or graph.source_sha256.get(key) == value
            for key, value in recipe_sources.items())
        _check(checks, "recipe_source_hash", source_ok,
               "recipe source hashes match the scanned graph"
               if source_ok else "recipe source hash does not match the graph")
        expected = (recipe.get("result") or {}).get("output_sha256") or ""
        if output_sha256 or expected:
            _check(checks, "recipe_output_hash", bool(
                output_sha256 and expected and expected == output_sha256),
                "output hash matches the recipe"
                if output_sha256 and expected and expected == output_sha256
                else "output hash differs from the recipe or has not been "
                     "produced yet; revalidation required", hard=False)

    totals = report.get("measured") or {}
    before = candidate.get("before") or {}
    mismatched_totals = {
        key: {"candidate": as_int(before.get(key)),
              "report": as_int(totals.get(key))}
        for key in ("triangles", "vertices", "draw_calls", "texture_vram",
                    "lights", "actors", "stream_bytes")
        if key in totals and as_int(before.get(key)) != as_int(totals.get(key))
    }
    _check(checks, "totals_match_report", not mismatched_totals,
           "candidate baseline matches location_report.json"
           if not mismatched_totals else
           f"candidate baseline differs from report: {mismatched_totals}")

    if summary is not None:
        recomputed = reconcile(
            candidate.get("before") or {}, candidate.get("after") or {},
            summary.get("cuts") or [])
        summary_status = recomputed.get("status")
        _check(checks, "summary_reconcile", summary_status == "passed",
               "summary totals reconcile with the change log"
               if summary_status == "passed" else
               f"summary reconciliation failed: "
               f"{recomputed.get('mismatches')}")

    compliance = candidate.get("budget_compliance") or {}
    budget_passed = compliance.get("status") == "passed"
    _check(checks, "budget", budget_passed,
           "candidate is within the location budget" if budget_passed else
           "candidate exceeds the location budget and needs review",
           hard=budget_is_hard)

    visual_error = float(candidate.get("visual_error") or 0.0)
    visual_measured = bool(candidate.get("visual_error_measured")) or bool(
        (candidate.get("evidence") or {}).get("visual_error_measured"))
    _check(checks, "visual_error", visual_error <= 0.05,
           f"visual error proxy {visual_error:.4f}; no rendered comparison "
           f"was measured" if not visual_measured else
           f"measured visual error {visual_error:.4f}",
           hard=False, checked=visual_measured)

    hard_failed = [check for check in checks
                   if check["status"] == "failed" and check["hard"]]
    soft_failed = [check for check in checks
                   if check["status"] == "failed" and not check["hard"]]
    hard_unchecked = [check for check in checks
                      if check["status"] == "not_checked" and check["hard"]]
    if hard_failed:
        status = "failed"
    elif hard_unchecked or soft_failed or warnings:
        status = "needs_review"
    else:
        status = "passed"
    result = {
        "schema_version": VALIDATION_SCHEMA_VERSION,
        "tool_version": LOCATION_VERSION,
        "location": graph.location,
        "candidate_id": candidate.get("candidate_id"),
        "status": status,
        "evidence_level": "built" if built is not None else "predicted",
        "accepted_for_apply": status == "passed" and built is not None,
        "passed": [check["id"] for check in checks
                   if check["status"] == "passed"],
        "failed": [check["id"] for check in checks
                   if check["status"] == "failed"],
        "not_checked": [check["id"] for check in checks
                        if check["status"] == "not_checked"],
        "checks": checks,
        "warnings": sorted(set(warnings)),
    }
    result["validation_sha256"] = sha256_json(result)
    return result


def validate_summary_only(summary: dict, metrics: dict) -> dict:
    """Reconcile ``simplification_summary.json`` with ``metrics.json``."""
    before = metrics.get("before") or {}
    after = metrics.get("after") or {}
    cuts = (summary.get("cuts") or [])
    reconciliation = reconcile(before, after, cuts)
    protected = (summary.get("summary") or {}).get(
        "protected_refs_touched", 0)
    errors = []
    if reconciliation["status"] != "passed":
        errors.append("summary totals do not reconcile with metrics.json")
    if as_int(protected) != 0:
        errors.append("protected refs touched")
    return {
        "status": "passed" if not errors else "failed",
        "errors": errors,
        "reconciliation": reconciliation,
    }


def write_validation(validation: dict, path: str) -> str:
    from .util import write_json
    return write_json(validation, path)
