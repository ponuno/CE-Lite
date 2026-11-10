"""Deterministic conversion plan.

The planner only decides *what* should happen.  It never modifies an asset.
Approved recipes are selected by ``source_sha256``; a filename match is never
promoted to an approved recipe.  When no recipe exists, the configured fallback
profile decides between a deterministic optimization and preservation.
"""

from __future__ import annotations

import os

from . import CONVERTER_VERSION
from .profiles import (KNOWN_COLLISION_TYPES, TEXT_SEMANTICS, FallbackProfile,
                       get_profile)
from .recipe_pack import RecipePack
from .util import sha256_json

_CLASS_KEYWORDS = (
    ("foliage", ("tree", "bush", "leaf", "leaves", "grass", "plant", "shrub",
                 "vine")),
    ("weapon", ("weapon", "gun", "rifle", "pistol", "knife", "sword", "ammo")),
    ("building", ("building", "house", "wall", "door", "window", "roof",
                  "store", "shack", "ruin")),
    ("clutter", ("clutter", "can", "bottle", "cup", "box", "crate", "plate",
                 "jar", "tool")),
)


def classify_name(path: str) -> str:
    name = os.path.basename(path).lower()
    for category, words in _CLASS_KEYWORDS:
        if any(word in name for word in words):
            return category
    return "static_prop"


def _texture_nodes_for(graph: dict, model_id: str) -> list[dict]:
    nodes = graph.get("nodes", {})
    result = []
    for edge in graph.get("edges", []):
        if edge.get("kind") == "texture" and edge.get("from") == model_id:
            node = nodes.get(edge.get("to"))
            if node:
                result.append(node)
    return result


def _text_semantics(nodes: list[dict]) -> list[str]:
    found = []
    for node in nodes:
        semantic = str((node.get("meta") or {}).get("semantic") or "")
        if semantic in TEXT_SEMANTICS and semantic not in found:
            found.append(semantic)
    return found


def _model_decision(node: dict, graph: dict, profile: FallbackProfile
                    ) -> tuple[bool, str, dict | None]:
    meta = node.get("meta") or {}
    if meta.get("error"):
        return False, f"model import failed: {meta['error']}", None
    if meta.get("skinned") and not profile.allow_skinned:
        return False, "skinned mesh; skin-aware LOD is not enabled in v1", None
    if meta.get("unsupported") and not profile.allow_unsupported_shaders:
        return False, ("unsupported shader properties: "
                       + ", ".join(meta["unsupported"])), None
    materials = meta.get("materials") or []
    if any(material.get("alpha_blend") for material in materials) and \
            not profile.allow_alpha_blend:
        return False, "alpha-blended material needs manual visual review", None
    if any(material.get("alpha_test") for material in materials) and \
            not profile.allow_alpha_test:
        return False, "alpha-tested material needs alpha validation", None
    texts = _text_semantics(_texture_nodes_for(graph, node["id"]))
    if texts and not profile.allow_sign_textures:
        return False, ("text/sign textures need OCR validation: "
                       + ", ".join(texts)), None
    collision = meta.get("collision") or {}
    unknown = [name for name in (collision.get("types") or {})
               if name not in KNOWN_COLLISION_TYPES]
    if unknown and not profile.allow_unknown_collision:
        return False, ("unsupported collision structures: "
                       + ", ".join(sorted(unknown))), None
    triangles = int(meta.get("triangles") or 0)
    if triangles < profile.min_triangles:
        return False, f"mesh has only {triangles} triangles; no safe gain", None
    classification = classify_name(node.get("path", ""))
    if classification in ("character", "particle"):
        return False, f"{classification} assets are not optimized in v1", None
    ratio = profile.ratio_for(classification)
    return True, "deterministic fallback", {
        "kind": "model",
        "profile": profile.name,
        "classification": classification,
        "target_ratio": ratio,
    }


