"""Reproducible optimization recipes.

A recipe is the portable artifact: profiles are shared defaults, a recipe keeps
the exact operations/weights for one asset. Applying a recipe is deterministic
and never invokes the agent. A source hash mismatch is a hard error: a similar
looking but different mesh must not be silently optimized with someone else's
recipe.
"""

from __future__ import annotations

import json
import os
import shutil

from . import RECIPE_VERSION, TOOL_VERSION
from .exporter import export_model
from .model import Model, sha256_file
from .optimizer import (SimplifySettings, optimize_vertex_cache,
                        simplify_model)
from .recipe_schema import (RecipeSchemaError, normalize_review,
                            validate_recipe)
from .validator import ValidationLimits, validate, validate_exported

PROFILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "profiles")


class RecipeError(Exception):
    pass


class RecipeMismatch(RecipeError):
    pass


def list_profiles() -> list[str]:
    if not os.path.isdir(PROFILES_DIR):
        return []
    return sorted(name[:-5] for name in os.listdir(PROFILES_DIR)
                  if name.endswith(".json"))


def load_profile(name: str = "static_prop") -> dict:
    path = os.path.join(PROFILES_DIR, f"{name}.json")
    if not os.path.isfile(path):
        raise RecipeError(f"unknown profile {name!r} (have: "
                          + ", ".join(list_profiles()) + ")")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def asset_id(source_path: str, source_sha256: str) -> str:
    stem = os.path.splitext(os.path.basename(source_path))[0].lower()
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in stem)
    return f"{safe}_{source_sha256[:8]}"


def _settings_from_operation(op: dict, profile: dict,
                             ratio: float | None = None,
                             weight_scale: float = 1.0) -> SimplifySettings:
    src = dict(profile)
    src.update(op.get("settings", {}))
    src["protect_regions"] = tuple(src.get("protect_regions") or ())
    if ratio is not None:
        src["target_ratio"] = ratio
        src["target_triangles"] = None
    for key in ("silhouette_weight", "normal_weight", "uv_weight",
                "material_boundary_weight", "color_weight"):
        if key in src and src[key] is not None:
            src[key] = float(src[key]) * weight_scale
    return SimplifySettings.from_dict(src)


def settings_from_profile(profile: dict, ratio: float,
                          weight_scale: float = 1.0,
                          protect_regions=None,
                          protect_boxes=None) -> SimplifySettings:
    src = dict(profile)
    src["target_ratio"] = ratio
    src["target_triangles"] = None
    for key in ("silhouette_weight", "normal_weight", "uv_weight",
                "material_boundary_weight", "color_weight"):
        if key in src and src[key] is not None:
            src[key] = float(src[key]) * weight_scale
    if protect_regions is not None:
        src["protect_regions"] = tuple(protect_regions)
    else:
        src["protect_regions"] = tuple(src.get("protect_regions") or ())
    if protect_boxes is not None:
        src["protect_boxes"] = tuple(
            tuple(float(v) for v in box) for box in protect_boxes)
    return SimplifySettings.from_dict(src)


