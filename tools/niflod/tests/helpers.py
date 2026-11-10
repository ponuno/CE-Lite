"""Synthetic Gamebryo NIF fixtures (no game files required)."""

from __future__ import annotations

import struct

import numpy as np

from niflod.model import Material, MeshData, Model  # noqa: E402

NIF_VERSION = 0x14020007
BSVER = 34


def _bstring(text: str) -> bytes:
    data = text.encode("cp1252", "replace")
    return bytes((len(data),)) + data


def _sized(text: str) -> bytes:
    data = text.encode("cp1252", "replace")
    return struct.pack("<I", len(data)) + data


def _net(name_index: int) -> bytes:
    return struct.pack("<IIi", name_index, 0, -1)


def _av() -> bytes:
    out = bytearray()
    out += struct.pack("<I", 0)               # flags
    out += struct.pack("<3f", 0.0, 0.0, 0.0)  # translation
    out += struct.pack("<9f", 1, 0, 0, 0, 1, 0, 0, 0, 1)
    out += struct.pack("<f", 1.0)             # scale
    out += struct.pack("<I", 0)               # properties
    out += struct.pack("<i", -1)              # collision
    return bytes(out)


def _av_with_props(props: list[int], collision: int = -1) -> bytes:
    out = bytearray()
    out += struct.pack("<I", 0)
    out += struct.pack("<3f", 0.0, 0.0, 0.0)
    out += struct.pack("<9f", 1, 0, 0, 0, 1, 0, 0, 0, 1)
    out += struct.pack("<f", 1.0)
    out += struct.pack("<I", len(props))
    for prop in props:
        out += struct.pack("<i", prop)
    out += struct.pack("<i", collision)
    return bytes(out)


def make_grid(n: int = 8, size: float = 10.0, colors: bool = True) -> MeshData:
    xs = np.linspace(0.0, size, n + 1)
    ys = np.linspace(0.0, size, n + 1)
    positions = []
    uvs = []
    col = []
    for y in ys:
        for x in xs:
            positions.append((x, y, 0.0))
            uvs.append((x / size, y / size))
            col.append((0.2 + 0.7 * x / size, 0.3, 0.8 - 0.4 * y / size, 1.0))
    triangles = []
    for j in range(n):
        for i in range(n):
            a = j * (n + 1) + i
            b = a + 1
            c = a + n + 1
            d = c + 1
            triangles.append((a, b, d))
            triangles.append((a, d, c))
    count = len(positions)
    mesh = MeshData(
        name="Grid",
        positions=np.asarray(positions, dtype=np.float64),
        triangles=np.asarray(triangles, dtype=np.int32),
        normals=np.tile((0.0, 0.0, 1.0), (count, 1)),
        uvs=np.asarray(uvs, dtype=np.float64),
        colors=np.asarray(col, dtype=np.float64) if colors else None,
        tangents=np.tile((1.0, 0.0, 0.0), (count, 1)),
        bitangents=np.tile((0.0, 1.0, 0.0), (count, 1)),
        data_index=2,
        data_type="NiTriShapeData",
        bs_flags=0x1001,
        uv_sets=1,
    )
    return mesh


def make_model(mesh: MeshData | None = None, source: str = "grid.nif") -> Model:
    mesh = mesh or make_grid()
    material = Material(index=0, key="test", texture=None, color=(0.8, 0.7, 0.6))
    return Model(source_path=source, source_sha256="0" * 64,
                 meshes=[mesh], materials=[material])


