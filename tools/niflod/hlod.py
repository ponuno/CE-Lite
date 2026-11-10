"""HLOD: merge distant models into fewer material batches.

The output is a standalone static NIF (no collision/animation) plus OBJ and the
internal npz model. Meshes are grouped by material so texture assignments stay
intact; the merged batch is simplified with the same attribute-aware optimizer.
"""

from __future__ import annotations

import os

import numpy as np

from .exporter import export_model
from .importer import import_nif
from .metrics import metrics_report
from .model import Material, MeshData, Model
from .nifwriter import export_model_nif
from .optimizer import SimplifySettings, simplify_model


def _transform_points(mesh: MeshData) -> np.ndarray:
    hom = np.concatenate([mesh.positions,
                          np.ones((mesh.vertex_count, 1))], axis=1)
    return (mesh.transform @ hom.T).T[:, :3]


def _transform_vectors(mesh: MeshData, values: np.ndarray) -> np.ndarray:
    m = mesh.transform[:3, :3]
    out = values @ m.T
    n = np.linalg.norm(out, axis=1, keepdims=True)
    return out / np.maximum(n, 1e-9)


def _is_foliage(material: Material) -> bool:
    name = (material.texture or "").lower()
    return (material.alpha_test or material.alpha_blend) and any(
        word in name for word in ("tree", "leaf", "leaves", "bush", "plant",
                                  "grass", "shrub", "fern", "vine"))


def _cross_quads(lo, hi, material_index: int, name: str) -> list[MeshData]:
    center = (np.asarray(lo) + np.asarray(hi)) * 0.5
    size = max(float(np.max(np.asarray(hi) - np.asarray(lo))), 1e-6)
    u = np.array((size * 0.5, 0.0, 0.0))
    v = np.array((0.0, 0.0, size * 0.5))
    w = np.array((0.0, size * 0.5, 0.0))
    uvs = np.array([[0.0, 1.0], [1.0, 1.0], [1.0, 0.0], [0.0, 0.0]])
    tris = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int32)
    out = []
    for label, axis, normal in (("X", u, (0.0, -1.0, 0.0)),
                                ("Y", w, (0.0, 0.0, -1.0))):
        corners = np.array([center - axis - v, center + axis - v,
                            center + axis + v, center - axis + v])
        out.append(MeshData(
            name=f"{name}_{label}", positions=corners, triangles=tris,
            material=material_index, uvs=uvs.copy(),
            normals=np.tile(np.asarray(normal, dtype=np.float64), (4, 1)),
            data_type="NiTriShapeData"))
    return out


def merge_models(models: list[Model], group_by_material: bool = True,
                 billboard_foliage: bool = False) -> Model:
    """Merge meshes from several models into one world-space Model."""
    groups: dict[str, list[tuple[Model, MeshData]]] = {}
    materials: dict[str, Material] = {}
    for model in models:
        for mesh in model.meshes:
            material = model.materials[mesh.material] if model.materials else \
                Material(0, "default")
            key = material.key if group_by_material else "all"
            groups.setdefault(key, []).append((model, mesh))
            materials.setdefault(key, material)
    out = Model(source_path=models[0].source_path if models else "hlod.nif",
                source_sha256="", game=models[0].game if models else "")
    billboard_groups = []
    for key, items in groups.items():
        positions = []
        normals = []
        uvs = []
        colors = []
        tangents = []
        bitangents = []
        tris = []
        offset = 0
        has_uv = all(mesh.uvs is not None for _model, mesh in items)
        has_colors = all(mesh.colors is not None for _model, mesh in items)
        has_tangents = all(mesh.tangents is not None and
                           mesh.bitangents is not None
                           for _model, mesh in items)
        names = []
        for model, mesh in items:
            world = _transform_points(mesh)
            positions.append(world)
            normals.append(_transform_vectors(mesh, mesh.normals)
                           if mesh.normals is not None
                           else np.tile((0.0, 0.0, 1.0), (mesh.vertex_count, 1)))
            if has_uv:
                uvs.append(mesh.uvs)
            if has_colors:
                colors.append(mesh.colors)
            if has_tangents:
                tangents.append(_transform_vectors(mesh, mesh.tangents))
                bitangents.append(_transform_vectors(mesh, mesh.bitangents))
            tris.append(mesh.triangles + offset)
            offset += mesh.vertex_count
            names.append(mesh.name)
        material = materials[key]
        mat_index = len(out.materials)
        material = Material(index=mat_index, key=material.key,
                            texture=material.texture,
                            normal_texture=material.normal_texture,
                            alpha=material.alpha, color=material.color,
                            emissive=material.emissive,
                            alpha_blend=material.alpha_blend,
                            alpha_test=material.alpha_test,
                            alpha_threshold=material.alpha_threshold,
                            alpha_func=material.alpha_func,
                            blend_src=material.blend_src,
                            blend_dst=material.blend_dst,
                            two_sided=material.two_sided, unlit=material.unlit)
        out.materials.append(material)
        if billboard_foliage and _is_foliage(material):
            all_positions = np.vstack(positions) if positions else np.zeros((0, 3))
            if all_positions.size:
                lo = all_positions.min(axis=0)
                hi = all_positions.max(axis=0)
                name = "HLOD_" + (key.split("|", 1)[0].split("/")[-1]
                                  or "billboard")
                out.meshes.extend(_cross_quads(lo, hi, mat_index, name))
                billboard_groups.append({
                    "key": key,
                    "texture": material.texture,
                    "quads": 2,
                    "source_meshes": len(items),
                })
                continue
        merged = MeshData(
            name="HLOD_" + (key.split("|", 1)[0].split("/")[-1] or "batch"),
            positions=np.vstack(positions),
            triangles=np.vstack(tris).astype(np.int32),
            material=mat_index,
            normals=np.vstack(normals),
            uvs=np.vstack(uvs) if has_uv else None,
            colors=np.vstack(colors) if has_colors else None,
            tangents=np.vstack(tangents) if has_tangents else None,
            bitangents=np.vstack(bitangents) if has_tangents else None,
            node_path="/".join(names),
            data_type="NiTriShapeData",
        )
        out.meshes.append(merged)
    if billboard_groups:
        out.metadata["billboard_groups"] = billboard_groups
    return out


