#!/usr/bin/env python3
"""Reader/writer for ``characters.idx``: base FormID -> character asset key.

An actor's body is a skinned mesh, not cell geometry, so the runtime cannot
find it from the G5M sidecar.  This file is the missing link: one row per
``NPC_``/``CREA`` base object the converted cells place, mapping it to the C3M
asset in ``characters/``.

Assets are keyed by *body model*, not by actor, so the twenty Goodsprings
settlers that wear ``OutfitRepublican01`` share one file.

Layout (little-endian, version 1)::

    char magic[4] = "CHR1"
    u16 version = 1
    u16 count
    per entry:
        u32 base_form_id
        char key[32]              # NUL-padded, no extension

The runtime reads it in ``character_set_load_index()``.
"""

from __future__ import annotations

import struct

MAGIC = b"CHR1"
VERSION = 1

KEY_MAX = 32

HEADER = struct.Struct("<4sHH")
ENTRY = struct.Struct(f"<I{KEY_MAX}s")


def write(path: str, links) -> None:
    """Write ``[(base_form_id, key), ...]`` to ``path``."""
    rows = [(int(form_id), key) for form_id, key in links if form_id and key]
    with open(path, "wb") as f:
        f.write(HEADER.pack(MAGIC, VERSION, len(rows)))
        for form_id, key in rows:
            raw = key.encode("utf-8")[:KEY_MAX - 1]
            f.write(ENTRY.pack(form_id, raw.ljust(KEY_MAX, b"\0")))


def read(path: str) -> list[tuple[int, str]]:
    """Parse ``path``.  Used by the tests and the asset inspector."""
    with open(path, "rb") as f:
        data = f.read()
    if len(data) < HEADER.size:
        raise ValueError(f"{path}: file is too short")
    magic, version, count = HEADER.unpack_from(data, 0)
    if magic != MAGIC:
        raise ValueError(f"{path}: bad magic {magic!r}")
    if version != VERSION:
        raise ValueError(f"{path}: unsupported version {version}")
    out = []
    p = HEADER.size
    for _ in range(count):
        if p + ENTRY.size > len(data):
            raise ValueError(f"{path}: truncated entry table")
        form_id, key = ENTRY.unpack_from(data, p)
        p += ENTRY.size
        out.append((form_id, key.split(b"\0", 1)[0].decode("utf-8", "replace")))
    return out


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Inspect a characters.idx.")
    ap.add_argument("index")
    args = ap.parse_args(argv)
    rows = read(args.index)
    print(f"{args.index}: {len(rows)} actors")
    for form_id, key in rows:
        print(f"  0x{form_id:08X} -> {key}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
