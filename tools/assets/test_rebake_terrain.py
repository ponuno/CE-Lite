#!/usr/bin/env python3
"""Tests for the terrain-only rebake helper."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import rebake_terrain as rt  # noqa: E402


class ExistingKeysTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.tex = self.root / "textures" / "terrain"
        self.tex.mkdir(parents=True)

    def _touch(self, name: str) -> None:
        (self.tex / name).write_bytes(b"x")

    def test_reads_grid_coordinates_from_filenames(self):
        self._touch("-17_1.t3x")
        self._touch("-15_-2.t3x")
        # Sorted by filename, so "-15_-2" comes before "-17_1".
        self.assertEqual(rt.existing_keys(str(self.root)),
                         [(-15, -2), (-17, 1)])

    def test_ignores_non_t3x_and_unparseable_names(self):
        self._touch("-17_1.t3x")
        self._touch("-17_1.tga")
        self._touch("notes.txt")
        self._touch("0x000DAEB8.t3x")
        self.assertEqual(rt.existing_keys(str(self.root)), [(-17, 1)])

    def test_missing_texture_dir_is_an_error(self):
        empty = Path(self.temp.name) / "nothing"
        empty.mkdir()
        with self.assertRaises(SystemExit):
            rt.existing_keys(str(empty))

    def test_empty_texture_dir_returns_nothing(self):
        self.assertEqual(rt.existing_keys(str(self.root)), [])


if __name__ == "__main__":
    unittest.main()
