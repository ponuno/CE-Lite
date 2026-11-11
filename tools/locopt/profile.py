"""Budget profiling for a location graph.

Produces ``location_report.json``: per-location and per-cell measurements,
budget compliance, hotspots, rule-based recommendations and a manual-review
queue.  Profiling never modifies assets.
"""

from __future__ import annotations

from typing import Any

from . import REPORT_SCHEMA_VERSION, TOOL_NAME, LOCATION_VERSION
from .location_graph import LocationGraph
from .util import as_int, rounded, write_json

# New 3DS targets from docs/ARCHITECTURE.md and docs/PLAN-stage5.md.
# ``triangles`` is the binding total; the static/NPC/effects numbers are
# planning caps.  A location may be under the total and still have a hot cell.
BUDGETS = {
    30: {
        "target_fps": 30,
        "frame_ms": 33.333,
        "triangles": 102000,
        "static_triangles": 70000,
        "npc_triangles": 24000,
        "effects_triangles": 8000,
        "draw_calls": 200,
        "texture_vram": 4 * 1024 * 1024,
        "linear_bytes": 20 * 1024 * 1024,
        "actors": 12,
        "lights": 0,
        "stream_bytes": 4_000_000,
        "physics_bodies": 64,
    },
    20: {
        "target_fps": 20,
        "frame_ms": 50.0,
        "triangles": 150000,
        "static_triangles": 110000,
        "npc_triangles": 36000,
        "effects_triangles": 12000,
        "draw_calls": 250,
        "texture_vram": 4 * 1024 * 1024,
        "linear_bytes": 20 * 1024 * 1024,
        "actors": 12,
        "lights": 0,
        "stream_bytes": 4_000_000,
        "physics_bodies": 64,
    },
}

PROFILE_SCALES = {
    "conservative": 0.85,
    "balanced": 1.0,
    "aggressive": 1.15,
}

STATUSES = ("passed", "needs_review", "failed")


def budget_for(target_fps: int = 20, profile: str = "balanced") -> dict:
    """Return a budget with a named planning profile applied."""
    base = BUDGETS.get(int(target_fps))
    if base is None:
        closest = min(BUDGETS, key=lambda value: abs(value - int(target_fps)))
        base = BUDGETS[closest]
    scale = PROFILE_SCALES.get(str(profile or "balanced").lower(),
                               PROFILE_SCALES["balanced"])
    budget = dict(base)
    budget["target_fps"] = int(target_fps)
    budget["frame_ms"] = round(1000.0 / max(1, int(target_fps)), 3)
    budget["profile"] = str(profile or "balanced")
    for key in ("triangles", "static_triangles", "npc_triangles",
                "effects_triangles", "draw_calls", "texture_vram",
                "stream_bytes"):
        budget[key] = int(round(budget[key] * scale))
    return budget


def _hotspot_names(measured: dict, budget: dict) -> list[str]:
    hotspots: list[str] = []
    checks = (
        ("triangles", "triangles", 0.80),
        ("draw_calls", "draw_calls", 0.80),
        ("texture_vram", "texture_vram", 0.80),
        ("stream_bytes", "stream_bytes", 0.80),
        ("actors", "actors", 1.0),
    )
    for key, budget_key, threshold in checks:
        limit = max(1, as_int(budget.get(budget_key)))
        if as_int(measured.get(key)) > limit * threshold:
            hotspots.append(key)
    if as_int(measured.get("lights")) > as_int(budget.get("lights")):
        hotspots.append("lights")
    if as_int(measured.get("transparent_surfaces")) > 24:
        hotspots.append("transparent_surfaces")
    return hotspots


