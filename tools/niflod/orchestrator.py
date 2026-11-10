"""Deterministic orchestrator: classify -> plan -> candidates -> validate.

The external AI is optional. This module implements the same loop with explicit
rules, metrics critics, hard limits and a manual-review queue, so a folder can be
processed unattended. If a recipe and its output hash already match the source,
the asset is skipped without rerunning candidate generation.

Outputs per run::

    orchestrator_report.json
    decisions/<asset_id>.json
    recipes/<asset_id>.json
    optimized/<asset_id>.nif
    manual_review.json
"""

from __future__ import annotations

import hashlib
import json
import os
import time

from .exporter import export_model
from .importer import import_nif
from .metrics import metrics_report
from .model import sha256_file
from .optimizer import SimplifySettings, simplify_model
from .planner import plan_asset
from .recipes import (RecipeMismatch, apply_recipe, asset_id, load_profile,
                      make_recipe)
from .validator import ValidationLimits, validate, validate_exported

CLASSES = ("static_prop", "building", "clutter", "foliage", "weapon",
           "character")
KEYWORDS = (
    ("foliage", ("tree", "bush", "leaf", "leaves", "grass", "plant", "shrub",
                 "vine")),
    ("weapon", ("weapon", "gun", "rifle", "pistol", "knife", "sword", "ammo")),
    ("building", ("building", "house", "wall", "door", "window", "roof",
                  "store", "shack", "ruin")),
    ("clutter", ("clutter", "can", "bottle", "cup", "box", "crate", "plate",
                 "jar", "tool")),
    ("character", ("character", "npc", "creature", "actor", "head", "body")),
)


class OrchestratorError(Exception):
    pass


def classify_asset(path: str, model=None) -> dict:
    name = os.path.basename(path).lower()
    chosen = "static_prop"
    evidence = []
    for category, words in KEYWORDS:
        hits = [word for word in words if word in name]
        if hits:
            chosen = category
            evidence = hits
            break
    if model is not None:
        if model.metadata.get("skinned"):
            return {"classification": "character",
                    "evidence": ["NiSkinInstance/NiSkinPartition"],
                    "deterministic": True}
        if chosen == "static_prop":
            if model.material_count >= 4:
                chosen = "building"
                evidence = [f"{model.material_count} material batches"]
            elif model.triangle_count <= 200:
                chosen = "clutter"
                evidence = [f"{model.triangle_count} triangles"]
    return {"classification": chosen, "evidence": evidence,
            "deterministic": True}


def _limits(profile: dict) -> ValidationLimits:
    validation = profile.get("validation") or {}
    return ValidationLimits(
        max_silhouette_error=float(
            validation.get("max_silhouette_error", 0.03)),
        max_normal_error=float(validation.get("max_normal_error", 0.08)),
        max_uv_error=float(validation.get("max_uv_error", 0.001)),
        max_material_changes=int(
            validation.get("max_material_changes", 0)),
        max_bbox_error=float(validation.get("max_bbox_error", 0.005)),
        max_hole_edges=int(validation.get("max_hole_edges", 0)),
        min_triangle_reduction=float(
            validation.get("min_triangle_reduction", 0.0)),
    )


def _recipe_output(recipe: dict, optimized_dir: str) -> str | None:
    asset = recipe.get("asset_id")
    if asset:
        path = os.path.join(optimized_dir, f"{asset}.nif")
        if os.path.isfile(path):
            return path
    source = recipe.get("source")
    if source:
        path = os.path.join(optimized_dir, os.path.basename(source))
        if os.path.isfile(path):
            return path
    return None


def _reusable(recipe_path: str, source_sha: str,
              optimized_dir: str) -> dict | None:
    if not os.path.isfile(recipe_path):
        return None
    try:
        with open(recipe_path, "r", encoding="utf-8") as f:
            recipe = json.load(f)
    except (OSError, ValueError):
        return None
    if recipe.get("source_sha256") != source_sha:
        return None
    output = _recipe_output(recipe, optimized_dir)
    expected = (recipe.get("result") or {}).get("output_sha256")
    if not output or not expected:
        return None
    try:
        if sha256_file(output) != expected:
            return None
    except OSError:
        return None
    return {"recipe": recipe_path, "output": output}


