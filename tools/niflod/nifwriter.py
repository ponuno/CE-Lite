"""Minimal from-scratch NIF 20.2.0.7 writer for HLOD/impostor outputs.

The patcher in ``exporter.py`` preserves an existing file. HLOD and generated
billboards have no source file, so this builder creates a valid static NIF with
a root NiNode, NiTriShape/NiTriShapeData blocks, NiMaterialProperty and
BSShaderPPLightingProperty/BSShaderTextureSet. It intentionally stays minimal:
no collision, animation, skinning or LOD links.
"""

from __future__ import annotations

import struct

import numpy as np

NIF_VERSION = 0x14020007
BSVER = 34


class NifBuildError(Exception):
    pass


def _bstring(text: str) -> bytes:
    data = text.encode("cp1252", "replace")
    if len(data) > 255:
        raise NifBuildError("bstring too long")
    return bytes((len(data),)) + data


def _sized(text: str) -> bytes:
    data = text.encode("cp1252", "replace")
    return struct.pack("<I", len(data)) + data


class NifBuilder:
    def __init__(self):
        self.types: list[str] = []
        self.blocks: list[bytes | None] = []
        self.block_types: list[str] = []
        self.strings: list[str] = []
        self._string_index: dict[str, int] = {}

    def string(self, text: str) -> int:
        if text not in self._string_index:
            self._string_index[text] = len(self.strings)
            self.strings.append(text)
        return self._string_index[text]

    def reserve(self, type_name: str) -> int:
        index = len(self.blocks)
        self.blocks.append(None)
        self.block_types.append(type_name)
        if type_name not in self.types:
            self.types.append(type_name)
        return index

    def set_block(self, index: int, data: bytes) -> None:
        self.blocks[index] = data

    def _net(self, name: str) -> bytes:
        return struct.pack("<IIi", self.string(name), 0, -1)

    @staticmethod
    def _av(props: list[int], collision: int = -1,
            translation=(0.0, 0.0, 0.0)) -> bytes:
        out = bytearray()
        out += struct.pack("<I", 0)
        out += struct.pack("<3f", *translation)
        out += struct.pack("<9f", 1, 0, 0, 0, 1, 0, 0, 0, 1)
        out += struct.pack("<f", 1.0)
        out += struct.pack("<I", len(props))
        for prop in props:
            out += struct.pack("<i", int(prop))
        out += struct.pack("<i", int(collision))
        return bytes(out)

    def build(self) -> bytes:
        if any(block is None for block in self.blocks):
            raise NifBuildError("unfilled block")
        blocks = [b for b in self.blocks if b is not None]
        header = bytearray()
        header += b"Gamebryo File Format, Version 20.2.0.7\n"
        header += struct.pack("<IBIII", NIF_VERSION, 1, 0, len(blocks), BSVER)
        header += _bstring("niflod") + _bstring("") + _bstring("")
        header += struct.pack("<H", len(self.types))
        for name in self.types:
            header += _sized(name)
        type_index = {name: i for i, name in enumerate(self.types)}
        for block_type in self.block_types:
            header += struct.pack("<H", type_index[block_type])
        for block in blocks:
            header += struct.pack("<I", len(block))
        header += struct.pack("<II", len(self.strings), 64)
        for text in self.strings:
            header += _sized(text)
        header += struct.pack("<I", 0)             # groups
        for block in blocks:
            header += block
        return bytes(header)


def _serialize_data(mesh) -> bytes:
    pos = np.asarray(mesh.positions, dtype=np.float64)
    n = pos.shape[0]
    tris = np.asarray(mesh.triangles, dtype=np.int64)
    if n > 65535 or tris.shape[0] > 65535:
        raise NifBuildError("NIF vertex/triangle limit exceeded")
    if n == 0 or tris.size == 0:
        raise NifBuildError("empty mesh")
    normals = mesh.normals
    if normals is None:
        normals = np.tile((0.0, 0.0, 1.0), (n, 1))
    uvs = mesh.uvs
    colors = mesh.colors
    tangents = mesh.tangents
    bitangents = mesh.bitangents
    flags = 0
    if uvs is not None:
        flags |= 0x0001
    if tangents is not None and bitangents is not None:
        flags |= 0x1000
    lo, hi = pos.min(axis=0), pos.max(axis=0)
    center = (lo + hi) * 0.5
    radius = float(np.max(np.linalg.norm(pos - center, axis=1)))
    out = bytearray()
    out += struct.pack("<iHBB", 0, n, 0, 0)
    out += b"\x01" + np.asarray(pos, dtype="<f4").tobytes()
    out += struct.pack("<H", flags)
    out += b"\x01" + np.asarray(normals, dtype="<f4").tobytes()
    if flags & 0x1000:
        out += np.asarray(tangents, dtype="<f4").tobytes()
        out += np.asarray(bitangents, dtype="<f4").tobytes()
    out += struct.pack("<4f", float(center[0]), float(center[1]),
                       float(center[2]), radius)
    out += b"\x01" if colors is not None else b"\x00"
    if colors is not None:
        out += np.asarray(colors, dtype="<f4").tobytes()
    if uvs is not None:
        out += np.asarray(uvs, dtype="<f4").tobytes()
    out += struct.pack("<Hi", 0, -1)
    out += struct.pack("<H", tris.shape[0])
    out += struct.pack("<I", tris.size) + b"\x01"
    out += np.asarray(tris, dtype="<u2").reshape(-1).tobytes()
    return bytes(out)