def make_nif(mesh: MeshData | None = None, strips: bool = False,
             texture: str | None = None,
             normal_texture: str | None = None,
             collision: bool = False,
             skinning: bool = False) -> bytes:
    mesh = mesh or make_grid()
    pos = np.asarray(mesh.positions, dtype="<f4")
    nrm = np.asarray(mesh.normals, dtype="<f4")
    tan = np.asarray(mesh.tangents, dtype="<f4")
    bit = np.asarray(mesh.bitangents, dtype="<f4")
    uv = np.asarray(mesh.uvs, dtype="<f4")
    col = (np.asarray(mesh.colors, dtype="<f4") if mesh.colors is not None
           else None)
    tris = np.asarray(mesh.triangles, dtype="<u2")
    n = pos.shape[0]
    center = pos.mean(axis=0)
    radius = float(np.max(np.linalg.norm(pos - center, axis=1)))

    data = bytearray()
    data += struct.pack("<iHBB", 0, n, 0, 0)
    data += b"\x01" + pos.tobytes()
    flags = 0x1001 | (0x1000 if tan.size else 0)
    data += struct.pack("<H", flags)
    data += b"\x01" + nrm.tobytes()
    if flags & 0x1000:
        data += tan.tobytes() + bit.tobytes()
    data += struct.pack("<4f", float(center[0]), float(center[1]),
                        float(center[2]), radius)
    data += b"\x01" if col is not None else b"\x00"
    if col is not None:
        data += col.tobytes()
    data += uv.tobytes()
    data += struct.pack("<Hi", 0, -1)
    data += struct.pack("<H", tris.shape[0])
    data += struct.pack("<I", tris.size) + b"\x01" + tris.reshape(-1).tobytes()
    data = bytes(data)

    node = _net(0) + _av() + struct.pack("<I", 1) + struct.pack("<i", 1) \
        + struct.pack("<I", 0)
    props = 1 if (texture or normal_texture) else 0
    shape = (_net(1) + _av() + struct.pack("<i", 2)
             + struct.pack("<i", -1)             # skin
             + struct.pack("<I", 0)              # materials
             + struct.pack("<i", -1)             # active material
             + b"\x00")                          # needs update
    if props:
        # Add the property reference in the AV block (after the collision ref).
        shape = (_net(1) + _av_with_props([3]) + struct.pack("<i", 2)
                 + struct.pack("<i", -1) + struct.pack("<I", 0)
                 + struct.pack("<i", -1) + b"\x00")
    blocks = [node, shape, data]
    types = ["NiNode", "NiTriShape" if not strips else "NiTriStrips",
             "NiTriShapeData" if not strips else "NiTriStripsData"]
    strings = ["Root", "Grid", ""]
    if props:
        shader = (_net(2) + struct.pack("<HIII", 0, 0, 0, 0)
                  + struct.pack("<fI", 1.0, 0)
                  + struct.pack("<i", 4))
        names = []
        if texture:
            names.append(texture)
        if normal_texture:
            names.append(normal_texture)
        texset = struct.pack("<I", len(names)) + b"".join(
            _sized(name) for name in names)
        blocks += [shader, texset]
        types += ["BSShaderPPLightingProperty", "BSShaderTextureSet"]

    if collision:
        base = len(blocks)
        data_i, shape_i, mopp_i, body_i, col_i = (
            base, base + 1, base + 2, base + 3, base + 4)
        grid = make_grid(4, size=10.0)
        centered = np.asarray(grid.positions, dtype=np.float64) - (5.0, 5.0, 0.0)
        verts = [(float(x), float(y), float(z))
                 for x, y, z in (centered / 7.0)]
        faces = [(int(a), int(b), int(c), 0) for a, b, c in grid.triangles]
        packed = bytearray(struct.pack("<I", len(faces)))
        for a, b, c, weld in faces:
            packed += struct.pack("<HHHH", a, b, c, weld)
        packed += struct.pack("<I", len(verts)) + b"\x00"
        for x, y, z in verts:
            packed += struct.pack("<3f", x, y, z)
        packed += struct.pack("<H", 1)
        packed += struct.pack("<BBHII", 1, 0, 0, len(verts), 12)
        shape_block = (struct.pack("<I", 0) + b"\x00" * 4
                       + struct.pack("<f", 0.1) + b"\x00" * 4
                       + struct.pack("<4f", 1, 1, 1, 0)
                       + struct.pack("<f", 0.1)
                       + struct.pack("<4f", 1, 1, 1, 0)
                       + struct.pack("<i", data_i))
        mopp = (struct.pack("<I", shape_i) + b"\x00" * 12
                + struct.pack("<f", 1.0) + struct.pack("<I", 0)
                + struct.pack("<4f", 0, 0, 0, 1))
        body = struct.pack("<I", mopp_i) + b"\x00" * 80
        coll = b"\x00" * 6 + struct.pack("<I", body_i)
        blocks += [bytes(packed), shape_block, mopp, body, coll]
        types += ["hkPackedNiTriStripsData", "bhkPackedNiTriStripsShape",
                  "bhkMoppBvTreeShape", "bhkRigidBodyT", "bhkCollisionObject"]

    if skinning:
        base = len(blocks)
        data_i, part_i, inst_i = base, base + 1, base + 2
        xform = struct.pack("<9f", 1, 0, 0, 0, 1, 0, 0, 0, 1)
        xform += struct.pack("<3f", 0, 0, 0) + struct.pack("<f", 1.0)
        skin_data = bytearray(xform)
        skin_data += struct.pack("<I", 1)
        skin_data += b"\x01"                    # has vertex weights
        skin_data += xform
        skin_data += struct.pack("<4f", 0, 0, 0, 10)
        skin_data += struct.pack("<H", 3)
        for index in range(3):
            skin_data += struct.pack("<Hf", index, 1.0)

        part = bytearray(struct.pack("<I", 1))
        part += struct.pack("<5H", 3, 1, 1, 0, 4)
        part += struct.pack("<H", 0)            # bone list
        part += b"\x01"                         # has vertex map
        part += struct.pack("<3H", 0, 1, 2)
        part += b"\x01"                         # has vertex weights
        for _ in range(3):
            part += struct.pack("<4f", 1.0, 0.0, 0.0, 0.0)
        part += struct.pack("<3H", 0, 1, 2)     # triangle
        part += b"\x01"                         # has bone indices
        for _ in range(3):
            part += bytes((0, 0, 0, 0))

        inst = (struct.pack("<IiiI", data_i, part_i, -1, 1)
                + struct.pack("<i", 0))
        blocks += [bytes(skin_data), bytes(part), inst]
        types += ["NiSkinData", "NiSkinPartition", "NiSkinInstance"]

    out = bytearray()
    out += b"Gamebryo File Format, Version 20.2.0.7\n"
    out += struct.pack("<IBIII", NIF_VERSION, 1, 0, len(blocks), BSVER)
    out += _bstring("niflod-test") + _bstring("") + _bstring("")
    out += struct.pack("<H", len(types))
    for name in types:
        out += _sized(name)
    for index in range(len(blocks)):
        out += struct.pack("<H", index)
    for block in blocks:
        out += struct.pack("<I", len(block))
    out += struct.pack("<II", len(strings), 16)
    for text in strings:
        out += _sized(text)
    out += struct.pack("<I", 0)
    for block in blocks:
        out += block
    return bytes(out)


