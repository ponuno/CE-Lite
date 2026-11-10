"""Asset Graph: models, textures, animations, collision and their relations.

The graph is the shared map the planner uses instead of treating every NIF in
isolation. It stores hashes, sizes, material IDs, texture references, LOD links,
animation/collision costs and reverse references (which models use a texture).
"""

from __future__ import annotations

import hashlib
import json
import os
import sys

_ASSETS = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "assets")
if _ASSETS not in sys.path:
    sys.path.insert(0, _ASSETS)

import nif as nif_mod  # noqa: E402

GRAPH_VERSION = 1
MODEL_EXT = (".nif",)
TEXTURE_EXT = (".dds", ".png", ".tga")
ANIM_EXT = (".kf",)


def normalized(path: str) -> str:
    return str(path).replace("\\", "/").lstrip("/")


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _file_id(kind: str, relpath: str) -> str:
    return f"{kind}:{normalized(relpath).lower()}"


def _iter_inputs(inputs) -> list[str]:
    files = []
    for item in inputs:
        if os.path.isdir(item):
            for root, _dirs, names in os.walk(item):
                for name in names:
                    if name.lower().endswith(MODEL_EXT + TEXTURE_EXT + ANIM_EXT):
                        files.append(os.path.join(root, name))
        elif os.path.isfile(item):
            files.append(item)
    return sorted(set(os.path.abspath(f) for f in files))


def _relpath(path: str, root: str) -> str:
    try:
        return normalized(os.path.relpath(path, root))
    except ValueError:
        return normalized(path)


def _texture_meta(path: str) -> dict:
    ext = os.path.splitext(path)[1].lower()
    meta = {"format": ext.lstrip(".").upper(), "width": 0, "height": 0,
            "mips": 1, "has_alpha": False, "estimated_vram": 0}
    try:
        if ext == ".dds":
            from niflod.texture.image import dds_info
            with open(path, "rb") as f:
                data = f.read(128)
            info = dds_info(data[:128])
            meta.update(width=info["width"], height=info["height"],
                        mips=info["mip_count"], format=info["fourcc"])
        else:
            from PIL import Image
            with Image.open(path) as img:
                meta.update(width=img.width, height=img.height,
                            has_alpha=("A" in img.getbands()))
    except Exception as exc:  # noqa: BLE001
        meta["error"] = str(exc)
    w, h, mips = meta["width"], meta["height"], max(1, meta["mips"])
    total = 0
    for _ in range(mips):
        total += max(1, w) * max(1, h) * 4
        w //= 2
        h //= 2
    meta["estimated_vram"] = total
    try:
        from niflod.texture.classify import classify
        from niflod.texture.image import load_texture
        image = load_texture(path)
        meta["semantic"] = classify(image, path)["semantic"]
        meta["has_alpha"] = image.has_alpha
    except Exception:  # noqa: BLE001
        pass
    return meta


