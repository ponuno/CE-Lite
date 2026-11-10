"""Write an optimized model back into a copy of the original NIF.

Only the ``NiTriShapeData`` / ``NiTriStripsData`` blocks are replaced. Every
other block (shaders, materials, collision, nodes, animations, LOD links) is
copied byte-for-byte; block references are indices, so they stay valid. The
header and block-size table are rebuilt with the new sizes.
"""

from __future__ import annotations

import os
import struct
import sys

import numpy as np

_ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "assets")
if _ASSETS not in sys.path:
    sys.path.insert(0, _ASSETS)

import nif as nif_mod  # noqa: E402

from .model import MeshData, Model  # noqa: E402


class ExportError(Exception):
    pass


def _compute_sphere(positions: np.ndarray) -> tuple[tuple[float, float, float], float]:
    lo, hi = positions.min(axis=0), positions.max(axis=0)
    center = (lo + hi) * 0.5
    radius = float(np.max(np.linalg.norm(positions - center, axis=1)))
    return (float(center[0]), float(center[1]), float(center[2])), radius


def _serialize_data(original_block, mesh: MeshData) -> bytes:
    """Serialize a new geometry-data block with the given mesh arrays."""
    positions = np.asarray(mesh.positions, dtype=np.float64)
    if positions.size == 0:
        raise ExportError(f"{mesh.name}: empty mesh")
    if positions.shape[0] > 65535 or mesh.triangle_count > 65535:
        raise ExportError(
            f"{mesh.name}: NIF limits exceeded ({positions.shape[0]} vertices, "
            f"{mesh.triangle_count} triangles; max 65535)")
    n = positions.shape[0]
    tris = np.asarray(mesh.triangles, dtype=np.int64)
    if tris.size and (tris.min() < 0 or tris.max() >= n):
        raise ExportError(f"{mesh.name}: triangle index out of range")

    # Constants from the source block that should survive.
    group = int(getattr(mesh, "_group", 0))
    keep_flags = int(getattr(mesh, "_keep_flags", 0))
    compress_flags = int(getattr(mesh, "_compress_flags", 0))
    consistency = int(getattr(mesh, "_consistency", 0))
    additional = int(getattr(mesh, "_additional", -1))
    flags = int(mesh.bs_flags)

    has_uv = mesh.uvs is not None
    has_colors = mesh.colors is not None
    has_normals = mesh.normals is not None
    has_tangents = mesh.tangents is not None and mesh.bitangents is not None
    if has_uv:
        flags |= 0x0001
    else:
        flags &= ~0x0001
    if has_tangents:
        flags |= 0x1000
    else:
        flags &= ~0x1000

    parts: list[bytes] = []
    parts.append(struct.pack("<iHBB", int(group), n, int(keep_flags) & 0xFF,
                             int(compress_flags) & 0xFF))
    parts.append(b"\x01")          # has vertices
    parts.append(np.asarray(positions, dtype="<f4").tobytes())
    parts.append(struct.pack("<H", flags & 0xFFFF))
    parts.append(b"\x01" if has_normals else b"\x00")
    if has_normals:
        parts.append(np.asarray(mesh.normals, dtype="<f4").tobytes())
    if has_tangents:
        parts.append(np.asarray(mesh.tangents, dtype="<f4").tobytes())
        parts.append(np.asarray(mesh.bitangents, dtype="<f4").tobytes())
    center, radius = _compute_sphere(positions)
    parts.append(struct.pack("<4f", center[0], center[1], center[2], radius))
    parts.append(b"\x01" if has_colors else b"\x00")
    if has_colors:
        parts.append(np.asarray(mesh.colors, dtype="<f4").tobytes())
    uv_sets = 1 if has_uv else 0
    for _ in range(uv_sets):
        parts.append(np.asarray(mesh.uvs, dtype="<f4").tobytes())
    parts.append(struct.pack("<Hi", consistency & 0xFFFF, additional))
    parts.append(struct.pack("<H", int(mesh.triangle_count)))
    if original_block.type == "NiTriStripsData":
        # One three-point strip per triangle: valid and order preserving.
        parts.append(struct.pack("<H", int(mesh.triangle_count)))
        if mesh.triangle_count:
            parts.append(np.full(int(mesh.triangle_count), 3,
                                 dtype="<u2").tobytes())
        parts.append(b"\x01")
        if mesh.triangle_count:
            parts.append(np.asarray(tris, dtype="<u2").reshape(-1).tobytes())
    else:
        parts.append(struct.pack("<I", int(mesh.triangle_count) * 3))
        parts.append(b"\x01" if mesh.triangle_count else b"\x00")
        if mesh.triangle_count:
            parts.append(np.asarray(tris, dtype="<u2").reshape(-1).tobytes())
    return b"".join(parts)


def _serialize_texture_set(strings: list[str]) -> bytes:
    out = bytearray(struct.pack("<I", len(strings)))
    for value in strings:
        raw = value.encode("cp1252", "replace")
        out += struct.pack("<I", len(raw)) + raw
    return bytes(out)


def _texture_set_strings(block, source_bytes: bytes) -> list[str]:
    reader = block.reader(source_bytes)
    count = reader.u32()
    if count > 64:
        raise ExportError(f"implausible texture slot count {count}")
    return [reader.sized_string() for _ in range(count)]


