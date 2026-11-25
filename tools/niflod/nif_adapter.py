"""Bridge from ``tools/assets/nif.Mesh`` to the niflod optimizer.

The production cell converter groups NIF geometry into material batches and
then needs to decimate those batches.  This module is the single adapter for
that step: it converts a batch into a :class:`niflod.model.MeshData`, runs the
same attribute-aware QEM optimizer used by the asset tool, and copies the
result back onto the original ``nif.Mesh`` metadata.

Using this adapter instead of a geometry-only decimator keeps UV seams, hard
edges and material boundaries intact.  The adapter deliberately reports what it
did in a stats block; a silent fallback to a different algorithm would make a
converted F3M look as if it had passed the niflod gates when it had not.
"""

from __future__ import annotations

import copy
import os
import sys

import numpy as np

_ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "assets")
if _ASSETS not in sys.path:
    sys.path.insert(0, _ASSETS)

import nif as nif_mod  # noqa: E402

from .model import Material, MeshData, Model  # noqa: E402
from .optimizer import SimplifySettings, simplify_model  # noqa: E402

MIN_DECIMATE_TRIANGLES = 64


def _attribute(value, width: int, count: int):
    if value is None or len(value) != count or count == 0:
        return None
    return np.asarray(value, dtype=np.float64).reshape(-1, width)


def mesh_data_from_nif(mesh, material_index: int = 0) -> MeshData:
    """Convert one ``nif.Mesh`` batch into a niflod ``MeshData``."""
    positions = np.asarray(mesh.vertices, dtype=np.float64)
    if positions.ndim != 2 or positions.shape[1] != 3:
        positions = positions.reshape(-1, 3)
    triangles = np.asarray(mesh.indices, dtype=np.int64).reshape(-1, 3)
    if positions.size and triangles.size:
        limit = positions.shape[0]
        triangles = triangles[(triangles >= 0).all(axis=1)
                              & (triangles < limit).all(axis=1)]
    count = positions.shape[0]
    return MeshData(
        name=mesh.name or "batch",
        positions=positions,
        triangles=np.asarray(triangles, dtype=np.int32),
        material=int(material_index),
        normals=_attribute(mesh.normals, 3, count),
        uvs=_attribute(mesh.uvs, 2, count),
        colors=_attribute(mesh.colors, 4, count),
        tangents=_attribute(mesh.tangents, 3, count),
        bitangents=_attribute(mesh.bitangents, 3, count),
        # Batch vertices are already in cell space.
        transform=np.eye(4, dtype=np.float64),
        node_path=getattr(mesh, "node_path", ""),
        data_index=int(getattr(mesh, "data_index", -1)),
        data_type=getattr(mesh, "data_type", "NiTriShapeData"),
        bs_flags=int(getattr(mesh, "bs_flags", 0)),
        uv_sets=int(getattr(mesh, "uv_sets", 0)),
    )


def nif_mesh_from_mesh_data(source, data: MeshData):
    """Copy an optimized ``MeshData`` back onto a ``nif.Mesh``.

    All material/shading/name metadata comes from ``source``.  Geometry and
    corner attributes come from ``data``.  ``local_*`` arrays are cleared
    because the batch is in cell space and the source local arrays would no
    longer describe the optimized vertices.
    """
    out = copy.copy(source)
    out.vertices = [tuple(float(v) for v in row) for row in data.positions]
    out.normals = ([] if data.normals is None
                   else [tuple(float(v) for v in row) for row in data.normals])
    out.uvs = ([] if data.uvs is None
               else [tuple(float(v) for v in row) for row in data.uvs])
    out.colors = ([] if data.colors is None
                  else [tuple(float(v) for v in row) for row in data.colors])
    out.tangents = ([] if data.tangents is None
                    else [tuple(float(v) for v in row)
                          for row in data.tangents])
    out.bitangents = ([] if data.bitangents is None
                      else [tuple(float(v) for v in row)
                            for row in data.bitangents])
    out.indices = [int(v) for v in data.triangles.reshape(-1)]
    out.local_vertices = []
    out.local_normals = []
    return out


def _material_for(mesh):
    try:
        return Material.from_nif_mesh(0, mesh)
    except Exception:  # noqa: BLE001 - older/fixture meshes may lack fields
        return Material(index=0, key=str(getattr(mesh, "texture", "") or "batch"))


def simplify_nif_meshes(meshes, keep: float, *,
                        min_triangles: int = MIN_DECIMATE_TRIANGLES,
                        skip=None) -> tuple[list, dict]:
    """Simplify material batches with the attribute-aware niflod optimizer.

    ``keep`` is the fraction of triangles to retain (0.5 keeps half).
    Terrain/water batches and batches below ``min_triangles`` are returned
    unchanged unless a custom ``skip`` predicate says otherwise.
    """
    keep = max(0.1, min(0.99, float(keep)))
    stats = {
        "decimator": "niflod-attribute-aware-qem",
        "requested_ratio": keep,
        "attribute_policy": [
            "uv_seams", "hard_edges", "material_boundaries", "bbox",
        ],
        "batches": 0,
        "decimated": 0,
        "unchanged": 0,
        "skipped": 0,
        "triangles_before": 0,
        "triangles_after": 0,
        "errors": [],
        "meshes": [],
    }
    out: list = []
    for mesh in meshes:
        triangles = len(mesh.indices) // 3
        stats["batches"] += 1
        stats["triangles_before"] += triangles
        is_skipped = (
            triangles < min_triangles
            or getattr(mesh, "terrain", False)
            or getattr(mesh, "water", False)
            or (skip is not None and bool(skip(mesh)))
        )
        if is_skipped:
            stats["skipped"] += 1
            stats["triangles_after"] += triangles
            out.append(mesh)
            continue
        try:
            data = mesh_data_from_nif(mesh)
            if data.triangle_count < 2:
                stats["skipped"] += 1
                stats["triangles_after"] += triangles
                out.append(mesh)
                continue
            model = Model(
                source_path=str(getattr(mesh, "name", "") or "batch"),
                meshes=[data],
                materials=[_material_for(mesh)],
            )
            optimized, report = simplify_model(
                model,
                SimplifySettings(
                    target_ratio=keep,
                    preserve_hard_edges=True,
                    preserve_uv_seams=True,
                    preserve_material_boundaries=True,
                    preserve_bbox=True,
                ),
            )
            result = optimized.meshes[0] if optimized.meshes else data
            rebuilt = nif_mesh_from_mesh_data(mesh, result)
            result_triangles = len(rebuilt.indices) // 3
            if result_triangles < triangles:
                stats["decimated"] += 1
            else:
                stats["unchanged"] += 1
            stats["triangles_after"] += result_triangles
            stats["meshes"].append({
                "name": str(getattr(mesh, "name", "") or ""),
                "triangles_before": triangles,
                "triangles_after": result_triangles,
                "mesh_stats": (report.get("mesh_stats") or [{}])[0],
            })
            out.append(rebuilt)
        except Exception as exc:  # noqa: BLE001 - one batch must not fail a cell
            stats["skipped"] += 1
            stats["triangles_after"] += triangles
            stats["errors"].append(
                f"{getattr(mesh, 'name', 'batch')}: {type(exc).__name__}: {exc}")
            out.append(mesh)
    return out, stats


__all__ = [
    "MIN_DECIMATE_TRIANGLES",
    "mesh_data_from_nif",
    "nif_mesh_from_mesh_data",
    "simplify_nif_meshes",
]
