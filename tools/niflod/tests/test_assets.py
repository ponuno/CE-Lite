"""Asset graph, profiling, materials, planner, collision and batch tests."""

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

import numpy as np  # noqa: E402

import helpers  # noqa: E402
from niflod.asset_graph import scan_assets, summary  # noqa: E402
from niflod.asset_tool import main as asset_tool_main  # noqa: E402
from niflod.collision import analyze_collision, suggest_collision  # noqa: E402
from niflod.material_analysis import analyze_materials  # noqa: E402
from niflod.model import Material, Model  # noqa: E402
from niflod.planner import plan_asset  # noqa: E402
from niflod.profiling import profile_graph  # noqa: E402
from niflod.recipes import load_profile  # noqa: E402
from niflod.texture.dds_write import write_dds  # noqa: E402


def _texture(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    h = w = 16
    y, x = np.mgrid[0:h, 0:w]
    img = np.stack([x * 16, y * 16, (x + y) * 8,
                    np.full_like(x, 255)], axis=-1).astype(np.uint8)
    write_dds(path, [img], "dxt1")


class AssetGraphTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = os.path.join(self.temp.name, "assets")
        tex = os.path.join(self.root, "textures", "test", "shared.dds")
        _texture(tex)
        for i in range(2):
            mesh = helpers.make_grid(5)
            if i:
                mesh.positions[:, 0] += 10
            helpers.write_nif(os.path.join(self.root, f"m{i}.nif"), mesh,
                              texture="textures/test/shared.dds")

    def test_scan_links_and_hashes(self):
        graph = scan_assets([self.root])
        self.assertEqual(graph["counts"]["models"], 2)
        self.assertEqual(graph["counts"]["textures"], 1)
        texture = next(node for node in graph["nodes"].values()
                       if node["kind"] == "texture")
        self.assertEqual(len(texture["used_by_models"]), 2)
        self.assertTrue(texture["sha256"])
        self.assertEqual(summary(graph)["textures_shared"], 1)

    def test_profile_hotspots(self):
        graph = scan_assets([self.root], hash_files=False)
        profile = profile_graph(graph, load_profile("static_prop"))
        self.assertEqual(profile["totals"]["models"], 2)
        self.assertGreater(profile["totals"]["triangles"], 0)
        self.assertGreaterEqual(profile["totals"]["texture_vram"], 0)
        self.assertIn("hotspots", profile)

    def test_planner_operations(self):
        model = Model("m.nif", meshes=helpers.make_model().meshes,
                      materials=[Material(0, "m",
                                          texture="textures/test/shared.dds")])
        plan = plan_asset(model, load_profile("static_prop"))
        kinds = [op["type"] for op in plan["operations"]]
        self.assertIn("remove_hidden_geometry", kinds)
        self.assertIn("simplify", kinds)
        self.assertIn("texture_lod", kinds)

    def test_material_analysis(self):
        model = helpers.make_model()
        model.materials.append(Material(1, "m2",
                                        texture=model.materials[0].texture))
        report = analyze_materials(model)
        self.assertEqual(report["material_count"], 2)
        self.assertIn("near_duplicate_materials", report)

    def test_collision_without_shapes(self):
        analysis = analyze_collision(os.path.join(self.root, "m0.nif"))
        self.assertEqual(analysis["shape_count"], 0)
        suggestion = suggest_collision(analysis)
        self.assertEqual(suggestion["status"], "analysis_only")

    def test_asset_tool_scan_profile_report(self):
        out = os.path.join(self.temp.name, "build")
        os.makedirs(out, exist_ok=True)
        self.assertEqual(asset_tool_main(
            ["scan", self.root, "--out", os.path.join(out,
                                                       "asset_graph.json")]), 0)
        self.assertEqual(asset_tool_main(
            ["profile", "--graph", os.path.join(out, "asset_graph.json"),
             "--out", os.path.join(out, "profile_report.json")]), 0)
        self.assertEqual(asset_tool_main(
            ["report", out, "--out", os.path.join(out, "report")]), 0)
        self.assertTrue(os.path.isfile(os.path.join(out, "report",
                                                    "index.html")))


if __name__ == "__main__":
    unittest.main()