def _candidate(path: str, model, source_path: str, profile: dict,
               ratio: float, out_path: str, game: str = "") -> dict:
    settings = SimplifySettings.from_dict({
        **profile, "target_ratio": float(ratio),
        "target_triangles": None, "preserve_bbox": True,
        "protect_regions": tuple(profile.get("protect_regions") or ()),
    })
    optimized, stats = simplify_model(model, settings)
    metrics = metrics_report(model, optimized)
    limits = _limits(profile)
    validation = validate(model, optimized, metrics, limits=limits,
                          source_path=source_path)
    export_info = None
    export_validation = None
    if validation["status"] == "passed":
        export_info = export_model(optimized, source_path, out_path)
        export_validation = validate_exported(out_path, optimized, limits)
    status = "passed"
    if validation["status"] != "passed":
        status = "validation_failed"
    elif export_validation and export_validation["status"] != "passed":
        status = "export_failed"
    return {
        "ratio": float(ratio),
        "status": status,
        "triangles": optimized.triangle_count,
        "triangle_reduction": metrics.get("triangle_reduction", 0.0),
        "metrics": metrics,
        "validation": validation,
        "export": export_info,
        "export_validation": export_validation,
        "model": optimized,
        "stats": stats,
        "output": out_path if export_info else None,
    }