def _texture_rewrite_patches(nif, source_bytes: bytes,
                             rewrites: dict[str, str]) -> dict[int, bytes]:
    """Patch ``BSShaderTextureSet`` blocks whose paths are in ``rewrites``."""
    patches: dict[int, bytes] = {}
    if not rewrites:
        return patches
    normalized = {
        key.replace("\\", "/").lstrip("/").lower():
        value.replace("\\", "/").lstrip("/")
        for key, value in rewrites.items() if key and value
    }
    for idx, block in enumerate(nif.blocks):
        if block.type != "BSShaderTextureSet":
            continue
        try:
            strings = _texture_set_strings(block, source_bytes)
        except Exception:  # noqa: BLE001 - leave unusual blocks untouched
            continue
        changed = False
        for i, value in enumerate(strings):
            key = value.replace("\\", "/").lstrip("/").lower()
            if key in normalized:
                strings[i] = normalized[key]
                changed = True
        if changed:
            patches[idx] = _serialize_texture_set(strings)
    return patches


def patch_nif(source_bytes: bytes, model: Model) -> bytes:
    if model.metadata.get("skinned"):
        expected_v = model.metadata.get("source_vertex_counts")
        expected_t = model.metadata.get("source_triangle_counts")
        if expected_v is not None and expected_t is not None:
            actual_v = [mesh.vertex_count for mesh in model.meshes]
            actual_t = [mesh.triangle_count for mesh in model.meshes]
            if actual_v != list(expected_v) or actual_t != list(expected_t):
                raise ExportError(
                    "skinned geometry changed: NiSkinInstance/NiSkinPartition "
                    "rewriting is not enabled; decimate inside partitions first")
    nif = nif_mod.NifFile(source_bytes)
    if not nif.blocks:
        raise ExportError("source NIF has no blocks")
    patches: dict[int, bytes] = {}
    seen: set[int] = set()
    for mesh in model.meshes:
        idx = int(mesh.data_index)
        if idx < 0 or idx >= len(nif.blocks):
            raise ExportError(f"{mesh.name}: no geometry data block index")
        if idx in seen:
            raise ExportError(f"{mesh.name}: data block {idx} is shared")
        seen.add(idx)
        block = nif.blocks[idx]
        if block.type not in ("NiTriShapeData", "NiTriStripsData"):
            raise ExportError(f"{mesh.name}: block {idx} is {block.type}, "
                              f"not geometry data")
        patches[idx] = _serialize_data(block, mesh)
    patches.update(_texture_rewrite_patches(
        nif, source_bytes, model.metadata.get("texture_rewrites") or {}))
    collision_lod = model.metadata.get("collision_lod")
    collision = {}
    if collision_lod:
        from .collision_write import patch_collision
        collision = patch_collision(source_bytes, collision_lod)
        patches.update(collision.get("patches") or {})

    from .nifpatch import rebuild
    result = rebuild(source_bytes, patches,
                     collision.get("retypes") or {})

    # Immediate round-trip: never hand back a file the reader rejects.
    check = nif_mod.NifFile(result)
    scene = check.scene()
    if len(scene.meshes) == 0:
        raise ExportError("patched NIF has no readable meshes")
    return result


def _attach_extra_constants(model: Model, source_bytes: bytes) -> None:
    """Copy group/consistency/additional fields from source data blocks."""
    nif = nif_mod.NifFile(source_bytes)
    for mesh in model.meshes:
        idx = mesh.data_index
        if not (0 <= idx < len(nif.blocks)):
            continue
        block = nif.blocks[idx]
        r = block.reader(source_bytes)
        group = r.i32()             # group id
        r.u16()                     # vertex count
        keep_flags = r.u8()         # keep flags
        compress_flags = r.u8()     # compress flags
        # Find consistency/additional by reusing the reader's geometry decode.
        geo = nif._geometry_data(block)
        mesh._group = group
        mesh._keep_flags = keep_flags
        mesh._compress_flags = compress_flags
        mesh._consistency = geo.consistency
        mesh._additional = geo.additional


def export_model(model: Model, source_path: str, out_path: str) -> dict:
    with open(source_path, "rb") as f:
        source = f.read()
    _attach_extra_constants(model, source)
    data = patch_nif(source, model)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".",
                exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(data)
    check = nif_mod.NifFile(data)
    scene = check.scene()
    result = {
        "output": os.path.abspath(out_path),
        "bytes": len(data),
        "meshes": len(scene.meshes),
        "triangles": sum(len(m.indices) // 3 for m in scene.meshes),
        "vertices": sum(len(m.vertices) for m in scene.meshes),
    }
    collision_lod = model.metadata.get("collision_lod")
    if collision_lod:
        from .collision_write import patch_collision
        collision = patch_collision(source, collision_lod)
        shapes = check.collision_shapes()
        result["collision"] = {
            "status": collision.get("status"),
            "mode": collision_lod.get("mode", "box"),
            "triangles": sum(len(shape.indices) // 3 for shape in shapes),
            "vertices": sum(len(shape.vertices) for shape in shapes),
            "shapes": len(shapes),
            "types": sorted({shape.type for shape in shapes}),
            "mopp_bypassed": collision.get("mopp_bypassed", []),
        }
    return result
