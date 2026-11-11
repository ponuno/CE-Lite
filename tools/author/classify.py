"""Asset classification and policy planning.

Classification is deterministic first.  Filename keywords are an initial hint,
never the sole approval reason for a risky asset.  The planner maps a category
to allowed operations, a profile and validation limits; it never mutates an
asset.
"""

from __future__ import annotations

import os

from .schemas import CATEGORIES

# Category -> niflod profile used for candidate generation.
PROFILE_FOR_CATEGORY = {
    "static_prop": "static_prop",
    "clutter": "clutter",
    "building": "building",
    "interior": "interior",
    "foliage": "foliage",
    "weapon": "weapon",
    "sign_text": "texture_sign",
    "ui": "static_prop",
    "character": "character",
    "particle": "particle",
    "unknown": "static_prop",
}

KEYWORDS = (
    ("foliage", ("tree", "bush", "shrub", "plant", "leaf", "leaves", "grass",
                 "foliage", "cactus", "vine", "fern")),
    ("sign_text", ("sign", "text", "label", "billboard", "poster", "graffiti",
                   "letter", "number", "symbol", "marquee")),
    ("character", ("character", "npc", "creature", "actor", "head", "body",
                   "skeleton", "hand")),
    ("weapon", ("weapon", "rifle", "pistol", "gun", "shotgun", "knife",
                "sword", "grenade", "ammo", "missile", "launcher")),
    ("building", ("building", "house", "shack", "saloon", "store", "school",
                  "warehouse", "station", "church", "ruin", "roof", "wall",
                  "window", "door")),
    ("interior", ("interior", "room", "int/", "int_")),
    ("particle", ("particle", "fx", "smoke", "spark", "flame", "dust")),
    ("ui", ("ui", "hud", "interface", "menu", "pipboy", "inventory")),
    ("clutter", ("clutter", "junk", "cup", "bottle", "plate", "tire", "crate",
                 "barrel", "box", "lamp", "chair", "table", "shelf", "machine",
                 "vending", "can", "tool")),
)