def _model_meta(path: str, relpath: str) -> dict:
    meta = {"triangles": 0, "vertices": 0, "meshes": 0, "materials": [],
            "textures": [], "collision": {"count": 0, "types": {},
                                           "triangles": 0, "vertices": 0},
            "animations": [], "lods": [], "unsupported": [], "error": None}
    try:
        nif = nif_mod.NifFile.from_path(path)
        scene = nif.scene()
        meta["triangles"] = sum(len(m.indices) // 3 for m in scene.meshes)
        meta["vertices"] = sum(len(m.vertices) for m in scene.meshes)
        meta["meshes"] = len(scene.meshes)
        meta["unsupported"] = sorted(scene.unsupported_properties)
        seen = set()
        for mesh in scene.meshes:
            slots = list(getattr(mesh, "texture_slots", []) or [])
            if mesh.texture and mesh.texture not in slots:
                slots.insert(0, mesh.texture)
            material = {
                "mesh": mesh.name,
                "triangles": len(mesh.indices) // 3,
                "vertices": len(mesh.vertices),
                "diffuse": normalized(mesh.texture) if mesh.texture else None,
                "normal": normalized(mesh.normal_texture)
                if mesh.normal_texture else None,
                "textures": [normalized(t) for t in slots],
                "alpha_test": bool(mesh.alpha_test),
                "alpha_blend": bool(mesh.alpha_blend),
                "unlit": bool(mesh.unlit),
                "two_sided": bool(mesh.two_sided),
            }
            meta["materials"].append(material)
            for texture in material["textures"]:
                if texture and texture not in seen:
                    seen.add(texture)
                    meta["textures"].append(texture)
        try:
            shapes = nif.collision_shapes()
            meta["collision"] = {
                "count": len(shapes),
                "types": {shape.type: sum(1 for s in shapes if s.type == shape.type)
                          for shape in shapes},
                "vertices": sum(len(s.vertices) for s in shapes),
                "triangles": sum(len(s.indices) // 3 for s in shapes),
            }
        except Exception:  # noqa: BLE001
            pass
    except Exception as exc:  # noqa: BLE001
        meta["error"] = str(exc)
    return meta


def _lod_candidates(relpath: str) -> list[str]:
    stem, _ext = os.path.splitext(normalized(relpath))
    base = stem.lower()
    out = []
    for suffix in ("_lod", "_lod1", "_lod01", "_lod2", "_lod02", "_lod3",
                   "_lod03"):
        out.append((base + suffix + ".nif").lower())
    return out


def scan_assets(inputs, game: str = "", hash_files: bool = True) -> dict:
    files = _iter_inputs(inputs)
    root = os.path.commonpath(inputs) if inputs else ""
    if root and os.path.isfile(root):
        root = os.path.dirname(root)
    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    model_ids: list[str] = []
    texture_ids: list[str] = []
    anim_ids: list[str] = []
    for path in files:
        rel = _relpath(path, root or os.path.dirname(path))
        lower = path.lower()
        if lower.endswith(MODEL_EXT):
            node_id = _file_id("nif", rel)
            meta = _model_meta(path, rel)
            node = {"id": node_id, "path": rel, "abs_path": path,
                    "kind": "model", "sha256": sha256_file(path)
                    if hash_files else "",
                    "bytes": os.path.getsize(path), "meta": meta}
            nodes[node_id] = node
            model_ids.append(node_id)
        elif lower.endswith(TEXTURE_EXT):
            node_id = _file_id("tex", rel)
            meta = _texture_meta(path)
            node = {"id": node_id, "path": rel, "abs_path": path,
                    "kind": "texture", "sha256": sha256_file(path)
                    if hash_files else "",
                    "bytes": os.path.getsize(path), "meta": meta}
            nodes[node_id] = node
            texture_ids.append(node_id)
        elif lower.endswith(ANIM_EXT):
            node_id = _file_id("kf", rel)
            nodes[node_id] = {"id": node_id, "path": rel, "abs_path": path,
                              "kind": "animation",
                              "sha256": sha256_file(path) if hash_files else "",
                              "bytes": os.path.getsize(path), "meta": {}}
            anim_ids.append(node_id)

    # Index textures by their normalized full path suffix for resolved links.
    texture_by_path = {node["path"].lower(): node_id
                       for node_id, node in nodes.items()
                       if node["kind"] == "texture"}
    texture_by_basename = {}
    for node_id, node in nodes.items():
        if node["kind"] == "texture":
            texture_by_basename.setdefault(
                os.path.basename(node["path"]).lower(), node_id)

    model_by_path = {node["path"].lower(): node_id for node_id in model_ids}
    for node_id in model_ids:
        node = nodes[node_id]
        meta = node["meta"]
        for texture in meta["textures"]:
            tex_id = texture_by_path.get(texture.lower())
            if tex_id is None:
                tex_id = texture_by_basename.get(
                    os.path.basename(texture).lower())
            if tex_id is None:
                tex_id = _file_id("tex", texture)
                if tex_id not in nodes:
                    nodes[tex_id] = {
                        "id": tex_id, "path": texture, "abs_path": None,
                        "kind": "texture", "sha256": "", "bytes": 0,
                        "meta": {"external": True},
                    }
                    texture_ids.append(tex_id)
            edges.append({"from": node_id, "to": tex_id, "kind": "texture"})
            nodes[tex_id].setdefault("used_by_models", [])
            if node["path"] not in nodes[tex_id]["used_by_models"]:
                nodes[tex_id]["used_by_models"].append(node["path"])
        for candidate in _lod_candidates(node["path"]):
            target = model_by_path.get(candidate)
            if target:
                edges.append({"from": node_id, "to": target, "kind": "lod"})
                meta["lods"].append(nodes[target]["path"])
        stem = os.path.splitext(os.path.basename(node["path"]))[0].lower()
        for anim_id in anim_ids:
            anim_stem = os.path.splitext(os.path.basename(
                nodes[anim_id]["path"]))[0].lower()
            if anim_stem and (anim_stem in stem or stem in anim_stem):
                edges.append({"from": node_id, "to": anim_id,
                              "kind": "animation"})
                meta["animations"].append(nodes[anim_id]["path"])
    for node in nodes.values():
        node.setdefault("used_by_models", [])
    return {
        "version": GRAPH_VERSION,
        "root": os.path.abspath(root) if root else "",
        "game": game,
        "generated": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc).isoformat(timespec="seconds"),
        "counts": {
            "models": len(model_ids), "textures": len(texture_ids),
            "animations": len(anim_ids),
            "total": len(nodes),
        },
        "nodes": nodes,
        "edges": edges,
    }


def save_graph(graph: dict, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(graph, f, indent=2)
    return path


def load_graph(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def summary(graph: dict) -> dict:
    nodes = graph.get("nodes", {})
    models = [n for n in nodes.values() if n.get("kind") == "model"]
    textures = [n for n in nodes.values() if n.get("kind") == "texture"]
    return {
        "models": len(models),
        "textures": len(textures),
        "animations": len([n for n in nodes.values()
                           if n.get("kind") == "animation"]),
        "triangles": sum(n["meta"].get("triangles", 0) for n in models),
        "texture_bytes": sum(n.get("bytes", 0) for n in textures),
        "models_with_errors": [
            n["path"] for n in models if n["meta"].get("error")
        ],
        "textures_unused": [n["path"] for n in textures
                            if n.get("kind") == "texture"
                            and not n.get("used_by_models")],
        "textures_shared": len([n for n in textures
                                if len(n.get("used_by_models", [])) > 1]),
    }
