"""Deterministic orchestrator tests: decision history, reuse, review queue."""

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

import helpers  # noqa: E402
from niflod.model import sha256_file  # noqa: E402
from niflod.orchestrator import classify_asset, run_orchestrator  # noqa: E402


class OrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = os.path.join(self.temp.name, "assets")
        os.makedirs(self.root)
        self.a = helpers.write_nif(os.path.join(self.root, "crate_a.nif"))
        self.b = helpers.write_nif(os.path.join(self.root, "crate_b.nif"))
        self.out = os.path.join(self.temp.name, "build")

    def test_classification(self):
        self.assertEqual(classify_asset("dead_tree.nif")["classification"],
                         "foliage")
        self.assertEqual(classify_asset("10mm_pistol.nif")["classification"],
                         "weapon")
        self.assertEqual(classify_asset("house_wall.nif")["classification"],
                         "building")
        self.assertEqual(classify_asset("npc_body.nif")["classification"],
                         "character")
        self.assertEqual(classify_asset("random_prop.nif")["classification"],
                         "static_prop")

    def test_optimize_saves_recipe_and_history(self):
        report = run_orchestrator([self.root], self.out, ratios=(0.5,),
                                  time_limit_s=120)
        self.assertEqual(report["summary"]["assets"], 2)
        self.assertEqual(report["summary"]["optimized"], 2)
        self.assertEqual(report["summary"]["ai_calls"], 0)
        self.assertEqual(report["manual_review"], [])
        for item in report["assets"]:
            self.assertEqual(item["status"], "optimized")
            self.assertTrue(os.path.isfile(item["output"]))
            self.assertTrue(os.path.isfile(item["recipe"]))
            with open(item["recipe"], encoding="utf-8") as f:
                recipe = json.load(f)
            self.assertEqual(recipe["source_sha256"],
                             sha256_file(item["path"]))
            self.assertEqual(recipe["result"]["output_sha256"],
                             sha256_file(item["output"]))
            decision = os.path.join(self.out, "decisions",
                                    f"{item['asset_id']}.json")
            with open(decision, encoding="utf-8") as f:
                history = json.load(f)
            self.assertEqual(history["chosen"], 0.5)
            self.assertTrue(history["candidates"])

    def test_second_run_reuses_recipe_without_candidates(self):
        first = run_orchestrator([self.root], self.out, ratios=(0.5,))
        second = run_orchestrator([self.root], self.out, ratios=(0.5,))
        self.assertEqual(first["summary"]["optimized"], 2)
        self.assertEqual(second["summary"]["reused"], 2)
        self.assertEqual(second["summary"]["candidate_evaluations"], 0)
        self.assertEqual(second["summary"]["ai_calls"], 0)

    def test_character_and_broken_asset_go_to_manual_review(self):
        helpers.write_nif(os.path.join(self.root, "npc_body.nif"))
        with open(os.path.join(self.root, "broken.nif"), "wb") as f:
            f.write(b"not a nif")
        report = run_orchestrator([self.root], self.out, ratios=(0.5,))
        statuses = {os.path.basename(r["path"]): r["status"]
                    for r in report["assets"]}
        self.assertEqual(statuses["npc_body.nif"], "manual_review")
        self.assertEqual(statuses["broken.nif"], "error")
        reasons = " ".join(item["reason"]
                           for item in report["manual_review"])
        self.assertIn("character", reasons)
        self.assertTrue(os.path.isfile(os.path.join(
            self.out, "manual_review.json")))

    def test_time_limit(self):
        report = run_orchestrator([self.root], self.out, ratios=(0.5,),
                                  time_limit_s=0)
        self.assertTrue(all(item["status"] == "timeout"
                            for item in report["assets"]))
        self.assertEqual(report["summary"]["optimized"], 0)


if __name__ == "__main__":
    unittest.main()
