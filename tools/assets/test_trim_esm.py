#!/usr/bin/env python3
"""Unit tests for the single-cell ESM trimmer (no game files required).

Run with:
    python tools/assets/test_trim_esm.py
"""

from __future__ import annotations

import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import esm
import trim_esm
from test_esm import grp, rec, sub

CELL_ID = 0x0010561A
STAT_ID = 0x000F2F64


def build_master() -> bytes:
    tes4 = rec(b"TES4", 0, sub(b"HEDR", b"\x00" * 12))
    cell = rec(b"CELL", CELL_ID,
               sub(b"EDID", b"TestCell\0") + sub(b"DATA", b"\x01"))
    stat = rec(b"STAT", STAT_ID,
               sub(b"EDID", b"Wall\0") + sub(b"MODL", b"wall.nif\0"))
    ref = rec(b"REFR", 0x01000001,
              sub(b"NAME", struct.pack("<I", STAT_ID)) +
              sub(b"DATA", struct.pack("<6f", 1, 2, 3, 0, 0, 0)))
    cell_children = grp(CELL_ID, esm.GROUP_CELL_CHILDREN,
                        cell + grp(CELL_ID, esm.GROUP_CELL_PERSISTENT, ref))
    cell_block = grp(0x100, esm.GROUP_INTERIOR_BLOCK,
                     grp(0x200, esm.GROUP_INTERIOR_SUBBLOCK, cell_children))
    cell_top = grp(int.from_bytes(b"CELL", "little"), esm.GROUP_TOP, cell_block)
    stat_top = grp(int.from_bytes(b"STAT", "little"), esm.GROUP_TOP, stat)
    gmst_top = grp(int.from_bytes(b"GMST", "little"), esm.GROUP_TOP,
                   rec(b"GMST", 0x00000001, sub(b"EDID", b"TestSetting\0")))
    world_top = grp(int.from_bytes(b"WRLD", "little"), esm.GROUP_TOP,
                    rec(b"WRLD", 0x00000002, sub(b"EDID", b"Wasteland\0")))
    return tes4 + gmst_top + stat_top + cell_top + world_top


class TrimTests(unittest.TestCase):
    def test_keeps_cell_and_drops_world(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "full.esm")
            dst = os.path.join(td, "min.esm")
            with open(src, "wb") as f:
                f.write(build_master())
            info = trim_esm.trim(src, "TestCell", dst)
            self.assertLess(info["output_size"], info["source_size"])
            with open(dst, "rb") as f:
                data = f.read()
            self.assertNotIn(b"WRLD", data)
            self.assertIn(b"GMST", data)
            esm_file = esm.EsmFile(dst)
            cell = esm_file.find_cell("TestCell")
            self.assertIsNotNone(cell)
            self.assertTrue(cell.is_interior)
            refs = esm_file.refs(cell)
            self.assertEqual(len(refs), 1)
            self.assertEqual(refs[0].base_id, STAT_ID)
            self.assertEqual(esm_file.model_path(STAT_ID), "wall.nif")

    def test_exterior_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "full.esm")
            raw = bytearray(build_master())
            # Flip the interior flag in the synthetic CELL DATA byte.
            idx = raw.find(b"DATA\x01\x00\x01")
            if idx >= 0:
                raw[idx + 6] = 0
            with open(src, "wb") as f:
                f.write(raw)
            with self.assertRaises(SystemExit):
                trim_esm.trim(src, "TestCell", os.path.join(td, "x.esm"))


if __name__ == "__main__":
    unittest.main()
