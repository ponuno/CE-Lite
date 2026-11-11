"""Recipe authoring, provenance and portable pack export.

The recipe writer is the only place that turns an AI decision plus
deterministic evidence into a recipe.  It rejects absolute paths, missing
hashes, unknown operations in strict mode, failed hard checks, output-hash
mismatches and destructive skinned edits.
"""

from __future__ import annotations

import json
import os
import shutil

from . import AUTHOR_VERSION
from .schemas import (AuthorSchemaError, RECIPE_STATES, canonical_json,
                      has_absolute_path, is_sha256, sha256_json,
                      transition_recipe_state)

KNOWN_OPERATIONS = (
    "simplify",
    "optimize_vertex_cache",
    "atlas_uv",
    "merge_materials",
    "remove_hidden_geometry",
    "simplify_collision",
    "protect_region",
    "resize",
    "generate_mipmaps",
    "compress",
    "renormalize_normals",
)

DESTRUCTIVE_OPERATIONS = (
    "simplify",
    "optimize_vertex_cache",
    "atlas_uv",
    "merge_materials",
    "simplify_collision",
)


class RecipeWriteError(RuntimeError):
    pass


def _sha256_file(path: str) -> str:
    import hashlib

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _now() -> str:
    import datetime

    return datetime.datetime.now(datetime.timezone.utc).isoformat(
        timespec="seconds")


def provenance_block(*, request: dict | None, call: dict | None,
                     candidate: dict | None, policy: dict | None,
                     evidence_hash: str = "", author: str = "") -> dict:
    """Record everything needed to reproduce and audit one decision."""
    return {
        "tool_version": AUTHOR_VERSION,
        "created": _now(),
        "author": author,
        "source_sha256": (request or {}).get("source_sha256", ""),
        "normalized_asset_hash": (request or {}).get(
            "normalized_asset_hash", ""),
        "target": (request or {}).get("target") or {},
        "candidate_id": (candidate or {}).get("candidate_id"),
        "profile": (policy or {}).get("profile"),
        "category": (policy or {}).get("category"),
        "protected_regions": (policy or {}).get("protected_regions", []),
        "evidence_sha256": evidence_hash,
        "ai": {
            "provider": (call or {}).get("provider", ""),
            "model": (call or {}).get("model", ""),
            "prompt_version": (call or {}).get("prompt_version", ""),
            "request_sha256": (call or {}).get("request_sha256", ""),
            "response_sha256": (call or {}).get("response_sha256", ""),
            "used": bool(call and call.get("ok")),
        },
    }


