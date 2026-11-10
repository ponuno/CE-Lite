"""Rebuild a NIF header when block sizes or block types change.

Bethesda NIF headers store: file/version fields, author strings, a shared type
table, a per-block type index, a per-block size table, a shared string table and
optional groups. Replacing a block's type (for example
``bhkPackedNiTriStripsShape`` -> ``bhkBoxShape``) requires appending a type
string, which shifts every following table and therefore every block offset.

``rebuild`` re-serializes those tables from the parsed source. Block payloads
are copied verbatim unless a replacement is supplied. Geometry data is never
scaled or reordered here.
"""

from __future__ import annotations

import struct
import sys
import os

_ASSETS = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "assets")
if _ASSETS not in sys.path:
    sys.path.insert(0, _ASSETS)

import nif as nif_mod  # noqa: E402


def _sized(value: str) -> bytes:
    raw = value.encode("cp1252", "replace")
    return struct.pack("<I", len(raw)) + raw


def _bstring(value: str) -> bytes:
    raw = value.encode("cp1252", "replace")
    return bytes((len(raw),)) + raw


def parse_header(data: bytes) -> dict:
    r = nif_mod.Reader(data)
    line = bytearray()
    while True:
        c = r.raw(1)
        if not c:
            raise ValueError("truncated NIF header")
        line += c
        if c == b"\n":
            break
    version = r.u32()
    endian = r.u8()
    user_version = r.u32()
    num_blocks = r.u32()
    bs_version = r.u32()
    author = r.bstring()
    process_script = r.bstring()
    export_script = r.bstring()
    num_types = r.u16()
    types = [r.sized_string() for _ in range(num_types)]
    type_index = [r.u16() for _ in range(num_blocks)]
    size_table_offset = r.p
    sizes = [r.u32() for _ in range(num_blocks)]
    num_strings = r.u32()
    max_string_length = r.u32()
    strings = [r.sized_string() for _ in range(num_strings)]
    num_groups = r.u32()
    groups = [r.u32() for _ in range(num_groups)]
    return {
        "line": bytes(line), "version": version, "endian": endian,
        "user_version": user_version, "num_blocks": num_blocks,
        "bs_version": bs_version, "author": author,
        "process_script": process_script, "export_script": export_script,
        "types": types, "type_index": type_index,
        "sizes": sizes, "size_table_offset": size_table_offset,
        "max_string_length": max_string_length, "strings": strings,
        "groups": groups, "block_start": r.p,
    }


def rebuild(data: bytes, patches: dict[int, bytes] | None = None,
            retypes: dict[int, str] | None = None) -> bytes:
    patches = patches or {}
    retypes = retypes or {}
    header = parse_header(data)
    nif = nif_mod.NifFile(data)
    types = list(header["types"])
    type_index = list(header["type_index"])
    for index, new_type in retypes.items():
        if not (0 <= index < len(nif.blocks)):
            raise ValueError(f"retype block {index} is out of range")
        if new_type in types:
            new_index = types.index(new_type)
        else:
            new_index = len(types)
            types.append(new_type)
        old = type_index[index]
        type_index[index] = (old & 0x8000) | new_index
    blocks = []
    sizes = []
    for index, block in enumerate(nif.blocks):
        payload = patches.get(index)
        if payload is None:
            payload = data[block.offset:block.offset + block.size]
        blocks.append(payload)
        sizes.append(len(payload))
    out = bytearray()
    out += header["line"]
    out += struct.pack("<IBIII", header["version"], header["endian"],
                       header["user_version"], len(blocks),
                       header["bs_version"])
    out += _bstring(header["author"])
    out += _bstring(header["process_script"])
    out += _bstring(header["export_script"])
    out += struct.pack("<H", len(types))
    for value in types:
        out += _sized(value)
    for value in type_index:
        out += struct.pack("<H", value)
    for value in sizes:
        out += struct.pack("<I", value)
    out += struct.pack("<II", len(header["strings"]),
                       header["max_string_length"])
    for value in header["strings"]:
        out += _sized(value)
    out += struct.pack("<I", len(header["groups"]))
    for value in header["groups"]:
        out += struct.pack("<I", value)
    out += b"".join(blocks)
    return bytes(out)
