"""Session persistence, cache keys and recipe writer/approval tests."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from author.fixtures import generate_fixtures  # noqa: E402
from author.recipes import (RecipeWriteError, approve_recipe,  # noqa: E402
                            migrate_recipe, transition_recipe,
                            validate_author_recipe, write_recipe)
from author.sessions import Session  # noqa: E402
from support import recipe_payload  # noqa: E402


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = os.path.join(self.temp.name, "fixtures")
        generate_fixtures(self.root)
        self.source = os.path.join(self.root, "static_prop", "crate.nif")

    def test_create_add_and_resume(self):
        path = os.path.join(self.temp.name, "session")
        session = Session.create(path, self.root, config={"max_candidates": 1})
        job = session.add_asset(self.source)
        self.assertEqual(job["status"], "pending")
        self.assertEqual(len(session.jobs), 1)
        resumed = Session(path)
        self.assertEqual(resumed.jobs[0]["asset_id"], job["asset_id"])
        self.assertEqual(resumed.target["platform"], "n3ds-fnv")

        record = resumed.set_asset_state(job["asset_id"], "needs_review",
                                         actor="test", job_status="needs_review")
        self.assertEqual(len(record["record_sha256"]), 64)
        self.assertEqual(len(resumed.decisions(job["asset_id"])), 1)

    def test_cache_key_is_target_and_model_specific(self):
        first = Session.create(os.path.join(self.temp.name, "a"), self.root,
                               platform="n3ds-fnv")
        second = Session.create(os.path.join(self.temp.name, "b"), self.root,
                                platform="3ds")
        kwargs = dict(source_sha256="a" * 64, normalized_hash="b" * 64,
                      settings={"ratio": 0.5}, profile="clutter",
                      profile_version=1, prompt_version="v1",
                      model="model-a")
        key_a = first.cache_key(**kwargs)
        key_b = second.cache_key(**kwargs)
        self.assertNotEqual(key_a, key_b)
        changed = dict(kwargs)
        changed["model"] = "model-b"
        self.assertNotEqual(key_a, first.cache_key(**changed))
        first.cache_store(key_a, {"value": 1})
        self.assertEqual(first.cache_lookup(key_a), {"value": 1})


class RecipeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = os.path.join(cls.temp.name, "fixtures")
        generate_fixtures(cls.root)
        cls.source = os.path.join(cls.root, "static_prop", "crate.nif")

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_recipe_written_and_read_back(self):
        recipe = recipe_payload()
        path = os.path.join(self.temp.name, "recipe.json")
        written = write_recipe(recipe, path)
        self.assertTrue(os.path.isfile(path))
        with open(path, "r", encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["asset_id"], recipe["asset_id"])
        self.assertEqual(len(written["sha256"]), 64)

    def test_source_hash_mismatch_rejected(self):
        recipe = recipe_payload(source_sha256="0" * 64)
        report = validate_author_recipe(recipe, source_path=self.source)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("source_sha256" in error
                            for error in report["errors"]))

    def test_absolute_path_rejected(self):
        recipe = recipe_payload()
        recipe["authoring"] = {"debug": "D:/local/asset.nif"}
        report = validate_author_recipe(recipe)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("absolute path" in error
                            for error in report["errors"]))

    def test_unknown_operation_rejected_in_strict_mode(self):
        recipe = recipe_payload()
        recipe["operations"] = [{"type": "invent_geometry"}]
        report = validate_author_recipe(recipe, strict_operations=True)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("unknown type" in error
                            for error in report["errors"]))
        report = validate_author_recipe(recipe, strict_operations=False)
        self.assertEqual(report["status"], "passed", report["errors"])

    def test_failed_validation_rejected(self):
        recipe = recipe_payload()
        recipe["validation_result"] = {"status": "failed",
                                       "errors": ["silhouette_error"]}
        report = validate_author_recipe(recipe)
        self.assertEqual(report["status"], "failed")

    def test_skinned_destructive_edit_rejected(self):
        report = validate_author_recipe(recipe_payload(), source_skinned=True)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("skinned" in error for error in report["errors"]))

    def test_approval_requires_passed_validation(self):
        recipe = recipe_payload()
        recipe["validation_result"] = {"status": "failed", "errors": ["x"]}
        with self.assertRaises(RecipeWriteError):
            approve_recipe(recipe, actor="human")

    def test_approval_transitions(self):
        approved = approve_recipe(recipe_payload(), actor="human")
        self.assertEqual(approved["state"], "approved")
        self.assertEqual(approved["review"]["status"], "approved")

    def test_transition_cannot_skip_validation(self):
        recipe = recipe_payload()
        recipe["state"] = "generated"
        with self.assertRaises(Exception):
            transition_recipe(recipe, "approved", actor="human")

    def test_migration_requires_review_and_keeps_source(self):
        recipe = recipe_payload()
        migrated = migrate_recipe(recipe, target_game="fo3",
                                  target_platform="n3ds-fo3",
                                  reason="port to FO3", author="human")
        self.assertEqual(migrated["state"], "needs_review")
        self.assertEqual(migrated["source_sha256"], recipe["source_sha256"])
        self.assertEqual(len(migrated["migrations"]), 1)


if __name__ == "__main__":
    unittest.main()
