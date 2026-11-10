"""Asset profiling: find the real cost before changing geometry.

Produces per-asset triangles/vertices/draw calls/materials/texture memory,
animation/collision cost, streaming size and VRAM estimates, plus hotspots and
deterministic recommendations. The AI planner consumes this report; the tool
does not decide the final optimization by itself.
"""

from __future__ import annotations

import json
import os
from collections import Counter

from .asset_graph import summary


def _material_key(material: dict) -> tuple:
    return (material.get("diffuse"), material.get("normal"),
            material.get("alpha_test"), material.get("alpha_blend"),
            material.get("unlit"), material.get("two_sided"))


def profile_graph(graph: dict, profile: dict | None = None) -> dict:
    profile = profile or {}
    max_triangles = int(profile.get("max_triangles") or 20000)
    max_texture_vram = int(profile.get("max_texture_vram") or 4 * 1024 * 1024)
    max_collision_triangles = int(profile.get("max_collision_triangles") or 500)
    nodes = graph.get("nodes", {})
    textures = {nid: node for nid, node in nodes.items()
                if node.get("kind") == "texture"}
    models = {nid: node for nid, node in nodes.items()
              if node.get("kind") == "model"}
    texture_use: dict[str, list[str]] = {}
    for edge in graph.get("edges", []):
        if edge.get("kind") == "texture":
            texture_use.setdefault(edge["to"], []).append(edge["from"])

    assets = []
    for nid, node in models.items():
        meta = node.get("meta", {})
        materials = meta.get("materials", [])
        material_keys = {_material_key(m) for m in materials}
        texture_ids = [edge["to"] for edge in graph.get("edges", [])
                       if edge.get("kind") == "texture"
                       and edge.get("from") == nid]
        texture_vram = sum(textures[t]["meta"].get("estimated_vram", 0)
                           for t in texture_ids if t in textures)
        texture_bytes = sum(textures[t].get("bytes", 0)
                            for t in texture_ids if t in textures)
        animation_bytes = sum(
            nodes[e["to"]].get("bytes", 0) for e in graph.get("edges", [])
            if e.get("kind") == "animation" and e.get("from") == nid
            and e["to"] in nodes)
        collision = meta.get("collision", {})
        vertex_bytes = meta.get("vertices", 0) * 24
        index_bytes = meta.get("triangles", 0) * 6
        issues = []
        if meta.get("error"):
            issues.append({"kind": "import_error", "severity": "error",
                           "message": meta["error"]})
        if meta.get("triangles", 0) > max_triangles:
            issues.append({"kind": "triangles", "severity": "high",
                           "message": f"{meta['triangles']} triangles > "
                                      f"profile limit {max_triangles}"})
        if len(material_keys) > 1:
            issues.append({"kind": "draw_calls", "severity": "medium",
                           "message": f"{len(material_keys)} material batches; "
                                      f"consider material merge/HLOD"})
        if texture_vram > max_texture_vram:
            issues.append({"kind": "texture_vram", "severity": "high",
                           "message": f"textures use {texture_vram / 1048576:.1f} "
                                      f"MiB VRAM"})
        if collision.get("triangles", 0) > max_collision_triangles:
            issues.append({"kind": "collision", "severity": "medium",
                           "message": f"collision has "
                                      f"{collision['triangles']} triangles"})
        if meta.get("unsupported"):
            issues.append({"kind": "unsupported_shader", "severity": "warning",
                           "message": "unsupported shader properties: "
                                      + ", ".join(meta["unsupported"])})
        if meta.get("skinned"):
            issues.append({"kind": "skinned", "severity": "warning",
                           "message": "skinned mesh: use character-lod policy; "
                                      "geometry decimation is disabled"})
        assets.append({
            "id": nid,
            "path": node["path"],
            "kind": "model",
            "sha256": node.get("sha256", ""),
            "bytes": node.get("bytes", 0),
            "triangles": meta.get("triangles", 0),
            "vertices": meta.get("vertices", 0),
            "meshes": meta.get("meshes", 0),
            "draw_calls": len(material_keys),
            "materials": len(materials),
            "material_batches": len(material_keys),
            "textures": len(set(texture_ids)),
            "texture_bytes": texture_bytes,
            "texture_vram": texture_vram,
            "animation_bytes": animation_bytes,
            "collision": collision,
            "collision_triangles": collision.get("triangles", 0),
            "vertex_bytes": vertex_bytes,
            "index_bytes": index_bytes,
            "estimated_streaming_bytes": (node.get("bytes", 0)
                                           + texture_bytes + animation_bytes),
            "estimated_vram": texture_vram + vertex_bytes + index_bytes,
            "issues": issues,
            "recommendations": [issue["message"] for issue in issues
                                if issue["kind"] != "import_error"],
        })

    texture_assets = []
    for nid, node in textures.items():
        meta = node.get("meta", {})
        texture_assets.append({
            "id": nid, "path": node["path"], "bytes": node.get("bytes", 0),
            "sha256": node.get("sha256", ""),
            "width": meta.get("width", 0), "height": meta.get("height", 0),
            "mips": meta.get("mips", 1), "format": meta.get("format"),
            "semantic": meta.get("semantic"),
            "estimated_vram": meta.get("estimated_vram", 0),
            "used_by_models": node.get("used_by_models", []),
        })

    def top(items, key, n=10):
        return sorted(items, key=lambda item: item.get(key, 0),
                      reverse=True)[:n]

    totals = {
        "models": len(assets),
        "textures": len(texture_assets),
        "triangles": sum(a["triangles"] for a in assets),
        "vertices": sum(a["vertices"] for a in assets),
        "draw_calls": sum(a["draw_calls"] for a in assets),
        "texture_bytes": sum(a["bytes"] for a in texture_assets),
        "texture_vram": sum(a["estimated_vram"] for a in texture_assets),
        "collision_triangles": sum(a["collision_triangles"] for a in assets),
        "estimated_streaming_bytes": sum(
            a["estimated_streaming_bytes"] for a in assets),
    }
    # Duplicate texture bytes by hash.
    by_hash: dict[str, list[dict]] = {}
    for tex in texture_assets:
        if tex["sha256"]:
            by_hash.setdefault(tex["sha256"], []).append(tex)
    duplicates = [group for group in by_hash.values() if len(group) > 1]
    duplicate_savings = sum(
        sum(t["bytes"] for t in group[1:]) for group in duplicates)
    return {
        "profile": profile.get("name", "default"),
        "summary": summary(graph),
        "totals": totals,
        "assets": sorted(assets, key=lambda a: a["estimated_vram"],
                         reverse=True),
        "textures": sorted(texture_assets,
                           key=lambda t: t["estimated_vram"], reverse=True),
        "hotspots": {
            "triangles": top(assets, "triangles"),
            "draw_calls": top(assets, "draw_calls"),
            "texture_vram": top(assets, "texture_vram"),
            "collision": top(assets, "collision_triangles"),
            "textures": top(texture_assets, "estimated_vram"),
        },
        "duplicate_texture_groups": duplicates,
        "duplicate_texture_savings_bytes": duplicate_savings,
        "manual_review": [
            {"path": a["path"], "reason": [i["message"] for i in a["issues"]]}
            for a in assets if any(i["severity"] in ("error", "high")
                                  for i in a["issues"])
        ],
    }


def save_profile(report: dict, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    return path


def top_recommendations(report: dict, limit: int = 20) -> list[dict]:
    out = []
    for asset in report.get("assets", []):
        for issue in asset.get("issues", []):
            out.append({"path": asset["path"], **issue})
    priority = {"error": 0, "high": 1, "medium": 2, "warning": 3}
    out.sort(key=lambda item: priority.get(item.get("severity"), 9))
    return out[:limit]