def make_author_recipe(*, asset_id: str, kind: str, source: str,
                       source_sha256: str, normalized_asset_hash: str,
                       game: str, platform: str, policy: dict,
                       operations: list[dict], metrics: dict,
                       validation: dict, regions: list[dict],
                       provenance: dict, candidate_id: str = "",
                       output_sha256: str = "", state: str = "generated",
                       review_actor: str = "", semantic: str = "",
                       text_regions=None, source_resolution=None,
                       output_extension: str = "") -> dict:
    """Build a schema-compatible recipe with authoring provenance."""
    if kind not in ("model", "texture"):
        raise RecipeWriteError(f"unsupported recipe kind {kind!r}")
    if not is_sha256(source_sha256):
        raise RecipeWriteError("source_sha256 is required")
    if state not in RECIPE_STATES:
        raise RecipeWriteError(f"unknown recipe state {state!r}")
    limits = dict(policy.get("validation_limits") or {})
    if kind == "texture":
        limits = limits or {
            "max_pixel_error": 0.04,
            "max_alpha_error": 0.01,
            "max_normal_error": 0.08,
            "min_ssim": 0.85,
            "max_vram_increase": 0,
        }
    validation = json.loads(json.dumps(validation or {}))
    # Validators carry a local diagnostic output path; recipes stay portable.
    validation.pop("exported", None)
    recipe = {
        "kind": kind,
        "recipe_version": 1,
        "asset_id": asset_id,
        "source": os.path.basename(str(source).replace("\\", "/")),
        "source_sha256": source_sha256,
        "normalized_asset_hash": normalized_asset_hash,
        "game": game,
        "platform": platform,
        "tool_version": AUTHOR_VERSION,
        "profile": policy.get("profile", "static_prop"),
        "profile_version": 1,
        "classification": policy.get("category", "unknown"),
        "candidate_id": candidate_id,
        "operations": list(operations),
        "protected_regions": list(regions or []),
        "validation": limits,
        "validation_result": dict(validation or {}),
        "result": {
            **{key: metrics.get(key) for key in (
                "triangles_before", "triangles_after", "triangle_reduction",
                "vertices_after", "silhouette_error", "normal_error",
                "uv_error", "material_changes", "bounding_box_error")},
            "output_sha256": output_sha256,
        },
        "state": state,
        "review": {
            "status": "pending",
            "author": review_actor,
            "notes": "generated by ce-author; approval is required",
        },
        "authoring": provenance,
        "created": _now(),
    }
    if kind == "model":
        recipe["normalized_mesh_hash"] = normalized_asset_hash
    else:
        recipe["normalized_texture_hash"] = normalized_asset_hash
        if semantic:
            recipe["semantic"] = semantic
        if text_regions:
            recipe["text_regions"] = list(text_regions)
        if source_resolution:
            recipe["source_resolution"] = list(source_resolution)
        if output_extension:
            recipe["output_extension"] = output_extension
    return recipe


def validate_author_recipe(recipe: dict, *, source_path: str | None = None,
                           produced_path: str | None = None,
                           source_skinned: bool = False,
                           strict_operations: bool = True) -> dict:
    from niflod.recipe_schema import validate_recipe

    errors: list[str] = []
    warnings: list[str] = []
    schema = validate_recipe(recipe, strict=True)
    errors.extend(schema["errors"])
    warnings.extend(schema["warnings"])

    if has_absolute_path(recipe):
        errors.append("recipe contains an absolute path")
    state = recipe.get("state")
    if state not in RECIPE_STATES:
        errors.append(f"recipe state must be one of {RECIPE_STATES}")
    operations = recipe.get("operations") or []
    if not operations:
        errors.append("recipe must contain operations")
    for index, operation in enumerate(operations):
        kind = operation.get("type") if isinstance(operation, dict) else None
        if strict_operations and kind not in KNOWN_OPERATIONS:
            errors.append(f"operation {index} has unknown type {kind!r}")
        if source_skinned and kind in DESTRUCTIVE_OPERATIONS:
            errors.append(
                f"operation {index} ({kind}) is destructive and the source is "
                f"skinned; skinned edits are not supported")

    validation = recipe.get("validation_result") or {}
    if validation.get("status") == "failed":
        errors.extend(f"hard check failed: {error}"
                      for error in validation.get("errors") or
                      ["validation status is failed"])
    if state == "approved":
        if (recipe.get("review") or {}).get("status") != "approved":
            errors.append("approved recipe must have review.status approved")
        if validation.get("status") != "passed":
            errors.append("approved recipe must have a passed validation")

    if source_path:
        if not os.path.isfile(source_path):
            errors.append(f"source file does not exist: {source_path}")
        elif _sha256_file(source_path) != recipe.get("source_sha256"):
            errors.append("source_sha256 does not match the source file")
    if produced_path:
        expected = (recipe.get("result") or {}).get("output_sha256")
        if not expected:
            errors.append("result.output_sha256 is required when an output "
                          "file is supplied")
        elif not os.path.isfile(produced_path):
            errors.append(f"produced file does not exist: {produced_path}")
        elif _sha256_file(produced_path) != expected:
            errors.append("result.output_sha256 does not match the produced "
                          "file")
    return {
        "status": "passed" if not errors else "failed",
        "errors": errors,
        "warnings": warnings,
    }