def _recommendations(hotspots: list[str], measured: dict, budget: dict,
                     cells: list[dict]) -> list[dict]:
    out: list[dict] = []
    if "triangles" in hotspots:
        ratio = min(0.85, max(0.35, budget["triangles"] * 0.85
                              / max(1, measured["triangles"])))
        out.append({
            "operation": "decimate_props",
            "parameters": {"ratio": rounded(ratio, 2)},
            "reason": "location triangles exceed the budget planning cap",
            "expected": "reduce static prop triangles while preserving "
                        "silhouettes and protected refs",
        })
        out.append({
            "operation": "hlod",
            "parameters": {"ratio": 0.25},
            "reason": "distant geometry is duplicated per cell",
            "expected": "merge distant static batches into one LOD representation",
        })
    if "draw_calls" in hotspots:
        out.append({
            "operation": "merge_batches",
            "parameters": {"mesh_bin": 1024},
            "reason": "draw calls exceed the budget planning cap",
            "expected": "merge compatible material batches",
        })
        out.append({
            "operation": "cap_refs",
            "parameters": {"max_refs": max(64, len(cells) * 180)},
            "reason": "repeated clutter refs dominate draw-call count",
            "expected": "remove only non-protected duplicate clutter",
        })
    if "texture_vram" in hotspots or "stream_bytes" in hotspots:
        out.append({
            "operation": "texture_lod",
            "parameters": {"max_side": 128},
            "reason": "texture VRAM/streaming exceeds the budget",
            "expected": "downscale distant/duplicate textures, keep signs and UI",
        })
    if "transparent_surfaces" in hotspots:
        out.append({
            "operation": "atlas_textures",
            "parameters": {"max_side": 1024},
            "reason": "overdraw from many alpha surfaces",
            "expected": "pack compatible alpha textures; keep alpha coverage",
        })
        out.append({
            "operation": "remove_hidden",
            "parameters": {"samples": 48},
            "reason": "transparent and hidden geometry overdraw the GPU",
            "expected": "drop geometry never visible from sampled cameras",
        })
    if "lights" in hotspots:
        out.append({
            "operation": "disable_lights",
            "parameters": {"keep": 0},
            "reason": "dynamic lights are not in the 3DS budget",
            "expected": "bake or disable editor lights after review",
        })
    if "actors" in hotspots:
        out.append({
            "operation": "cap_actors",
            "parameters": {"max_actors": int(budget["actors"])},
            "reason": "actor count exceeds the NPC budget",
            "expected": "downgrade crowd actors to crowd LOD",
        })
    return out


def _manual_review(graph: LocationGraph, measured: dict,
                   budget: dict) -> list[dict]:
    queue: list[dict] = []
    for item in graph.missing.get("forms", [])[:32]:
        queue.append({"kind": "missing_form", "id": item,
                      "reason": "base form is from an unloaded master; counts "
                                "are incomplete"})
    for item in graph.missing.get("models", [])[:32]:
        queue.append({"kind": "missing_model", "id": item,
                      "reason": "model not found; geometry is unknown"})
    for texture in sorted(graph.textures):
        if as_int(graph.textures[texture].get("estimated")):
            queue.append({"kind": "estimated_texture", "id": texture,
                          "reason": "DDS header unavailable; VRAM estimate is "
                                    "synthetic"})
            if len(queue) > 48:
                break
    if as_int(measured.get("actors")) > as_int(budget.get("actors")):
        queue.append({"kind": "actor_budget",
                      "id": "location",
                      "reason": "actor count over budget; NPC LOD requires "
                                "human approval"})
    if as_int(measured.get("lights")) > as_int(budget.get("lights")):
        queue.append({"kind": "light_budget", "id": "location",
                      "reason": "dynamic lights must be reviewed before they "
                                "are disabled or baked"})
    for ref in graph.protected_refs()[:64]:
        reasons = ",".join(ref.get("protected_reasons") or ())
        queue.append({"kind": "protected_ref", "id": ref["ref"],
                      "cell": ref.get("cell"), "reason": reasons,
                      "action": "keep"})
    # Deterministic order: explicit kind, then id.
    queue.sort(key=lambda item: (str(item.get("kind")),
                                 str(item.get("id"))))
    return queue


