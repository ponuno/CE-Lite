"""Cost model tests."""

from __future__ import annotations

import unittest

from helpers import fixture_budget, fixture_graph, selected_candidate

from locopt import cost as cost_mod


class CostTests(unittest.TestCase):
    def test_calibration_within_twenty_percent(self):
        sample = cost_mod.CALIBRATION_REFERENCES["goodsprings_hardware_offline"]
        estimate = cost_mod.estimate(sample, source="hardware-offline")
        error = abs(estimate["estimated_frame_ms"]
                    - sample["measured_frame_ms"]) / sample["measured_frame_ms"]
        self.assertLess(error, 0.20, estimate)
        self.assertGreater(estimate["confidence"], 0.5)

    def test_more_triangles_cost_more(self):
        low = cost_mod.estimate({"triangles": 10000, "draw_calls": 20,
                                 "actors": 4})
        high = cost_mod.estimate({"triangles": 100000, "draw_calls": 20,
                                  "actors": 4})
        self.assertLess(low["estimated_frame_ms"], high["estimated_frame_ms"])
        self.assertGreater(low["estimated_fps"], high["estimated_fps"])

    def test_more_draws_cost_more(self):
        low = cost_mod.estimate({"triangles": 10000, "draw_calls": 20})
        high = cost_mod.estimate({"triangles": 10000, "draw_calls": 200})
        self.assertLess(low["estimated_frame_ms"], high["estimated_frame_ms"])

    def test_memory_estimates(self):
        estimate = cost_mod.estimate({"triangles": 10000, "vertices": 6000,
                                      "texture_vram": 1000000,
                                      "collision_triangles": 100})
        self.assertGreater(estimate["estimated_geometry_bytes"], 0)
        self.assertGreater(estimate["estimated_vram_bytes"], 1000000)
        self.assertGreater(estimate["estimated_linear_bytes"], 0)

    def test_budget_compliance(self):
        budget = fixture_budget()
        estimate = cost_mod.estimate({"triangles": 100000, "draw_calls": 200,
                                      "actors": 10, "texture_vram": 1000000,
                                      "stream_bytes": 1000000})
        compliance = cost_mod.budget_compliance(estimate, budget,
                                                {"triangles": 100000,
                                                 "draw_calls": 200,
                                                 "actors": 10,
                                                 "texture_vram": 1000000,
                                                 "stream_bytes": 1000000})
        self.assertEqual(compliance["status"], "passed")
        bad = cost_mod.budget_compliance(
            estimate, budget,
            {"triangles": 999999, "draw_calls": 200, "actors": 10,
             "texture_vram": 1000000, "stream_bytes": 1000000})
        self.assertEqual(bad["status"], "failed")

    def test_fixture_candidate_passes(self):
        graph = fixture_graph()
        budget = fixture_budget()
        candidate = selected_candidate(graph, budget)
        self.assertEqual(candidate["budget_compliance"]["status"], "passed")
        self.assertGreater(candidate["estimated_fps"], 20)

    def test_calibration_returns_explicit_overrides(self):
        sample = cost_mod.CALIBRATION_REFERENCES["goodsprings_hardware_offline"]
        calibration = cost_mod.calibrate(sample)
        self.assertIn("triangle_us", calibration["overrides"])
        self.assertGreater(calibration["predicted_frame_ms"], 0)


if __name__ == "__main__":
    unittest.main()
