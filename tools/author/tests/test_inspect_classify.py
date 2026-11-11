"""Inspection, evidence reproducibility and classification tests."""

from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from author.classify import (classify_evidence, merge_ai_classification,
                             plan_policy)  # noqa: E402
from author.fixtures import generate_fixtures  # noqa: E402
from author.evidence import evidence_hash, inspect_asset  # noqa: E402


class InspectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = os.path.join(cls.temp.name, "fixtures")
        generate_fixtures(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_model_evidence_has_views_and_hash(self):
        out = os.path.join(self.temp.name, "evidence", "crate")
        evidence = inspect_asset(
            os.path.join(self.root, "static_prop", "crate.nif"), out)
        self.assertEqual(evidence["kind"], "model")
        self.assertEqual(len(evidence["source"]["sha256"]), 64)
        names = {view["name"] for view in evidence["views"]}
        self.assertIn("front", names)
        self.assertIn("wireframe", names)
        self.assertIn("silhouette", names)
        for view in evidence["views"]:
            self.assertTrue(os.path.isfile(os.path.join(out, view["path"])),
                            view)
        self.assertTrue(os.path.isfile(os.path.join(out, "source.json")))
        self.assertTrue(os.path.isfile(os.path.join(out, "metrics.json")))

    def test_evidence_is_reproducible(self):
        path = os.path.join(self.root, "static_prop", "crate.nif")
        first = inspect_asset(
            path, os.path.join(self.temp.name, "a", "asset_x"), render=False)
        second = inspect_asset(
            path, os.path.join(self.temp.name, "b", "asset_x"), render=False)
        self.assertEqual(evidence_hash(first), evidence_hash(second))
        self.assertEqual(first["source"]["sha256"], second["source"]["sha256"])

    def test_source_file_is_not_modified(self):
        path = os.path.join(self.root, "static_prop", "crate.nif")
        with open(path, "rb") as handle:
            before = hashlib.sha256(handle.read()).hexdigest()
        inspect_asset(path, os.path.join(self.temp.name, "unchanged"))
        with open(path, "rb") as handle:
            after = hashlib.sha256(handle.read()).hexdigest()
        self.assertEqual(before, after)

    def test_classification_categories(self):
        crate = inspect_asset(
            os.path.join(self.root, "static_prop", "crate.nif"),
            os.path.join(self.temp.name, "crate2"), render=False)
        self.assertEqual(classify_evidence(crate)["category"], "clutter")

        skinned = inspect_asset(
            os.path.join(self.root, "skinned", "character.nif"),
            os.path.join(self.temp.name, "character"), render=False)
        result = classify_evidence(skinned)
        self.assertEqual(result["category"], "character")
        self.assertTrue(result["requires_review"])
        self.assertNotIn("simplify",
                         plan_policy("character")["allowed_operations"])

        sign = inspect_asset(
            os.path.join(self.root, "signs", "store_sign.png"),
            os.path.join(self.temp.name, "sign"))
        sign_class = classify_evidence(sign)
        self.assertEqual(sign_class["category"], "sign_text")
        policy = plan_policy("sign_text", "texture", sign_class)
        self.assertNotIn("resize", policy["allowed_operations"])
        self.assertTrue(policy["requires_review"])

    def test_normal_texture_semantic(self):
        evidence = inspect_asset(
            os.path.join(self.root, "normals", "rock_n.png"),
            os.path.join(self.temp.name, "normal"))
        self.assertEqual(evidence["metrics"]["semantic"], "normal")
        self.assertTrue(evidence["metrics"]["normal_map"])

    def test_ai_classification_cannot_approve_risky_category(self):
        local = {"category": "clutter", "confidence": 0.7,
                 "requires_review": False, "evidence": []}
        merged = merge_ai_classification(
            local, {"classification": "character", "confidence": 0.99,
                    "requires_human_review": False})
        self.assertEqual(merged["category"], "clutter")
        self.assertTrue(merged["requires_review"])
        self.assertIn("AI suggested character", " ".join(merged["evidence"]))


if __name__ == "__main__":
    unittest.main()
