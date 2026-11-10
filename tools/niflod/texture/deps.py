"""NIF -> material -> texture dependency scanning and asset manifests."""

from __future__ import annotations

import hashlib
import json
import os
import sys

_ASSETS = os.path.join(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))), "assets")
if _ASSETS not in sys.path:
    sys.path.insert(0, _ASSETS)

import nif as nif_mod  # noqa: E402

from .image import TextureImage, load_texture  # noqa: E402


def _normalize(path: str) -> str:
    return (path or "").replace("\\", "/").lower()


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def scan_nif(path: str, game: str = "") -> dict:
    with open(path, "rb") as f:
        data = f.read()
    nif = nif_mod.NifFile(data)
    scene = nif.scene()
    materials = []
    textures: dict[str, dict] = {}
    for mesh in scene.meshes:
        slots = list(getattr(mesh, "texture_slots", []) or [])
        if mesh.texture and mesh.texture not in slots:
            slots.insert(0, mesh.texture)
        entry = {
            "mesh": mesh.name,
            "node": getattr(mesh, "node_path", ""),
            "triangles": len(mesh.indices) // 3,
            "vertices": len(mesh.vertices),
            "diffuse": _normalize(mesh.texture) if mesh.texture else None,
            "normal": _normalize(mesh.normal_texture) if mesh.normal_texture else None,
            "textures": [_normalize(p) for p in slots],
            "alpha_test": bool(mesh.alpha_test),
            "alpha_blend": bool(mesh.alpha_blend),
            "unlit": bool(mesh.unlit),
        }
        materials.append(entry)
        for slot, tex in enumerate(slots):
            key = _normalize(tex)
            if not key:
                continue
            info = textures.setdefault(key, {
                "path": key,
                "slot": slot,
                "used_by_meshes": [],
                "used_by_materials": [],
            })
            info["used_by_meshes"].append(mesh.name)
            info["used_by_materials"].append(mesh.name)
    return {
        "model": os.path.abspath(path).replace("\\", "/"),
        "source_sha256": hashlib.sha256(data).hexdigest(),
        "game": game,
        "meshes": materials,
        "textures": list(textures.values()),
    }


def scan_nifs(paths: list[str], game: str = "", with_metadata: bool = False) -> dict:
    models = []
    texture_index: dict[str, dict] = {}
    for path in paths:
        try:
            info = scan_nif(path, game)
        except Exception as exc:  # noqa: BLE001
            models.append({"model": path, "error": str(exc)})
            continue
        models.append(info)
        for tex in info["textures"]:
            key = tex["path"]
            entry = texture_index.setdefault(key, {
                "path": key,
                "used_by_models": [],
                "used_by_materials": [],
            })
            entry["used_by_models"].append(os.path.basename(path))
            entry["used_by_materials"].extend(tex["used_by_materials"])
            if with_metadata:
                try:
                    image = load_texture(key, game=game)
                    from .classify import classify
                    entry["metadata"] = {**image.to_dict(),
                                         "semantic": classify(image, key)["semantic"]}
                except Exception as exc:  # noqa: BLE001
                    entry["metadata_error"] = str(exc)
    for entry in texture_index.values():
        entry["used_by_models"] = sorted(set(entry["used_by_models"]))
        entry["used_by_materials"] = sorted(set(entry["used_by_materials"]))
    return {
        "models": models,
        "texture_count": len(texture_index),
        "textures": sorted(texture_index.values(), key=lambda x: x["path"]),
    }


def find_duplicates(paths: list[str], game: str = "") -> list[list[dict]]:
    by_hash: dict[str, list[dict]] = {}
    for path in paths:
        try:
            if os.path.isfile(path):
                digest = _sha256(path)
                size = os.path.getsize(path)
            elif game:
                from .image import load_texture_from_game
                image = load_texture_from_game(path, game)
                digest = image.source_sha256
                size = image.source_bytes
            else:
                continue
        except Exception:  # noqa: BLE001
            continue
        by_hash.setdefault(digest, []).append({"path": path, "bytes": size})
    return [group for group in by_hash.values() if len(group) > 1]


def unused_textures(folder: str, referenced: set[str]) -> list[dict]:
    wanted = {_normalize(p) for p in referenced}
    out = []
    for root, _dirs, files in os.walk(folder):
        for name in files:
            if not name.lower().endswith((".dds", ".png", ".tga")):
                continue
            full = os.path.join(root, name)
            rel = os.path.relpath(full, folder).replace("\\", "/").lower()
            key = rel if rel.startswith(("textures/", "meshes/")) else f"textures/{rel}"
            if key not in wanted and rel not in wanted:
                out.append({"path": full, "bytes": os.path.getsize(full)})
    return out


def build_manifest(nif_path: str, game: str = "",
                   texture_recipe: str | None = None,
                   model_recipe: str | None = None) -> dict:
    info = scan_nif(nif_path, game)
    materials = []
    for mesh in info["meshes"]:
        materials.append({
            "name": mesh["mesh"],
            "diffuse": mesh["diffuse"],
            "normal": mesh["normal"],
            "textures": mesh["textures"],
            "alpha_test": mesh["alpha_test"],
            "alpha_blend": mesh["alpha_blend"],
            "unlit": mesh["unlit"],
        })
    return {
        "model": info["model"],
        "model_sha256": info["source_sha256"],
        "materials": materials,
        "texture_recipe": texture_recipe,
        "mesh_recipe": model_recipe,
        "textures": info["textures"],
    }
