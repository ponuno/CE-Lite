"""Per-material simplification rules.

Bethesda meshes often carry one material per shape. These rules make a profile
material-aware without letting the agent edit binary data: metal keeps creases,
glass keeps alpha/seams, skin/face is conservative, grunge/dirt may be reduced
more aggressively.
"""

from __future__ import annotations

import copy

from .optimizer import SimplifySettings


def classify_material(material, mesh_name: str = "") -> str:
    text = " ".join([
        (material.texture or "") if material else "",
        (material.normal_texture or "") if material else "",
        mesh_name or "",
    ]).lower().replace("\\", "/")
    text = text.replace("textures/", "").replace("data/", "")
    if any(k in text for k in ("face", "head", "skin", "eye", "hair")):
        return "skin"
    if any(k in text for k in ("glass", "window", "transparent", "pane")):
        return "glass"
    if any(k in text for k in ("sign", "text", "label", "poster", "billboard")):
        return "text"
    if any(k in text for k in ("metal", "steel", "iron", "chrome", "aluminum")):
        return "metal"
    if any(k in text for k in ("wood", "plank", "timber", "board")):
        return "wood"
    if any(k in text for k in ("concrete", "stone", "rock", "brick", "rubble")):
        return "concrete"
    if any(k in text for k in ("cloth", "fabric", "leather", "canvas")):
        return "fabric"
    if any(k in text for k in ("dirt", "grunge", "dust", "rust", "mud")):
        return "dirt"
    return "default"


def adjust_settings(settings: SimplifySettings, material, mesh_name: str = ""
                    ) -> tuple[SimplifySettings, dict]:
    rule = classify_material(material, mesh_name)
    s = copy.deepcopy(settings)
    protect = list(s.protect_regions)
    if rule == "skin":
        s.silhouette_weight *= 1.6
        s.normal_weight *= 1.6
        s.uv_weight *= 1.3
        s.max_error_ratio *= 0.6
        protect.append("face")
    elif rule == "glass":
        s.max_error_ratio *= 0.5
        s.preserve_uv_seams = True
        s.preserve_hard_edges = True
        protect.extend(("uv_seams", "hard_edges"))
    elif rule == "text":
        s.uv_weight *= 1.8
        s.silhouette_weight *= 1.2
        s.preserve_uv_seams = True
        s.max_error_ratio *= 0.7
        protect.append("uv_seams")
    elif rule == "metal":
        s.normal_weight *= 1.6
        s.preserve_hard_edges = True
        protect.append("hard_edges")
    elif rule == "wood":
        s.normal_weight *= 1.2
    elif rule == "fabric":
        s.silhouette_weight *= 1.2
        s.normal_weight *= 1.2
    elif rule == "dirt":
        s.silhouette_weight *= 0.75
        s.normal_weight *= 0.75
        s.max_error_ratio *= 1.25
    if any(k in (mesh_name or "").lower() for k in ("weapon", "gun", "rifle",
                                                    "pistol", "sword", "knife")):
        protect.append("weapon_edge")
    s.protect_regions = tuple(dict.fromkeys(protect))
    return s, {"rule": rule, "material": getattr(material, "index", None),
               "texture": getattr(material, "texture", None)}
