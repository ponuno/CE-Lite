"""Semantic texture classification (suggestion only).

The external AI may override the semantic. This heuristic exists so `analyze`
and batch reports have a useful default, not to make irreversible decisions.
"""

from __future__ import annotations

import os

import numpy as np

from .image import TextureImage

SEMANTICS = (
    "diffuse", "normal", "specular", "gloss", "environment", "glow",
    "alpha_mask", "foliage", "ui", "sign_text", "unknown",
)


def _keywords(path: str) -> list[str]:
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    return [part for part in stem.replace("-", "_").split("_") if part]


def classify(image: TextureImage, path: str | None = None,
             used_by_materials: list[str] | None = None) -> dict:
    path = (path or image.path or "").replace("\\", "/").lower()
    name = os.path.basename(path)
    words = _keywords(path)
    # "textures" is part of almost every path; do not use it as a sign hint.
    context = "/".join(part for part in path.split("/")
                       if part not in ("textures", "data"))
    evidence: list[str] = []

    def has(*needles):
        return any(n in context for n in needles) or any(
            w in words for w in needles)

    if has("normal", "nrm", "bump") or name.endswith("_n.dds") or "_n_" in name:
        semantic = "normal"
        evidence.append("normal-map name")
    elif has("specular", "spec", "roughness", "rough", "gloss") or \
            name.endswith(("_s.dds", "_g.dds")):
        semantic = "gloss" if has("gloss", "rough") else "specular"
        evidence.append("specular/gloss name")
    elif has("glow", "emissive", "emit") or name.endswith("_e.dds"):
        semantic = "glow"
        evidence.append("emissive/glow name")
    elif has("mask", "opacity", "alpha") or name.endswith("_m.dds"):
        semantic = "alpha_mask"
        evidence.append("mask/alpha name")
    elif has("ui", "hud", "interface", "menu", "pipboy"):
        semantic = "ui"
        evidence.append("UI name")
    elif has("tree", "leaf", "leaves", "bush", "shrub", "plant", "grass",
             "foliage", "cactus", "vine", "fern"):
        semantic = "foliage"
        evidence.append("foliage name")
    elif has("sign", "text", "label", "billboard", "poster", "graffiti",
             "letter", "number", "symbol"):
        semantic = "sign_text"
        evidence.append("sign/text name")
    elif has("env", "environment", "cube", "reflect"):
        semantic = "environment"
        evidence.append("environment name")
    else:
        semantic = "diffuse"
        evidence.append("default diffuse")

    alpha = float(np.mean(image.rgba[..., 3] < 250))
    if alpha > 0.01:
        evidence.append(f"alpha coverage {alpha:.1%}")
    if image.width and image.height:
        if image.width > image.height * 2 or image.height > image.width * 2:
            evidence.append("non-square aspect")
    confidence = 0.6 + 0.1 * min(2, len(evidence))
    if used_by_materials:
        evidence.append(f"used by {len(used_by_materials)} material(s)")
    return {
        "semantic": semantic,
        "confidence": min(0.9, confidence),
        "evidence": evidence,
        "has_alpha": image.has_alpha,
        "alpha_coverage": image.alpha_coverage,
        "power_of_two": (image.width & (image.width - 1)) == 0
        and (image.height & (image.height - 1)) == 0,
        "note": "suggestion only; the agent may set a different semantic",
    }