def profile_graph(graph: LocationGraph, *, target_fps: int = 20,
                  profile: str = "balanced",
                  budget_override: dict | None = None) -> dict:
    """Build the deterministic ``location_report.json`` value."""
    budget = budget_for(target_fps, profile)
    if budget_override:
        budget.update({key: value for key, value in budget_override.items()
                       if value is not None})
    stats = graph.statistics()
    measured = {
        key: as_int(stats.get(key))
        for key in ("triangles", "vertices", "draw_calls", "unique_models",
                    "texture_vram", "collision_triangles", "lights", "actors",
                    "doors", "transparent_surfaces", "stream_bytes", "refs")
    }
    measured["protected_refs"] = as_int(stats.get("protected_refs"))
    measured["cells"] = as_int(stats.get("cells"))
    hotspots = _hotspot_names(measured, budget)
    failures = []
    for key in ("triangles", "draw_calls", "texture_vram", "stream_bytes",
                "actors", "lights"):
        limit = as_int(budget.get(key))
        if as_int(measured.get(key)) > limit:
            failures.append({
                "metric": key,
                "measured": as_int(measured.get(key)),
                "budget": limit,
                "over": as_int(measured.get(key)) - limit,
            })
    status = "passed" if not failures else "failed"
    if status == "passed" and graph.missing.get("models"):
        status = "needs_review"

    cells = []
    for cell in graph.cells:
        item = dict(cell)
        item["measured"] = {
            key: as_int(item.get("measured", {}).get(key))
            for key in ("triangles", "vertices", "draw_calls", "unique_models",
                        "texture_vram", "collision_triangles", "lights",
                        "actors", "doors", "transparent_surfaces",
                        "stream_bytes", "refs")
        }
        cell_budget = budget["triangles"] / max(1, len(graph.cells))
        parent_hotspots = []
        if item["measured"]["triangles"] > cell_budget * 1.25:
            parent_hotspots.append("triangles")
        if item["measured"]["draw_calls"] > (
                budget["draw_calls"] / max(1, len(graph.cells))) * 1.25:
            parent_hotspots.append("draw_calls")
        if item["measured"]["texture_vram"] > budget["texture_vram"] * 0.6:
            parent_hotspots.append("texture_vram")
        if item["measured"]["lights"] > 0:
            parent_hotspots.append("lights")
        if item["measured"]["actors"] > budget["actors"] / max(
                1, len(graph.cells)):
            parent_hotspots.append("actors")
        item["hotspots"] = parent_hotspots
        item["protected_refs"] = sorted(
            ref["ref"] for ref in graph.protected_refs()
            if ref.get("cell") == cell.get("edid"))
        cells.append(item)
    cells.sort(key=lambda item: (
        str(item.get("world") or ""), as_int(item.get("gx")),
        as_int(item.get("gy")), str(item.get("edid") or "").lower()))

    report = {
        "tool_version": LOCATION_VERSION,
        "schema_version": REPORT_SCHEMA_VERSION,
        "tool": TOOL_NAME,
        "location": graph.location,
        "kind": graph.kind,
        "source_sha256": dict(graph.source_sha256),
        "graph_sha256": graph.graph_hash(),
        "budget": budget,
        "measured": measured,
        "hotspots": hotspots,
        "status": status,
        "failures": failures,
        "cells": cells,
        "recommendations": _recommendations(
            hotspots, measured, budget, graph.cells),
        "manual_review": _manual_review(graph, measured, budget),
        "notes": [
            "Geometry is static placement data; actors and effects are "
            "estimated separately.",
            "Measured here means 'measured from the deterministic graph', not "
            "hardware profiling. Hardware perf_report is final.",
        ],
    }
    return report


def write_report(report: dict, path: str) -> str:
    return write_json(report, path)


def report_sha256(report: dict) -> str:
    from .util import sha256_json
    return sha256_json(report)