def _texture_decision(node: dict, profile: FallbackProfile
                      ) -> tuple[bool, str, dict | None]:
    meta = node.get("meta") or {}
    if meta.get("external"):
        return False, "texture is referenced but not present in the VFS", None
    if meta.get("error"):
        return False, f"texture import failed: {meta['error']}", None
    semantic = str(meta.get("semantic") or "diffuse")
    if semantic in TEXT_SEMANTICS and not profile.allow_sign_textures:
        return False, f"{semantic} texture needs text-region validation", None
    scale = profile.texture_scale_for(semantic)
    width = int(meta.get("width") or 0)
    height = int(meta.get("height") or 0)
    longest = max(width, height)
    if longest and longest * scale < profile.min_texture_side:
        return False, f"{width}x{height} is already below the useful size", None
    if scale >= 1.0:
        return False, f"profile preserves {semantic} textures", None
    if meta.get("has_alpha") and semantic == "sign_text":
        return False, "alpha text texture needs OCR validation", None
    return True, "deterministic fallback", {
        "kind": "texture",
        "profile": profile.name,
        "semantic": semantic,
        "ratio": scale,
        "source_resolution": [width, height],
        "validation": dict(profile.texture_limits),
    }


def _informational_skip(reason: str) -> bool:
    return (reason.startswith("mesh has only")
            or reason.startswith("is already below")
            or reason.startswith("profile preserves"))


