"""Validation report correctness: failures must carry errors, not silence."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

import helpers  # noqa: E402
from niflod.exporter import export_model  # noqa: E402
from niflod.importer import import_nif  # noqa: E402
from niflod.metrics import metrics_report  # noqa: E402
from niflod.optimizer import SimplifySettings, simplify_model  # noqa: E402
from niflod.texture import metrics as tex_metrics  # noqa: E402
from niflod.validator import (ValidationLimits, nif_health, validate,  # noqa: E402
                              validate_exported)
from niflod.viewer import _html  # noqa: E402


class ModelValidationReportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = os.path.join(self.temp.name, "grid.nif")
        helpers.write_nif(self.source)
        self.model = import_nif(self.source)
        self.optimized, _ = simplify_model(
            self.model, SimplifySettings(target_ratio=0.5))
        self.metrics = metrics_report(self.model, self.optimized)

    def test_failed_validation_has_errors(self):
        report = validate(
            self.model, self.optimized, self.metrics,
            limits=ValidationLimits(max_uv_error=-1.0),
            source_path=self.source)
        self.assertEqual(report["status"], "failed")
        self.assertIn("uv_distortion", report["failed"])
        self.assertTrue(report["errors"], report)
        self.assertTrue(any("uv_distortion" in error for error in report["errors"]))

    def test_missing_metrics_are_not_checked_not_passed(self):
        report = validate(self.model, self.optimized, {})
        self.assertEqual(report["status"], "not_checked")
        self.assertNotEqual(report["status"], "passed")
        self.assertIn("uv_error", report["not_checked"])
        self.assertIn("meshes.after", report["not_checked"])
        self.assertEqual(report["acceptance_level"], "none")

    def test_scaled_uvs_are_a_uv_error(self):
        broken = self.optimized.clone()
        broken.meshes[0].uvs = broken.meshes[0].uvs * 100.0
        metrics = metrics_report(self.model, broken)
        self.assertGreater(metrics["uv_error"], 1.0)
        report = validate(self.model, broken, metrics)
        self.assertEqual(report["status"], "failed")
        self.assertIn("uv_distortion", report["failed"])

    def test_render_metrics_create_a_full_acceptance_level(self):
        metrics = dict(self.metrics)
        metrics["silhouette_error"] = 0.0
        metrics["normal_error"] = 0.0
        report = validate(self.model, self.optimized, metrics)
        self.assertEqual(report["acceptance_level"], "full")
        self.assertNotIn("silhouette_error", report["not_checked"])

    def test_passed_validation_has_no_errors(self):
        report = validate(
            self.model, self.optimized, self.metrics,
            limits=ValidationLimits(max_uv_error=1.0),
            source_path=self.source)
        self.assertEqual(report["status"], "passed", report)
        self.assertEqual(report["errors"], [])

    def test_failed_export_has_errors(self):
        out = os.path.join(self.temp.name, "exported.nif")
        export_model(self.optimized, self.source, out)
        broken = self.optimized.clone()
        broken.meshes = []
        report = validate_exported(out, broken)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(report["errors"], report)
        self.assertTrue(report["failed"])
        self.assertEqual(report["warnings"], [])

    def test_broken_nif_health_has_error(self):
        path = os.path.join(self.temp.name, "broken.nif")
        with open(path, "wb") as f:
            f.write(b"not a nif")
        health = nif_health(path)
        self.assertFalse(health["ok"])
        self.assertTrue(health["errors"])


class ViewerValidationReportTests(unittest.TestCase):
    @staticmethod
    def _html_for(validation: dict) -> str:
        return _html({}, {}, {"triangles_before": 10, "triangles_after": 5},
                     validation, "a.nif", "b.nif")

    def test_failed_validation_never_prints_only_no_warnings(self):
        html = self._html_for({
            "status": "failed", "failed": ["uv_seams"],
            "errors": ["uv_seams: value=0.5, limit=0.001"],
            "warnings": [], "checks": [],
        })
        self.assertIn("Errors", html)
        self.assertIn("uv_seams", html)
        self.assertIn("No warnings; validation failed", html)
        self.assertNotIn(
            "<h2 style=\"margin-top:16px\">Warnings</h2>\n      "
            "<p class=\"muted\">No warnings.</p>", html)

    def test_failed_validation_derives_errors_from_failed_checks(self):
        html = self._html_for({
            "status": "failed", "failed": ["no_holes"],
            "warnings": [], "checks": [
                {"name": "no_holes", "ok": False, "value": 3, "limit": 0},
            ],
        })
        self.assertIn("no_holes", html)
        self.assertIn("Errors", html)

    def test_passed_validation_can_say_no_warnings(self):
        html = self._html_for({
            "status": "passed", "failed": [], "errors": [],
            "warnings": [], "checks": [],
        })
        self.assertIn("No warnings.", html)
        self.assertIn("No errors.", html)


class TextureValidationReportTests(unittest.TestCase):
    def test_failed_acceptance_has_errors(self):
        metrics = {
            "pixel_error": 0.9,
            "alpha_error": 0.0,
            "normal_angular_error": None,
            "ssim": 0.1,
            "estimated_vram_saving": 0.0,
            "text": {},
        }
        report = tex_metrics.acceptance(metrics)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(report["errors"])
        self.assertIn("pixel_error", report["failed"])

    def test_passed_acceptance_has_no_errors(self):
        metrics = {
            "pixel_error": 0.0,
            "alpha_error": 0.0,
            "normal_angular_error": None,
            "ssim": 1.0,
            "estimated_vram_saving": 0.5,
            "text": {},
        }
        report = tex_metrics.acceptance(metrics)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["errors"], [])


if __name__ == "__main__":
    unittest.main()
