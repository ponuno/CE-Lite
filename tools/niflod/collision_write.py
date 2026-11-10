"""Write simplified collision back into a NIF copy.

Only ``hkPackedNiTriStripsData`` is rewritten for now; the surrounding
``bhkPackedNiTriStripsShape`` / rigid body / collision object blocks keep their
transform, Havok scale and material. Because a stale MOPP tree would describe
the old triangles, the rigid body is re-pointed directly at the packed shape
when the source wrapped it in ``bhkMoppBvTreeShape``. The unused MOPP block
stays in the file, unreferenced.

Collision is an explicit recipe operation (``simplify_collision``); the render
mesh and every non-collision block are untouched.
"""

from __future__ import annotations

import os
import struct
import sys

import numpy as np

_ASSETS = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "assets")
if _ASSETS not in sys.path:
    sys.path.insert(0, _ASSETS)

import nif as nif_mod  # noqa: E402

HAVOK_SCALE = nif_mod.HAVOK_SCALE
PACKED_DATA = "hkPackedNiTriStripsData"
PACKED_SHAPE = "bhkPackedNiTriStripsShape"
MOPP = "bhkMoppBvTreeShape"
BODY_TYPES = ("bhkRigidBody", "bhkRigidBodyT")
COLLISION_OBJECTS = ("bhkCollisionObject", "bhkPCollisionObject",
                     "bhkSPCollisionObject", "bhkNPCollisionObject")


class CollisionWriteError(Exception):
    pass


def _parse_packed(nif, block) -> dict:
    r = block.reader(nif.data)
    triangle_count = r.u32()
    if triangle_count > 1 << 20:
        raise CollisionWriteError("collision triangle count is implausible")
    triangles = []
    for _ in range(triangle_count):
        a, b, c, weld = r.u16(), r.u16(), r.u16(), r.u16()
        triangles.append((a, b, c, weld))
    vertex_count = r.u32()
    if vertex_count > 1 << 20:
        raise CollisionWriteError("collision vertex count is implausible")
    compressed = r.u8()
    if compressed:
        raise CollisionWriteError(
            "compressed hkPackedNiTriStripsData is not supported")
    vertices = [r.vec3() for _ in range(vertex_count)]
    sub_count = r.u16()
    subparts = [r.raw(12) for _ in range(sub_count)]
    return {
        "triangles": triangles,
        "vertices": vertices,
        "subparts": subparts,
        "compressed": bool(compressed),
        "consumed": r.p - block.offset,
        "size": block.size,
    }


def _serialize_packed(data: dict) -> bytes:
    out = bytearray()
    tris = data["triangles"]
    out += struct.pack("<I", len(tris))
    for a, b, c, weld in tris:
        out += struct.pack("<HHHH", int(a), int(b), int(c), int(weld))
    verts = data["vertices"]
    out += struct.pack("<I", len(verts))
    out += b"\x00"                       # Compressed = false
    for x, y, z in verts:
        out += struct.pack("<3f", float(x), float(y), float(z))
    subparts = data["subparts"]
    out += struct.pack("<H", len(subparts))
    for raw in subparts:
        if len(raw) != 12:
            raise CollisionWriteError("subpart record must be 12 bytes")
        out += raw
    return bytes(out)


def _normalize_mesh(vertices, triangles) -> tuple[list, list]:
    """Drop invalid/degenerate triangles, remap vertices, keep deterministic."""
    count = len(vertices)
    keep = []
    for a, b, c, weld in triangles:
        if max(a, b, c) >= count or len({a, b, c}) < 3:
            continue
        keep.append((a, b, c, weld))
    if not keep:
        raise CollisionWriteError("collision mesh has no valid triangles")
    used = sorted({int(i) for tri in keep for i in tri[:3]})
    remap = {old: new for new, old in enumerate(used)}
    verts = [tuple(vertices[i]) for i in used]
    tris = [(remap[a], remap[b], remap[c], weld)
            for a, b, c, weld in keep]
    return verts, tris


def _box_dims(vertices) -> tuple[np.ndarray, np.ndarray]:
    if not vertices:
        raise CollisionWriteError("collision mesh has no vertices")
    arr = np.asarray(vertices, dtype=np.float64)
    lo = arr.min(axis=0)
    hi = arr.max(axis=0)
    half = np.maximum((hi - lo) * 0.5, 1e-4)
    center = (lo + hi) * 0.5
    return center, half


