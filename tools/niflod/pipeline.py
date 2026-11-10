"""One-shot deterministic batch pipeline.

``asset-tool pipeline`` chains the existing stages:

    scan -> profile -> hottest candidates -> optimize -> validate -> report

The AI stays external: candidate generation only renders/measures variants and
optimization only applies recipes whose source hash matches. Every stage writes
its usual JSON artifact so individual commands can be rerun in isolation.
"""

from __future__ import annotations

import json
import os

from .asset_graph import save_graph, scan_assets, summary
from .profiling import profile_graph, save_profile
from .recipes import load_profile


def _totals(profile: dict) -> dict:
    return profile.get("totals", {}) if profile else {}


def _savings(before: dict, after: dict) -> dict:
    before, after = _totals(before), _totals(after)
    keys = ("triangles", "vertices", "draw_calls", "texture_bytes",
            "texture_vram", "collision_triangles",
            "estimated_streaming_bytes")
    out = {}
    for key in keys:
        old = int(before.get(key, 0) or 0)
        new = int(after.get(key, 0) or 0)
        out[key] = {
            "before": old,
            "after": new,
            "delta": new - old,
            "saved": old - new,
            "ratio": ((old - new) / old) if old else 0.0,
        }
    return out


def _hot_models(profile: dict, nodes: dict, limit: int) -> list[str]:
    """Pick local model paths from the profile hotspots, deterministically."""
    hotspots = profile.get("hotspots", {})
    picked = []
    seen = set()
    for key in ("triangles", "draw_calls", "texture_vram", "collision"):
        for item in hotspots.get(key, []):
            node_id = item.get("id")
            if node_id in seen:
                continue
            node = nodes.get(node_id)
            if not node or node.get("kind") != "model" or not node.get("abs_path"):
                continue
            seen.add(node_id)
            picked.append(node["abs_path"])
            if len(picked) >= limit:
                return picked
    return picked


