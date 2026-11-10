"""Deterministic operation planner.

The planner reads a profile and an asset profile and emits a candidate operation
chain with rationale. It does not choose the final winner: the external agent can
accept, edit or reject the plan.
"""

from __future__ import annotations

from .character_lod import plan_character_lods
from .material_analysis import analyze_materials
from .model import Model


def plan_asset(model: Model, profile: dict | None = None,
               analysis: dict | None = None) -> dict:
    profile = profile or {}
    materials = analyze_materials(model)
    triangles = model.triangle_count
    max_triangles = int(profile.get("max_triangles") or 20000)
    lod_ratios = profile.get("lod_ratios", [1.0, 0.5, 0.2, 0.08])
    operations = []
    rationale = []
    if profile.get("allow_hidden_geometry_removal", True):
        operations.append({
            "type": "remove_hidden_geometry",
            "settings": {"camera_samples": 64, "resolution": 128},
        })
        rationale.append("remove internal/back-side geometry before decimation")
    if triangles > max_triangles or triangles > 0:
        target_ratio = float(lod_ratios[1] if len(lod_ratios) > 1 else 0.5)
        operations.append({
            "type": "simplify",
            "settings": {
                "target_ratio": target_ratio,
                "silhouette_weight": profile.get("silhouette_weight", 8.0),
                "normal_weight": profile.get("normal_weight", 3.0),
                "uv_weight": profile.get("uv_weight", 6.0),
                "material_boundary_weight": profile.get(
                    "material_boundary_weight", 100.0),
                "preserve_hard_edges": profile.get(
                    "preserve_hard_edges", True),
                "preserve_uv_seams": profile.get("preserve_uv_seams", True),
                "protect_regions": profile.get("protect_regions", []),
                "protect_thin": profile.get("protect_thin", True),
            },
        })
        rationale.append(f"target LOD1 ratio {target_ratio:.2f} from profile "
                         f"'{profile.get('name', 'default')}'")
    if materials["batches"] > 1:
        operations.append({
            "type": "merge_materials",
            "settings": {"group_by": "material", "hlod_candidate": True},
        })
        rationale.append(f"{materials['batches']} material batches suggest "
                         f"material-aware batching/HLOD")
    if any(m["texture_count"] for m in materials["materials"]):
        operations.append({
            "type": "texture_lod",
            "settings": {"scales": profile.get("texture_scales",
                                               [1.0, 0.75, 0.5, 0.25]),
                         "semantic_aware": True},
        })
        rationale.append("link texture resolution to mesh LOD")
    if any("sign" in (m.get("texture") or "") or "text" in
           (m.get("texture") or "") for m in materials["materials"]):
        operations.append({
            "type": "protect_text",
            "settings": {"ocr": True, "minimum_resolution": [1024, 512]},
        })
        rationale.append("sign/text material: OCR/text-region policy required")
    if profile.get("classification") == "character":
        operations.append({
            "type": "character_lod",
            "settings": plan_character_lods(
                bones=int(profile.get("bones", 60)),
                partitions=int(profile.get("partitions", 6))),
        })
        rationale.append("character policy only; skinning-aware edit is not v1")
    return {
        "asset": model.source_path,
        "profile": profile.get("name", "default"),
        "counts": {"triangles": triangles, "meshes": len(model.meshes),
                   "materials": materials["material_count"],
                   "batches": materials["batches"]},
        "operations": operations,
        "rationale": rationale,
        "material_report": materials,
        "status": "proposal",
        "note": "external agent accepts/edits this plan; no files are changed",
    }
