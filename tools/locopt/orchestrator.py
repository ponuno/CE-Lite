"""Budget-driven deterministic search and manual-review queue.

Hard gates run first.  Eligible candidates are Pareto-ranked on triangles,
draw calls, texture VRAM, streaming bytes, visual error and estimated FPS.  A
single deterministic policy picks the winner; the same inputs always produce the
same decision.  No AI call is needed.
"""

from __future__ import annotations

import os
from typing import Any

from . import LOCATION_VERSION
from . import candidates as candidates_mod
from . import changes as changes_mod
from . import cost as cost_mod
from . import metrics as metrics_mod
from . import recipes as recipes_mod
from . import validate as validate_mod
from .profile import profile_graph
from .util import as_float, as_int, rounded, sha256_json, write_json

ORCHESTRATOR_VERSION = "1"
VISUAL_ERROR_LIMIT = 0.05
BUDGET_KEYS = ("triangles", "draw_calls", "texture_vram", "stream_bytes",
               "actors", "lights")


def _eligible(candidate: dict) -> bool:
    return (candidate.get("status") in ("validated", "needs_review", "candidate")
            and all((candidate.get("hard_gates") or {}).values()))


def _budget_passed(candidate: dict) -> bool:
    return (candidate.get("budget_compliance") or {}).get("status") == "passed"


def _metric_vector(candidate: dict) -> dict:
    metrics = candidate.get("metrics") or {}
    return {
        "tris": as_int(metrics.get("tris")),
        "draws": as_int(metrics.get("draws")),
        "texture_vram": as_int(metrics.get("texture_vram")),
        "stream_bytes": as_int(metrics.get("stream_bytes")),
        "visual_error": as_float(metrics.get("visual_error")),
        "estimated_fps": as_float(metrics.get("estimated_fps")),
    }


def dominates(first: dict, second: dict) -> bool:
    """True when ``first`` is no worse on all objectives and better on one."""
    a = _metric_vector(first)
    b = _metric_vector(second)
    objectives = (
        (a["tris"], b["tris"], False),
        (a["draws"], b["draws"], False),
        (a["texture_vram"], b["texture_vram"], False),
        (a["stream_bytes"], b["stream_bytes"], False),
        (a["visual_error"], b["visual_error"], False),
        (a["estimated_fps"], b["estimated_fps"], True),
    )
    better = False
    for left, right, maximize in objectives:
        if maximize:
            if left < right:
                return False
            if left > right:
                better = True
        else:
            if left > right:
                return False
            if left < right:
                better = True
    return better


def pareto_front(candidates: list[dict]) -> list[dict]:
    front = []
    for candidate in candidates:
        if any(dominates(other, candidate) for other in candidates
               if other is not candidate):
            continue
        front.append(candidate)
    return sorted(front, key=lambda item: str(item.get("candidate_id")))


def rank_candidates(candidate_result: dict, *, visual_error_limit: float =
                    VISUAL_ERROR_LIMIT) -> list[dict]:
    eligible = [candidate for candidate in candidate_result.get("candidates") or []
                if _eligible(candidate)]
    if not eligible:
        return []
    front = pareto_front(eligible)
    pool = front or eligible

    def key(candidate: dict) -> tuple:
        metrics = candidate.get("metrics") or {}
        return (
            0 if _budget_passed(candidate) else 1,
            0 if as_float(metrics.get("visual_error")) <= visual_error_limit
            else 1,
            -as_float(metrics.get("estimated_fps")),
            as_float(metrics.get("visual_error")),
            as_int(candidate.get("cuts_total")),
            str(candidate.get("candidate_id")),
        )

    ranked = sorted(pool, key=key)
    out = []
    for index, candidate in enumerate(ranked, start=1):
        out.append({
            "rank": index,
            "candidate_id": candidate.get("candidate_id"),
            "name": candidate.get("name"),
            "score": rounded(-key(candidate)[2], 2),
            "budget_passed": _budget_passed(candidate),
            "estimated_fps": as_float(
                (candidate.get("metrics") or {}).get("estimated_fps")),
            "visual_error": as_float(
                (candidate.get("metrics") or {}).get("visual_error")),
            "cuts_total": as_int(candidate.get("cuts_total")),
            "pareto": candidate in front,
            "status": candidate.get("status"),
        })
    return out


def manual_review_queue(report: dict, candidate_result: dict,
                        ranked: list[dict]) -> list[dict]:
    queue: list[dict] = []
    for item in report.get("manual_review") or []:
        if isinstance(item, dict) and item.get("kind") == "protected_ref":
            continue
        queue.append(dict(item, source="location_report"))
    for ref in report.get("protected_refs_list") or []:
        queue.append({"kind": "protected_ref", "id": ref,
                      "reason": "protected by the location graph",
                      "source": "location_report"})
    if not ranked:
        queue.append({
            "kind": "no_candidate",
            "id": "location",
            "reason": "no candidate passed the deterministic hard gates",
            "source": "orchestrator",
        })
    for candidate in candidate_result.get("candidates") or []:
        if not all((candidate.get("hard_gates") or {}).values()):
            queue.append({
                "kind": "hard_gate_failed",
                "id": candidate.get("candidate_id"),
                "reason": "candidate failed a deterministic hard gate",
                "source": "orchestrator",
            })
        elif not _budget_passed(candidate):
            queue.append({
                "kind": "over_budget",
                "id": candidate.get("candidate_id"),
                "reason": "candidate exceeds the location budget",
                "source": "orchestrator",
            })
        if as_float((candidate.get("metrics") or {}).get("visual_error")) > \
                VISUAL_ERROR_LIMIT:
            queue.append({
                "kind": "visual_error",
                "id": candidate.get("candidate_id"),
                "reason": "visual error proxy exceeds the review threshold",
                "source": "orchestrator",
            })
    unique = {}
    for item in queue:
        key = (str(item.get("kind")), str(item.get("id")))
        unique.setdefault(key, item)
    return [unique[key] for key in sorted(unique)]


