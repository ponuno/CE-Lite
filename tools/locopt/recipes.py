"""Location recipes: apply, verify and roll back a deterministic pack.

A location recipe is a portable description of the operations selected for a
location.  Applying it writes a **separate** output tree; the source ESM/BSA/NIF/
DDS files are never touched.  ``verify`` re-applies the recipe to a temporary
tree and compares the payload hash.

F3M/G5M payloads are produced by the existing converter.  This module assembles
the runtime pack and copies payloads when ``--assets`` is supplied; it never
invents binary asset bytes.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
from typing import Any

from . import LOCATION_VERSION, RECIPE_SCHEMA_VERSION
from .candidates import OPERATIONS
from .util import (canonical_json, directory_hash, directory_hashes, read_json,
                   sha256_file, sha256_json, write_json, write_text)

BACKUP_SUFFIX = ".locopt-backup"
MANIFEST_NAME = "manifest.json"
RECIPE_NAME = "location_recipe.json"


class RecipeError(RuntimeError):
    pass


def validate_location_recipe(recipe: dict) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(recipe, dict):
        return {"status": "failed", "errors": ["recipe must be an object"],
                "warnings": []}
    if recipe.get("kind") != "location":
        errors.append("kind must be 'location'")
    if recipe.get("schema_version") != RECIPE_SCHEMA_VERSION:
        errors.append(f"schema_version must be {RECIPE_SCHEMA_VERSION}")
    if not str(recipe.get("location") or "").strip():
        errors.append("location must be non-empty")
    if not isinstance(recipe.get("source_sha256"), dict):
        errors.append("source_sha256 must be an object")
    if not isinstance(recipe.get("budget"), dict):
        errors.append("budget must be an object")
    protected = recipe.get("protected_refs")
    if not isinstance(protected, list):
        errors.append("protected_refs must be a list")
    operations = recipe.get("operations")
    if not isinstance(operations, list):
        errors.append("operations must be a list")
    else:
        for index, operation in enumerate(operations):
            if not isinstance(operation, dict):
                errors.append(f"operation {index} is not an object")
                continue
            if operation.get("type") not in OPERATIONS:
                errors.append(f"unknown operation {operation.get('type')!r}")
            if "parameters" in operation and not isinstance(
                    operation["parameters"], dict):
                errors.append(f"operation {index} parameters must be an object")
    result = recipe.get("result")
    if not isinstance(result, dict):
        errors.append("result must be an object")
    elif not isinstance(result.get("output_sha256"), str):
        errors.append("result.output_sha256 must be a string")
    elif result.get("output_sha256") and len(
            str(result["output_sha256"])) != 64:
        errors.append("result.output_sha256 must be 64 hex characters")
    # Portable paths: reject absolute paths anywhere.
    text = canonical_json(recipe)
    if any(token in text for token in (
            "C:\\", "D:\\", "\\\\server\\", "/home/", "/Users/")):
        errors.append("recipe contains an absolute path")
    return {
        "status": "passed" if not errors else "failed",
        "errors": errors,
        "warnings": warnings,
    }


def location_recipe_sha256(recipe: dict) -> str:
    import copy
    value = copy.deepcopy(recipe)
    value.get("result", {}).pop("output_sha256", None)
    value.pop("recipe_sha256", None)
    return sha256_json(value)


def runtime_index(recipe: dict, report: dict | None,
                  cell_payloads: dict[str, str] | None = None) -> dict:
    cells = []
    payloads = cell_payloads or {}
    for cell in (report or {}).get("cells") or ():
        edid = str(cell.get("edid") or "")
        payload = payloads.get(edid)
        cells.append({
            "edid": edid,
            "gx": cell.get("gx"),
            "gy": cell.get("gy"),
            "interior": bool(cell.get("interior")),
            "payload": payload or f"cells/{edid}.f3m",
            "status": "built" if payload else "external",
        })
    return {
        "schema_version": 1,
        "tool_version": LOCATION_VERSION,
        "location": recipe.get("location"),
        "target_fps": (recipe.get("budget") or {}).get("target_fps"),
        "cells": sorted(cells, key=lambda item: (
            str(item.get("gx")), str(item.get("gy")),
            str(item.get("edid")).lower())),
        "status": "built" if payloads else "pending-external-build",
        "note": "F3M/G5M payloads are produced by ce-convert/convert_cell; "
                "locopt never invents binary assets.",
    }


def _copy_assets(assets_dir: str, runtime_dir: str) -> dict[str, str]:
    payloads: dict[str, str] = {}
    if not assets_dir or not os.path.isdir(assets_dir):
        return payloads
    cells_dir = os.path.join(runtime_dir, "cells")
    os.makedirs(cells_dir, exist_ok=True)
    for base, dirs, files in os.walk(assets_dir):
        dirs.sort()
        for name in sorted(files):
            if not name.lower().endswith((".f3m", ".g5m", ".idx")):
                continue
            source = os.path.join(base, name)
            relative = os.path.relpath(source, assets_dir).replace("\\", "/")
            if name.lower().endswith(".idx"):
                target = os.path.join(runtime_dir, name)
            else:
                target = os.path.join(cells_dir, name)
                payloads[os.path.splitext(name)[0]] = \
                    f"cells/{name}"
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(source, target)
    return payloads


def _payload_hashes(out_dir: str) -> dict[str, str]:
    hashes = directory_hashes(out_dir)
    for name in (MANIFEST_NAME, RECIPE_NAME, "validation.json"):
        # Recipe and validation record the payload hash; including them would be
        # circular.  The manifest is metadata.
        hashes.pop(name, None)
    return hashes


def _compare_hashes(expected: dict[str, str], actual: dict[str, str],
                    label: str) -> list[str]:
    """Describe every missing/extra/changed payload file."""
    errors: list[str] = []
    missing = sorted(set(expected) - set(actual))
    extra = sorted(set(actual) - set(expected))
    changed = sorted(key for key in set(expected) & set(actual)
                     if expected[key] != actual[key])
    if missing or extra or changed:
        errors.append(
            f"{label} file hash set differs (missing={missing[:4]}, "
            f"extra={extra[:4]}, changed={changed[:4]})")
    return errors


def _payload_sha(hashes: dict[str, str]) -> str:
    return sha256_json(hashes)


def measure_pack(out_dir: str) -> dict:
    """Measure the F3M payloads actually present in a built pack.

    This is deliberately separate from candidate prediction: it only reports
    what can be read back from ``out_dir``.  Missing or unreadable payloads are
    reported as errors rather than silently treated as zero geometry.
    """
    hashes = _payload_hashes(out_dir)
    payloads = []
    errors: list[str] = []
    f3m_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "assets")
    if f3m_path not in sys.path:
        sys.path.insert(0, f3m_path)
    try:
        import f3m as f3m_mod  # type: ignore
    except Exception as exc:  # noqa: BLE001
        return {"status": "unmeasured", "payloads": [], "files": hashes,
                "errors": [f"F3M reader unavailable: {exc}"]}
    for relative in sorted(hashes):
        if not relative.lower().endswith(".f3m"):
            continue
        path = os.path.join(out_dir, relative)
        try:
            scene = f3m_mod.read_f3m(path)
            payloads.append({
                "file": relative,
                "meshes": len(scene.get("meshes") or []),
                "triangles": sum(len(mesh.indices) // 3
                                 for mesh in scene.get("meshes") or []),
                "vertices": sum(len(mesh.vertices)
                                for mesh in scene.get("meshes") or []),
                "bytes": os.path.getsize(path),
            })
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{relative}: {exc}")
    return {
        "status": "measured" if payloads and not errors else (
            "unmeasured" if not payloads else "failed"),
        "payloads": payloads,
        "files": hashes,
        "triangles": sum(item["triangles"] for item in payloads),
        "vertices": sum(item["vertices"] for item in payloads),
        "bytes": sum(item["bytes"] for item in payloads),
        "errors": errors,
    }


def apply_recipe(recipe: dict, *, out_dir: str,
                 report: dict | None = None,
                 metrics: dict | None = None,
                 summary: dict | None = None,
                 plan: dict | None = None,
                 change_log: dict | None = None,
                 validation: dict | None = None,
                 assets_dir: str | None = None,
                 dry_run: bool = False,
                 backup: bool = False) -> dict:
    check = validate_location_recipe(recipe)
    if check["status"] != "passed":
        raise RecipeError("invalid location recipe: " +
                          "; ".join(check["errors"]))
    if dry_run:
        return {
            "status": "dry_run",
            "out_dir": out_dir,
            "recipe_sha256": location_recipe_sha256(recipe),
            "operations": recipe.get("operations") or [],
            "errors": [],
            "warnings": ["dry run wrote no files"],
        }
    out_dir = os.path.abspath(out_dir)
    if backup and os.path.isdir(out_dir):
        backup_output(out_dir)
        shutil.rmtree(out_dir)
    elif os.path.isdir(out_dir):
        # A previous pack must be replaced atomically enough for a local tool;
        # keep a backup only when requested, but never merge stale files.
        shutil.rmtree(out_dir)
    os.makedirs(out_dir, exist_ok=True)

    payloads = {}
    runtime_dir = os.path.join(out_dir, "runtime")
    os.makedirs(runtime_dir, exist_ok=True)
    payloads = _copy_assets(assets_dir or "", runtime_dir)

    write_json(recipe, os.path.join(out_dir, RECIPE_NAME))
    if report is not None:
        write_json(report, os.path.join(out_dir, "location_report.json"))
    if metrics is not None:
        write_json(metrics, os.path.join(out_dir, "location_metrics.json"))
    if summary is not None:
        write_json(summary, os.path.join(out_dir,
                                         "simplification_summary.json"))
        write_text(_markdown_for(summary),
                   os.path.join(out_dir, "simplification_summary.md"))
    if plan is not None:
        write_json(plan, os.path.join(out_dir, "plan.json"))
    if change_log is not None:
        write_json(change_log, os.path.join(out_dir, "change_log.json"))
    if validation is not None:
        write_json(validation, os.path.join(out_dir, "validation.json"))
    if not os.path.isfile(os.path.join(runtime_dir, "world.idx")):
        write_json(runtime_index(recipe, report, payloads),
                   os.path.join(runtime_dir, "world.idx"))

    hashes = _payload_hashes(out_dir)
    payload_sha = _payload_sha(hashes)
    manifest = {
        "schema_version": 1,
        "tool_version": LOCATION_VERSION,
        "kind": "location-pack",
        "location": recipe.get("location"),
        "recipe_sha256": location_recipe_sha256(recipe),
        "recipe_file_sha256": sha256_file(os.path.join(out_dir, RECIPE_NAME)),
        "output_sha256": payload_sha,
        "files": hashes,
        # A pack is only as validated as the validation record written into it.
        # Missing validation is explicitly unvalidated, never silently passed.
        "status": "unvalidated" if validation is None
        else (validation.get("status") or "unknown"),
    }
    write_json(manifest, os.path.join(out_dir, MANIFEST_NAME))
    return {
        "status": "applied",
        "out_dir": out_dir,
        "output_sha256": payload_sha,
        "recipe_sha256": manifest["recipe_sha256"],
        "files": len(hashes),
        "runtime_index": os.path.join(runtime_dir, "world.idx"),
        "errors": [],
        "warnings": [] if assets_dir else [
            "no --assets payload directory; runtime/world.idx marks cells as "
            "external",
        ],
    }


def _markdown_for(summary: dict) -> str:
    from .metrics import summary_markdown
    return summary_markdown(summary)


def verify_recipe(recipe: dict, *, out_dir: str,
                  report: dict | None = None,
                  metrics: dict | None = None,
                  summary: dict | None = None,
                  plan: dict | None = None,
                  change_log: dict | None = None,
                  validation: dict | None = None,
                  assets_dir: str | None = None) -> dict:
    manifest_path = os.path.join(out_dir, MANIFEST_NAME)
    manifest = read_json(manifest_path)
    if not isinstance(manifest, dict):
        return {"status": "failed",
                "errors": ["manifest.json is missing or invalid"],
                "warnings": []}
    errors: list[str] = []

    # Inspect the pack that actually exists on disk.  Re-applying the recipe to
    # a temporary tree proves determinism, but it says nothing about a corrupt
    # or modified out_dir.
    actual_hashes = _payload_hashes(out_dir)
    actual_sha = _payload_sha(actual_hashes)
    manifest_hashes = manifest.get("files") or {}
    errors.extend(_compare_hashes(manifest_hashes, actual_hashes,
                                  "applied pack"))
    if actual_sha != manifest.get("output_sha256"):
        errors.append("current pack payload hash differs from the manifest")

    recipe_path = os.path.join(out_dir, RECIPE_NAME)
    if not os.path.isfile(recipe_path):
        errors.append("location_recipe.json is missing from the applied pack")
    elif manifest.get("recipe_file_sha256") != sha256_file(recipe_path):
        errors.append("applied location_recipe.json differs from the manifest")
    if manifest.get("recipe_sha256") != location_recipe_sha256(recipe):
        errors.append("supplied recipe differs from the applied recipe")

    # Optional artifacts live inside the pack.  If the caller does not
    # re-supply them, read the copies that were actually applied so a plain
    # ``verify --recipe ... --out ...`` can validate a normal pack.
    def applied_json(name: str, value):
        if value is not None:
            return value
        return read_json(os.path.join(out_dir, name))

    report = applied_json("location_report.json", report)
    metrics = applied_json("location_metrics.json", metrics)
    summary = applied_json("simplification_summary.json", summary)
    plan = applied_json("plan.json", plan)
    change_log = applied_json("change_log.json", change_log)
    validation = applied_json("validation.json", validation)

    # Re-apply with the payloads that are actually in the pack.  Without this,
    # a caller that applied with --assets but verified without --assets would
    # get a false failure.
    if assets_dir is None:
        actual_runtime = os.path.join(out_dir, "runtime")
        if os.path.isdir(actual_runtime):
            assets_dir = actual_runtime

    with tempfile.TemporaryDirectory(prefix="locopt-verify-") as temp:
        applied = apply_recipe(
            recipe, out_dir=temp, report=report, metrics=metrics,
            summary=summary, plan=plan, change_log=change_log,
            validation=validation, assets_dir=assets_dir)
        hashes = _payload_hashes(temp)
        payload_sha = _payload_sha(hashes)
        if payload_sha != applied["output_sha256"]:
            errors.append("re-applied output is not deterministic")
    errors.extend(_compare_hashes(manifest_hashes, hashes,
                                  "re-applied output"))
    if payload_sha != manifest.get("output_sha256"):
        errors.append("re-applied payload hash differs from the applied pack")
    if actual_sha != payload_sha:
        errors.append("current pack diverges from the re-applied recipe")

    expected = (recipe.get("result") or {}).get("output_sha256") or ""
    if expected and expected != payload_sha:
        errors.append("recipe result.output_sha256 does not match the "
                      "re-applied output")
    return {
        "status": "passed" if not errors else "failed",
        "output_sha256": actual_sha,
        "reapplied_sha256": payload_sha,
        "recipe_sha256": location_recipe_sha256(recipe),
        "measurement": measure_pack(out_dir),
        "errors": errors,
        "warnings": [],
    }


def backup_output(out_dir: str) -> str:
    out_dir = os.path.abspath(out_dir)
    if not os.path.isdir(out_dir):
        return ""
    backup_dir = out_dir + BACKUP_SUFFIX
    if os.path.isdir(backup_dir):
        shutil.rmtree(backup_dir)
    shutil.copytree(out_dir, backup_dir)
    return backup_dir


def rollback_output(out_dir: str) -> dict:
    out_dir = os.path.abspath(out_dir)
    backup_dir = out_dir + BACKUP_SUFFIX
    if not os.path.isdir(backup_dir):
        return {"status": "failed",
                "errors": ["no backup exists for this output tree"],
                "warnings": []}
    if os.path.isdir(out_dir):
        shutil.rmtree(out_dir)
    shutil.copytree(backup_dir, out_dir)
    return {"status": "rolled_back", "out_dir": out_dir, "errors": [],
            "warnings": []}


def load_recipe(path: str) -> dict:
    value = read_json(path)
    if not isinstance(value, dict):
        raise RecipeError(f"recipe is not an object: {path}")
    return value
