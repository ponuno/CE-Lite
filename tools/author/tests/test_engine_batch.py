"""End-to-end engine, batch resume and review UI tests."""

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

from author.batch import run_batch  # noqa: E402
from author.engine import approve_asset, run_asset  # noqa: E402
from author.fixtures import generate_fixtures  # noqa: E402
from author.providers import (AgentClient, ProviderConfig,  # noqa: E402
                              StaticProvider)
from author.recipes import verify_session_recipes  # noqa: E402
from author.review import build_review  # noqa: E402
from author.sessions import Session  # noqa: E402


class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = os.path.join(cls.temp.name, "fixtures")
        generate_fixtures(cls.root)
        cls.crate = os.path.join(cls.root, "static_prop", "crate.nif")

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def _session(self, name: str) -> Session:
        return Session.create(os.path.join(self.temp.name, name), self.root,
                              config={"max_candidates": 2,
                                      "max_runtime_s": 90})

    def test_dry_run_does_not_write_recipes(self):
        session = self._session("dry")
        job = session.add_asset(self.crate)
        report = run_batch(session, dry_run=True)
        self.assertTrue(report["dry_run"])
        self.assertEqual(report["would_process"], 1)
        self.assertFalse(os.path.isfile(session.recipe_path(job["asset_id"])))

    def test_no_ai_produces_validated_recipe_for_review(self):
        session = self._session("no-ai")
        job = session.add_asset(self.crate)
        result = run_asset(session, job["asset_id"], no_ai=True)
        self.assertIn(result["status"], ("validated", "needs_review"))
        self.assertEqual(result["reapply"]["status"], "passed")
        self.assertTrue(os.path.isfile(session.recipe_path(job["asset_id"])))
        with open(session.recipe_path(job["asset_id"]), "r",
                  encoding="utf-8") as handle:
            recipe = json.load(handle)
        self.assertNotEqual(recipe["state"], "approved")
        self.assertNotEqual(recipe["review"]["status"], "approved")
        self.assertEqual(recipe["result"]["output_sha256"],
                         result["reapply"]["output_sha256"])

    def test_texture_recipe_validation_can_be_approved(self):
        # Texture candidates store the acceptance verdict under
        # "acceptance"; the recipe's validation_result must carry it so the
        # recipe can reach "passed" and be approved/exported.
        texture = os.path.join(self.root, "normals", "rock_n.png")
        session = self._session("texture")
        job = session.add_asset(texture)
        asset_id = job["asset_id"]
        result = run_asset(session, asset_id, no_ai=True)
        self.assertEqual(result["reapply"]["status"], "passed")
        with open(session.recipe_path(asset_id), "r", encoding="utf-8") as handle:
            recipe = json.load(handle)
        self.assertEqual((recipe.get("validation_result") or {}).get("status"),
                         "passed", recipe.get("validation_result"))
        approved = approve_asset(session, asset_id, actor="tester",
                                 notes="test approval")
        self.assertEqual(approved["status"], "approved")
        self.assertEqual(approved["recipe"]["state"], "approved")
        self.assertEqual(approved["recipe"]["review"]["status"], "approved")
        self.assertEqual(approved["recipe"]["review"]["author"], "tester")
        self.assertEqual(session.job(asset_id)["status"], "approved")

    def test_batch_resume_skips_terminal_assets(self):
        session = self._session("resume")
        job = session.add_asset(self.crate)
        first = run_batch(session, no_ai=True)
        self.assertEqual(first["processed"], 1)
        second = run_batch(session, no_ai=True)
        self.assertEqual(second["processed"], 0)
        self.assertEqual(session.job(job["asset_id"])["status"],
                         "needs_review")

    def test_ai_selection_and_approval(self):
        session = self._session("ai")
        job = session.add_asset(self.crate)
        asset_id = job["asset_id"]
        run_asset(session, asset_id, no_ai=True)
        with open(os.path.join(session.asset_dir(asset_id),
                               "request.json"), "r", encoding="utf-8") as fh:
            request = json.load(fh)
        candidate_id = request["candidates"][0]["candidate_id"]
        response = {
            "response_version": 1,
            "asset_id": asset_id,
            "decision": "select_candidate",
            "candidate_id": candidate_id,
            "classification": "clutter",
            "protected_regions": [
                "outer_silhouette", "thin_parts",
                {"type": "bbox", "name": "hard_edges", "space": "model",
                 "bbox": [1.0, 2.0, 3.0, 4.0], "confidence": 0.9,
                 "source": "ai", "requires_review": True},
            ],
            "parameters": {"target_ratio": 0.6},
            "confidence": 0.9,
            "reasoning_summary": "silhouette preserved",
            "requires_human_review": False,
            "provider": "static",
            "model": "fixture",
        }
        config = ProviderConfig(name="static", kind="static",
                                model="fixture", prompt_version="v-test")
        client = AgentClient(StaticProvider({"rank_candidates": response},
                                            config))
        result = run_asset(session, asset_id, client=client, force=True)
        self.assertEqual(result["status"], "validated")
        self.assertEqual(result["decision"]["provider"], "static")
        self.assertIn("outer_silhouette",
                      {region["name"] for region in result["regions"]})
        self.assertIn("thin_parts",
                      set(result["candidate"]["settings"]["protect_regions"]))
        self.assertIn([1.0, 2.0, 3.0, 4.0],
                      result["candidate"]["settings"]["protect_boxes"])
        self.assertTrue(result["recipe"])
        with open(session.recipe_path(asset_id), "r", encoding="utf-8") as fh:
            written = json.load(fh)
        self.assertTrue(written["authoring"]
                        ["regions_changed_after_decision"])

        approval = approve_asset(session, asset_id, actor="human")
        self.assertEqual(approval["status"], "approved")
        self.assertEqual(session.job(asset_id)["status"], "approved")
        verification = verify_session_recipes(session)
        self.assertEqual(verification["status"], "passed")
        self.assertEqual(verification["verified"], 1)

    def test_concurrent_batch_respects_category_gates(self):
        session = Session.create(
            os.path.join(self.temp.name, "concurrent"), self.root,
            config={"max_candidates": 1, "max_runtime_s": 90})
        building = os.path.join(self.root, "building",
                                "high_poly_building.nif")
        for index in range(3):
            target = os.path.join(self.root, "building",
                                  f"high_poly_building_{index}.nif")
            if not os.path.isfile(target):
                import shutil
                shutil.copyfile(building, target)
            session.add_asset(target)
        report = run_batch(session, no_ai=True, jobs=2)
        self.assertEqual(report["processed"], 3)
        self.assertTrue(all(result is not None
                            for result in report["results"]))

    def test_provider_failure_keeps_candidates_and_session(self):
        session = self._session("provider-failure")
        job = session.add_asset(self.crate)
        client = AgentClient(StaticProvider({}))
        result = run_asset(session, job["asset_id"], client=client, force=True)
        self.assertEqual(result["status"], "needs_review")
        self.assertTrue(result.get("ai_error"))
        self.assertTrue(os.path.isfile(os.path.join(
            session.asset_dir(job["asset_id"]), "candidates.json")))
        self.assertIsNotNone(Session(session.root))

    def test_review_page_distinguishes_validation_and_approval(self):
        session = self._session("review")
        job = session.add_asset(self.crate)
        run_asset(session, job["asset_id"], no_ai=True)
        report = build_review(session)
        with open(report["index"], "r", encoding="utf-8") as handle:
            page = handle.read()
        self.assertIn("validation passed", page)
        self.assertIn("human review pending", page)
        self.assertIn("Validation passed is not approval", page)
        self.assertIn("skinned inspection: supported", page)
        self.assertIn("deformation-preserving simplification: not verified",
                      page)

    def test_review_page_shows_preserved_unsupported_asset(self):
        session = self._session("review-skinned")
        source = os.path.join(self.root, "skinned", "character.nif")
        job = session.add_asset(source)
        result = run_asset(session, job["asset_id"], no_ai=True)
        self.assertEqual(result["status"], "preserved")
        report = build_review(session)
        with open(report["index"], "r", encoding="utf-8") as handle:
            page = handle.read()
        self.assertIn("Asset preserved without optimization", page)
        self.assertIn("No recipe approval is needed", page)
        self.assertIn("deformation-preserving simplification: not verified",
                      page)
        self.assertFalse(report["capabilities"]
                         ["deformation_preserving_simplification"]["supported"])


if __name__ == "__main__":
    unittest.main()
