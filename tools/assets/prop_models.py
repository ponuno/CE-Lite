#!/usr/bin/env python3
"""Per-base-object visual assets for dynamic props.

A dynamic G5M record only carries a collision proxy.  The visible model has to
be a separate F3M instance so the runtime can draw it at the body transform.
This module writes one ``props/<base_form_id>.f3m`` per movable base object,
with vertices in **body-local** space: the selected collision box's centre is
the origin and its axes are the body axes.  The runtime then draws the asset
with ``model = body position * body rotation`` and the initial pose matches the
static placement exactly.

The asset is keyed by the base FormID, not by the reference, so twenty bottles
share one file.  Textures are written into the same ``textures/`` tree as the
cell so the existing runtime texture cache can resolve them.

This module is deliberately independent of ``convert_cell`` at import time to
avoid a cycle; the caller passes the small helpers it already has.
"""

from __future__ import annotations

import math
import os

import convert_textures
import dynamic_objects
import f3m
import nif as nif_mod


def _normalized_rotation(m):
    """Rows of the 3x3 part normalised, matching ``dynamic_objects.box_body``."""
    axes = []
    for r in range(3):
        ax = [m[r][0], m[r][1], m[r][2]]
        length = math.sqrt(sum(v * v for v in ax))
        if length < 1e-9:
            axes.append([1.0 if i == r else 0.0 for i in range(3)])
        else:
            axes.append([v / length for v in ax])
    return axes


def body_local_matrix(shape_transform):
    """Rigid inverse of the box transform: model space -> body-local space.

    The collision box may carry a uniform scale; the body rotation uses the
    normalised axes and the half extents absorb the scale (the same rule as
    ``dynamic_objects.box_body``).  Non-uniform scale is therefore not baked
    into the visual; callers that need it must reject the asset explicitly.
    """
    axes = _normalized_rotation(shape_transform)
    t = (shape_transform[0][3], shape_transform[1][3], shape_transform[2][3])
    inv = nif_mod.identity()
    for i in range(3):
        for j in range(3):
            inv[i][j] = axes[j][i]
    for i in range(3):
        inv[i][3] = -sum(axes[k][i] * t[k] for k in range(3))
    return inv


def _convert_texture(game, raw, out_dir, max_side, fmt, tex3ds, opaque):
    if not raw:
        return None
    source = game.read_texture_source(raw)
    if source is None:
        return None
    info = convert_textures.convert_one(
        source, out_dir, max_side, fmt, True, False, tex3ds, [],
        force_opaque=opaque, fill_padding=opaque)
    return info.get("output")


def ensure_prop(game, form, shapes, prop_root, args, stats: dict | None = None):
    """Write ``props/<base>.f3m`` once; return its path or ``None``.

    ``prop_root`` is the runtime asset root (the directory that contains
    ``props/`` and ``textures/``).  ``args`` supplies ``max_texture``,
    ``max_normal`` and ``no_flip_v``; a minimal namespace is enough.
    """
    model = (getattr(form, "render_model", None) or
             getattr(form, "world_model", None) or
             getattr(form, "model", None))
    if form is None or not model:
        return None
    if not dynamic_objects.is_dynamic_form(form, shapes):
        return None
    shape = dynamic_objects.pick_body_shape(shapes)
    if shape is None:
        return None

    rel = os.path.join("props", f"{form.form_id:08X}.f3m")
    path = os.path.join(prop_root, rel)
    if os.path.isfile(path):
        return path

    try:
        data, _archive, _resolved = game.read_model(model)
        scene = nif_mod.NifFile(data).scene(strip_root=True)
    except Exception:
        return None

    # transform_mesh/group_meshes are owned by convert_cell; import lazily so
    # this module can also be used from tests without a converter cycle.
    import convert_cell

    inv = body_local_matrix(shape.transform)
    meshes = []
    for mesh in scene.meshes:
        if not mesh.vertices or not mesh.indices:
            continue
        meshes.append(convert_cell.transform_mesh(mesh, inv))
    if not meshes:
        return None

    tex3ds = None
    if not getattr(args, "no_textures", False):
        tex3ds = convert_textures.find_tex3ds()
    for mesh in meshes:
        if getattr(args, "no_textures", False):
            mesh.texture = None
            mesh.normal_texture = None
            continue
        mesh.texture = _convert_texture(
            game, mesh.texture, prop_root,
            getattr(args, "max_texture", 256), "auto-etc1", tex3ds, True)
        mesh.normal_texture = _convert_texture(
            game, mesh.normal_texture, prop_root,
            getattr(args, "max_normal", 128), "rgb", tex3ds, False)

    batches = convert_cell.group_meshes(meshes)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    f3m.write_f3m(path, batches, flip_v=not getattr(args, "no_flip_v", False),
                  transparent_last=True)
    if stats is not None:
        stats["props"] = stats.get("props", 0) + 1
        stats["prop_vertices"] = stats.get("prop_vertices", 0) + sum(
            len(m.vertices) for m in batches)
        stats["prop_triangles"] = stats.get("prop_triangles", 0) + sum(
            len(m.indices) // 3 for m in batches)
    return path
