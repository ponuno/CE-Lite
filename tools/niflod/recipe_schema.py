"""Shared recipe contract for model and texture recipes.

Both recipe families are portable artifacts.  They must identify the source by
hash, record the tool version and operations, carry validation limits and the
output hash, and never contain absolute paths.

The functions here are deliberately dependency-free (no numpy/Pillow) so the
same contract can be used by the model tool, the texture tool and the batch
pipeline.
"""

from __future__ import annotations

import os
import re

from . import RECIPE_VERSION, TOOL_VERSION

MODEL_KIND = "model"
TEXTURE_KIND = "texture"
KINDS = (MODEL_KIND, TEXTURE_KIND)

# Review status values used by recipes and candidate lists.
REVIEW_STATUSES = ("pending", "approved", "needs_review", "failed")
# Legacy value emitted by an early orchestrator build.
LEGACY_REVIEW_STATUSES = {"auto": "approved"}

CANDIDATE_STATUSES = ("candidate", "approved", "needs_review", "failed")

VALIDATION_STATUSES = ("passed", "failed", "pending", "unknown")

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_ABS_PATH_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|[\\/]|\\\\)")


class RecipeSchemaError(ValueError):
    """A recipe violates the portable contract."""


def recipe_kind(recipe: dict) -> str:
    """Return ``model`` or ``texture``; infer it for legacy recipes."""
    explicit = (recipe or {}).get("kind")
    if explicit in KINDS:
        return explicit
    if (recipe or {}).get("semantic") is not None or \
            "source_resolution" in (recipe or {}):
        return TEXTURE_KIND
    return MODEL_KIND


def is_absolute_path(value) -> bool:
    if not isinstance(value, str) or not value:
        return False
    return bool(_ABS_PATH_RE.match(value))


def normalize_review(review: dict | None, default: str = "pending") -> dict:
    """Return a review object with a valid status.

    ``auto`` is accepted as a legacy alias for ``approved`` so old recipes and
    orchestrator decisions keep loading.  Unknown statuses are an error.
    """
    result = dict(review or {})
    status = result.get("status", default)
    status = LEGACY_REVIEW_STATUSES.get(status, status)
    if status not in REVIEW_STATUSES:
        raise RecipeSchemaError(
            f"invalid review status {status!r}; expected one of "
            + ", ".join(REVIEW_STATUSES))
    result["status"] = status
    result.setdefault("author", "")
    result.setdefault("notes", "")
    return result


def normalize_candidate_status(status: str, default: str = "candidate") -> str:
    value = LEGACY_REVIEW_STATUSES.get(status or default, status or default)
    if value not in CANDIDATE_STATUSES:
        raise RecipeSchemaError(
            f"invalid candidate status {value!r}; expected one of "
            + ", ".join(CANDIDATE_STATUSES))
    return value


def _normalized_hash(recipe: dict, kind: str) -> str | None:
    common = recipe.get("normalized_asset_hash")
    if common:
        return common
    if kind == MODEL_KIND:
        return recipe.get("normalized_mesh_hash")
    return recipe.get("normalized_texture_hash")


