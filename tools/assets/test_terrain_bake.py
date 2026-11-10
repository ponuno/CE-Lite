#!/usr/bin/env python3
"""Unit tests for the offline LAND layer compositor (no game files)."""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import esm
import terrain_bake


class SolidTile:
    def __init__(self, r, g, b):
        self.width = 1
        self.height = 1
        self.rgba = bytearray((r, g, b, 255))


class FakeCache:
    def __init__(self, colors):
        self.colors = colors       # raw path -> (r, g, b)

    def tile(self, path):
        color = self.colors.get((path or "").lower())
        return SolidTile(*color) if color else None


def land_with_quads():
    land = esm.LandInfo(0x100)
    land.heights = [0.0] * (esm.LAND_GRID * esm.LAND_GRID)
    for quadrant, path in enumerate(("r.dds", "g.dds", "b.dds", "w.dds")):
        layer = esm.LandLayer(quadrant, 0x1000 + quadrant)
        layer.texture = path
        land.base_layers.append(layer)
    return land


class CompositeTests(unittest.TestCase):
    def setUp(self):
        self.cache = FakeCache({
            "r.dds": (255, 0, 0),
            "g.dds": (0, 255, 0),
            "b.dds": (0, 0, 255),
            "w.dds": (255, 255, 255),
            "black.dds": (0, 0, 0),
        })

    def pixel(self, image, x, y):
        o = (y * image["width"] + x) * 4
        return tuple(image["rgba"][o:o + 4])

    def test_quadrant_mapping(self):
        land = land_with_quads()
        image = terrain_bake.composite(land, self.cache, size=16, tiling=1.0)
        # quadrant 0 = bottom left, 1 = bottom right, 2 = top left,
        # 3 = top right.  Image row 0 is the southern (bottom) edge.
        self.assertEqual(self.pixel(image, 4, 4), (255, 0, 0, 255))
        self.assertEqual(self.pixel(image, 12, 4), (0, 255, 0, 255))
        self.assertEqual(self.pixel(image, 4, 12), (0, 0, 255, 255))
        self.assertEqual(self.pixel(image, 12, 12), (255, 255, 255, 255))

    def test_alpha_layer_blends_over_base(self):
        land = land_with_quads()
        alpha = esm.LandLayer(0, 0x2000, 0, [])
        alpha.texture = "black.dds"
        alpha.points = [(x, y, 0.5)
                        for y in range(17) for x in range(17)]
        land.alpha_layers.append(alpha)
        image = terrain_bake.composite(land, self.cache, size=16, tiling=1.0)
        self.assertEqual(self.pixel(image, 4, 4), (128, 0, 0, 255))
        self.assertEqual(self.pixel(image, 12, 12), (255, 255, 255, 255))

    def test_vertex_colours_modulate(self):
        land = land_with_quads()
        land.colors = [(128, 128, 128)] * (esm.LAND_GRID * esm.LAND_GRID)
        image = terrain_bake.composite(land, self.cache, size=16, tiling=1.0)
        self.assertEqual(self.pixel(image, 12, 12), (128, 128, 128, 255))

    def test_missing_base_uses_fallback_colour(self):
        land = esm.LandInfo(0x101)
        land.heights = [0.0] * (esm.LAND_GRID * esm.LAND_GRID)
        image = terrain_bake.composite(land, self.cache, size=16, tiling=1.0)
        self.assertEqual(image["base_layers"], 0)
        self.assertEqual(image["missing_base_pixels"], 16 * 16)

    def test_alpha_grid_and_bilinear(self):
        points = [(x, 0, x / 16.0) for x in range(17)]
        grid = terrain_bake._alpha_grid(points)
        self.assertAlmostEqual(terrain_bake._bilinear_grid(grid, 8, 0), 0.5)
        self.assertAlmostEqual(terrain_bake._bilinear_grid(grid, 4, 0), 0.25)
        self.assertAlmostEqual(terrain_bake._bilinear_grid(grid, 0, 0), 0.0)
        self.assertAlmostEqual(terrain_bake._bilinear_grid(grid, 16, 0), 1.0)
        # Rows without points stay transparent.
        self.assertAlmostEqual(terrain_bake._bilinear_grid(grid, 8, 16), 0.0)

    def test_invalid_alpha_positions_are_ignored(self):
        grid = terrain_bake._alpha_grid([(17, 0, 1.0), (0, 99, 1.0),
                                         (2, 3, 2.0)])
        self.assertEqual(sum(grid), 1.0)      # clamped opacity on (2,3)
        self.assertEqual(grid[3 * 17 + 2], 1.0)


if __name__ == "__main__":
    unittest.main()