def _write_json(obj, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
    return path


def run_orchestrator(paths, out_dir: str, profile_name: str = "static_prop",
                     ratios=(0.5, 0.3), max_assets: int = 20,
                     time_limit_s: float | None = None,
                     game: str = "", allow_character: bool = False) -> dict:
    started = time.monotonic()
    profile = load_profile(profile_name)
    files = []
    for item in paths:
        if os.path.isdir(item):
            for root, _dirs, names in os.walk(item):
                for name in names:
                    if name.lower().endswith(".nif"):
                        files.append(os.path.join(root, name))
        elif os.path.isfile(item) and item.lower().endswith(".nif"):
            files.append(item)
    files = sorted(set(os.path.abspath(path) for path in files))[:max_assets]
    os.makedirs(out_dir, exist_ok=True)
    dirs = {name: os.path.join(out_dir, name)
            for name in ("decisions", "recipes", "optimized", "candidates")}
    for directory in dirs.values():
        os.makedirs(directory, exist_ok=True)
    results = []
    manual_review = []
    for path in files:
        if time_limit_s is not None and time.monotonic() - started > time_limit_s:
            manual_review.append({"path": path, "reason": "time limit reached"})
            results.append({"path": path, "status": "timeout"})
            continue
        try:
            sha = sha256_file(path)
            classification = classify_asset(path)
            if (classification["classification"] == "character"
                    and not allow_character):
                manual_review.append({
                    "path": path,
                    "reason": "character assets need skinning-aware LOD; "
                              "use character-lod policy or --allow-character",
                })
                results.append({"path": path, "status": "manual_review",
                                "classification": classification})
                continue
            model = import_nif(path, game=game, allow_skinned=True)
            classification = classify_asset(path, model)
            if (classification["classification"] == "character"
                    and not allow_character):
                manual_review.append({
                    "path": path,
                    "reason": "character assets need skinning-aware LOD; "
                              "use character-lod policy or --allow-character",
                })
                results.append({"path": path, "status": "manual_review",
                                "classification": classification})
                continue
            plan = plan_asset(model, {**profile,
                                      "classification":
                                      classification["classification"]})
            asset = asset_id(path, sha)
            recipe_path = os.path.join(dirs["recipes"], f"{asset}.json")
            output_path = os.path.join(dirs["optimized"], f"{asset}.nif")
            reused = _reusable(recipe_path, sha, dirs["optimized"])
            if reused:
                results.append({
                    "path": path, "asset_id": asset, "status": "reused",
                    "classification": classification,
                    "recipe": recipe_path, "output": reused["output"],
                })
                continue
            candidates = []
            for index, ratio in enumerate(ratios):
                if (time_limit_s is not None
                        and time.monotonic() - started > time_limit_s):
                    break
                candidate_path = os.path.join(
                    dirs["candidates"], f"{asset}_c{index}.nif")
                result = _candidate(path, model, path, profile,
                                    float(ratio), candidate_path, game=game)
                result.pop("model", None)
                candidates.append(result)
            passed = [c for c in candidates if c["status"] == "passed"]
            chosen = (min(passed, key=lambda c: (c["triangles"], c["ratio"]))
                      if passed else None)
            decision = {
                "asset_id": asset,
                "source": os.path.abspath(path),
                "source_sha256": sha,
                "classification": classification,
                "plan": plan,
                "candidates": candidates,
                "chosen": chosen["ratio"] if chosen else None,
                "review": {"status": "auto" if chosen else "needs_review",
                           "author": "orchestrator"},
            }
            _write_json(decision,
                        os.path.join(dirs["decisions"], f"{asset}.json"))
            if chosen is None:
                reasons = []
                for candidate in candidates:
                    validation = candidate.get("validation") or {}
                    failed = validation.get("errors") or validation.get("failed")
                    if failed:
                        reasons.extend(failed)
                manual_review.append({
                    "path": path,
                    "reason": ("no candidate passed validation: "
                               + ", ".join(sorted(set(reasons)) or
                                          ["unknown failure"])),
                    "decision": os.path.join(dirs["decisions"], f"{asset}.json"),
                })
                results.append({"path": path, "asset_id": asset,
                                "status": "manual_review",
                                "classification": classification,
                                "candidates": candidates})
                continue
            review = {"status": "approved", "author": "orchestrator",
                      "notes": "selected lowest triangle count that passed "
                               "the metric and reimport critics"}
            recipe = make_recipe(
                import_nif(path, game=game),
                classification["classification"], profile,
                [{"type": "simplify",
                  "settings": {"target_ratio": chosen["ratio"]}}],
                chosen["metrics"], chosen["validation"], review=review,
                game=game, notes="generated by deterministic orchestrator")
            recipe["result"]["output_sha256"] = sha256_file(chosen["output"])
            recipe["decision"] = {
                "history": [{"ratio": c["ratio"], "status": c["status"],
                             "triangles": c["triangles"],
                             "reduction": c["triangle_reduction"]}
                            for c in candidates],
                "chosen": chosen["ratio"],
            }
            _write_json(recipe, recipe_path)
            final_output = os.path.join(dirs["optimized"], f"{asset}.nif")
            if os.path.abspath(chosen["output"]) != os.path.abspath(final_output):
                os.replace(chosen["output"], final_output)
            results.append({
                "path": path, "asset_id": asset, "status": "optimized",
                "classification": classification,
                "recipe": recipe_path, "output": final_output,
                "ratio": chosen["ratio"],
                "triangles": chosen["triangles"],
                "triangle_reduction": chosen["triangle_reduction"],
                "candidates": candidates,
            })
        except Exception as exc:  # noqa: BLE001
            manual_review.append({"path": path, "reason": str(exc)})
            results.append({"path": path, "status": "error",
                            "error": str(exc)})
    report = {
        "status": "ok",
        "profile": profile_name,
        "inputs": [os.path.abspath(p) for p in paths],
        "out": os.path.abspath(out_dir),
        "assets": results,
        "summary": {
            "assets": len(results),
            "optimized": sum(1 for r in results if r["status"] == "optimized"),
            "reused": sum(1 for r in results if r["status"] == "reused"),
            "manual_review": len(manual_review),
            "errors": sum(1 for r in results if r["status"] == "error"),
            "time_s": time.monotonic() - started,
            "ai_calls": 0,
            "candidate_evaluations": sum(
                len(r.get("candidates") or []) for r in results),
        },
        "manual_review": manual_review,
        "limits": {"max_assets": max_assets, "time_limit_s": time_limit_s,
                   "ratios": [float(r) for r in ratios]},
        "artifacts": {name: directory for name, directory in dirs.items()},
    }
    _write_json(report, os.path.join(out_dir, "orchestrator_report.json"))
    _write_json(manual_review, os.path.join(out_dir, "manual_review.json"))
    return report
