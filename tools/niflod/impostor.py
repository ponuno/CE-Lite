"""Simple billboard/impostor generator for distant foliage/props.

This is the deterministic fallback, not an AI-painted impostor: it creates
crossed or single quads using the source material's texture and full UV range.
Octahedral impostors/atlases can be added later on top of the same output model.
"""

from __future__ import annotations

import json
import os

import numpy as np

from .importer import import_nif
from .model import Material, MeshData, Model
from .nifwriter import export_model_nif
from .hlod import write_obj


def _quad(center, axis_u, axis_v, normal, material_index, name):
    c = np.asarray(center, dtype=np.float64)
    u = np.asarray(axis_u, dtype=np.float64)
    v = np.asarray(axis_v, dtype=np.float64)
    corners = np.array([
        c - u - v, c + u - v, c + u + v, c - u + v,
    ], dtype=np.float64)
    uvs = np.array([[0.0, 1.0], [1.0, 1.0], [1.0, 0.0], [0.0, 0.0]],
                   dtype=np.float64)
    normals = np.tile(np.asarray(normal, dtype=np.float64), (4, 1))
    triangles = np.array([[0, 1, 2], [0, 2, 3]], dtype=np.int32)
    return MeshData(name=name, positions=corners, triangles=triangles,
                    material=material_index, normals=normals, uvs=uvs,
                    data_type="NiTriShapeData")


def build_impostor(source_path: str, mode: str = "cross",
                   material_index: int | None = None,
                   scale: float = 1.0) -> Model:
    source = import_nif(source_path)
    lo, hi = source.bounds()
    center = (lo + hi) * 0.5
    size = high = max(float(np.max(hi - lo)), 1e-6) * float(scale)
    width = high
    height = high
    u = np.array((width * 0.5, 0.0, 0.0))
    v = np.array((0.0, 0.0, height * 0.5))
    w = np.array((0.0, width * 0.5, 0.0))
    if material_index is None:
        material_index = source.meshes[0].material if source.meshes else 0
    material = source.materials[material_index] if source.materials else \
        Material(0, "impostor")
    material = Material(index=0, key=material.key, texture=material.texture,
                        normal_texture=material.normal_texture,
                        alpha=material.alpha, color=material.color,
                        emissive=material.emissive,
                        alpha_blend=material.alpha_blend,
                        alpha_test=material.alpha_test,
                        alpha_threshold=material.alpha_threshold,
                        alpha_func=material.alpha_func,
                        blend_src=material.blend_src,
                        blend_dst=material.blend_dst,
                        two_sided=True, unlit=material.unlit)
    meshes = []
    if mode == "billboard":
        meshes.append(_quad(center, u, v, (0.0, -1.0, 0.0), 0, "Impostor"))
    else:
        meshes.append(_quad(center, u, v, (0.0, -1.0, 0.0), 0, "Impostor_X"))
        meshes.append(_quad(center, w, v, (0.0, 0.0, -1.0), 0, "Impostor_Y"))
    out = Model(source_path=source_path, source_sha256=source.source_sha256,
                game=source.game, meshes=meshes, materials=[material],
                metadata={"mode": mode, "source_triangles": source.triangle_count,
                          "scale": scale})
    return out


def export_impostor(source_path: str, out_dir: str, mode: str = "cross",
                    material_index: int | None = None,
                    scale: float = 1.0) -> dict:
    model = build_impostor(source_path, mode, material_index, scale)
    os.makedirs(out_dir, exist_ok=True)
    nif = os.path.join(out_dir, "impostor.nif")
    obj = os.path.join(out_dir, "impostor.obj")
    npz = os.path.join(out_dir, "impostor.npz")
    info = export_model_nif(model, nif)
    write_obj(model, obj)
    model.save_npz(npz)
    report = {
        "source": os.path.abspath(source_path),
        "mode": mode,
        "output": info,
        "obj": os.path.abspath(obj),
        "npz": os.path.abspath(npz),
        "material": model.materials[0].to_dict(),
        "triangles_before": model.metadata["source_triangles"],
        "triangles_after": model.triangle_count,
    }
    with open(os.path.join(out_dir, "impostor_report.json"), "w",
              encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    return report
