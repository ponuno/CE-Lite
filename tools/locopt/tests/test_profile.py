"""Budget profiling tests."""

from __future__ import annotations

import unittest

from helpers import fixture_graph, fixture_report, selected_candidate

from locopt import cost as cost_mod
from locopt.profile import budget_for, profile_graph
from locopt.util import sha256_json


class BudgetTests(unittest.TestCase):
    def test_default_budgets(self):
        twenty = budget_for(20)
        thirty = budget_for(30)
        self.assertEqual(twenty["target_fps"], 20)
        self.assertEqual(twenty["draw_calls"], 250)
        self.assertEqual(twenty["triangles"], 150000)
        self.assertEqual(twenty["lights"], 0)
        self.assertEqual(thirty["target_fps"], 30)
        self.assertEqual(thirty["draw_calls"], 200)
        self.assertLess(thirty["triangles"], twenty["triangles"])

    def test_profile_scales(self):
        conservative = budget_for(20, "conservative")
        aggressive = budget_for(20, "aggressive")
        self.assertLess(conservative["triangles"], aggressive["triangles"])

    def test_fixture_report_fails_before(self):
        report = fixture_report()
        self.assertEqual(report["status"], "failed")
        self.assertIn("draw_calls", report["hotspots"])
        self.assertIn("texture_vram", report["hotspots"])
        failed = {item["metric"] for item in report["failures"]}
        self.assertIn("draw_calls", failed)
        self.assertIn("texture_vram", failed)
        self.assertIn("stream_bytes", failed)

    def test_fixture_report_after_passes(self):
        graph = fixture_graph()
        report = fixture_report(graph)
        candidate = selected_candidate(graph, report["budget"])
        self.assertEqual(candidate["budget_compliance"]["status"], "passed")
        self.assertEqual(candidate["status"], "validated")

    def test_deterministic_report(self):
        graph = fixture_graph()
        first = profile_graph(graph, target_fps=20,
                              budget_override={"lights": 2, "actors": 20})
        second = profile_graph(fixture_graph(), target_fps=20,
                               budget_override={"lights": 2, "actors": 20})
        self.assertEqual(sha256_json(first), sha256_json(second))
        self.assertEqual(first["cells"], sorted(
            first["cells"], key=lambda item: (
                str(item.get("world") or ""), item.get("gx") or 0,
                item.get("gy") or 0, str(item.get("edid")).lower())))

    def test_recommendations(self):
        report = fixture_report()
        operations = {item["operation"]
                      for item in report["recommendations"]}
        self.assertIn("merge_batches", operations)
        self.assertIn("texture_lod", operations)
        self.assertIn("cap_refs", operations)

    def test_cost_estimate_attached(self):
        report = fixture_report()
        self.assertIn("estimated", report)
        self.assertGreater(report["estimated"]["estimated_fps"], 0)
        self.assertLessEqual(
            report["estimated"]["estimated_fps_1pct"],
            report["estimated"]["estimated_fps"] + 0.01)


if __name__ == "__main__":
    unittest.main()