def write_nif(path: str, mesh: MeshData | None = None, **kwargs) -> str:
    with open(path, "wb") as f:
        f.write(make_nif(mesh, **kwargs))
    return path


def write_bsa(path: str, entries: dict[str, bytes], version: int = 104) -> str:
    """Write a minimal uncompressed BSA that ``tools/assets/bsa.py`` reads.

    ``entries`` maps inner paths with either slash style to file bytes. The
    fixture is deliberately small: one folder table, no compression and no
    embedded file names.
    """
    import os

    folders: dict[str, list[tuple[str, bytes]]] = {}
    for inner, data in entries.items():
        rel = inner.replace("\\", "/").lstrip("/")
        folder, name = os.path.split(rel)
        folders.setdefault(folder.lower(), []).append((name, data))
    names = [name for folder in sorted(folders)
             for name, _data in folders[folder]]
    name_table = b"".join(name.encode("cp1252", "replace") + b"\0"
                          for name in names)
    header = struct.Struct("<4sIIIIIIII")
    folder_rec = struct.Struct("<QII")
    file_rec = struct.Struct("<QII")

    folder_items = [(folder, folders[folder]) for folder in sorted(folders)]
    block_sizes = []
    for folder, files in folder_items:
        block_sizes.append(len(_bstring(folder)) + file_rec.size * len(files))
    block_offsets = []
    cursor = header.size + folder_rec.size * len(folder_items)
    for size in block_sizes:
        block_offsets.append(cursor)
        cursor += size
    data_start = cursor + len(name_table)
    data_offset = data_start
    blocks = []
    folder_records = []
    for (folder, files), block_offset in zip(folder_items, block_offsets):
        body = bytearray(_bstring(folder))
        for name, data in files:
            body += file_rec.pack(0, len(data), data_offset)
            data_offset += len(data)
        blocks.append(bytes(body))
        folder_records.append(folder_rec.pack(
            0, len(files), block_offset + len(name_table)))
    folder_name_len = sum(len(_bstring(folder))
                          for folder, _files in folder_items)
    out = bytearray()
    out += header.pack(b"BSA\0", version, data_start, 0x3,
                       len(folder_items), len(names), folder_name_len,
                       len(name_table), 0)
    out += b"".join(folder_records)
    out += b"".join(blocks)
    out += name_table
    for _folder, files in folder_items:
        for _name, data in files:
            out += data
    with open(path, "wb") as f:
        f.write(bytes(out))
    return path
