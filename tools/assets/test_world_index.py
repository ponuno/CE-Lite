#!/usr/bin/env python3
"""Tests for the W5M1 world index."""

import os
import struct
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import world_index as wi


class WorldIndexTests(unittest.TestCase):
    def _index(self):
        index = wi.WorldIndex(0x000DA726)
        index.grid_min = (-2, -1)
        index.grid_max = (3, 4)
        index.cells = [
            wi.WorldCell(1, 2, (100.0, 200.0, 300.0),
                         (110.0, 210.0, 310.0),
                         wi.CELL_HAS_LAND | wi.CELL_HAS_SCENE),
            wi.WorldCell(2, 2, (0.0, 0.0, 0.0), (1.0, 1.0, 1.0),
                         wi.CELL_HAS_WATER),
        ]
        index.lod = [
            wi.WorldLod(0, 0, (-100.0,) * 3, (100.0,) * 3,
                        wi.LOD_HAS_SCENE),
        ]
        index.spawn = (-71680.0, 2048.0, 1234.5)
        index.spawn_yaw = 1.25
        index.texture_root = "textures/"
        index.cell_dir = "cells/"
        index.lod_dir = "lod/"
        return index

    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "world.idx")
            wi.write_world_index(path, self._index())
            loaded = wi.read_world_index(path)
        self.assertEqual(loaded.world_id, 0x000DA726)
        self.assertEqual(loaded.grid_min, (-2, -1))
        self.assertEqual(loaded.grid_max, (3, 4))
        self.assertEqual(len(loaded.cells), 2)
        self.assertEqual(loaded.cells[0].gx, 1)
        self.assertEqual(loaded.cells[0].flags,
                         wi.CELL_HAS_LAND | wi.CELL_HAS_SCENE)
        self.assertEqual(loaded.cells[0].bounds_min, (100.0, 200.0, 300.0))
        self.assertEqual(len(loaded.lod), 1)
        self.assertEqual(loaded.lod[0].bx, 0)
        self.assertEqual(loaded.spawn, (-71680.0, 2048.0, 1234.5))
        self.assertAlmostEqual(loaded.spawn_yaw, 1.25)
        self.assertEqual(loaded.texture_root, "textures/")
        self.assertEqual(loaded.cell_dir, "cells/")
        self.assertEqual(loaded.lod_dir, "lod/")

    def test_cell_lookup(self):
        index = self._index()
        self.assertIsNotNone(index.cell(1, 2))
        self.assertIsNone(index.cell(9, 9))

    def test_rejects_bad_magic(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "world.idx")
            with open(path, "wb") as f:
                f.write(b"NOPE" + b"\0" * 32)
            with self.assertRaises(wi.WorldIndexError):
                wi.read_world_index(path)

    def test_rejects_truncated_file(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "world.idx")
            wi.write_world_index(path, self._index())
            with open(path, "rb") as f:
                data = f.read()
            with open(path, "wb") as f:
                f.write(data[:-7])
            with self.assertRaises(wi.WorldIndexError):
                wi.read_world_index(path)

    def test_rejects_trailing_data(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "world.idx")
            wi.write_world_index(path, self._index())
            with open(path, "ab") as f:
                f.write(struct.pack("<I", 0xDEADBEEF))
            with self.assertRaises(wi.WorldIndexError):
                wi.read_world_index(path)


if __name__ == "__main__":
    unittest.main()
