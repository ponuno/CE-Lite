"""NIF -> normalized model importer.

Uses the repository's Gamebryo reader (``tools/assets/nif.py``) and keeps the
arrays the simplifier needs: local positions, UVs, normals, vertex colours and
tangents, plus the source block index for the exporter.
"""

from __future__ import annotations

import hashlib
import os
import sys

import numpy as np

_ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "assets")
if _ASSETS not in sys.path:
    sys.path.insert(0, _ASSETS)

import nif as nif_mod  # noqa: E402

from .model import Material, MeshData, Model  # noqa: E402


class ImportError_(Exception):
    pass


def _array(value, width: int):
    if value is None or len(value) == 0:
        return None
    return np.asarray(value, dtype=np.float64).reshape(-1, width)


def detect_game(path: str) -> str:
    """Best-effort game root from a path under ``Data``."""
    current = os.path.abspath(path)
    while True:
        parent = os.path.dirname(current)
        if not parent or parent == current:
            return ""
        if os.path.basename(current).lower() == "data":
            return parent
        current = parent


def import_nif_bytes(data: bytes, source_path: str = "<memory>",
                     game: str = "", allow_skinned: bool = False) -> Model:
    try:
        nif = nif_mod.NifFile(data)
    except Exception as exc:  # noqa: BLE001 - report the parser's message
        raise ImportError_(f"{source_path}: {exc}") from exc

    skinned = [b.type for b in nif.blocks
               if "Skin" in b.type and "Instance" in b.type]
    if skinned and not allow_skinned:
        raise ImportError_(
            f"{source_path}: skinned meshes are not supported in v1 "
            f"({', '.join(sorted(set(skinned)))}); pass allow_skinned=True "
            f"for read-only analysis")
    skin_report = None
    if skinned:
        try:
            from .skinning import describe_skinning_bytes
            skin_report = describe_skinning_bytes(data)
        except Exception:  # noqa: BLE001
            skin_report = {"skinned": True, "status": "unreadable"}

    try:
        scene = nif.scene()
    except Exception as exc:  # noqa: BLE001
        raise ImportError_(f"{source_path}: {exc}") from exc
    if not scene.meshes:
        raise ImportError_(f"{source_path}: no static NiTriShape/NiTriStrips "
                           f"geometry found")

    model = Model(
        source_path=os.path.abspath(source_path),
        source_sha256=hashlib.sha256(data).hexdigest(),
        game=game or detect_game(source_path),
        metadata={
            "format": "nif",
            "nif_version": "20.2.0.7",
            "bs_version": nif.bs_version,
            "blocks": len(nif.blocks),
            "unsupported_properties": dict(scene.unsupported_properties),
            "textures": list(scene.textures),
            "normal_textures": list(scene.normal_textures),
            "shader_textures": list(getattr(scene, "shader_textures", [])),
            "node_count": sum(1 for b in nif.blocks if b.type in nif_mod.NODE_TYPES),
            "skinned": bool(skinned),
            "skinning": skin_report,
        },
    )

    by_key: dict[str, Material] = {}
    for mesh in scene.meshes:
        material = Material.from_nif_mesh(len(model.materials), mesh)
        key = material.key
        if key in by_key:
            material = by_key[key]
        else:
            by_key[key] = material
            model.materials.append(material)

        positions = _array(mesh.local_vertices, 3)
        if positions is None:
            positions = _array(mesh.vertices, 3)
        normals = _array(mesh.local_normals, 3)
        if normals is None:
            normals = _array(mesh.normals, 3)
        uvs = _array(mesh.uvs, 2)
        colors = _array(mesh.colors, 4)
        tangents = _array(mesh.tangents, 3)
        bitangents = _array(mesh.bitangents, 3)
        triangles = np.asarray(mesh.indices, dtype=np.int32).reshape(-1, 3)
        if positions is None or triangles.size == 0:
            continue

        # Drop out-of-range indices instead of guessing.
        limit = positions.shape[0]
        triangles = triangles[(triangles >= 0).all(axis=1)
                              & (triangles < limit).all(axis=1)]
        mesh_data = MeshData(
            name=mesh.name or f"mesh{len(model.meshes)}",
            positions=positions,
            triangles=triangles,
            material=material.index,
            normals=normals,
            uvs=uvs,
            colors=colors,
            tangents=tangents,
            bitangents=bitangents,
            transform=mesh.transform,
            node_path=mesh.node_path,
            data_index=int(getattr(mesh, "data_index", -1)),
            data_type=getattr(mesh, "data_type", "NiTriShapeData"),
            bs_flags=int(getattr(mesh, "bs_flags", 0)),
            uv_sets=int(getattr(mesh, "uv_sets", 0)),
        )
        model.meshes.append(mesh_data)

    if not model.meshes:
        raise ImportError_(f"{source_path}: all geometry was empty")
    if skinned:
        model.metadata["source_vertex_counts"] = [
            mesh.vertex_count for mesh in model.meshes]
        model.metadata["source_triangle_counts"] = [
            mesh.triangle_count for mesh in model.meshes]
    return model


def import_nif(path: str, game: str = "",
               allow_skinned: bool = False) -> Model:
    with open(path, "rb") as f:
        data = f.read()
    return import_nif_bytes(data, path, game, allow_skinned=allow_skinned)
