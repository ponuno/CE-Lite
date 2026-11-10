"""Collision analysis and collision-LOD recommendations.

Render geometry must not be reused as collision. This module reads bhk shapes,
profiles their cost and recommends box/simplified-mesh targets. Writing those
shapes is done by ``collision_write.py`` as an explicit recipe operation
(``simplify_collision``); nothing changes unless the recipe asks for it.
"""

from __future__ import annotations

import json
import os
import sys

_ASSETS = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "assets")
if _ASSETS not in sys.path:
    sys.path.insert(0, _ASSETS)

import nif as nif_mod  # noqa: E402


def analyze_collision(nif_path: str) -> dict:
    nif = nif_mod.NifFile.from_path(nif_path)
    shapes = nif.collision_shapes()
    out = []
    total_vertices = 0
    total_triangles = 0
    for i, shape in enumerate(shapes):
        vertices = len(shape.vertices)
        triangles = len(shape.indices) // 3
        total_vertices += vertices
        total_triangles += triangles
        out.append({
            "index": i,
            "type": shape.type,
            "vertices": vertices,
            "triangles": triangles,
            "dims": list(shape.dims),
            "transform": shape.transform,
        })
    return {
        "path": os.path.abspath(nif_path),
        "shape_count": len(shapes),
        "types": sorted({shape.type for shape in shapes}),
        "vertices": total_vertices,
        "triangles": total_triangles,
        "shapes": out,
    }


def suggest_collision(analysis: dict, profile: dict | None = None) -> dict:
    profile = profile or {}
    max_triangles = int(profile.get("max_collision_triangles") or 500)
    recommendations = []
    has_mesh = any(shape["type"] == "mesh" for shape in analysis["shapes"])
    if analysis["shape_count"] == 0:
        recommendations.append("no collision shapes; keep as-is or add authored "
                               "collision separately")
    elif analysis["triangles"] > max_triangles:
        recommendations.append(
            f"collision has {analysis['triangles']} triangles; build a "
            f"simplified convex/box collision LOD")
    elif analysis["vertices"] > 128 and has_mesh:
        recommendations.append("mesh collision is fine for the near LOD; "
                               "use box/convex for distant LODs")
    if has_mesh:
        recommendations.append("keep render mesh and collision mesh separate")
    near_mode = ("simplified_mesh" if analysis["triangles"] > max_triangles
                 else "keep")
    lods = []
    if analysis["shape_count"]:
        lods = [
            {"lod": "near", "mode": near_mode,
             "ratio": float(profile.get("near_collision_ratio", 0.5))},
            {"lod": "mid", "mode": "simplified_mesh",
             "ratio": float(profile.get("mid_collision_ratio", 0.3))},
            {"lod": "far", "mode": "box"},
        ]
    return {
        "path": analysis["path"],
        "max_collision_triangles": max_triangles,
        "recommendations": recommendations,
        "suggested_modes": (["box", "simplified_mesh"] if analysis["triangles"]
                            else []),
        "recommended_lods": lods,
        "status": "ready" if analysis["shape_count"] else "analysis_only",
        "write_supported": has_mesh,
        "note": ("apply the explicit simplify_collision recipe operation; "
                 "render geometry is never changed"),
    }


def write_collision_report(nif_path: str, out_path: str,
                           profile: dict | None = None) -> dict:
    analysis = analyze_collision(nif_path)
    suggestion = suggest_collision(analysis, profile)
    lods = suggestion.get("recommended_lods") or []
    recipe_operation = None
    if lods:
        far = next((lod for lod in lods if lod["mode"] == "box"), lods[-1])
        recipe_operation = {
            "type": "simplify_collision",
            "settings": {"mode": far["mode"],
                         "max_triangles": suggestion["max_collision_triangles"]},
        }
    report = {"analysis": analysis, "suggestion": suggestion,
              "collision_recipe": {
                  "version": 1,
                  "source_sha256": _file_sha256(nif_path),
                  "operations": ([recipe_operation] if recipe_operation else []),
                  "status": "proposal",
              }}
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    return report


def _file_sha256(path: str) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()
