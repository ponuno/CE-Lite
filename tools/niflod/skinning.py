"""Skinning analysis for FO3/FNV NIFs (safe, read-only).

The static optimizer refuses to change skinned geometry. This module reads
``NiSkinInstance`` / ``NiSkinData`` / ``NiSkinPartition`` so character assets can
be classified, validated and budgeted, while guaranteeing that weights,
partitions and bone palettes are never silently corrupted.

No block is written here. ``export_model`` compares source and optimized vertex
counts for skinned models and refuses destructive edits.
"""

from __future__ import annotations

import os
import sys

_ASSETS = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "assets")
if _ASSETS not in sys.path:
    sys.path.insert(0, _ASSETS)

import nif as nif_mod  # noqa: E402

SKIN_INSTANCE = "NiSkinInstance"
SKIN_DATA = "NiSkinData"
SKIN_PARTITION = "NiSkinPartition"


class SkinError(Exception):
    pass


def _read_bool(r) -> bool:
    return bool(r.u8())


def _read_transform(r) -> None:
    r.p += 52                                # rotation 9f + translation 3f + scale


def parse_skin_data(nif, block) -> dict:
    r = block.reader(nif.data)
    _read_transform(r)
    num_bones = r.u32()
    if num_bones > 1024:
        raise SkinError(f"implausible bone count {num_bones}")
    has_weights = _read_bool(r)
    bones = []
    for _ in range(num_bones):
        _read_transform(r)
        r.p += 16                            # bounding sphere
        count = r.u16()
        weights = []
        if has_weights:
            for _ in range(count):
                index = r.u16()
                weight = r.f32()
                weights.append((int(index), float(weight)))
        bones.append({"vertices": count, "weights": weights})
    return {"bones": num_bones, "has_weights": has_weights,
            "bone_data": bones}


def _read_partition(r) -> dict:
    num_vertices = r.u16()
    num_triangles = r.u16()
    num_bones = r.u16()
    num_strips = r.u16()
    num_weights = r.u16()
    bones = [r.u16() for _ in range(num_bones)]
    has_map = _read_bool(r)
    vertex_map = ([r.u16() for _ in range(num_vertices)] if has_map
                  else list(range(num_vertices)))
    has_weights = _read_bool(r)
    weights = []
    if has_weights:
        weights = [[r.f32() for _ in range(num_weights)]
                   for _ in range(num_vertices)]
    strip_lengths = [r.u16() for _ in range(num_strips)]
    if num_strips:
        total = sum(strip_lengths)
        r.p += 2 * total
    else:
        r.p += 6 * num_triangles
    has_bone_indices = _read_bool(r)
    bone_indices = []
    if has_bone_indices:
        bone_indices = [[r.u8() for _ in range(num_weights)]
                        for _ in range(num_vertices)]
    return {
        "vertices": num_vertices,
        "triangles": num_triangles,
        "bones": bones,
        "num_bones": num_bones,
        "num_weights_per_vertex": num_weights,
        "vertex_map": vertex_map,
        "vertex_weights": weights,
        "bone_indices": bone_indices,
        "has_vertex_map": has_map,
        "has_vertex_weights": has_weights,
        "has_bone_indices": has_bone_indices,
    }


def parse_skin_partition(nif, block) -> dict:
    r = block.reader(nif.data)
    count = r.u32()
    if count > 4096:
        raise SkinError(f"implausible partition count {count}")
    partitions = [_read_partition(r) for _ in range(count)]
    return {"partitions": count, "data": partitions}


def describe_skinning_bytes(data: bytes) -> dict:
    nif = nif_mod.NifFile(data)
    instances = []
    for index, block in enumerate(nif.blocks):
        if block.type != SKIN_INSTANCE:
            continue
        r = block.reader(nif.data)
        data_ref = r.u32()
        partition_ref = r.i32()
        skeleton = r.i32()
        bone_count = r.u32()
        bones = [r.i32() for _ in range(min(bone_count, 1024))]
        instances.append({
            "block": index,
            "data": data_ref,
            "partition": partition_ref,
            "skeleton_root": skeleton,
            "bones": bone_count,
            "bone_refs": bones,
        })
    skin_data = []
    for index, block in enumerate(nif.blocks):
        if block.type != SKIN_DATA:
            continue
        try:
            parsed = parse_skin_data(nif, block)
        except SkinError:
            continue
        skin_data.append({"block": index, **parsed})
    partitions = []
    for index, block in enumerate(nif.blocks):
        if block.type != SKIN_PARTITION:
            continue
        try:
            parsed = parse_skin_partition(nif, block)
        except SkinError:
            continue
        partitions.append({"block": index, **parsed})

    sums: dict[int, float] = {}
    influences: dict[int, int] = {}
    for skin in skin_data:
        for bone in skin["bone_data"]:
            for vertex, weight in bone["weights"]:
                sums[vertex] = sums.get(vertex, 0.0) + weight
                influences[vertex] = influences.get(vertex, 0) + 1
    unweighted = sum(1 for total in sums.values() if total <= 1e-6)
    bad_sums = sum(1 for total in sums.values()
                   if abs(total - 1.0) > 1e-3)
    partition_issues = []
    for item in partitions:
        for part in item["data"]:
            if part["num_bones"] and any(b >= 1024 for b in part["bones"]):
                partition_issues.append("bone index out of range")
            if (part["has_bone_indices"]
                    and any(index >= max(1, part["num_bones"])
                            for row in part["bone_indices"]
                            for index in row)):
                partition_issues.append("bone weight index out of range")
    return {
        "skinned": bool(instances or skin_data or partitions),
        "instances": instances,
        "skin_data": skin_data,
        "partitions": partitions,
        "weights": {
            "vertices": len(sums),
            "unweighted": unweighted,
            "bad_sums": bad_sums,
            "max_influences": max(influences.values()) if influences else 0,
            "sum_min": min(sums.values()) if sums else None,
            "sum_max": max(sums.values()) if sums else None,
        },
        "partition_issues": sorted(set(partition_issues)),
        "status": ("validated" if not unweighted and not bad_sums
                   and not partition_issues else "needs_review"),
    }


def describe_skinning(path: str) -> dict:
    with open(path, "rb") as f:
        data = f.read()
    report = describe_skinning_bytes(data)
    report["path"] = os.path.abspath(path)
    return report