def _apply_operations(model: Model, operations: list[dict]) -> tuple[Model, list]:
    current = model.clone()
    log = []
    pending_protect: list[str] = []
    for op in operations:
        kind = op.get("type")
        settings = op.get("settings", {}) or {}
        if kind == "protect_region":
            region = op.get("region") or settings.get("region")
            if region:
                pending_protect.append(region)
            log.append({"type": kind, "region": region, "status": "pending"})
        elif kind == "simplify":
            merged = dict(settings)
            if pending_protect:
                merged["protect_regions"] = list(
                    dict.fromkeys(list(merged.get("protect_regions") or [])
                                  + pending_protect))
                pending_protect = []
            current, stats = simplify_model(
                current, SimplifySettings.from_dict(merged))
            log.append({"type": kind, "settings": merged,
                        "status": "applied", "stats": stats})
        elif kind == "optimize_vertex_cache":
            current, stats = optimize_vertex_cache(
                current, int(settings.get("cache_size", 16)))
            log.append({"type": kind, "settings": settings,
                        "status": "applied", "stats": stats})
        elif kind == "atlas_uv":
            from .atlas_uv import apply_atlas_uv
            params = dict(settings)
            params.update({k: v for k, v in op.items()
                           if k not in ("type", "settings", "status")})
            current, stats = apply_atlas_uv(current, params)
            log.append({"type": kind, "settings": params,
                        "status": "applied", "stats": stats})
        elif kind == "merge_materials":
            from .atlas_uv import merge_materials
            params = dict(settings)
            params.update({k: v for k, v in op.items()
                           if k not in ("type", "settings", "status")})
            current, stats = merge_materials(current, params)
            log.append({"type": kind, "settings": params,
                        "status": "applied", "stats": stats})
        elif kind == "simplify_collision":
            from .collision_write import apply_collision_settings
            current, stats = apply_collision_settings(current, op)
            log.append({"type": kind, "settings": stats["settings"],
                        "status": "pending_export", "stats": stats})
        elif kind == "remove_hidden_geometry":
            log.append({"type": kind, "settings": settings,
                        "status": "skipped",
                        "reason": "hidden-geometry pass is not enabled in v1"})
        else:
            log.append({"type": kind, "status": "skipped",
                        "reason": "unknown operation"})
    return current, log


def make_recipe(model: Model, classification: str, profile: dict,
                operations: list[dict], metrics: dict, validation: dict,
                review: dict | None = None, game: str = "",
                platform: str = "New 3DS", notes: str = "",
                lod_policy: dict | None = None) -> dict:
    lods = []
    for i, ratio in enumerate(profile.get("lod_ratios", [1.0, 0.5, 0.2, 0.08])):
        lods.append({
            "name": f"LOD{i}",
            "ratio": float(ratio),
            "screen_error_limit": [0.0, 0.01, 0.03, 0.07][min(i, 3)],
        })
    recipe = {
        "kind": "model",
        "recipe_version": RECIPE_VERSION,
        "asset_id": asset_id(model.source_path, model.source_sha256),
        "source": os.path.basename(model.source_path),
        "source_sha256": model.source_sha256,
        "normalized_asset_hash": model.hash_normalized(),
        "normalized_mesh_hash": model.hash_normalized(),
        "game": game or model.game,
        "platform": platform,
        "tool_version": TOOL_VERSION,
        "optimizer": "qem_attribute_aware",
        "profile": profile.get("name", "default"),
        "profile_version": profile.get("version", 1),
        "classification": classification,
        "operations": operations,
        "lods": lods,
        "validation": {
            **(profile.get("validation") or {}),
            "require_game_test": True,
        },
        "result": {
            "triangles_before": metrics.get("triangles_before"),
            "triangles_after": metrics.get("triangles_after"),
            "triangle_reduction": metrics.get("triangle_reduction"),
            "vertices_after": metrics.get("vertices_after"),
            "silhouette_error": metrics.get("silhouette_error"),
            "normal_error": metrics.get("normal_error"),
            "uv_error": metrics.get("uv_error"),
            "material_changes": metrics.get("material_changes"),
            "bounding_box_error": metrics.get("bounding_box_error"),
            "output_sha256": metrics.get("output_sha256", ""),
        },
        "validation_result": validation,
        "review": normalize_review(review or {
            "status": "pending",
            "author": "",
            "notes": notes,
        }),
        "created": _now(),
    }
    if lod_policy:
        from .lod import update_recipe_lods
        update_recipe_lods(recipe, lod_policy)
    return recipe


def _now() -> str:
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).isoformat(
        timespec="seconds")


def recipe_hash(recipe: dict) -> str:
    import hashlib
    payload = json.dumps(recipe, sort_keys=True, ensure_ascii=False).encode()
    return hashlib.sha256(payload).hexdigest()


def _check_source(recipe: dict, source_path: str) -> None:
    expected = recipe.get("source_sha256")
    if not expected:
        raise RecipeError("recipe has no source_sha256")
    actual = sha256_file(source_path)
    if actual != expected:
        raise RecipeMismatch(
            "Source asset does not match recipe.\n"
            "AI re-analysis or manual review is required.")
    normalized = recipe.get("normalized_mesh_hash")
    if normalized:
        # The importer computes the same hash; apply_recipe checks it after import.
        pass


