"""Provider bridge tests: static provider, failure, redaction, comments."""

from __future__ import annotations

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from locopt import candidates as candidates_mod  # noqa: E402
from locopt import fixture as fixture_mod  # noqa: E402
from locopt import metrics as metrics_mod  # noqa: E402
from locopt import profile as profile_mod  # noqa: E402
from locopt.fixture import _mock_comments  # noqa: E402
from locopt.gui.agent_bridge import (AgentBridge, BridgeConfig,  # noqa: E402
                                     redact_request)


def _fixture():
    graph = fixture_mod.fixture_graph()
    report = profile_mod.profile_graph(
        graph, target_fps=20, budget_override={"lights": 2, "actors": 20})
    candidates = candidates_mod.generate_candidates(
        graph, budget=report["budget"])
    return graph, report, candidates


class BridgeTests(unittest.TestCase):
    def test_static_provider_selects_candidate(self):
        graph, report, candidates = _fixture()

        def responder(request):
            return {
                "response_version": 1,
                "asset_id": request["asset_id"],
                "decision": "select_candidate",
                "classification": "building",
                "confidence": 0.81,
                "reasoning_summary": "c002 meets the budget",
                "requires_human_review": True,
                "provider": "static",
                "model": "mock",
                "candidate_id": "c002",
            }
        bridge = AgentBridge(
            BridgeConfig(kind="static", name="static", model="mock"),
            responses={"plan_location": responder})
        result = bridge.plan(location_report=report, candidates=candidates)
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["decision"]["candidate_id"], "c002")
        self.assertFalse(result["applied"])

    def test_accepts_without_human_review(self):
        graph, report, candidates = _fixture()

        def responder(request):
            return {
                "response_version": 1,
                "asset_id": request["asset_id"],
                "decision": "select_candidate",
                "classification": "building",
                "confidence": 0.81,
                "reasoning_summary": "c002 meets the budget",
                "requires_human_review": False,
                "provider": "static",
                "model": "mock",
                "candidate_id": "c002",
            }
        bridge = AgentBridge(
            BridgeConfig(kind="static", name="static", model="mock"),
            responses={"plan_location": responder})
        result = bridge.plan(location_report=report, candidates=candidates)
        self.assertEqual(result["status"], "accepted")

    def test_null_provider_falls_back(self):
        graph, report, candidates = _fixture()
        bridge = AgentBridge(BridgeConfig(kind="null", name="null",
                                         model="deterministic"))
        result = bridge.plan(location_report=report, candidates=candidates)
        self.assertEqual(result["status"], "needs_review")
        self.assertFalse(result["applied"])
        self.assertIn(result["response"]["decision"],
                      ("select_candidate", "request_review"))

    def test_invalid_candidate_rejected(self):
        graph, report, candidates = _fixture()

        def responder(request):
            return {
                "response_version": 1,
                "asset_id": request["asset_id"],
                "decision": "select_candidate",
                "classification": "building",
                "confidence": 0.5,
                "reasoning_summary": "unknown",
                "requires_human_review": False,
                "provider": "static",
                "model": "mock",
                "candidate_id": "c999",
            }
        bridge = AgentBridge(
            BridgeConfig(kind="static", name="static", model="mock"),
            responses={"plan_location": responder})
        result = bridge.plan(location_report=report, candidates=candidates)
        self.assertFalse(result["applied"])
        self.assertEqual(result["validation"]["status"], "failed")

    def test_absolute_path_response_rejected(self):
        graph, report, candidates = _fixture()

        def responder(request):
            return {
                "response_version": 1,
                "asset_id": request["asset_id"],
                "decision": "preserve",
                "classification": "building",
                "confidence": 0.5,
                "reasoning_summary": "C:\\secret\\asset.nif",
                "requires_human_review": True,
                "provider": "static",
                "model": "mock",
            }
        bridge = AgentBridge(
            BridgeConfig(kind="static", name="static", model="mock"),
            responses={"plan_location": responder})
        result = bridge.plan(location_report=report, candidates=candidates)
        self.assertEqual(result["status"], "rejected")
        self.assertFalse(result["applied"])

    def test_redaction_strips_remote_renders(self):
        request = {
            "views": [{"name": "front", "path": "renders/front.png"}],
            "candidates": [{"candidate_id": "c1",
                            "views": [{"name": "front",
                                       "path": "renders/front.png"}]}],
            "constraints": {"profiling": {"history": [1, 2],
                                          "artifacts": {"views": ["a"]}}},
            "other": "C:\\secret\\file.nif",
        }
        redacted = redact_request(request, remote=True, allow_renders=False)
        self.assertEqual(redacted["views"], [])
        self.assertEqual(redacted["candidates"][0]["views"], [])
        self.assertNotIn("history", redacted["constraints"]["profiling"])
        self.assertEqual(redacted["other"], "file.nif")

    def test_comment_cuts_accepted(self):
        graph, report, candidates = _fixture()
        candidate = candidates_mod.apply_plan(
            graph, next(item for item in fixture_mod.fixture_grid()
                        if item["id"] == "c002"),
            budget=report["budget"])
        summary = metrics_mod.build_simplification_summary(
            graph=graph, candidate=candidate, report=report)
        comments = _mock_comments(summary["cuts"])

        def responder(request):
            return {"comments": comments, "summary": "narrative"}
        bridge = AgentBridge(
            BridgeConfig(kind="static", name="static", model="mock"),
            responses={"comment_cuts": responder})
        result = bridge.comment(summary)
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(len(result["comments"]), 37)

    def test_comment_unknown_cut_rejected(self):
        graph, report, candidates = _fixture()
        candidate = candidates_mod.apply_plan(
            graph, next(item for item in fixture_mod.fixture_grid()
                        if item["id"] == "c002"),
            budget=report["budget"])
        summary = metrics_mod.build_simplification_summary(
            graph=graph, candidate=candidate, report=report)

        def responder(request):
            return {"comments": [{"cut_id": "cut-9999", "text": "x",
                                  "confidence": 0.5}],
                    "summary": "narrative"}
        bridge = AgentBridge(
            BridgeConfig(kind="static", name="static", model="mock"),
            responses={"comment_cuts": responder})
        result = bridge.comment(summary)
        self.assertEqual(result["status"], "rejected")
        self.assertEqual(result["comments"], [])

    def test_provenance(self):
        graph, report, candidates = _fixture()
        bridge = AgentBridge(BridgeConfig(kind="null", name="null",
                                          model="deterministic"))
        bridge.plan(location_report=report, candidates=candidates)
        provenance = bridge.provenance()
        self.assertGreaterEqual(provenance["calls"], 1)
        self.assertEqual(provenance["config"]["kind"], "null")


if __name__ == "__main__":
    unittest.main()