def write_recipe(recipe: dict, path: str, **validation_options) -> dict:
    report = validate_author_recipe(recipe, **validation_options)
    if report["errors"]:
        raise RecipeWriteError("refusing to write recipe: "
                               + "; ".join(report["errors"]))
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(recipe, handle, indent=2, sort_keys=True,
                  ensure_ascii=False)
        handle.write("\n")
    os.replace(temp, path)
    return {"path": path, "sha256": _sha256_file(path), "report": report}


def transition_recipe(recipe: dict, state: str, *, actor: str = "",
                      notes: str = "") -> dict:
    current = str(recipe.get("state") or "generated")
    new_state = transition_recipe_state(current, state)
    value = json.loads(json.dumps(recipe))
    value["state"] = new_state
    review = dict(value.get("review") or {})
    review["status"] = {
        "approved": "approved",
        "failed": "failed",
        "needs_review": "needs_review",
        "validated": "pending",
        "generated": "pending",
    }[new_state]
    review["author"] = actor or review.get("author", "")
    if notes:
        review["notes"] = notes
    value["review"] = review
    value["authoring"] = dict(value.get("authoring") or {})
    value["authoring"]["state_changed_by"] = actor
    value["authoring"]["state_changed_at"] = _now()
    return value


def approve_recipe(recipe: dict, *, actor: str, notes: str = "") -> dict:
    if (recipe.get("validation_result") or {}).get("status") != "passed":
        raise RecipeWriteError("cannot approve a recipe without a passed "
                               "validation")
    if recipe.get("state") == "generated":
        recipe = transition_recipe(recipe, "validated", actor=actor,
                                   notes="deterministic validation passed")
    if recipe.get("state") == "validated":
        recipe = transition_recipe(recipe, "needs_review", actor=actor,
                                   notes="human review requested")
    return transition_recipe(recipe, "approved", actor=actor, notes=notes)


def recipe_hash(recipe: dict) -> str:
    return sha256_json(recipe)


def _recipe_relative(kind: str, asset_id: str) -> str:
    folder = "models" if kind == "model" else "textures"
    return f"{folder}/{asset_id}.json"


def export_pack(session, out_dir: str, *, name: str, version: str = "1",
                author: str = "", license: str = "") -> dict:
    """Export only validated, approved recipes and write the pack manifest."""
    from converter.recipe_pack import (load_pack, write_json_pack_manifest,
                                       write_manifest_index)

    out_dir = os.path.abspath(out_dir)
    os.makedirs(os.path.join(out_dir, "models"), exist_ok=True)
    os.makedirs(os.path.join(out_dir, "textures"), exist_ok=True)
    # A pack is a snapshot of this session. Remove only previously exported
    # recipe JSON from the two managed folders so stale approvals cannot leak.
    for folder in ("models", "textures"):
        directory = os.path.join(out_dir, folder)
        for name in os.listdir(directory):
            if name.lower().endswith(".json"):
                os.remove(os.path.join(directory, name))
    exported = []
    skipped = []
    for job in session.jobs:
        asset_id = job["asset_id"]
        if job.get("status") != "approved":
            skipped.append({"asset_id": asset_id,
                            "reason": f"job status {job.get('status')!r}"})
            continue
        path = session.recipe_path(asset_id)
        if not os.path.isfile(path):
            skipped.append({"asset_id": asset_id, "reason": "recipe missing"})
            continue
        with open(path, "r", encoding="utf-8") as handle:
            recipe = json.load(handle)
        if recipe.get("state") != "approved" or \
                (recipe.get("review") or {}).get("status") != "approved":
            skipped.append({"asset_id": asset_id,
                            "reason": "recipe is not approved"})
            continue
        if (recipe.get("validation_result") or {}).get("status") != "passed":
            skipped.append({"asset_id": asset_id,
                            "reason": "validation is not passed"})
            continue
        relative = _recipe_relative(recipe.get("kind", "model"), asset_id)
        destination = os.path.join(out_dir, relative)
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        shutil.copyfile(path, destination)
        exported.append({"asset_id": asset_id, "path": relative,
                         "source_sha256": recipe.get("source_sha256"),
                         "output_sha256": (recipe.get("result") or {}).get(
                             "output_sha256")})
    manifest = write_manifest_index(
        out_dir, name=name, version=version,
        target_game=session.target.get("game", "fnv"),
        target_platform=session.target.get("platform", "n3ds-fnv"),
        author=author, license=license)
    write_json_pack_manifest(out_dir, manifest)
    pack = load_pack(out_dir, allow_legacy=False)
    return {
        "status": pack.status,
        "out": out_dir,
        "manifest": manifest,
        "exported": exported,
        "skipped": skipped,
        "pack": pack.to_dict(),
    }