def export_model_nif(model, path: str) -> dict:
    """Write a standalone static NIF for a Model."""
    if not model.meshes:
        raise NifBuildError("model has no meshes")
    builder = NifBuilder()
    root_index = builder.reserve("NiNode")
    shape_indices = []
    # Reserve all shape nodes first so the root child list is known.
    per_mesh = []
    for mesh in model.meshes:
        material = model.materials[mesh.material] if model.materials else None
        shape_index = builder.reserve("NiTriShape")
        data_index = builder.reserve("NiTriShapeData")
        material_index = builder.reserve("NiMaterialProperty")
        shader_index = None
        texset_index = None
        alpha_index = None
        stencil_index = None
        if material and (material.texture or material.normal_texture):
            shader_index = builder.reserve("BSShaderPPLightingProperty")
            texset_index = builder.reserve("BSShaderTextureSet")
        if material and (material.alpha_test or material.alpha_blend):
            alpha_index = builder.reserve("NiAlphaProperty")
        if material and material.two_sided:
            stencil_index = builder.reserve("NiStencilProperty")
        props = [material_index]
        if shader_index is not None:
            props.append(shader_index)
        if alpha_index is not None:
            props.append(alpha_index)
        if stencil_index is not None:
            props.append(stencil_index)
        per_mesh.append((mesh, material, shape_index, data_index,
                         material_index, shader_index, texset_index,
                         alpha_index, stencil_index, props))
        shape_indices.append(shape_index)

    # Root node.
    builder.set_block(root_index,
                      builder._net("Scene") + builder._av([])
                      + struct.pack("<I", len(shape_indices))
                      + b"".join(struct.pack("<i", i) for i in shape_indices)
                      + struct.pack("<I", 0))
    for mesh, material, shape_index, data_index, material_index, shader_index, \
            texset_index, alpha_index, stencil_index, props in per_mesh:
        builder.set_block(shape_index,
                          builder._net(mesh.name or "Mesh")
                          + builder._av(props)
                          + struct.pack("<i", data_index)
                          + struct.pack("<i", -1)       # skin
                          + struct.pack("<I", 0)        # materials
                          + struct.pack("<i", -1)       # active material
                          + b"\x00")                    # needs update
        builder.set_block(data_index, _serialize_data(mesh))
        color = material.color if material else (1.0, 1.0, 1.0)
        alpha = material.alpha if material else 1.0
        builder.set_block(material_index,
                          builder._net((mesh.name or "Material") + ":Mat")
                          + struct.pack("<3f", 0.5, 0.5, 0.5)
                          + struct.pack("<3f", *color)
                          + struct.pack("<f", 0.5)
                          + struct.pack("<f", alpha)
                          + struct.pack("<f", 0.0))
        if shader_index is not None and texset_index is not None:
            builder.set_block(shader_index,
                              builder._net(mesh.name or "Shader")
                              + struct.pack("<HIII", 0, 0, 0, 0)
                              + struct.pack("<fI", 1.0, 0)
                              + struct.pack("<i", texset_index))
            textures = []
            if material.texture:
                textures.append(material.texture)
            if material.normal_texture:
                textures.append(material.normal_texture)
            builder.set_block(texset_index,
                              struct.pack("<I", len(textures))
                              + b"".join(_sized(t) for t in textures))
        if alpha_index is not None:
            flags = 0
            if material.alpha_blend:
                flags |= 0x0001
            if material.alpha_test:
                flags |= 0x0200
            flags |= (int(material.alpha_func) & 0x7) << 10
            flags |= (int(material.blend_src) & 0xF) << 1
            flags |= (int(material.blend_dst) & 0xF) << 5
            builder.set_block(alpha_index,
                              builder._net(mesh.name or "Alpha")
                              + struct.pack("<H", flags)
                              + bytes((int(material.alpha_threshold) & 0xFF,)))
        if stencil_index is not None:
            builder.set_block(stencil_index,
                              builder._net(mesh.name or "Stencil")
                              + struct.pack("<H", 0x0C00))
    data = builder.build()
    import os
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return {"output": os.path.abspath(path), "bytes": len(data),
            "meshes": len(model.meshes),
            "triangles": model.triangle_count,
            "vertices": model.vertex_count}