def _quat_rotate(q, value) -> np.ndarray:
    x, y, z, w = q
    n = np.sqrt(x * x + y * y + z * z + w * w)
    if n > 1e-20:
        x, y, z, w = x / n, y / n, z / n, w / n
    else:
        x = y = z = 0.0
        w = 1.0
    v = np.asarray(value, dtype=np.float64)
    # v' = v + 2 * cross(q.xyz, cross(q.xyz, v) + q.w * v)
    qv = np.array([x, y, z], dtype=np.float64)
    return v + 2.0 * np.cross(qv, np.cross(qv, v) + w * v)


def _shape_material(subparts) -> int:
    if not subparts:
        return 0
    return struct.unpack_from("<I", subparts[0], 8)[0]


def _box_block(material: int, half) -> bytes:
    return (struct.pack("<If", material, 0.1) + b"\x00" * 8
            + struct.pack("<3f", *(float(v) for v in half))
            + struct.pack("<f", 0.0))


def _capsule_block(material: int, half) -> bytes:
    axis = int(np.argmax(half))
    radius = float(np.mean([half[i] for i in range(3) if i != axis]))
    length = float(half[axis])
    first = [0.0, 0.0, 0.0]
    second = [0.0, 0.0, 0.0]
    first[axis] = -max(length - radius, 0.0)
    second[axis] = max(length - radius, 0.0)
    return (struct.pack("<If", material, radius) + b"\x00" * 8
            + struct.pack("<3f", *first) + struct.pack("<f", radius)
            + struct.pack("<3f", *second) + struct.pack("<f", radius))


def _convex_block(material: int, half) -> bytes:
    hx, hy, hz = (float(v) for v in half)
    corners = sorted([
        (-hx, -hy, -hz), (hx, -hy, -hz), (hx, hy, -hz), (-hx, hy, -hz),
        (-hx, -hy, hz), (hx, -hy, hz), (hx, hy, hz), (-hx, hy, hz),
    ])
    normals = [((1, 0, 0), hx), ((-1, 0, 0), hx),
               ((0, 1, 0), hy), ((0, -1, 0), hy),
               ((0, 0, 1), hz), ((0, 0, -1), hz)]
    normals.sort(key=lambda item: item[0])
    out = bytearray(struct.pack("<If", material, 0.1))
    out += b"\x00" * 32                       # two bhkWorldObjCInfoProperty
    out += struct.pack("<I", len(corners))
    for x, y, z in corners:
        out += struct.pack("<4f", x, y, z, 0.0)
    out += struct.pack("<I", len(normals))
    for normal, distance in normals:
        out += struct.pack("<4f", normal[0], normal[1], normal[2], distance)
    return bytes(out)


def _box_mesh(vertices) -> tuple[list, list]:
    center, half = _box_dims(vertices)
    lo = center - half
    hi = center + half
    corners = [
        (lo[0], lo[1], lo[2]), (hi[0], lo[1], lo[2]),
        (hi[0], hi[1], lo[2]), (lo[0], hi[1], lo[2]),
        (lo[0], lo[1], hi[2]), (hi[0], lo[1], hi[2]),
        (hi[0], hi[1], hi[2]), (lo[0], hi[1], hi[2]),
    ]
    faces = [
        (0, 3, 2, 0), (0, 2, 1, 0), (4, 5, 6, 0), (4, 6, 7, 0),
        (0, 1, 5, 0), (0, 5, 4, 0), (1, 2, 6, 0), (1, 6, 5, 0),
        (2, 3, 7, 0), (2, 7, 6, 0), (3, 0, 4, 0), (3, 4, 7, 0),
    ]
    return [tuple(float(v) for v in c) for c in corners], faces