def version_warnings(recipe: dict) -> list[str]:
    warnings = []
    if recipe.get("recipe_version") != RECIPE_VERSION:
        warnings.append(
            f"Recipe format {recipe.get('recipe_version')} differs from "
            f"current {RECIPE_VERSION}; revalidation recommended.")
    if recipe.get("tool_version") != TOOL_VERSION:
        warnings.append(
            f"Recipe created with optimizer {recipe.get('tool_version')}. "
            f"Current optimizer is {TOOL_VERSION}. Revalidation recommended.")
    return warnings


def apply_recipe(model: Model, recipe: dict, source_path: str | None = None,
                 check_hash: bool = True) -> tuple[Model, dict]:
    schema = validate_recipe(recipe, kind="model")
    if schema["errors"]:
        raise RecipeSchemaError(
            "invalid model recipe: " + "; ".join(schema["errors"]))
    warnings = version_warnings(recipe) + schema["warnings"]
    if source_path and check_hash:
        _check_source(recipe, source_path)
    if check_hash and recipe.get("source_sha256"):
        if model.source_sha256 != recipe["source_sha256"]:
            raise RecipeMismatch(
                "Source asset does not match recipe.\n"
                "AI re-analysis or manual review is required.")
    optimized, log = _apply_operations(model, recipe.get("operations", []))
    if recipe.get("normalized_mesh_hash") and check_hash:
        # Normalized hash describes the source, not the result.
        if model.hash_normalized() != recipe["normalized_mesh_hash"]:
            raise RecipeMismatch(
                "Normalized mesh does not match recipe.\n"
                "AI re-analysis or manual review is required.")
    elif recipe.get("normalized_asset_hash") and check_hash:
        if model.hash_normalized() != recipe["normalized_asset_hash"]:
            raise RecipeMismatch(
                "Normalized mesh does not match recipe.\n"
                "AI re-analysis or manual review is required.")
    return optimized, {"operations": log, "warnings": warnings,
                       "recipe_hash": recipe_hash(recipe),
                       "schema": schema}


def apply_recipe_file(source_path: str, recipe_path: str, out_dir: str,
                      game: str = "", write_recipe_copy: bool = True) -> dict:
    from .importer import import_nif

    with open(recipe_path, "r", encoding="utf-8") as f:
        recipe = json.load(f)
    model = import_nif(source_path, game=game)
    optimized, info = apply_recipe(model, recipe, source_path=source_path)
    os.makedirs(out_dir, exist_ok=True)
    out_nif = os.path.join(out_dir, os.path.basename(source_path))
    export = export_model(optimized, source_path, out_nif)
    export_info = validate_exported(out_nif, optimized)
    output_sha = sha256_file(out_nif)
    expected = (recipe.get("result") or {}).get("output_sha256")
    if expected:
        if output_sha != expected:
            info["warnings"].append(
                "Output hash differs from the recipe; revalidation recommended.")
        else:
            info["output_match"] = True
    if write_recipe_copy:
        shutil.copyfile(recipe_path, os.path.join(out_dir, "recipe.json"))
    report = {
        "status": "passed" if export_info["status"] == "passed" else "failed",
        "recipe_id": recipe.get("asset_id"),
        "source_match": True,
        "output_match": output_sha == expected if expected else None,
        "output": export,
        "output_sha256": output_sha,
        "export_validation": export_info,
        "recipe": info,
        "errors": list(export_info.get("errors") or []),
        "warnings": info.get("warnings", []),
    }
    with open(os.path.join(out_dir, "optimization_report.json"), "w",
              encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    return report


def verify_recipe(source_path: str, recipe_path: str, out_dir: str | None = None,
                  game: str = "") -> dict:
    import tempfile
    from .importer import import_nif

    with open(recipe_path, "r", encoding="utf-8") as f:
        recipe = json.load(f)
    result = {
        "status": "failed",
        "recipe_id": recipe.get("asset_id"),
        "source_match": False,
        "output_match": None,
        "errors": [],
        "warnings": version_warnings(recipe),
    }
    try:
        _check_source(recipe, source_path)
        result["source_match"] = True
        model = import_nif(source_path, game=game)
        optimized, info = apply_recipe(model, recipe, source_path=source_path)
        if out_dir is None:
            out_dir = tempfile.mkdtemp(prefix="niflod-verify-")
        os.makedirs(out_dir, exist_ok=True)
        out_nif = os.path.join(out_dir, os.path.basename(source_path))
        export_model(optimized, source_path, out_nif)
        result["output_sha256"] = sha256_file(out_nif)
        expected = (recipe.get("result") or {}).get("output_sha256")
        if expected:
            result["output_match"] = result["output_sha256"] == expected
            if not result["output_match"]:
                result["warnings"].append(
                    "Output hash differs from the recipe; revalidation recommended.")
        result["export_validation"] = validate_exported(out_nif, optimized)
        result["errors"] = list(
            result["export_validation"].get("errors") or [])
        result["status"] = ("passed"
                            if result["export_validation"]["status"] == "passed"
                            and result["output_match"] is not False
                            else "failed")
        result["output"] = out_nif
        result["recipe"] = info
    except RecipeMismatch as exc:
        result["error"] = str(exc)
        result["errors"].append(str(exc))
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)
        result["errors"].append(str(exc))
    return result


