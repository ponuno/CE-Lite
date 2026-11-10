"""Material state and draw-call analysis."""

from __future__ import annotations

from collections import Counter, defaultdict

from .model import Model


def _material_state(material) -> dict:
    alpha = ("blend" if material.alpha_blend else
             "test" if material.alpha_test else "opaque")
    return {
        "texture": (material.texture or "").replace("\\", "/").lower(),
        "normal": (material.normal_texture or "").replace("\\", "/").lower(),
        "alpha_mode": alpha,
        "alpha_threshold": material.alpha_threshold,
        "blend_src": material.blend_src,
        "blend_dst": material.blend_dst,
        "two_sided": bool(material.two_sided),
        "unlit": bool(material.unlit),
        "texture_count": sum(1 for t in (material.texture,
                                         material.normal_texture) if t),
    }


def analyze_materials(model: Model) -> dict:
    materials = []
    batches: dict[str, list[str]] = defaultdict(list)
    for material in model.materials:
        state = _material_state(material)
        batch_key = "|".join(str(v) for v in (
            state["texture"], state["normal"], state["alpha_mode"],
            state["blend_src"], state["blend_dst"], state["two_sided"],
            state["unlit"]))
        batches[batch_key].append(str(material.index))
        materials.append({
            "index": material.index,
            "batch_key": batch_key,
            **state,
            "meshes": [mesh.name for mesh in model.meshes
                       if mesh.material == material.index],
        })
    duplicate_groups = [group for group in batches.values() if len(group) > 1]
    alpha_modes = Counter(m["alpha_mode"] for m in materials)
    same_diffuse: dict[str, list[int]] = defaultdict(list)
    for m in materials:
        if m["texture"]:
            same_diffuse[m["texture"]].append(m["index"])
    near_duplicates = [{
        "texture": texture,
        "materials": ids,
        "note": "same diffuse, different normal/alpha/flags; verify before merging",
    } for texture, ids in same_diffuse.items() if len(ids) > 1]
    atlas_groups = []
    by_state: dict[tuple, list] = defaultdict(list)
    for material in model.materials:
        if not material.texture:
            continue
        state = (material.normal_texture or "",
                 bool(material.alpha_blend), bool(material.alpha_test),
                 material.alpha_threshold, material.blend_src,
                 material.blend_dst, bool(material.two_sided),
                 bool(material.unlit))
        by_state[state].append(material)
    for state, members in sorted(by_state.items(), key=lambda item:
                                 str(item[0])):
        textures = sorted({(m.texture or "").lower() for m in members})
        if len(textures) < 2:
            continue
        atlas_groups.append({
            "textures": textures,
            "materials": [m.index for m in members],
            "state": {
                "normal": state[0],
                "alpha_blend": state[1],
                "alpha_test": state[2],
                "alpha_threshold": state[3],
                "blend_src": state[4],
                "blend_dst": state[5],
                "two_sided": state[6],
                "unlit": state[7],
            },
            "note": ("compatible material state; atlas_uv can merge these "
                     "draw calls with one texture"),
        })
    return {
        "material_count": len(materials),
        "draw_calls": len(set(m["batch_key"] for m in materials)),
        "meshes": len(model.meshes),
        "batches": len(set(m["batch_key"] for m in materials)),
        "duplicate_batches": duplicate_groups,
        "near_duplicate_materials": near_duplicates,
        "atlas_groups": atlas_groups,
        "alpha_modes": dict(alpha_modes),
        "normal_maps": sum(1 for m in materials if m["normal"]),
        "unlit": sum(1 for m in materials if m["unlit"]),
        "two_sided": sum(1 for m in materials if m["two_sided"]),
        "materials": materials,
        "recommendations": _recommendations(materials, duplicate_groups,
                                            near_duplicates, model,
                                            atlas_groups),
    }


def _recommendations(materials, duplicate_groups, near_duplicates, model,
                     atlas_groups=None):
    atlas_groups = atlas_groups or []
    out = []
    if duplicate_groups:
        out.append(f"{len(duplicate_groups)} duplicate material batch(es): "
                   f"merge meshes or use HLOD")
    if near_duplicates:
        out.append(f"{len(near_duplicates)} diffuse texture(s) reused with "
                   f"different material state; verify atlas/merge safety")
    if atlas_groups:
        out.append(f"{len(atlas_groups)} atlas-compatible material group(s): "
                   f"run texture atlas + atlas_uv to cut draw calls")
    if len(materials) > 4:
        out.append(f"{len(materials)} material batches; draw-call reduction "
                   f"may be more valuable than more triangle cuts")
    if any(m["alpha_mode"] == "blend" for m in materials):
        out.append("alpha-blend materials: keep sorting/overdraw in mind")
    if any(m["normal"] for m in materials):
        out.append("normal maps present: lower normal-map resolution separately")
    return out


def aggregate_materials(graph: dict) -> dict:
    nodes = graph.get("nodes", {})
    per_model = []
    material_textures: Counter = Counter()
    for node in nodes.values():
        if node.get("kind") != "model":
            continue
        meta = node.get("meta", {})
        materials = meta.get("materials", [])
        keys = set()
        for material in materials:
            key = (material.get("diffuse"), material.get("normal"),
                   material.get("alpha_test"), material.get("alpha_blend"),
                   material.get("unlit"), material.get("two_sided"))
            keys.add(key)
            for texture in material.get("textures", []):
                material_textures[texture] += 1
        per_model.append({
            "path": node["path"],
            "materials": len(materials),
            "batches": len(keys),
            "duplicate_materials": len(materials) - len(keys),
        })
    shared = [{"texture": tex, "references": count}
              for tex, count in material_textures.items() if count > 1]
    return {
        "models": per_model,
        "total_materials": sum(m["materials"] for m in per_model),
        "total_batches": sum(m["batches"] for m in per_model),
        "duplicate_materials": sum(m["duplicate_materials"] for m in per_model),
        "shared_textures": sorted(shared, key=lambda x: -x["references"])[:50],
    }