def _simplified_mesh(vertices, triangles, ratio: float,
                     preserve_bbox: bool = True):
    from .model import MeshData, Model
    from .optimizer import SimplifySettings, simplify_model

    verts = np.asarray(vertices, dtype=np.float64) * HAVOK_SCALE
    tris = np.asarray([tri[:3] for tri in triangles], dtype=np.int32)
    mesh = MeshData(name="collision", positions=verts, triangles=tris)
    model = Model(source_path="<collision>", meshes=[mesh])
    settings = SimplifySettings.from_dict({
        "target_ratio": float(ratio),
        "preserve_bbox": bool(preserve_bbox),
        "protect_thin": False,
        "remove_hidden_geometry": False,
    })
    optimized, _stats = simplify_model(model, settings)
    out_mesh = optimized.meshes[0]
    out_verts = [(float(x / HAVOK_SCALE), float(y / HAVOK_SCALE),
                  float(z / HAVOK_SCALE)) for x, y, z in out_mesh.positions]
    out_tris = [(int(a), int(b), int(c), 0)
                for a, b, c in out_mesh.triangles]
    return out_verts, out_tris


def build_collision_lod(data: dict, settings: dict | None = None) -> dict:
    settings = settings or {}
    mode = str(settings.get("mode") or "box").lower()
    before_triangles = len(data["triangles"])
    before_vertices = len(data["vertices"])
    threshold = int(settings.get("max_triangles") or 0)
    if threshold and before_triangles <= threshold:
        return {"changed": False, "mode": mode,
                "reason": f"{before_triangles} triangles <= max {threshold}",
                "before": {"triangles": before_triangles,
                           "vertices": before_vertices}}
    material = _shape_material(data["subparts"])
    result = {
        "changed": True,
        "mode": mode,
        "before": {"triangles": before_triangles,
                   "vertices": before_vertices,
                   "subparts": len(data["subparts"])},
        "subparts_collapsed": len(data["subparts"]) > 1,
    }
    if mode in ("box", "bbox"):
        center, half = _box_dims(data["vertices"])
        result.update({
            "shape_type": "bhkBoxShape",
            "shape_block": _box_block(material, half),
            "center": [float(v) for v in center],
            "after": {"type": "box", "triangles": 0, "vertices": 0,
                      "dims": [float(v) for v in half]},
        })
    elif mode == "capsule":
        center, half = _box_dims(data["vertices"])
        result.update({
            "shape_type": "bhkCapsuleShape",
            "shape_block": _capsule_block(material, half),
            "center": [float(v) for v in center],
            "after": {"type": "capsule", "triangles": 0, "vertices": 0,
                      "dims": [float(v) for v in half]},
        })
    elif mode == "convex":
        center, half = _box_dims(data["vertices"])
        result.update({
            "shape_type": "bhkConvexVerticesShape",
            "shape_block": _convex_block(material, half),
            "center": [float(v) for v in center],
            "after": {"type": "convex", "triangles": 0, "vertices": 8,
                      "dims": [float(v) for v in half]},
        })
    elif mode in ("box_mesh", "boxed_mesh"):
        vertices, triangles = _box_mesh(data["vertices"])
        vertices, triangles = _normalize_mesh(vertices, triangles)
        subparts = data["subparts"]
        subpart = (subparts[0] if subparts
                   else struct.pack("<BBHII", 1, 0, 0, 0, 0))
        layer, flags, group = struct.unpack_from("<BBH", subpart, 0)
        mat = struct.unpack_from("<I", subpart, 8)[0]
        new_subpart = struct.pack("<BBHII", layer, flags, group,
                                  len(vertices), mat)
        result.update({
            "shape_type": PACKED_SHAPE,
            "data": {"triangles": triangles, "vertices": vertices,
                     "subparts": [new_subpart], "compressed": False},
            "after": {"type": "mesh", "triangles": len(triangles),
                      "vertices": len(vertices), "subparts": 1},
        })
    elif mode in ("simplified_mesh", "mesh", "simplify"):
        vertices, triangles = _simplified_mesh(
            data["vertices"], data["triangles"],
            float(settings.get("ratio", 0.5)),
            bool(settings.get("preserve_bbox", True)))
        vertices, triangles = _normalize_mesh(vertices, triangles)
        subparts = data["subparts"]
        subpart = (subparts[0] if subparts
                   else struct.pack("<BBHII", 1, 0, 0, 0, 0))
        layer, flags, group = struct.unpack_from("<BBH", subpart, 0)
        mat = struct.unpack_from("<I", subpart, 8)[0]
        new_subpart = struct.pack("<BBHII", layer, flags, group,
                                  len(vertices), mat)
        result.update({
            "shape_type": PACKED_SHAPE,
            "data": {"triangles": triangles, "vertices": vertices,
                     "subparts": [new_subpart], "compressed": False},
            "after": {"type": "mesh", "triangles": len(triangles),
                      "vertices": len(vertices), "subparts": 1},
        })
    elif mode == "keep":
        return {"changed": False, "mode": mode, "reason": "keep",
                "before": {"triangles": before_triangles,
                           "vertices": before_vertices}}
    else:
        raise CollisionWriteError(f"unknown collision LOD mode {mode!r}")
    return result


