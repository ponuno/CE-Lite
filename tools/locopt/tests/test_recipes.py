"""Location recipe apply/verify/rollback tests."""

from __future__ import annotations

import os
import unittest

from helpers import remove_dir, temp_dir

from locopt import fixture as fixture_mod
from locopt import recipes as recipes_mod
from locopt.util import read_json


class RecipeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = temp_dir()
        cls.state = fixture_mod.build_session(cls.root)
        files = cls.state["files"]
        cls.recipe = read_json(os.path.join(cls.root, files["recipe"]))
        cls.report = read_json(os.path.join(cls.root, "location_report.json"))
        cls.metrics = read_json(os.path.join(cls.root, files["metrics"]))
        cls.summary = read_json(os.path.join(cls.root, files["summary"]))
        cls.plan = read_json(os.path.join(cls.root, files["plan"]))
        cls.change_log = read_json(os.path.join(cls.root, files["change_log"]))
        cls.validation = read_json(os.path.join(cls.root, files["validation"]))

    @classmethod
    def tearDownClass(cls):
        remove_dir(cls.root)

    def _apply(self, out: str, **kwargs):
        return recipes_mod.apply_recipe(
            self.recipe, out_dir=out, report=self.report,
            metrics=self.metrics, summary=self.summary, plan=self.plan,
            change_log=self.change_log, validation=self.validation, **kwargs)

    def test_recipe_valid(self):
        result = recipes_mod.validate_location_recipe(self.recipe)
        self.assertEqual(result["status"], "passed", result["errors"])

    def test_apply_is_deterministic(self):
        first_dir = temp_dir()
        second_dir = temp_dir()
        try:
            first = self._apply(first_dir)
            second = self._apply(second_dir)
            self.assertEqual(first["output_sha256"], second["output_sha256"])
            self.assertEqual(first["recipe_sha256"], second["recipe_sha256"])
            self.assertTrue(os.path.isfile(
                os.path.join(first_dir, "runtime", "world.idx")))
        finally:
            remove_dir(first_dir)
            remove_dir(second_dir)

    def test_verify(self):
        out = temp_dir()
        try:
            applied = self._apply(out)
            result = recipes_mod.verify_recipe(
                self.recipe, out_dir=out, report=self.report,
                metrics=self.metrics, summary=self.summary, plan=self.plan,
                change_log=self.change_log, validation=self.validation)
            self.assertEqual(result["status"], "passed", result["errors"])
            self.assertEqual(result["output_sha256"],
                             applied["output_sha256"])
            self.assertEqual(result["measurement"]["status"], "unmeasured")
        finally:
            remove_dir(out)

    def test_verify_detects_corrupted_built_pack(self):
        out = temp_dir()
        try:
            self._apply(out)
            runtime_index = os.path.join(out, "runtime", "world.idx")
            with open(runtime_index, "w", encoding="utf-8") as handle:
                handle.write('{"corrupted": true}\n')
            result = recipes_mod.verify_recipe(
                self.recipe, out_dir=out, report=self.report,
                metrics=self.metrics, summary=self.summary, plan=self.plan,
                change_log=self.change_log, validation=self.validation)
            self.assertEqual(result["status"], "failed")
            self.assertTrue(any("applied pack" in error
                                or "current pack" in error
                                for error in result["errors"]))
        finally:
            remove_dir(out)

    def test_apply_without_validation_is_not_validated(self):
        out = temp_dir()
        try:
            recipes_mod.apply_recipe(
                self.recipe, out_dir=out, report=self.report,
                metrics=self.metrics, summary=self.summary, plan=self.plan,
                change_log=self.change_log, validation=None)
            manifest = read_json(os.path.join(out, recipes_mod.MANIFEST_NAME))
            self.assertEqual(manifest["status"], "unvalidated")
        finally:
            remove_dir(out)

    def test_dry_run_writes_nothing(self):
        out = os.path.join(temp_dir(), "pack")
        try:
            result = self._apply(out, dry_run=True)
            self.assertEqual(result["status"], "dry_run")
            self.assertFalse(os.path.exists(out))
        finally:
            remove_dir(os.path.dirname(out))

    def test_backup_and_rollback(self):
        out = temp_dir()
        try:
            self._apply(out, backup=True)
            marker = os.path.join(out, "marker.txt")
            with open(marker, "w", encoding="utf-8") as handle:
                handle.write("changed")
            self._apply(out, backup=True)
            self.assertFalse(os.path.exists(marker))
            result = recipes_mod.rollback_output(out)
            self.assertEqual(result["status"], "rolled_back")
            self.assertTrue(os.path.isfile(
                os.path.join(out, "location_recipe.json")))
            self.assertTrue(os.path.exists(marker))
        finally:
            remove_dir(out)
            remove_dir(out + recipes_mod.BACKUP_SUFFIX)

    def test_invalid_recipe_rejected(self):
        recipe = dict(self.recipe)
        recipe["kind"] = "asset"
        with self.assertRaises(recipes_mod.RecipeError):
            recipes_mod.apply_recipe(recipe, out_dir=temp_dir())

    def test_absolute_path_rejected(self):
        recipe = dict(self.recipe)
        recipe["location"] = "C:\\FNV\\FalloutNV.esm"
        result = recipes_mod.validate_location_recipe(recipe)
        self.assertEqual(result["status"], "failed")

    def test_unknown_operation_rejected(self):
        recipe = dict(self.recipe)
        recipe["operations"] = [{"type": "delete_everything",
                                 "parameters": {}}]
        result = recipes_mod.validate_location_recipe(recipe)
        self.assertIn("unknown operation", " ".join(result["errors"]))

    def test_runtime_index_records_external_payloads(self):
        index = recipes_mod.runtime_index(self.recipe, self.report)
        self.assertEqual(index["status"], "pending-external-build")
        self.assertEqual(len(index["cells"]), 9)
        self.assertTrue(all(cell["status"] == "external"
                            for cell in index["cells"]))


if __name__ == "__main__":
    unittest.main()