def selection_explanation(chosen: dict, ranked: list[dict]) -> str:
    if chosen is None:
        return ("No candidate passed the hard gates; the location needs human "
                "review.")
    metrics = chosen.get("metrics") or {}
    return (
        f"Selected {chosen.get('candidate_id')} ({chosen.get('name')}): "
        f"{as_int(metrics.get('tris'))} tris, "
        f"{as_int(metrics.get('draws'))} draws, "
        f"{as_int(metrics.get('texture_vram'))} B VRAM, estimated "
        f"{as_float(metrics.get('estimated_fps')):.2f} FPS, visual error "
        f"{as_float(metrics.get('visual_error')):.4f}, "
        f"{as_int(chosen.get('cuts_total'))} cuts. Deterministic ranking: "
        + ", ".join(item["candidate_id"] for item in ranked[:4]))


def orchestrate_location(graph, *, budget: dict | None = None,
                         report: dict | None = None,
                         grid: list[dict] | None = None,
                         out_dir: str | None = None,
                         target_fps: int = 20) -> dict:
    report = report or profile_graph(graph, target_fps=target_fps)
    budget = budget or report["budget"]
    candidate_out = os.path.join(out_dir, "candidates") if out_dir else None
    candidate_result = candidates_mod.generate_candidates(
        graph, budget=budget, grid=grid, out_dir=candidate_out)
    ranked = rank_candidates(candidate_result)
    review = manual_review_queue(report, candidate_result, ranked)
    budget_ok = bool(ranked) and bool(ranked[0].get("budget_passed"))
    if ranked and not budget_ok:
        review.append({
            "kind": "no_budget_candidate",
            "id": ranked[0].get("candidate_id"),
            "reason": "no candidate meets the location budget; the best "
                      "candidate is proposed for review",
            "source": "orchestrator",
        })
        review = sorted({(item.get("kind"), item.get("id")): item
                         for item in review}.values(),
                        key=lambda item: (str(item.get("kind")),
                                          str(item.get("id"))))
    chosen_id = ranked[0]["candidate_id"] if ranked else None
    chosen = None
    summary = None
    validation = None
    recipe = None
    if chosen_id:
        spec = next((item for item in (grid or candidates_mod.CANDIDATE_GRID)
                     if item.get("id") == chosen_id), None)
        if spec is None:
            spec = next((item.get("spec") for item in
                         candidate_result.get("candidates") or []
                         if item.get("candidate_id") == chosen_id), None)
        chosen = candidates_mod.apply_plan(graph, spec, budget=budget)
        summary = changes_mod.build_summary(graph, chosen, report)
        recipe = candidates_mod.build_location_recipe(
            graph, spec, budget, chosen)
        validation = validate_mod.validate_candidate(
            graph, report, chosen, recipe=recipe, summary=summary)
        recipe["result"]["validation"] = validation["status"]
        recipe["recipe_sha256"] = recipes_mod.location_recipe_sha256(recipe)
        if out_dir:
            folder = os.path.join(out_dir, "selected")
            os.makedirs(folder, exist_ok=True)
            write_json({
                "schema_version": 1,
                "tool_version": LOCATION_VERSION,
                "location": graph.location,
                "candidate_id": chosen_id,
                "before": chosen["before"],
                "after": chosen["after"],
                "delta": chosen["delta"],
                "budget_compliance": chosen["budget_compliance"],
                "estimated": chosen["estimated"],
                "cuts_total": chosen["cuts_total"],
                "by_operation": chosen["by_operation"],
                "visual_error": chosen["visual_error"],
            }, os.path.join(folder, "metrics.json"))
            write_json({
                "schema_version": 1,
                "tool_version": LOCATION_VERSION,
                "location": graph.location,
                "candidate_id": chosen_id,
                "before": chosen["before"],
                "after": chosen["after"],
                "cuts": chosen["cuts"],
            }, os.path.join(folder, "change_log.json"))
            changes_mod.write_summary(summary, folder)
            write_json(validation, os.path.join(folder, "validation.json"))
            write_json(recipe, os.path.join(folder, "location_recipe.json"))
    decision = {
        "schema_version": 1,
        "tool_version": LOCATION_VERSION,
        "orchestrator_version": ORCHESTRATOR_VERSION,
        "location": graph.location,
        "status": "selected" if chosen_id and budget_ok else "needs_review",
        "candidate_id": chosen_id,
        "reason": selection_explanation(chosen, ranked),
        "ranking": ranked,
        "manual_review": review,
        "deterministic": True,
        "graph_sha256": graph.graph_hash(),
        "budget": budget,
        "validation": validation.get("status") if validation else None,
        "summary_sha256": summary.get("summary_sha256") if summary else None,
        "recipe_sha256": (recipe or {}).get("recipe_sha256"),
    }
    if out_dir:
        write_json(decision, os.path.join(out_dir, "orchestrator.json"))
    return decision


def orchestrate_many(locations: list[tuple[str, Any]], *, out_root: str,
                     target_fps: int = 20,
                     grid: list[dict] | None = None) -> dict:
    results = []
    for name, graph in sorted(locations, key=lambda item: item[0]):
        out_dir = os.path.join(out_root, str(name))
        results.append(orchestrate_location(
            graph, out_dir=out_dir, target_fps=target_fps, grid=grid))
    return {
        "schema_version": 1,
        "tool_version": LOCATION_VERSION,
        "status": "passed" if all(
            result["status"] == "selected" for result in results)
        else "needs_review",
        "locations": results,
    }
