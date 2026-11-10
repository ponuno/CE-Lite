#!/usr/bin/env python3
"""Reader/writer for ``world.idx`` (stage 5 M5).

``convert_world.py`` writes one small F3M1 scene and one G5M sidecar per
exterior cell.  The runtime needs a single index that describes the grid,
per-cell bounds, the separate terrain-LOD blocks and the spawn point, so it
can open only the files around the player.

Layout (little-endian, version 1)::

    char magic[4] = "W5M1"
    u32 version = 1
    u32 world_id
    i32 grid_min[2], grid_max[2]
    u32 cell_count
    per cell:
        i32 gx, gy
        f32 bounds_min[3], bounds_max[3]
        u32 flags                 # CELL_* bits
    u32 lod_count
    per LOD block:
        i32 bx, by
        f32 bounds_min[3], bounds_max[3]
        u32 flags
    f32 spawn[3], f32 spawn_yaw
    u32 texture_root_len, char texture_root[]
    u32 cell_dir_len, char cell_dir[]
    u32 lod_dir_len, char lod_dir[]

File names are derived from the grid, so the index does not store offsets:
``<cell_dir>/<gx>_<gy>.f3m`` and ``.game``; ``<lod_dir>/<bx>_<by>.f3m``.
"""

from __future__ import annotations

import struct

MAGIC = b"W5M1"
VERSION = 1

CELL_HAS_LAND = 0x1
CELL_HAS_WATER = 0x2
CELL_HAS_SCENE = 0x4
CELL_HAS_GAME = 0x8

LOD_HAS_SCENE = 0x1

CELL_HEADER = struct.Struct("<ii 6f I")
LOD_HEADER = struct.Struct("<ii 6f I")


class WorldIndexError(Exception):
    pass


class WorldCell:
    __slots__ = ("gx", "gy", "bounds_min", "bounds_max", "flags")

    def __init__(self, gx: int = 0, gy: int = 0, bounds_min=(0.0,) * 3,
                 bounds_max=(0.0,) * 3, flags: int = 0):
        self.gx = int(gx)
        self.gy = int(gy)
        self.bounds_min = tuple(float(v) for v in bounds_min)
        self.bounds_max = tuple(float(v) for v in bounds_max)
        self.flags = int(flags)

    def __repr__(self) -> str:
        return (f"WorldCell({self.gx},{self.gy}, flags=0x{self.flags:X}, "
                f"{self.bounds_min}..{self.bounds_max})")


class WorldLod:
    __slots__ = ("bx", "by", "bounds_min", "bounds_max", "flags")

    def __init__(self, bx: int = 0, by: int = 0, bounds_min=(0.0,) * 3,
                 bounds_max=(0.0,) * 3, flags: int = 0):
        self.bx = int(bx)
        self.by = int(by)
        self.bounds_min = tuple(float(v) for v in bounds_min)
        self.bounds_max = tuple(float(v) for v in bounds_max)
        self.flags = int(flags)

    def __repr__(self) -> str:
        return (f"WorldLod({self.bx},{self.by}, flags=0x{self.flags:X}, "
                f"{self.bounds_min}..{self.bounds_max})")


class WorldIndex:
    __slots__ = ("world_id", "grid_min", "grid_max", "cells", "lod",
                 "spawn", "spawn_yaw", "texture_root", "cell_dir",
                 "lod_dir")

    def __init__(self, world_id: int = 0):
        self.world_id = int(world_id)
        self.grid_min = (0, 0)
        self.grid_max = (0, 0)
        self.cells: list[WorldCell] = []
        self.lod: list[WorldLod] = []
        self.spawn = (0.0, 0.0, 0.0)
        self.spawn_yaw = 0.0
        self.texture_root = "textures/"
        self.cell_dir = "cells/"
        self.lod_dir = "lod/"

    def cell(self, gx: int, gy: int) -> WorldCell | None:
        for cell in self.cells:
            if cell.gx == gx and cell.gy == gy:
                return cell
        return None

    def __repr__(self) -> str:
        return (f"WorldIndex(0x{self.world_id:08X}, grid "
                f"{self.grid_min}..{self.grid_max}, {len(self.cells)} cells, "
                f"{len(self.lod)} LOD blocks)")


def _write_string(f, value: str) -> None:
    raw = value.encode("utf-8")
    f.write(struct.pack("<I", len(raw)))
    f.write(raw)


def _read_string(r) -> str:
    size = r.u32()
    if size > 4096:
        raise WorldIndexError(f"string too long ({size})")
    return r.raw(size).decode("utf-8", "replace")


def write_world_index(path: str, index: WorldIndex) -> None:
    with open(path, "wb") as f:
        f.write(MAGIC)
        f.write(struct.pack("<II", VERSION, index.world_id))
        f.write(struct.pack("<iiii", *index.grid_min, *index.grid_max))
        f.write(struct.pack("<I", len(index.cells)))
        for cell in index.cells:
            f.write(CELL_HEADER.pack(cell.gx, cell.gy, *cell.bounds_min,
                                     *cell.bounds_max, cell.flags))
        f.write(struct.pack("<I", len(index.lod)))
        for lod in index.lod:
            f.write(LOD_HEADER.pack(lod.bx, lod.by, *lod.bounds_min,
                                    *lod.bounds_max, lod.flags))
        f.write(struct.pack("<3ff", *index.spawn, index.spawn_yaw))
        _write_string(f, index.texture_root)
        _write_string(f, index.cell_dir)
        _write_string(f, index.lod_dir)


class _Reader:
    __slots__ = ("f", "path")

    def __init__(self, f, path: str):
        self.f = f
        self.path = path

    def raw(self, size: int) -> bytes:
        data = self.f.read(size)
        if len(data) != size:
            raise WorldIndexError(f"{self.path}: truncated at {self.f.tell()}")
        return data

    def u32(self) -> int:
        return struct.unpack("<I", self.raw(4))[0]

    def i32(self) -> int:
        return struct.unpack("<i", self.raw(4))[0]


def read_world_index(path: str) -> WorldIndex:
    with open(path, "rb") as f:
        r = _Reader(f, path)
        if r.raw(4) != MAGIC:
            raise WorldIndexError(f"{path}: not a W5M1 index")
        version = r.u32()
        if version != VERSION:
            raise WorldIndexError(f"{path}: unsupported version {version}")
        index = WorldIndex(r.u32())
        index.grid_min = (r.i32(), r.i32())
        index.grid_max = (r.i32(), r.i32())
        count = r.u32()
        if count > 1_000_000:
            raise WorldIndexError(f"{path}: too many cells ({count})")
        for _ in range(count):
            values = CELL_HEADER.unpack(r.raw(CELL_HEADER.size))
            index.cells.append(WorldCell(
                values[0], values[1], values[2:5], values[5:8], values[8]))
        count = r.u32()
        if count > 1_000_000:
            raise WorldIndexError(f"{path}: too many LOD blocks ({count})")
        for _ in range(count):
            values = LOD_HEADER.unpack(r.raw(LOD_HEADER.size))
            index.lod.append(WorldLod(
                values[0], values[1], values[2:5], values[5:8], values[8]))
        index.spawn = struct.unpack("<3f", r.raw(12))
        index.spawn_yaw = struct.unpack("<f", r.raw(4))[0]
        index.texture_root = _read_string(r)
        index.cell_dir = _read_string(r)
        index.lod_dir = _read_string(r)
        trailing = f.read(1)
        if trailing:
            raise WorldIndexError(f"{path}: trailing data")
        return index