def verify_pack(path: str) -> dict:
    from converter.recipe_pack import load_pack

    pack = load_pack(path, allow_legacy=True)
    return {
        "status": pack.status,
        "recipe_count": len(pack.entries),
        "invalid": [entry.to_dict() for entry in pack.invalid],
        "manifest_errors": list(pack.manifest_errors),
        "manifest_warnings": list(pack.manifest_warnings),
        "index_hash": pack.computed_index_hash,
    }


def verify_session_recipes(session) -> dict:
    """Reapply each approved recipe from its source and compare hashes."""
    from niflod.recipes import verify_recipe as verify_model

    results = []
    for job in session.jobs:
        if job.get("status") != "approved":
            continue
        path = session.recipe_path(job["asset_id"])
        if not os.path.isfile(path):
            results.append({"asset_id": job["asset_id"],
                            "status": "failed", "errors": ["recipe missing"]})
            continue
        with open(path, "r", encoding="utf-8") as handle:
            recipe = json.load(handle)
        source = job.get("local_path") or os.path.join(
            session.source_root, job.get("source", ""))
        if recipe.get("kind") == "texture":
            from niflod.texture.recipes import verify_texture_recipe
            report = verify_texture_recipe(source, path)
        else:
            report = verify_model(source, path)
        results.append({"asset_id": job["asset_id"],
                        "status": report.get("status"),
                        "source_match": report.get("source_match"),
                        "output_match": report.get("output_match"),
                        "errors": list(report.get("errors") or [])})
    return {
        "status": "passed" if all(item["status"] == "passed"
                                  and item.get("output_match") is not False
                                  for item in results) else "failed",
        "verified": len(results),
        "recipes": results,
    }


def migrate_recipe(recipe: dict, *, target_game: str, target_platform: str,
                   reason: str, author: str = "") -> dict:
    """Explicit migration; never reuse a recipe across targets silently."""
    if not reason:
        raise RecipeWriteError("migration requires a reason")
    value = json.loads(json.dumps(recipe))
    migrations = list(value.get("migrations") or [])
    migrations.append({
        "from": {"game": value.get("game"),
                 "platform": value.get("platform")},
        "to": {"game": target_game, "platform": target_platform},
        "reason": reason,
        "author": author,
        "created": _now(),
    })
    value["game"] = target_game
    value["platform"] = target_platform
    value["migrations"] = migrations
    value["state"] = "needs_review"
    value["review"] = {
        "status": "needs_review",
        "author": author,
        "notes": "migrated target; revalidation and approval required",
    }
    return value


def recipe_summary(recipe: dict) -> dict:
    return {
        "asset_id": recipe.get("asset_id"),
        "kind": recipe.get("kind"),
        "state": recipe.get("state"),
        "review": (recipe.get("review") or {}).get("status"),
        "source_sha256": recipe.get("source_sha256"),
        "output_sha256": (recipe.get("result") or {}).get("output_sha256"),
        "candidate_id": recipe.get("candidate_id"),
        "canonical_sha256": recipe_hash(recipe),
    }


def dump_recipe(recipe: dict) -> str:
    return canonical_json(recipe)