def validate_recipe(recipe: dict, kind: str | None = None,
                    strict: bool = False) -> dict:
    """Validate the shared portable recipe contract.

    ``strict`` turns legacy compatibility warnings (missing normalized hash,
    tool version or result block) into errors.  New recipes created by this
    repository are expected to pass ``strict=True``.

    Returns a report with ``status``, ``errors`` and ``warnings``.  The caller
    decides whether schema errors are fatal; recipe application treats them as
    fatal.
    """
    errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(recipe, dict):
        return {"status": "failed", "kind": kind or "unknown",
                "errors": ["recipe is not a JSON object"], "warnings": []}

    kind = kind or recipe_kind(recipe)
    if kind not in KINDS:
        errors.append(f"unknown recipe kind {kind!r}")
        return {"status": "failed", "kind": kind, "errors": errors,
                "warnings": warnings}

    def require(condition: bool, message: str) -> None:
        if not condition:
            errors.append(message)

    def legacy(condition: bool, message: str) -> None:
        if not condition:
            (errors if strict else warnings).append(message)

    version = recipe.get("recipe_version")
    require(isinstance(version, int) and not isinstance(version, bool),
            "recipe_version must be an integer")
    if isinstance(version, int) and version != RECIPE_VERSION:
        warnings.append(
            f"recipe_version {version} differs from current {RECIPE_VERSION}")

    require(bool(str(recipe.get("asset_id") or "").strip()),
            "asset_id is required")

    source = recipe.get("source")
    require(isinstance(source, str) and bool(source.strip()),
            "source is required")
    if isinstance(source, str) and is_absolute_path(source):
        errors.append("source must be a relative path, not an absolute path")
    if isinstance(source, str) and ".." in source.replace("\\", "/").split("/"):
        errors.append("source must not escape its root with '..'")

    sha = recipe.get("source_sha256")
    require(isinstance(sha, str) and bool(_SHA256_RE.match(sha)),
            "source_sha256 must be 64 lowercase hex characters")

    normalized = _normalized_hash(recipe, kind)
    legacy(bool(normalized and _SHA256_RE.match(str(normalized))),
           f"{kind} recipe is missing a normalized_asset_hash")
    if normalized and not _SHA256_RE.match(str(normalized)):
        errors.append("normalized_asset_hash must be 64 lowercase hex characters")

    tool = recipe.get("tool_version")
    legacy(isinstance(tool, str) and bool(tool.strip()),
           "tool_version is required")

    operations = recipe.get("operations")
    require(isinstance(operations, list) and bool(operations),
            "operations must be a non-empty list")
    if isinstance(operations, list):
        for index, op in enumerate(operations):
            if not isinstance(op, dict):
                errors.append(f"operation {index} is not an object")
            elif not str(op.get("type") or "").strip():
                errors.append(f"operation {index} has no type")

    if not isinstance(recipe.get("validation"), dict):
        errors.append("validation limits object is required")

    result = recipe.get("result")
    require(isinstance(result, dict), "result object is required")
    if isinstance(result, dict):
        if "output_sha256" not in result:
            legacy(False, "result.output_sha256 is required")
        elif result.get("output_sha256") and not _SHA256_RE.match(
                str(result.get("output_sha256"))):
            errors.append(
                "result.output_sha256 must be 64 lowercase hex characters")

    try:
        review = normalize_review(recipe.get("review"))
    except RecipeSchemaError as exc:
        errors.append(str(exc))
    else:
        if not isinstance(recipe.get("review"), dict):
            warnings.append("review object missing; defaulted to pending")

    if kind == MODEL_KIND and "lods" in recipe and \
            not isinstance(recipe.get("lods"), list):
        errors.append("lods must be a list when present")

    return {
        "status": "passed" if not errors else "failed",
        "kind": kind,
        "errors": errors,
        "warnings": warnings,
        "review": review if "review" in locals() else None,
    }


def ensure_recipe(recipe: dict, kind: str | None = None,
                  strict: bool = False) -> dict:
    """Validate and normalize a recipe, raising on contract errors."""
    report = validate_recipe(recipe, kind=kind, strict=strict)
    if report["errors"]:
        raise RecipeSchemaError(
            "invalid recipe: " + "; ".join(report["errors"]))
    normalized = dict(recipe)
    normalized["kind"] = report["kind"]
    normalized.setdefault("tool_version", TOOL_VERSION)
    normalized["review"] = report["review"] or normalize_review(
        recipe.get("review"))
    normalized_hash = _normalized_hash(recipe, report["kind"])
    if normalized_hash:
        normalized["normalized_asset_hash"] = normalized_hash
    return normalized


def relative_source(path: str) -> str:
    """Return the portable source spelling used inside recipes.

    Recipes store only a basename today because an asset can be located
    through loose files or a BSA.  This helper also normalizes separators.
    """
    return os.path.basename(str(path).replace("\\", "/"))
