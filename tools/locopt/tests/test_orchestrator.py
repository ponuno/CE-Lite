"""Deterministic orchestrator tests."""

from __future__ import annotations

import os
import unittest

from helpers import fixture_budget, fixture_graph, fixture_report, remove_dir, temp_dir

from locopt import candidates as candidates_mod
from locopt import orchestrator as orchestrator_mod


class OrchestratorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = fixture_graph()
        cls.report = fixture_report(cls.graph)
        cls.budget = cls.report["budget"]
        cls.result = candidates_mod.generate_candidates(
            cls.graph, budget=cls.budget)

    def test_ranking_is_deterministic(self):
        first = orchestrator_mod.rank_candidates(self.result)
        second = orchestrator_mod.rank_candidates(self.result)
        self.assertEqual(first, second)
        self.assertTrue(first)
        self.assertEqual(first[0]["rank"], 1)

    def test_pareto_front_not_empty(self):
        eligible = [candidate for candidate in self.result["candidates"]
                    if all((candidate.get("hard_gates") or {}).values())]
        front = orchestrator_mod.pareto_front(eligible)
        self.assertTrue(front)
        for candidate in front:
            others = [other for other in eligible if other is not candidate]
            self.assertFalse(any(orchestrator_mod.dominates(other, candidate)
                                 for other in others))

    def test_selection_is_stable(self):
        first = orchestrator_mod.orchestrate_location(
            self.graph, report=self.report)
        second = orchestrator_mod.orchestrate_location(
            fixture_graph(), report=fixture_report())
        self.assertEqual(first["candidate_id"], second["candidate_id"])
        self.assertEqual(first["status"], second["status"])
        self.assertTrue(first["deterministic"])
        self.assertIsNotNone(first["candidate_id"])

    def test_manual_review_queue(self):
        ranked = orchestrator_mod.rank_candidates(self.result)
        queue = orchestrator_mod.manual_review_queue(
            self.report, self.result, ranked)
        kinds = {item["kind"] for item in queue}
        self.assertIn("over_budget", kinds)
        self.assertTrue(all("reason" in item for item in queue))

    def test_orchestrate_writes_artifacts(self):
        out = temp_dir()
        try:
            result = orchestrator_mod.orchestrate_location(
                self.graph, report=self.report, out_dir=out)
            self.assertTrue(os.path.isfile(
                os.path.join(out, "orchestrator.json")))
            self.assertTrue(os.path.isfile(
                os.path.join(out, "selected", "simplification_summary.json")))
            self.assertTrue(os.path.isfile(
                os.path.join(out, "selected", "validation.json")))
            self.assertTrue(os.path.isfile(
                os.path.join(out, "selected", "location_recipe.json")))
            self.assertIsNotNone(result["summary_sha256"])
        finally:
            remove_dir(out)

    def test_no_candidate_needs_review(self):
        # A budget that nothing can meet forces the manual-review path.
        impossible = dict(self.budget)
        impossible["triangles"] = 1
        impossible["draw_calls"] = 1
        result = orchestrator_mod.orchestrate_location(
            self.graph, budget=impossible, report=self.report)
        self.assertEqual(result["status"], "needs_review")
        self.assertIsNotNone(result["candidate_id"])
        kinds = {item["kind"] for item in result["manual_review"]}
        self.assertIn("no_budget_candidate", kinds)


if __name__ == "__main__":
    unittest.main()
