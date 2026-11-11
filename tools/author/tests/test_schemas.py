"""Contract tests: request, response, regions and recipe states."""

from __future__ import annotations

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from author.schemas import (AuthorSchemaError, can_transition,  # noqa: E402
                            has_absolute_path, transition_recipe_state,
                            validate_region, validate_request,
                            validate_response, validate_session_meta)
from support import request_payload, response_payload  # noqa: E402


class RequestTests(unittest.TestCase):
    def test_valid_request(self):
        report = validate_request(request_payload())
        self.assertEqual(report["status"], "passed", report["errors"])

    def test_missing_keys_are_errors(self):
        request = request_payload()
        request.pop("normalized_asset_hash")
        request.pop("allowed_decisions")
        report = validate_request(request)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("normalized_asset_hash" in error
                            for error in report["errors"]))
        self.assertTrue(any("allowed_decisions" in error
                            for error in report["errors"]))

    def test_absolute_view_path_rejected(self):
        request = request_payload()
        request["views"][0]["path"] = "C:/secret/front.png"
        report = validate_request(request)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("relative" in error for error in report["errors"]))

    def test_select_requires_candidates(self):
        request = request_payload()
        request["candidates"] = []
        report = validate_request(request)
        self.assertEqual(report["status"], "failed")


class ResponseTests(unittest.TestCase):
    def setUp(self):
        self.request = request_payload()

    def test_valid_response(self):
        report = validate_response(response_payload(request=self.request),
                                   self.request)
        self.assertEqual(report["status"], "passed", report["errors"])

    def test_unknown_key_is_rejected_in_strict_mode(self):
        response = response_payload(request=self.request)
        response["apply_directly"] = True
        report = validate_response(response, self.request, strict=True)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("unknown keys" in error
                            for error in report["errors"]))

    def test_decision_must_be_allowed(self):
        request = request_payload()
        request["allowed_decisions"] = ["preserve", "request_review"]
        report = validate_response(response_payload(request=request), request)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("not allowed" in error
                            for error in report["errors"]))

    def test_preserve_cannot_carry_candidate(self):
        response = response_payload(request=self.request)
        response["decision"] = "preserve"
        report = validate_response(response, self.request)
        self.assertEqual(report["status"], "failed")

    def test_candidate_must_exist(self):
        response = response_payload(request=self.request)
        response["candidate_id"] = "c99_missing"
        report = validate_response(response, self.request)
        self.assertEqual(report["status"], "failed")

    def test_unknown_region_rejected(self):
        response = response_payload(request=self.request)
        response["protected_regions"] = ["outer_silhouette", "invented"]
        report = validate_response(response, self.request)
        self.assertEqual(report["status"], "failed")


class RegionTests(unittest.TestCase):
    def test_bbox_region(self):
        report = validate_region({
            "type": "bbox", "name": "sign_text", "space": "texture",
            "bbox": [120, 64, 380, 190], "confidence": 0.93, "source": "ai",
            "requires_review": True,
        })
        self.assertEqual(report["status"], "passed", report["errors"])

    def test_bad_bbox_order(self):
        report = validate_region({
            "type": "bbox", "name": "sign_text", "space": "texture",
            "bbox": [300, 190, 100, 64],
        })
        self.assertEqual(report["status"], "failed")

    def test_constraint_only_region_needs_no_bbox(self):
        report = validate_region({
            "type": "bbox", "name": "thin_parts", "space": "model",
            "constraint_only": True,
        })
        self.assertEqual(report["status"], "passed", report["errors"])


class StateTests(unittest.TestCase):
    def test_validated_is_not_approved(self):
        self.assertTrue(can_transition("generated", "validated"))
        self.assertTrue(can_transition("validated", "needs_review"))
        self.assertTrue(can_transition("needs_review", "approved"))
        self.assertFalse(can_transition("generated", "approved"))
        self.assertFalse(can_transition("approved", "validated"))
        with self.assertRaises(AuthorSchemaError):
            transition_recipe_state("generated", "approved")

    def test_failed_is_terminal(self):
        self.assertFalse(can_transition("failed", "validated"))


class PathTests(unittest.TestCase):
    def test_absolute_paths_detected_recursively(self):
        self.assertTrue(has_absolute_path(
            {"a": [{"b": "C:/Users/x.nif"}]}))
        self.assertTrue(has_absolute_path({"a": "\\\\server\\share"}))
        self.assertFalse(has_absolute_path({"a": ["textures/x.dds"]}))

    def test_session_meta(self):
        meta = {
            "session_version": 1,
            "session_id": "demo",
            "created": "2026-01-01T00:00:00Z",
            "target": {"game": "fnv", "platform": "n3ds-fnv"},
            "config": {},
            "assets": [],
        }
        report = validate_session_meta(meta)
        self.assertEqual(report["status"], "passed", report["errors"])


if __name__ == "__main__":
    unittest.main()
