"""Texture-atlas UV rewrite as a deterministic recipe operation.

The texture packer (``niflod.texture.atlas``) returns a mapping with
``uv_scale``/``uv_offset`` per source texture. This module applies that mapping
to a normalized ``Model`` and records texture-reference rewrites for the
exporter, which patches ``BSShaderTextureSet`` blocks in the NIF copy.

No atlas is built here; an external agent or the texture tool decides which
textures to pack. The operation is explicit, hash-checked and reversible like
any other recipe step.
"""

from __future__ import annotations

import numpy as np

from .metrics import mesh_metrics


class AtlasUVError(Exception):
    pass


def _normal(path: str | None) -> str:
    return (path or "").replace("\\", "/").lstrip("/").lower()


def _mapping_table(mapping) -> dict[str, dict]:
    if isinstance(mapping, dict):
        return {_normal(key): dict(value) for key, value in mapping.items()}
    table = {}
    for entry in mapping or []:
        source = entry.get("source")
        if not source:
            raise AtlasUVError("atlas mapping entry has no source texture")
        table[_normal(source)] = dict(entry)
    return table


def _pair(value, name: str) -> np.ndarray:
    try:
        arr = np.asarray(value, dtype=np.float64).reshape(2)
    except Exception as exc:  # noqa: BLE001
        raise AtlasUVError(f"{name} must be a pair of numbers") from exc
    if not np.isfinite(arr).all():
        raise AtlasUVError(f"{name} contains non-finite values")
    return arr


def _uv_bounds(uvs: np.ndarray) -> dict:
    if uvs is None or uvs.size == 0:
        return {"min": [0.0, 0.0], "max": [0.0, 0.0]}
    return {"min": [float(v) for v in uvs.min(axis=0)],
            "max": [float(v) for v in uvs.max(axis=0)]}


def _seam_count(meshes) -> int:
    return sum(mesh_metrics(mesh)["uv_seam_edges"] for mesh in meshes)


def apply_atlas_uv(model, operation: dict) -> tuple[object, dict]:
    """Apply ``uv * uv_scale + uv_offset`` to meshes that use mapped textures.

    ``operation`` keys:
      - ``atlas``: destination texture path (optional; mapping entries may set
        their own ``atlas``);
      - ``mapping``: list of packer entries or ``{source: entry}`` dict;
      - ``clamp``: ``"error"`` (default), ``"clamp"`` or ``"allow"``.
    """
    table = _mapping_table(operation.get("mapping"))
    if not table:
        raise AtlasUVError("atlas_uv operation has an empty mapping")
    default_atlas = operation.get("atlas") or operation.get("texture")
    clamp = str(operation.get("clamp") or "error").lower()
    if clamp not in ("error", "clamp", "allow"):
        raise AtlasUVError(f"unknown clamp policy {clamp!r}")
    tolerance = float(operation.get("tolerance", 1e-4))

    target = model.clone()
    seams_before = _seam_count(target.meshes)
    rewrites: dict[str, str] = dict(
        target.metadata.get("texture_rewrites") or {})
    applied_materials = []
    applied_meshes = []
    skipped = []
    bounds = {}

    for material in target.materials:
        key = _normal(material.texture)
        entry = table.get(key)
        if entry is None:
            continue
        atlas = entry.get("atlas") or default_atlas
        if not atlas:
            raise AtlasUVError(
                f"no atlas texture for {material.texture!r} (set 'atlas')")
        scale = _pair(entry.get("uv_scale", (1.0, 1.0)), "uv_scale")
        offset = _pair(entry.get("uv_offset", (0.0, 0.0)), "uv_offset")
        moved = []
        bound_meshes = [mesh for mesh in target.meshes
                        if mesh.material == material.index]
        if not bound_meshes:
            skipped.append({"material": material.index,
                            "reason": "material has no meshes"})
            continue
        missing_uv = [mesh.name for mesh in bound_meshes
                      if mesh.uvs is None]
        if missing_uv:
            raise AtlasUVError(
                f"cannot atlas {material.texture!r}: no UVs on "
                f"{', '.join(missing_uv)}")
        for mesh in bound_meshes:
            before = mesh.uvs.copy()
            after = before * scale.reshape(1, 2) + offset.reshape(1, 2)
            outside = ((after < -tolerance) | (after > 1.0 + tolerance))
            if outside.any():
                if clamp == "error":
                    lo, hi = after.min(axis=0), after.max(axis=0)
                    raise AtlasUVError(
                        f"{mesh.name}: UV outside [0,1] after atlas mapping "
                        f"(min={lo.tolist()}, max={hi.tolist()}); "
                        f"use clamp='clamp' or 'allow'")
                if clamp == "clamp":
                    after = np.clip(after, 0.0, 1.0)
            mesh.uvs = after
            moved.append(mesh.name)
            bounds[mesh.name] = {"before": _uv_bounds(before),
                                 "after": _uv_bounds(after)}
        if moved:
            rewrites[key] = _normal(atlas)
            material.texture = atlas
            applied_materials.append({
                "material": material.index,
                "source": key,
                "atlas": atlas,
                "uv_scale": [float(v) for v in scale],
                "uv_offset": [float(v) for v in offset],
                "meshes": moved,
            })
            applied_meshes.extend(moved)

    if not applied_materials:
        raise AtlasUVError("no material texture matched the atlas mapping")
    seams_after = _seam_count(target.meshes)
    if seams_after > seams_before:
        raise AtlasUVError(
            f"atlas mapping created {seams_after - seams_before} UV seam(s)")
    if rewrites:
        target.metadata["texture_rewrites"] = rewrites
    stats = {
        "operation": "atlas_uv",
        "clamp": clamp,
        "materials": applied_materials,
        "meshes": applied_meshes,
        "skipped": skipped,
        "uv_seams_before": seams_before,
        "uv_seams_after": seams_after,
        "texture_rewrites": rewrites,
        "uv_bounds": bounds,
    }
    return target, stats


def merge_materials(model, operation: dict | None = None) -> tuple[object, dict]:
    """Collapse materials with an identical full material state.

    This makes draw-call accounting deterministic before an atlas/HLOD merge.
    The NIF exporter still writes geometry only; identical texture/shader state
    is what the runtime batches on.
    """
    target = model.clone()
    groups: dict[tuple, int] = {}
    canonical_old: dict[int, int] = {}
    kept_indices = []
    for material in target.materials:
        state = (_normal(material.texture),
                 _normal(material.normal_texture), material.alpha,
                 tuple(material.color), tuple(material.emissive),
                 material.alpha_blend, material.alpha_test,
                 material.alpha_threshold, material.alpha_func,
                 material.blend_src, material.blend_dst,
                 material.two_sided, material.unlit)
        if state in groups:
            canonical_old[material.index] = groups[state]
        else:
            groups[state] = material.index
            canonical_old[material.index] = material.index
            kept_indices.append(material.index)
    removed = len(target.materials) - len(kept_indices)
    if removed:
        new_index = {old: i for i, old in enumerate(kept_indices)}
        target.materials = [m for m in target.materials
                            if m.index in new_index]
        for material in target.materials:
            material.index = new_index[material.index]
        for mesh in target.meshes:
            mesh.material = new_index[canonical_old.get(
                mesh.material, mesh.material)]
    stats = {"operation": "merge_materials",
             "materials_before": len(model.materials),
             "materials_after": len(target.materials),
             "merged": removed}
    if removed:
        target.metadata["material_merge"] = stats
    return target, stats