def _json_write(obj, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
    return path


def run_pipeline(inputs, out: str, game: str = "", profile: str = "static_prop",
                 include_bsa: bool = False, hash_bsa: bool = False,
                 hash_files: bool = True, jobs: int = 1,
                 recipes_dir: str | None = None, limit: int = 5,
                 ratios=None, scales=None, size: int = 384,
                 skip_candidates: bool = False, dry_run: bool = False,
                 backup: bool = False, use_cache: bool = True) -> dict:
    from .asset_tool import (build_report, generate_candidates,
                             optimize_inputs, validate_inputs)

    os.makedirs(out, exist_ok=True)
    graph_path = os.path.join(out, "asset_graph.json")
    profile_path = os.path.join(out, "profile_report.json")
    cache_path = (os.path.join(out, "asset_graph_cache.json")
                  if use_cache else None)
    stages = {}

    graph = scan_assets(inputs, game=game, hash_files=hash_files,
                        include_bsa=include_bsa, hash_bsa=hash_bsa,
                        cache_path=cache_path, jobs=jobs)
    save_graph(graph, graph_path)
    stages["scan"] = {
        "status": "ok",
        "counts": graph["counts"],
        "sources": graph.get("sources", {}),
        "artifact": graph_path,
    }

    profile_report = profile_graph(graph, load_profile(profile))
    save_profile(profile_report, profile_path)
    stages["profile"] = {
        "status": "ok",
        "totals": profile_report["totals"],
        "manual_review": len(profile_report.get("manual_review", [])),
        "artifact": profile_path,
    }

    manual_review = list(profile_report.get("manual_review", []))
    bsa_models = [n for n in graph["nodes"].values()
                  if n.get("kind") == "model"
                  and (n.get("source") or {}).get("type") == "bsa"]
    if bsa_models:
        manual_review.append({
            "path": graph.get("root", ""),
            "reason": (f"{len(bsa_models)} model(s) live only in BSA archives; "
                       "extract them to a working folder before optimizing"),
        })

    candidates = None
    selected = []
    if dry_run:
        stages["candidates"] = {"status": "skipped", "reason": "dry run"}
    elif skip_candidates:
        stages["candidates"] = {"status": "skipped", "reason": "requested"}
    else:
        selected = _hot_models(profile_report, graph.get("nodes", {}), limit)
        if not selected:
            stages["candidates"] = {"status": "skipped",
                                    "reason": "no local hot models"}
        else:
            candidates = generate_candidates(
                selected, os.path.join(out, "candidates"), game=game,
                profile=profile, ratios=ratios, scales=scales, limit=limit,
                size=size)
            stages["candidates"] = {
                "status": "ok",
                "assets": selected,
                "candidates": candidates.get("candidates", 0),
                "artifact": os.path.join(out, "candidates", "candidates.json"),
            }

    optimize = None
    optimized_dir = os.path.join(out, "optimized")
    if recipes_dir:
        optimize = optimize_inputs(
            inputs, recipes_dir, optimized_dir, game=game, dry_run=dry_run,
            backup=backup, jobs=jobs)
        stages["optimize"] = {
            "status": "dry_run" if dry_run else "ok",
            "planned": optimize.get("planned", 0),
            "applied": optimize.get("applied", 0),
            "disk_saving": optimize.get("disk_saving", 0.0),
            "manual_review": len(optimize.get("manual_review", [])),
            "artifact": None if dry_run else os.path.join(
                optimized_dir, "optimize_report.json"),
        }
        manual_review.extend(optimize.get("manual_review", []))
    else:
        stages["optimize"] = {"status": "skipped", "reason": "no --recipes"}

    savings = None
    validation = None
    if (optimize and optimize.get("applied") and not dry_run
            and os.path.isdir(optimized_dir)):
        optimized_graph = scan_assets([optimized_dir], game=game,
                                      hash_files=True, cache_path=None,
                                      jobs=jobs)
        optimized_profile = profile_graph(
            optimized_graph, load_profile(profile))
        optimized_profile_path = os.path.join(out, "profile_optimized.json")
        save_profile(optimized_profile, optimized_profile_path)
        optimized_graph_path = os.path.join(out, "asset_graph_optimized.json")
        save_graph(optimized_graph, optimized_graph_path)
        savings = _savings(profile_report, optimized_profile)
        stages["savings"] = {
            "status": "ok",
            "artifact": optimized_profile_path,
            "graph": optimized_graph_path,
        }
        validation = validate_inputs(
            [optimized_dir], recipes_dir, os.path.join(out, "validation"))
        manual_review.extend(validation.get("manual_review", []))
        stages["validate"] = {
            "status": "ok",
            "processed": validation["processed"],
            "recipe_matches": validation["recipe_matches"],
            "manual_review": len(validation["manual_review"]),
            "artifact": os.path.join(out, "validation",
                                     "validation_report.json"),
        }
    else:
        stages["validate"] = {
            "status": "skipped",
            "reason": ("dry run" if dry_run else
                       "no optimized outputs (pass --recipes)"),
        }

    report = build_report(out, os.path.join(out, "report"))
    deduped = []
    for item in manual_review:
        if item not in deduped:
            deduped.append(item)
    pipeline_report = {
        "status": "ok",
        "game": game,
        "inputs": [os.path.abspath(p) for p in inputs],
        "out": os.path.abspath(out),
        "profile": profile,
        "dry_run": dry_run,
        "graph": summary(graph),
        "stages": stages,
        "savings": savings,
        "stale_recipes": (optimize or {}).get("stale_recipes", []),
        "manual_review": deduped,
        "report": report.get("profile", {}).get("totals", {}),
        "artifacts": {
            "graph": graph_path,
            "profile": profile_path,
            "report": os.path.join(out, "report", "index.html"),
            "pipeline": os.path.join(out, "pipeline_report.json"),
        },
    }
    _json_write(pipeline_report, os.path.join(out, "pipeline_report.json"))
    return pipeline_report