# Operations the deterministic core can reproduce from a recipe.
SAFE_OPERATIONS = (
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

# Operations that are never allowed for the category.
FORBIDDEN_FOR_CATEGORY = {
    "character": ("simplify", "optimize_vertex_cache", "simplify_collision",
                  "merge_materials"),
    "sign_text": ("simplify", "resize", "compress"),
    "unknown": ("simplify", "resize", "compress"),
}

DEFAULT_LIMITS = {
    "max_silhouette_error": 0.03,
    "max_normal_error": 0.08,
    "max_uv_error": 0.001,
    "max_material_changes": 0,
    "max_bbox_error": 0.005,
    "max_hole_edges": 0,
}

_STRICT_LIMITS = {
    **DEFAULT_LIMITS,
    "max_silhouette_error": 0.02,
    "max_normal_error": 0.06,
    "max_uv_error": 0.0005,
    "max_bbox_error": 0.003,
}

_LIMITS_FOR_CATEGORY = {
    "building": _STRICT_LIMITS,
    "weapon": _STRICT_LIMITS,
    "foliage": {**DEFAULT_LIMITS, "max_silhouette_error": 0.04,
                "max_uv_error": 0.002},
}


def _name_text(evidence: dict) -> str:
    source = evidence.get("source") or {}
    material_textures = [
        str(material.get("texture") or "")
        for material in evidence.get("materials") or []
    ]
    return " ".join([str(source.get("path") or "")] + material_textures
                    ).lower().replace("\\", "/")


def _keyword_category(text: str) -> tuple[str, list[str]]:
    for category, words in KEYWORDS:
        hits = [word for word in words if word in text]
        if hits:
            return category, hits[:3]
    return "", []


def classify_evidence(evidence: dict) -> dict:
    """Classify one inspected asset from deterministic evidence."""
    kind = evidence.get("kind")
    metrics = evidence.get("metrics") or {}
    source = evidence.get("source") or {}
    name = str(source.get("path") or "")
    evidence_notes: list[str] = []
    category = ""
    confidence = 0.35

    keyword_category, hits = _keyword_category(_name_text(evidence))
    if keyword_category:
        category = keyword_category
        confidence = 0.66
        evidence_notes.append("name matches " + ", ".join(hits))

    if kind == "texture":
        semantic = str(metrics.get("semantic") or "")
        if semantic == "sign_text":
            category = "sign_text"
            confidence = max(confidence, 0.78)
            evidence_notes.append("texture semantic is sign_text")
        elif semantic == "normal":
            category = category or "static_prop"
            confidence = max(confidence, 0.7)
            evidence_notes.append("normal map")
        elif semantic == "ui":
            category = "ui"
            confidence = max(confidence, 0.8)
            evidence_notes.append("texture semantic is UI")
        elif semantic == "foliage":
            category = "foliage"
            confidence = max(confidence, 0.8)
            evidence_notes.append("texture semantic is foliage")
        if metrics.get("alpha") and metrics.get("text_indicators", {}).get(
                "region_count"):
            category = "sign_text"
            confidence = max(confidence, 0.74)
            evidence_notes.append("alpha texture with detected text regions")

    if kind == "model":
        if metrics.get("skinned"):
            category = "character"
            confidence = max(confidence, 0.95)
            evidence_notes.append("NiSkinInstance/NiSkinPartition present")
        if metrics.get("unsupported_shader_properties"):
            confidence = min(confidence, 0.5)
            evidence_notes.append("unsupported shader properties present")
        if metrics.get("alpha_test_materials") and not category:
            category = "foliage"
            confidence = max(confidence, 0.6)
            evidence_notes.append("alpha-test material on a static mesh")
        triangles = int(metrics.get("triangles_before") or 0)
        materials = int(metrics.get("materials") or 0)
        if not category:
            if materials >= 4:
                category = "building"
                confidence = max(confidence, 0.62)
                evidence_notes.append(f"{materials} material batches")
            elif triangles and triangles <= 300:
                category = "clutter"
                confidence = max(confidence, 0.6)
                evidence_notes.append(f"{triangles} triangles")
            else:
                category = "static_prop"
                evidence_notes.append("default static prop")

    if category not in CATEGORIES:
        category = "unknown"
        confidence = 0.3
        evidence_notes.append("no deterministic category matched")
    if not evidence_notes:
        evidence_notes.append("no strong evidence")

    requires_review = (
        category in ("character", "unknown", "sign_text")
        or bool(metrics.get("unsupported_shader_properties"))
        or confidence < 0.6
    )
    return {
        "category": category,
        "suggested": category,
        "confidence": round(float(min(0.98, max(0.0, confidence))), 2),
        "evidence": evidence_notes,
        "source": "deterministic",
        "deterministic": True,
        "requires_review": requires_review,
        "note": "suggestion only; an AI classification may override it",
    }


def merge_ai_classification(local: dict, ai: dict) -> dict:
    """Combine a deterministic hint and an advisory AI classification."""
    category = ai.get("classification") or ai.get("category")
    if category not in CATEGORIES:
        return local
    confidence = float(ai.get("confidence", 0.0) or 0.0)
    merged = dict(local)
    risky = category in ("character", "sign_text", "unknown")
    if risky or confidence < 0.6:
        merged["ai_suggestion"] = category
        merged["ai_confidence"] = confidence
        merged["requires_review"] = True
        merged["evidence"] = list(local.get("evidence") or []) + [
            f"AI suggested {category} with confidence {confidence:.2f}; "
            f"risky categories require review"
        ]
        return merged
    if local.get("category") != category:
        merged["deterministic_category"] = local.get("category")
    merged.update({
        "category": category,
        "suggested": category,
        "confidence": confidence,
        "source": "ai",
        "requires_review": bool(ai.get("requires_human_review", False)),
    })
    merged["evidence"] = list(local.get("evidence") or []) + [
        f"AI classification {category} (confidence {confidence:.2f})"
    ]
    return merged


def plan_policy(category: str, kind: str = "model",
                classification: dict | None = None) -> dict:
    """Map a category to a deterministic target policy."""
    if category not in CATEGORIES:
        category = "unknown"
    profile = PROFILE_FOR_CATEGORY[category]
    forbidden = set(FORBIDDEN_FOR_CATEGORY.get(category, ()))
    allowed = [op for op in SAFE_OPERATIONS if op not in forbidden]
    limits = dict(_LIMITS_FOR_CATEGORY.get(category, DEFAULT_LIMITS))
    if kind == "texture":
        limits = {
            "max_pixel_error": 0.04,
            "max_alpha_error": 0.01,
            "max_normal_error": 0.08,
            "min_ssim": 0.85,
            "min_ocr_confidence": 0.85,
            "max_vram_increase": 0,
        }
    notes = []
    requires_review = bool((classification or {}).get("requires_review"))
    if category == "character":
        notes.append("inspect only; skinning-aware edits are not enabled in v1")
        requires_review = True
    elif category == "sign_text":
        notes.append("preserve source resolution and text regions")
        requires_review = True
    elif category == "unknown":
        notes.append("preserve and request human review")
        requires_review = True
    elif category == "foliage":
        notes.append("alpha-aware LOD with coverage validation")
    elif category == "building":
        notes.append("silhouette-preserving simplification and stronger "
                     "distant LOD")
    elif category == "clutter":
        notes.append("conservative texture resize and static QEM")
    if kind == "texture":
        allowed = [op for op in allowed if op in (
            "resize", "generate_mipmaps", "compress", "renormalize_normals")]
        if category in ("sign_text", "ui"):
            allowed = ["generate_mipmaps"]
    return {
        "category": category,
        "kind": kind,
        "profile": profile,
        "allowed_operations": allowed,
        "forbidden_operations": sorted(forbidden),
        "validation_limits": limits,
        "requires_review": requires_review,
        "notes": notes,
    }
