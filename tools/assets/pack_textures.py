"""Pack a deployed world's .t3x textures into one archive.

Measured on Azahar with readtime.txt (179 textures, 3.2 MB):

    open 17.2 ms   read 4.5 ms   close 14.5 ms   per file

87% of the texture load time is the fopen/fclose IPC round trip, not the
bytes.  A cell needs ~22 textures, so ~800 ms per cell is pure open/close.
One archive read through a single persistent handle removes it.

Layout (little endian):

    magic   "TXP1"
    u32     count
    count x { u32 offset, u32 size, u16 path_len, path bytes }
    blobs, concatenated, 4-byte aligned

Paths are relative to the world directory and use forward slashes, matching
the ``rel`` string the F3M stores (``textures/clutter/junk/gscrate.t3x``).

Usage:
    py -3 tools/assets/pack_textures.py <world_dir>
    py -3 tools/assets/pack_textures.py <world_dir> --check
"""

from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

MAGIC = b"TXP1"
ALIGN = 4


def collect(world_dir: Path) -> list[tuple[str, Path]]:
    tex_root = world_dir / "textures"
    if not tex_root.is_dir():
        raise SystemExit(f"{tex_root} is not a directory")
    entries = []
    for path in sorted(tex_root.rglob("*.t3x")):
        rel = path.relative_to(world_dir).as_posix()
        entries.append((rel, path))
    return entries


def build(world_dir: Path, out_pak: Path, out_idx: Path) -> tuple[int, int]:
    entries = collect(world_dir)
    if not entries:
        raise SystemExit(f"no .t3x files under {world_dir / 'textures'}")

    header = bytearray()
    header += MAGIC
    header += struct.pack("<I", len(entries))

    blobs = bytearray()
    base = len(header) + sum(
        4 + 4 + 2 + len(rel.encode("utf-8")) for rel, _ in entries
    )
    # Pad the blob area so the first blob starts aligned.
    pad = (-base) % ALIGN
    base += pad

    for rel, path in entries:
        data = path.read_bytes()
        offset = base + len(blobs)
        raw = rel.encode("utf-8")
        if len(raw) > 0xFFFF:
            raise SystemExit(f"path too long: {rel}")
        header += struct.pack("<IIH", offset, len(data), len(raw))
        header += raw
        blobs += data
        blobs += b"\0" * ((-len(data)) % ALIGN)

    header += b"\0" * pad
    out_pak.write_bytes(bytes(header) + bytes(blobs))
    out_idx.write_bytes(bytes(header))
    return len(entries), len(header) + len(blobs)


def check(world_dir: Path) -> int:
    pak = world_dir / "textures.pak"
    idx = world_dir / "textures.idx"
    if not pak.is_file() or not idx.is_file():
        print("missing textures.pak / textures.idx")
        return 1
    blob = pak.read_bytes()
    if blob[:4] != MAGIC:
        print("bad magic")
        return 1
    (count,) = struct.unpack_from("<I", blob, 4)
    pos = 8
    seen = 0
    for _ in range(count):
        offset, size, path_len = struct.unpack_from("<IIH", blob, pos)
        pos += 10
        rel = blob[pos : pos + path_len].decode("utf-8")
        pos += path_len
        if offset + size > len(blob):
            print(f"{rel}: out of range")
            return 1
        seen += 1
    on_disk = len(collect(world_dir))
    print(f"pack: {seen} entries, {len(blob)} bytes; {on_disk} .t3x on disk")
    return 0 if seen == on_disk else 1


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("world_dir", type=Path)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)

    world_dir = args.world_dir
    if args.check:
        return check(world_dir)

    count, total = build(
        world_dir, world_dir / "textures.pak", world_dir / "textures.idx"
    )
    print(f"packed {count} textures into {total} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
