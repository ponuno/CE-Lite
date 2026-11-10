"""Portable recipe contract tests shared by model and texture recipes."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

import helpers  # noqa: E402
from niflod.importer import import_nif  # noqa: E402
from niflod.model import sha256_file  # noqa: E402
from niflod.recipe_schema import (RecipeSchemaError, ensure_recipe,  # noqa: E402
                                  normalize_review, recipe_kind,
                                  relative_source, validate_recipe)
from niflod.recipes import (apply_recipe_file, load_profile,  # noqa: E402
                            make_recipe)


class RecipeContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = os.path.join(self.temp.name, "grid.nif")
        helpers.write_nif(self.source)
        self.model = import_nif(self.source)
        self.recipe = make_recipe(
            self.model, "static_prop", load_profile("static_prop"),
            [{"type": "simplify",
              "settings": {"target_ratio": 0.5}}],
            {"triangles_before": 128, "triangles_after": 60,
             "output_sha256": ""},
            {"status": "pending", "checks": [], "errors": [], "warnings": []})

    def test_model_recipe_has_shared_contract(self):
        report = validate_recipe(self.recipe, kind="model", strict=True)
        self.assertEqual(report["status"], "passed", report)
        self.assertEqual(self.recipe["kind"], "model")
        self.assertEqual(self.recipe["normalized_asset_hash"],
                         self.recipe["normalized_mesh_hash"])
        self.assertEqual(self.recipe["review"]["status"], "pending")
        self.assertIn("output_sha256", self.recipe["result"])
        self.assertTrue(self.recipe["operations"])

    def test_absolute_source_is_rejected(self):
        recipe = dict(self.recipe)
        recipe["source"] = "C:/Users/someone/model.nif"
        report = validate_recipe(recipe)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("relative path" in e for e in report["errors"]))

    def test_parent_escape_is_rejected(self):
        recipe = dict(self.recipe)
        recipe["source"] = "../outside/model.nif"
        report = validate_recipe(recipe)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any(".." in e for e in report["errors"]))

    def test_invalid_review_status_is_an_error(self):
        recipe = dict(self.recipe)
        recipe["review"] = {"status": "maybe"}
        report = validate_recipe(recipe)
        self.assertEqual(report["status"], "failed")
        self.assertIn("review status", " ".join(report["errors"]))

    def test_legacy_auto_review_normalizes_to_approved(self):
        self.assertEqual(normalize_review({"status": "auto"})["status"],
                         "approved")

    def test_legacy_recipe_is_normalized_not_rejected(self):
        recipe = dict(self.recipe)
        recipe.pop("kind", None)
        recipe.pop("tool_version", None)
        report = validate_recipe(recipe)
        self.assertEqual(report["status"], "passed", report)
        self.assertTrue(report["warnings"])
        normalized = ensure_recipe(recipe)
        self.assertEqual(normalized["kind"], "model")
        self.assertTrue(normalized["tool_version"])

    def test_schema_error_raises(self):
        recipe = dict(self.recipe)
        recipe["source_sha256"] = "not-a-hash"
        with self.assertRaises(RecipeSchemaError):
            ensure_recipe(recipe)

    def test_texture_kind_is_inferred(self):
        self.assertEqual(recipe_kind({
            "recipe_version": 1, "semantic": "diffuse",
            "operations": [{"type": "resize"}],
        }), "texture")
        self.assertEqual(recipe_kind(self.recipe), "model")

    def test_relative_source(self):
        self.assertEqual(relative_source("C:\\game\\Data\\Meshes\\a.nif"),
                         "a.nif")

    def test_deterministic_reapplication(self):
        recipe_path = os.path.join(self.temp.name, "recipe.json")
        import json
        with open(recipe_path, "w", encoding="utf-8") as f:
            json.dump(self.recipe, f)
        first = apply_recipe_file(self.source, recipe_path,
                                  os.path.join(self.temp.name, "first"))
        second = apply_recipe_file(self.source, recipe_path,
                                   os.path.join(self.temp.name, "second"))
        self.assertEqual(first["output_sha256"], second["output_sha256"])
        self.assertEqual(sha256_file(first["output"]["output"]),
                         sha256_file(second["output"]["output"]))


if __name__ == "__main__":
    unittest.main()