def write_obj(model: Model, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("# niflod HLOD export\n")
        v_offset = 1
        for mesh in model.meshes:
            world = _transform_points(mesh)
            f.write(f"o {mesh.name}\n")
            for p in world:
                f.write(f"v {p[0]:.6f} {p[1]:.6f} {p[2]:.6f}\n")
            if mesh.uvs is not None:
                for uv in mesh.uvs:
                    f.write(f"vt {uv[0]:.6f} {uv[1]:.6f}\n")
            normals = (_transform_vectors(mesh, mesh.normals)
                       if mesh.normals is not None else None)
            if normals is not None:
                for n in normals:
                    f.write(f"vn {n[0]:.6f} {n[1]:.6f} {n[2]:.6f}\n")
            for tri in mesh.triangles:
                parts = []
                for idx in tri:
                    vi = v_offset + int(idx)
                    if mesh.uvs is not None and normals is not None:
                        parts.append(f"{vi}/{vi}/{vi}")
                    elif mesh.uvs is not None:
                        parts.append(f"{vi}/{vi}")
                    elif normals is not None:
                        parts.append(f"{vi}//{vi}")
                    else:
                        parts.append(str(vi))
                f.write("f " + " ".join(parts) + "\n")
            v_offset += mesh.vertex_count
    return path


def build_hlod(paths: list[str], out_dir: str, ratio: float = 0.25,
               profile: dict | None = None, game: str = "",
               group_by_material: bool = True,
               billboard_foliage: bool = False) -> dict:
    models = [import_nif(path, game=game) for path in paths]
    if not models:
        raise ValueError("no models")
    merged = merge_models(models, group_by_material=group_by_material,
                          billboard_foliage=billboard_foliage)
    settings = SimplifySettings.from_dict({
        "target_ratio": float(ratio),
        "preserve_bbox": True,
        "remove_hidden_geometry": False,
        **(profile or {}),
    })
    optimized, stats = simplify_model(merged, settings)
    os.makedirs(out_dir, exist_ok=True)
    out_nif = os.path.join(out_dir, "hlod.nif")
    out_obj = os.path.join(out_dir, "hlod.obj")
    out_npz = os.path.join(out_dir, "hlod.npz")
    nif_info = export_model_nif(optimized, out_nif)
    write_obj(optimized, out_obj)
    optimized.save_npz(out_npz)
    before_meshes = sum(len(m.meshes) for m in models)
    report = {
        "sources": [os.path.abspath(p) for p in paths],
        "output": nif_info,
        "obj": os.path.abspath(out_obj),
        "npz": os.path.abspath(out_npz),
        "ratio": ratio,
        "group_by_material": group_by_material,
        "billboard_foliage": billboard_foliage,
        "billboard_groups": merged.metadata.get("billboard_groups", []),
        "draw_calls_before": before_meshes,
        "draw_calls_after": len(optimized.meshes),
        "triangles_before": sum(m.triangle_count for m in models),
        "triangles_merged": merged.triangle_count,
        "triangles_after": optimized.triangle_count,
        "materials": len(optimized.materials),
        "textures": sorted({m.texture for m in optimized.materials if m.texture}),
        "stats": stats,
        "metrics": metrics_report(merged, optimized),
    }
    import json
    with open(os.path.join(out_dir, "hlod_report.json"), "w",
              encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    return report
