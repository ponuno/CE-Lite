"""Semantic protected regions.

Regions are the most valuable provider output because they constrain the
deterministic optimizer without letting an AI invent geometry.  A region is
machine-readable and can come from an AI, a human or the deterministic core.
"""

from __future__ import annotations

import json
import os

from .schemas import (AuthorSchemaError, REGION_NAMES, normalize_region,
                      sha256_json, validate_region)

# Region name -> optimizer protection flags understood by niflod.
_OPTIMIZER_FLAGS = {
    "outer_silhouette": ("outer_silhouette",),
    "thin_parts": ("thin_parts",),
    "wires": ("thin_parts",),
    "hard_edges": ("hard_edges",),
    "uv_seams": ("uv_seams",),
    "sign_text": ("thin_parts",),
    "face": ("face",),
    "weapon_edge": ("weapon_edge",),
    "interactive_part": ("thin_parts",),
    # Collision boundaries are not render geometry; keep it as a bbox
    # constraint and never feed it to the mesh optimizer.
    "collision_boundary": (),
}


def normalize_regions(regions, source: str = "human") -> list[dict]:
    """Accept name strings or region objects and return normalized objects."""
    result: list[dict] = []
    for item in regions or []:
        if isinstance(item, str):
            if item not in REGION_NAMES:
                raise AuthorSchemaError(f"unknown region name {item!r}")
            value = {
                "type": "bbox",
                "name": item,
                "space": "model",
                "bbox": [0, 0, 0, 0],
                "confidence": 1.0,
                "source": source,
                "requires_review": source == "ai",
            }
            # A name-only region is a constraint flag, not a drawable box.
            value["constraint_only"] = True
            result.append(normalize_region(value))
            continue
        value = normalize_region(item)
        value.setdefault("source", source)
        result.append(value)
    return dedupe_regions(result)


def dedupe_regions(regions: list[dict]) -> list[dict]:
    seen = set()
    result = []
    for region in sorted(regions, key=lambda item: (
            str(item.get("name")), str(item.get("space")),
            json.dumps(item.get("bbox"), sort_keys=True))):
        key = sha256_json({key: region.get(key) for key in (
            "type", "name", "space", "bbox", "constraint_only")})
        if key in seen:
            continue
        seen.add(key)
        result.append(region)
    return result


def optimizer_constraints(regions: list[dict]) -> list[str]:
    flags: list[str] = []
    for region in regions or []:
        for flag in _OPTIMIZER_FLAGS.get(region.get("name"), ()):
            if flag not in flags:
                flags.append(flag)
    return flags


def optimizer_boxes(regions: list[dict]) -> list[list[float]]:
    """Model-space boxes that must reach the optimizer as spatial constraints.

    ``optimizer_constraints`` only exposes semantic flags; without these boxes
    two AI regions of the same type would produce identical protection.  The
    schema stores model-space boxes as ``[x0, y0, x1, y1]``.  Constraint-only
    regions are names, not drawable boxes, and are skipped.
    """
    boxes: list[list[float]] = []
    seen = set()
    for region in regions or []:
        if region.get("type") != "bbox" or region.get("constraint_only"):
            continue
        if region.get("space") != "model":
            continue
        bbox = region.get("bbox")
        if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
            continue
        try:
            box = [float(value) for value in bbox]
        except (TypeError, ValueError):
            continue
        if not (box[0] < box[2] and box[1] < box[3]):
            continue
        key = tuple(round(value, 6) for value in box)
        if key in seen:
            continue
        seen.add(key)
        boxes.append([round(value, 6) for value in box])
    return sorted(boxes)


def texture_bboxes(regions: list[dict]) -> list[dict]:
    return [region for region in regions or []
            if region.get("space") == "texture"
            and region.get("type") == "bbox"
            and not region.get("constraint_only")]


def requires_review(regions: list[dict], confidence_floor: float = 0.75) -> bool:
    for region in regions or []:
        if region.get("requires_review"):
            return True
        if region.get("source") == "ai" and float(
                region.get("confidence", 1.0)) < confidence_floor:
            return True
    return False


def load_regions(path: str) -> list[dict]:
    if not os.path.isfile(path):
        return []
    with open(path, "r", encoding="utf-8") as handle:
        value = json.load(handle)
    if isinstance(value, dict):
        value = value.get("regions") or []
    report = validate_regions(value)
    if report["errors"]:
        raise AuthorSchemaError("invalid regions file: "
                                + "; ".join(report["errors"]))
    return normalize_regions(value)


def save_regions(regions: list[dict], path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    payload = {
        "regions": dedupe_regions(regions),
        "region_hash": sha256_json(dedupe_regions(regions)),
    }
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return path


def validate_regions(regions) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(regions, list):
        return {"status": "failed", "errors": ["regions must be a list"],
                "warnings": []}
    for index, region in enumerate(regions):
        if isinstance(region, str):
            if region not in REGION_NAMES:
                errors.append(f"region {index}: unknown name {region!r}")
            continue
        report = validate_region(region)
        errors.extend(f"region {index}: {error}" for error in report["errors"])
        warnings.extend(report["warnings"])
    return {"status": "passed" if not errors else "failed",
            "errors": errors, "warnings": warnings}
