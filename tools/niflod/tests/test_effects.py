"""Impostor atlas, particle atlas and foliage/overdraw tests."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
sys.path.insert(0, os.path.join(_TOOLS, "niflod", "tests"))

import numpy as np  # noqa: E402

import helpers  # noqa: E402
from niflod.impostor_atlas import build_impostor_atlas  # noqa: E402
from niflod.particles import (build_particle_atlas,  # noqa: E402
                              foliage_lod_policy, overdraw_estimate,
                              spawn_rate_policy)
from niflod.texture.image import TextureImage, load_texture  # noqa: E402


def _particle_rgba(size=32, alpha=False):
    rgba = np.zeros((size, size, 4), dtype=np.uint8)
    rgba[..., 0] = 200
    rgba[..., 1] = 120
    rgba[..., 2] = 40
    if alpha:
        y, x = np.mgrid[0:size, 0:size]
        rgba[..., 3] = np.where((x - size / 2) ** 2 +
                                (y - size / 2) ** 2 < (size * 0.4) ** 2,
                                255, 0)
    else:
        rgba[..., 3] = 255
    return rgba


class ImpostorAtlasTests(unittest.TestCase):
    def test_atlas_views_and_mapping(self):
        with tempfile.TemporaryDirectory() as td:
            source = helpers.write_nif(os.path.join(td, "tree.nif"))
            out = os.path.join(td, "impostor")
            report = build_impostor_atlas(source, out, views=6, size=48)
            self.assertEqual(report["views"], 6)
            self.assertEqual(len(report["mapping"]), 6)
            self.assertTrue(os.path.isfile(os.path.join(out, "impostor.dds")))
            self.assertTrue(os.path.isfile(report["mapping_path"]))
            loaded = load_texture(os.path.join(out, "impostor.dds"))
            self.assertGreaterEqual(loaded.width, 48)
            self.assertGreater(report["coverage"]["max"], 0.0)
            with open(report["mapping_path"], encoding="utf-8") as f:
                payload = json.load(f)
            self.assertEqual(len(payload["mapping"]), 6)
            for entry in payload["mapping"]:
                self.assertIn("uv_scale", entry)
                self.assertIn("uv_offset", entry)
                self.assertIn("direction", entry)


class ParticleTests(unittest.TestCase):
    def test_overdraw_and_spawn(self):
        report = overdraw_estimate(100, 16.0, screen=(400, 240),
                                   alpha_coverage=0.5)
        self.assertAlmostEqual(report["overdraw_ratio"],
                               100 * 256 * 0.5 / (400 * 240))
        self.assertEqual(report["status"], "ok")
        bad = overdraw_estimate(10000, 64.0, alpha_coverage=1.0)
        self.assertEqual(bad["status"], "over_budget")
        spawn = spawn_rate_policy(120, 2.0, max_spawn_per_s=30)
        self.assertEqual(spawn["spawn_per_s"], 30)
        self.assertTrue(spawn["capped"])
        self.assertEqual(spawn["max_alive"], 120)

    def test_particle_atlas_alpha(self):
        with tempfile.TemporaryDirectory() as td:
            images = [
                TextureImage(path="smoke", rgba=_particle_rgba(32, True)),
                TextureImage(path="spark", rgba=_particle_rgba(16, True)),
            ]
            report = build_particle_atlas(images, td, max_size=128)
            self.assertEqual(len(report["mapping"]), 2)
            self.assertTrue(os.path.isfile(report["texture"]["path"]))
            self.assertGreater(report["alpha_coverage"], 0.0)
            self.assertTrue(os.path.isfile(report["mapping_path"]))

    def test_foliage_lod_policy(self):
        self.assertEqual(foliage_lod_policy(10)["mode"], "mesh")
        self.assertEqual(foliage_lod_policy(80)["mode"], "cross_billboard")
        self.assertEqual(foliage_lod_policy(200)["mode"], "impostor")
        self.assertTrue(foliage_lod_policy(80)["alpha_test"])


if __name__ == "__main__":
    unittest.main()