def make_plan(graph: dict, pack: RecipePack, *, profile_name: str = "safe",
              game: str = "fnv", platform: str = "n3ds-fnv",
              allow_fallback: bool = True, limit: int | None = None,
              kinds: tuple[str, ...] = ("model", "texture")) -> dict:
    profile = get_profile(profile_name)
    compatible, compatibility_reason = pack.target_compatible(game, platform)
    if not compatible and compatibility_reason not in pack.manifest_errors:
        pack.manifest_errors.append(compatibility_reason)
    nodes = graph.get("nodes", {})
    source_hashes = {str(node.get("sha256") or "") for node in nodes.values()
                     if node.get("sha256")}
    items: list[dict] = []
    manual_review: list[dict] = []
    hash_mismatches: list[dict] = []
    invalid_recipes = []
    fallback_count = 0
    actions = {"apply_recipe": 0, "fallback": 0, "preserve": 0}

    for entry in pack.invalid:
        invalid_recipes.append({
            "recipe": entry.relative_path,
            "asset_id": entry.asset_id,
            "source_sha256": entry.source_sha256,
            "errors": list(entry.errors),
        })

    ordered = sorted(
        (node for node in nodes.values()
         if node.get("kind") in kinds and node.get("provenance", {}).get(
             "source_type") != "external"),
        key=lambda node: node.get("path", "").lower())

    for node in ordered:
        kind = node["kind"]
        source_sha = str(node.get("sha256") or "")
        path = node.get("path", "")
        item = {
            "path": path,
            "kind": kind,
            "sha256": source_sha,
            "bytes": int(node.get("bytes") or 0),
            "action": "preserve",
            "reason": "",
        }
        recipe_entry, reason = pack.select(source_sha, kind, game, platform)
        if recipe_entry is not None:
            item.update({
                "action": "apply_recipe",
                "reason": "approved recipe matched by source hash",
                "recipe": recipe_entry.relative_path,
                "recipe_asset_id": recipe_entry.asset_id,
                "recipe_status": recipe_entry.review_status,
            })
            actions["apply_recipe"] += 1
        else:
            review = pack.review_entries(source_sha, kind)
            invalid = [entry for entry in pack.by_sha.get(source_sha, [])
                       if entry.kind == kind and not entry.valid]
            if review:
                item.update({
                    "action": "preserve",
                    "reason": ("recipe exists but is "
                               f"{review[0].review_status}; manual review"),
                    "recipe": review[0].relative_path,
                    "recipe_asset_id": review[0].asset_id,
                    "recipe_status": review[0].review_status,
                })
                manual_review.append({
                    "path": path,
                    "category": "recipe_review",
                    "reason": item["reason"],
                    "recipe": review[0].relative_path,
                })
            elif invalid:
                item.update({
                    "action": "preserve",
                    "reason": "recipe contract is invalid",
                    "recipe": invalid[0].relative_path,
                    "recipe_errors": list(invalid[0].errors),
                })
                manual_review.append({
                    "path": path,
                    "category": "invalid_recipe",
                    "reason": "recipe contract is invalid",
                    "recipe": invalid[0].relative_path,
                    "errors": list(invalid[0].errors),
                })
            else:
                name_matches = pack.entries_for_name(path, kind)
                if name_matches and all(
                        entry.source_sha256 != source_sha
                        for entry in name_matches):
                    item.update({
                        "action": "preserve",
                        "reason": ("recipe name matches but source hash differs; "
                                   "manual review"),
                        "recipe": name_matches[0].relative_path,
                        "recipe_status": name_matches[0].review_status,
                    })
                    hash_mismatches.append({
                        "path": path,
                        "recipe": name_matches[0].relative_path,
                        "recipe_source_sha256":
                            name_matches[0].source_sha256,
                        "source_sha256": source_sha,
                    })
                    manual_review.append({
                        "path": path,
                        "category": "hash_mismatch",
                        "reason": item["reason"],
                        "recipe": name_matches[0].relative_path,
                    })
                elif not allow_fallback:
                    item["reason"] = "no recipe and fallback is disabled"
                elif limit is not None and fallback_count >= limit:
                    item["reason"] = f"fallback limit {limit} reached"
                else:
                    if kind == "model":
                        eligible, why, settings = _model_decision(
                            node, graph, profile)
                    else:
                        eligible, why, settings = _texture_decision(
                            node, profile)
                    if eligible:
                        item.update({
                            "action": "fallback",
                            "reason": why,
                            "fallback": settings,
                        })
                        actions["fallback"] += 1
                        fallback_count += 1
                    else:
                        item["reason"] = why
                        if not _informational_skip(why):
                            manual_review.append({
                                "path": path,
                                "category": "preserved",
                                "reason": why,
                            })
        if item["action"] == "preserve":
            actions["preserve"] += 1
        items.append(item)

    stale = pack.stale(source_hashes)
    status = "ok"
    if pack.manifest_errors:
        status = "failed"
    elif manual_review or pack.invalid:
        status = "needs_review"
    payload = {
        "version": 1,
        "converter_version": CONVERTER_VERSION,
        "kind": "ce-lite-conversion-plan",
        "profile": profile.name,
        "profile_definition": {
            "description": profile.description,
            "model_ratios": profile.model_ratios,
            "texture_scales": profile.texture_scales,
        },
        "target": {"game": game, "platform": platform},
        "recipe_pack": {
            "root": pack.root,
            "legacy": pack.legacy,
            "status": pack.status,
            "manifest_errors": list(pack.manifest_errors),
            "manifest_warnings": list(pack.manifest_warnings),
            "recipe_count": len(pack.entries),
            "approved": sum(1 for entry in pack.entries
                            if entry.valid and
                            entry.review_status == "approved"),
        },
        "settings": {
            "allow_fallback": bool(allow_fallback),
            "fallback_limit": limit,
            "kinds": list(kinds),
        },
        "counts": {
            "assets": len(items),
            **actions,
            "manual_review": len(manual_review),
            "stale_recipes": len(stale),
            "invalid_recipes": len(invalid_recipes),
            "hash_mismatches": len(hash_mismatches),
        },
        "status": status,
        "items": items,
        "manual_review": manual_review,
        "hash_mismatches": hash_mismatches,
        "invalid_recipes": invalid_recipes,
        "stale_recipes": stale,
    }
    payload["plan_hash"] = sha256_json({
        "target": payload["target"],
        "profile": payload["profile"],
        "settings": payload["settings"],
        "items": [
            [item["path"], item["sha256"], item["action"],
             item.get("recipe"), item.get("fallback")]
            for item in items
        ],
    })
    return payload