def _packed_shapes(nif) -> list[tuple[int, int]]:
    """Return (shape_block, data_block) for packed collision shapes."""
    out = []
    for idx, block in enumerate(nif.blocks):
        if block.type != PACKED_SHAPE:
            continue
        r = block.reader(nif.data)
        r.p = block.offset + 52
        data_index = r.u32()
        if 0 <= data_index < len(nif.blocks):
            data_block = nif.blocks[data_index]
            if data_block.type == PACKED_DATA:
                out.append((idx, data_index))
    return out


def _bodies_for_shape(nif, shape_index: int) -> list[tuple[int, bool]]:
    """Return (body_block, wrapped_in_mopp) referencing a shape."""
    leaves = set()
    for idx, block in enumerate(nif.blocks):
        if block.type != MOPP:
            continue
        r = block.reader(nif.data)
        if r.u32() == shape_index:
            leaves.add(idx)
    out = []
    for idx, block in enumerate(nif.blocks):
        if block.type not in BODY_TYPES:
            continue
        r = block.reader(nif.data)
        body_shape = r.u32()
        if body_shape == shape_index:
            out.append((idx, False))
        elif body_shape in leaves:
            out.append((idx, True))
    return out


def _shift_body(raw: bytearray, center) -> None:
    """Move the body so a shape centred at ``center`` stays in place."""
    tx, ty, tz, tw = struct.unpack_from("<4f", raw, 52)
    quat = struct.unpack_from("<4f", raw, 68)
    shift = _quat_rotate(quat, center)
    struct.pack_into("<4f", raw, 52, tx + shift[0], ty + shift[1],
                     tz + shift[2], tw)


def patch_collision(source_bytes: bytes, settings: dict | None = None) -> dict:
    nif = nif_mod.NifFile(source_bytes)
    shapes = _packed_shapes(nif)
    if not shapes:
        return {"status": "skipped", "reason": "no packed collision shape",
                "changed": False, "patches": {}, "retypes": {}}
    report = {"status": "ok", "shapes": [], "patches": {}, "retypes": {},
              "mopp_bypassed": []}
    patched_data = set()
    for shape_index, data_index in shapes:
        block = nif.blocks[data_index]
        parsed = _parse_packed(nif, block)
        lod = build_collision_lod(parsed, settings)
        shape_report = {"shape_block": shape_index,
                        "data_block": data_index, **lod}
        report["shapes"].append(shape_report)
        if not lod.get("changed"):
            continue
        center = lod.get("center")
        if "shape_block" in lod:
            report["patches"][shape_index] = lod["shape_block"]
            report["retypes"][shape_index] = lod["shape_type"]
        else:
            if data_index in patched_data:
                raise CollisionWriteError(
                    f"collision data block {data_index} is shared by shapes")
            patched_data.add(data_index)
            report["patches"][data_index] = _serialize_packed(lod["data"])
        for body, via_mopp in _bodies_for_shape(nif, shape_index):
            body_block = nif.blocks[body]
            raw = bytearray(source_bytes[body_block.offset:
                                         body_block.offset + body_block.size])
            if via_mopp:
                struct.pack_into("<I", raw, 0, shape_index)
                report["mopp_bypassed"].append(body)
            if center is not None:
                _shift_body(raw, center)
            report["patches"][body] = bytes(raw)
    if not report["patches"]:
        report["status"] = "unchanged"
    return report


def apply_collision_settings(model, operation: dict) -> tuple[object, dict]:
    params = dict(operation.get("settings") or {})
    params.update({k: v for k, v in operation.items()
                   if k not in ("type", "settings", "status")})
    target = model.clone()
    target.metadata["collision_lod"] = params
    return target, {"operation": "simplify_collision", "settings": params,
                    "status": "pending_export"}
