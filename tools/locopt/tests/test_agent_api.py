"""Agent request/response contract tests."""

from __future__ import annotations

import unittest

from helpers import fixture_graph, fixture_report

from author.schemas import validate_request, validate_response
from locopt import candidates as candidates_mod
from locopt.gui import profiling as profiling_gui
from locopt.agent_api import (build_agent_request, decision_record,
                              fallback_decision, validate_agent_response)


class AgentApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = fixture_graph()
        cls.report = fixture_report(cls.graph)
        cls.candidates = candidates_mod.generate_candidates(
            cls.graph, budget=cls.report["budget"])
        cls.view = build_agent_request(
            location_report=cls.report, candidates=cls.candidates,
            profiling=profiling_gui.synthetic_snapshot())
        cls.request = cls.view["request"]

    def test_request_is_author_valid(self):
        result = validate_request(self.request)
        self.assertEqual(result["status"], "passed", result["errors"])
        self.assertIn("select_candidate",
                      self.request["allowed_decisions"])
        self.assertTrue(self.request["candidates"])

    def test_valid_response(self):
        response = {
            "response_version": 1,
            "asset_id": self.request["asset_id"],
            "decision": "select_candidate",
            "classification": "building",
            "confidence": 0.78,
            "reasoning_summary": "c002 meets the budget",
            "requires_human_review": True,
            "provider": "test",
            "model": "mock",
            "candidate_id": "c002",
        }
        result = validate_agent_response(response, self.request)
        self.assertEqual(result["status"], "passed", result["errors"])
        author = validate_response(result["normalized"], self.request,
                                   strict=True)
        self.assertEqual(author["status"], "passed", author["errors"])

    def test_unknown_candidate_rejected(self):
        response = {
            "response_version": 1,
            "asset_id": self.request["asset_id"],
            "decision": "select_candidate",
            "classification": "building",
            "confidence": 0.5,
            "reasoning_summary": "x",
            "requires_human_review": False,
            "provider": "test",
            "model": "mock",
            "candidate_id": "c999",
        }
        result = validate_agent_response(response, self.request)
        self.assertEqual(result["status"], "failed")

    def test_invalid_decision_rejected(self):
        response = {
            "response_version": 1,
            "asset_id": self.request["asset_id"],
            "decision": "delete_everything",
            "classification": "building",
            "confidence": 0.5,
            "reasoning_summary": "x",
            "requires_human_review": False,
            "provider": "test",
            "model": "mock",
        }
        result = validate_agent_response(response, self.request)
        self.assertEqual(result["status"], "failed")

    def test_absolute_path_rejected(self):
        response = {
            "response_version": 1,
            "asset_id": self.request["asset_id"],
            "decision": "preserve",
            "classification": "building",
            "confidence": 0.5,
            "reasoning_summary": "C:\\secret\\asset.nif",
            "requires_human_review": True,
            "provider": "test",
            "model": "mock",
        }
        result = validate_agent_response(response, self.request)
        self.assertEqual(result["status"], "failed")

    def test_decision_record_has_hashes(self):
        response = {
            "response_version": 1,
            "asset_id": self.request["asset_id"],
            "decision": "preserve",
            "classification": "building",
            "confidence": 0.5,
            "reasoning_summary": "keep",
            "requires_human_review": True,
            "provider": "test",
            "model": "mock",
        }
        record = decision_record(response, self.request)
        self.assertEqual(record["validation"]["status"], "passed")
        self.assertEqual(len(record["prompt_hash"]), 64)
        self.assertEqual(len(record["response_hash"]), 64)
        self.assertIn("record_sha256", record)

    def test_fallback_selects_eligible_candidate(self):
        fallback = fallback_decision(self.candidates, reason="provider down")
        self.assertEqual(fallback["decision"], "select_candidate")
        self.assertTrue(fallback["requires_human_review"])

    def test_no_eligible_candidates_requests_review(self):
        empty = {"candidates": []}
        fallback = fallback_decision(empty, reason="nothing passed")
        self.assertEqual(fallback["decision"], "request_review")

    def test_request_has_no_absolute_paths(self):
        from author.schemas import has_absolute_path
        self.assertFalse(has_absolute_path(self.request))
        self.assertFalse(has_absolute_path(self.view))


if __name__ == "__main__":
    unittest.main()