def export_lods(source_path: str, recipe_path: str, out_dir: str,
                game: str = "") -> dict:
    """Apply the recipe at each LOD ratio; LOD0 is a byte copy of the source."""
    from .importer import import_nif

    with open(recipe_path, "r", encoding="utf-8") as f:
        recipe = json.load(f)
    schema = validate_recipe(recipe, kind="model")
    if schema["errors"]:
        raise RecipeSchemaError(
            "invalid model recipe: " + "; ".join(schema["errors"]))
    _check_source(recipe, source_path)
    model = import_nif(source_path, game=game)
    profile = load_profile(recipe.get("profile", "default"))
    ops = recipe.get("operations", [])
    base = next((op for op in reversed(ops) if op.get("type") == "simplify"), {})
    settings_dict = dict(base.get("settings", {}))
    cache_ops = [op for op in ops if op.get("type") == "optimize_vertex_cache"]
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(source_path))[0]
    outputs = []
    for lod in recipe.get("lods", []):
        name = lod.get("name", "LOD")
        ratio = float(lod.get("ratio", 1.0))
        out_nif = os.path.join(out_dir, f"{stem}_{name.lower()}.nif")
        if ratio >= 0.999:
            shutil.copyfile(source_path, out_nif)
            outputs.append({"name": name, "ratio": ratio, "output": out_nif,
                            "mode": "source copy",
                            "enter_px": lod.get("enter_px"),
                            "exit_px": lod.get("exit_px"),
                            "min_distance": lod.get("min_distance"),
                            "max_distance": lod.get("max_distance")})
            continue
        settings = dict(settings_dict)
        settings["target_ratio"] = ratio
        settings["target_triangles"] = None
        current, stats = simplify_model(model, SimplifySettings.from_dict(settings))
        for op in cache_ops:
            current, _ = optimize_vertex_cache(
                current, int((op.get("settings") or {}).get("cache_size", 16)))
        export_model(current, source_path, out_nif)
        check = validate_exported(out_nif, current)
        outputs.append({"name": name, "ratio": ratio, "output": out_nif,
                        "triangles": current.triangle_count,
                        "status": check["status"], "stats": stats,
                        "enter_px": lod.get("enter_px"),
                        "exit_px": lod.get("exit_px"),
                        "min_distance": lod.get("min_distance"),
                        "max_distance": lod.get("max_distance"),
                        "screen_error_limit": lod.get("screen_error_limit")})
    report = {
        "asset_id": recipe.get("asset_id"),
        "source": os.path.abspath(source_path),
        "outputs": outputs,
        "warnings": version_warnings(recipe) + schema["warnings"],
    }
    with open(os.path.join(out_dir, "lod_report.json"), "w",
              encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    return report
