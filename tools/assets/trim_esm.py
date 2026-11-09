#!/usr/bin/env python3
"""Build a small test ESM containing one interior cell.

The full FalloutNV.esm is 245 MiB; most of it is WRLD (192 MiB) and CELL
(12 MiB).  When iterating on one interior cell we do not need the exterior
world or the other cells.  This tool copies:

* the TES4 header;
* every top-level group except WRLD and CELL verbatim (globals, items, NPCs,
  base forms, scripts, ...);
* only the target cell's CELL group subtree (CELL + persistent/temporary REFR).

The resulting master keeps the original FormIDs and record bytes, so the game's
loader reads exactly the same records, just far fewer of them.  It is meant for
*test runs*; use the full ESM for final validation.

Example::

    python tools/assets/trim_esm.py \
        --esm "D:/.../Data/FalloutNV.esm" \
        --cell RanchHouseInterior03 \
        --out D:/fnv-quick/Data/FalloutNV.esm
"""

from __future__ import annotations

import argparse
import mmap
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import esm as esm_mod

RECORD_HEADER = struct.Struct("<4sIIIIHH")
GROUP_HEADER = struct.Struct("<4sI4siHHHH")

CELL_GROUP_TYPES = {esm_mod.GROUP_CELL_CHILDREN,
                    esm_mod.GROUP_CELL_PERSISTENT,
                    esm_mod.GROUP_CELL_TEMPORARY,
                    esm_mod.GROUP_CELL_VISIBLE}

# Smallest set that passed LoadDataFiles in native fnvemu (6 s vs 401 s for the
# full ESM).  It is for stage-3/asset tests, not for playing the game.
MINIMAL_KEEP = {
    "GMST", "GLOB", "CLAS", "FACT", "RACE", "SOUN", "SCPT", "STAT", "MISC",
    "CONT", "FURN", "DOOR", "ACTI", "LIGH", "TXST", "SCOL", "MSTT", "PWAT",
    "GRAS", "TREE", "IDLM", "NOTE", "AVIF", "HDPT", "HAIR", "EYES", "FLST",
    "LVLI", "WEAP", "ARMO", "AMMO", "KEYM", "ALCH", "BOOK", "INGR", "IDLE",
    "ANIO", "IMAD",
}


def host_path(value: str) -> str:
    if value and os.sep == "/":
        return value.replace("\\", "/")
    return value


def _group_header(label: bytes, gtype: int, stamp: int, unk: int,
                  version: int, unk2: int, payload: bytes) -> bytes:
    return GROUP_HEADER.pack(b"GRUP", 24 + len(payload), label, gtype,
                             stamp, unk, version, unk2) + payload


def _filter_cell_group(buf, pos: int, target_id: int) -> bytes | None:
    """Return a rebuilt group containing only the target cell, or None."""
    sig, gsize, label, gtype, stamp, unk, version, unk2 = GROUP_HEADER.unpack_from(
        buf, pos)
    if gsize < 24 or pos + gsize > len(buf):
        return None
    if gtype in CELL_GROUP_TYPES:
        label_id = struct.unpack("<I", label)[0]
        if label_id == target_id:
            return bytes(buf[pos:pos + gsize])
    # Ancestor: keep only child groups that contain the target.  Direct
    # records in block/subblock groups are not needed for an interior cell.
    children = []
    p = pos + 24
    end = pos + gsize
    while p + 4 <= end:
        child_sig = bytes(buf[p:p + 4])
        if child_sig == b"GRUP":
            size = struct.unpack_from("<I", buf, p + 4)[0]
            if size < 24 or p + size > end:
                return None
            kept = _filter_cell_group(buf, p, target_id)
            if kept:
                children.append(kept)
            p += size
        else:
            size = struct.unpack_from("<I", buf, p + 4)[0]
            p += 24 + size
    if not children:
        return None
    return _group_header(label, gtype, stamp, unk, version, unk2,
                         b"".join(children))


def trim(esm_path: str, cell_edid: str, out_path: str,
         keep: set[str] | None = None) -> dict:
    esm = esm_mod.EsmFile(esm_path)
    cell = esm.find_cell(cell_edid)
    if cell is None:
        raise SystemExit(f"error: cell {cell_edid!r} not found")
    if not cell.is_interior:
        raise SystemExit("error: trim_esm.py currently supports interior cells only")

    with open(esm_path, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as buf:
            out = bytearray()
            p = 0
            kept_groups = []
            while p + 4 <= size:
                sig = bytes(buf[p:p + 4])
                if sig != b"GRUP":
                    _sig, rsize = RECORD_HEADER.unpack_from(buf, p)[:2]
                    out += buf[p:p + 24 + rsize]
                    p += 24 + rsize
                    continue
                _sig, gsize, label, gtype, stamp, unk, version, unk2 = \
                    GROUP_HEADER.unpack_from(buf, p)
                if gsize < 24 or p + gsize > size:
                    raise SystemExit(f"error: bad group at 0x{p:x}")
                name = label[:4]
                if name == b"WRLD":
                    kept_groups.append("WRLD: dropped")
                elif name == b"CELL":
                    kept = _filter_cell_group(buf, p, cell.form_id)
                    if kept:
                        out += kept
                        kept_groups.append(f"CELL: kept {cell.edid}")
                    else:
                        kept_groups.append("CELL: target not found")
                elif keep is not None and name.decode("ascii", "replace") not in keep:
                    kept_groups.append(f"{name.decode('ascii', 'replace')}: dropped")
                else:
                    out += buf[p:p + gsize]
                    kept_groups.append(name.decode("ascii", "replace"))
                p += gsize

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(out)
    return {
        "source": esm_path,
        "output": out_path,
        "cell": cell.edid,
        "form_id": f"0x{cell.form_id:08X}",
        "source_size": size,
        "output_size": len(out),
        "groups": kept_groups,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Copy one interior cell + global groups into a small test ESM.")
    ap.add_argument("--esm", required=True)
    ap.add_argument("--cell", required=True, help="cell EDID or form ID")
    ap.add_argument("--out", required=True)
    ap.add_argument("--keep", default=None,
                    help="comma-separated top-level groups to keep (default: all "
                         "except WRLD/CELL)")
    ap.add_argument("--minimal", action="store_true",
                    help="keep the minimal group set used for quick stage-3 tests")
    args = ap.parse_args(argv)

    keep = None
    if args.minimal:
        keep = set(MINIMAL_KEEP)
    elif args.keep:
        keep = {s.strip().upper() for s in args.keep.split(",") if s.strip()}
    info = trim(host_path(args.esm), args.cell, host_path(args.out), keep)
    print(f"cell: {info['cell']} ({info['form_id']})")
    print(f"source: {info['source_size']} bytes")
    print(f"output: {info['output_size']} bytes "
          f"({info['output_size'] / (1 << 20):.1f} MiB)")
    for name in info["groups"]:
        print(f"  {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
