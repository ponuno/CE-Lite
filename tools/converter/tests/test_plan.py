"""Planner tests: approved recipes, hash mismatch and safe fallbacks."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
sys.path.insert(0, os.path.join(_TOOLS, "converter", "tests"))

import support  # noqa: E402
from converter.graph import build_graph  # noqa: E402
from converter.plan import make_plan  # noqa: E402
from converter.recipe_pack import load_pack  # noqa: E402
from converter.vfs import resolve_layers  # noqa: E402


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = self.temp.name
        self.files = support.make_data(self.root)
        self.resolved = resolve_layers(self.files["data"])
        self.graph = build_graph(self.resolved)
        self.pack_dir = os.path.join(self.root, "recipes")

    def _graph_item(self, path: str) -> dict:
        for node in self.graph["nodes"].values():
            if node["path"].lower() == path.lower():
                return node
        raise AssertionError(path)

    def test_empty_pack_uses_safe_fallback(self):
        os.makedirs(self.pack_dir)
        pack = load_pack(self.pack_dir)
        plan = make_plan(self.graph, pack, profile_name="safe")
        actions = {item["path"]: item["action"] for item in plan["items"]}
        self.assertEqual(actions["meshes/test/grid.nif"], "fallback")
        self.assertEqual(actions["textures/test/wall.dds"], "fallback")
        model = next(item for item in plan["items"]
                     if item["kind"] == "model")
        self.assertGreater(model["fallback"]["target_ratio"], 0.5)

    def test_approved_recipe_is_selected_by_hash(self):
        node = self._graph_item("meshes/test/grid.nif")
        item = support.recipe("model", "grid.nif", node["sha256"])
        support.write_pack(self.pack_dir, [item])
        pack = load_pack(self.pack_dir)
        plan = make_plan(self.graph, pack, profile_name="safe")
        model = next(item for item in plan["items"]
                     if item["path"] == "meshes/test/grid.nif")
        self.assertEqual(model["action"], "apply_recipe")
        self.assertEqual(model["recipe_status"], "approved")

    def test_filename_match_with_wrong_hash_needs_review(self):
        support.write_pack(self.pack_dir, [
            support.recipe("model", "grid.nif", support.sha("other source"))])
        pack = load_pack(self.pack_dir)
        plan = make_plan(self.graph, pack, profile_name="safe")
        model = next(item for item in plan["items"]
                     if item["path"] == "meshes/test/grid.nif")
        self.assertEqual(model["action"], "preserve")
        self.assertIn("hash differs", model["reason"])
        self.assertEqual(len(plan["hash_mismatches"]), 1)

    def test_needs_review_recipe_is_preserved(self):
        node = self._graph_item("meshes/test/grid.nif")
        support.write_pack(self.pack_dir, [
            support.recipe("model", "grid.nif", node["sha256"],
                           review="needs_review")])
        plan = make_plan(self.graph, load_pack(self.pack_dir),
                         profile_name="safe")
        model = next(item for item in plan["items"]
                     if item["path"] == "meshes/test/grid.nif")
        self.assertEqual(model["action"], "preserve")
        self.assertEqual(model["recipe_status"], "needs_review")

    def test_skinned_mesh_is_preserved(self):
        files = support.make_data(os.path.join(self.root, "skinned"),
                                  texture=False, skinning=True)
        resolved = resolve_layers(files["data"])
        graph = build_graph(resolved)
        os.makedirs(self.pack_dir, exist_ok=True)
        plan = make_plan(graph, load_pack(self.pack_dir),
                         profile_name="safe")
        model = next(item for item in plan["items"]
                     if item["kind"] == "model")
        self.assertEqual(model["action"], "preserve")
        self.assertIn("skinned", model["reason"])


if __name__ == "__main__":
    unittest.main()
