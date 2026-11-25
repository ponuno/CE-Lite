"""Profiling snapshot schema, import and store tests."""

from __future__ import annotations

import os
import unittest

from helpers import fixture_report, remove_dir, temp_dir

from locopt.gui import profiling as profiling_mod


class SnapshotTests(unittest.TestCase):
    def test_synthetic_snapshot_valid(self):
        snapshot = profiling_mod.synthetic_snapshot()
        result = profiling_mod.validate_snapshot(snapshot)
        self.assertEqual(result["status"], "passed", result["errors"])
        self.assertEqual(snapshot["identity"]["source"], "fixture")
        self.assertTrue(snapshot["identity"]["synthetic"])
        self.assertFalse(profiling_mod.acceptance_eligible(snapshot)["eligible"])
        self.assertEqual(len(snapshot["snapshot_sha256"]), 64)

    def test_synthetic_marker_blocks_hardware_labelled_fixture(self):
        snapshot = profiling_mod.synthetic_snapshot(
            source="hardware-offline")
        result = profiling_mod.acceptance_eligible(snapshot)
        self.assertFalse(result["eligible"])
        self.assertTrue(any("synthetic" in reason for reason in result["reasons"]))

    def test_zero_free_memory_blocks_acceptance(self):
        snapshot = profiling_mod.synthetic_snapshot()
        snapshot["identity"].pop("synthetic", None)
        snapshot["measured"]["linear_free"] = 0
        snapshot["measured"]["vram_free"] = 0
        result = profiling_mod.acceptance_eligible(snapshot)
        self.assertFalse(result["eligible"])
        self.assertTrue(any("linear_free" in reason for reason in result["reasons"]))
        self.assertTrue(any("vram_free" in reason for reason in result["reasons"]))

    def test_missing_free_memory_blocks_acceptance(self):
        snapshot = profiling_mod.synthetic_snapshot()
        snapshot["identity"].pop("synthetic", None)
        snapshot["measured"].pop("linear_free")
        snapshot["measured"].pop("vram_free")
        result = profiling_mod.acceptance_eligible(snapshot)
        self.assertFalse(result["eligible"])
        self.assertTrue(any("not measured" in reason
                            for reason in result["reasons"]))

    def test_missing_identity_rejected(self):
        snapshot = profiling_mod.synthetic_snapshot()
        del snapshot["identity"]
        result = profiling_mod.validate_snapshot(snapshot)
        self.assertEqual(result["status"], "failed")

    def test_missing_frame_data_rejected(self):
        snapshot = profiling_mod.synthetic_snapshot()
        snapshot["measured"].pop("frame_ms", None)
        snapshot["measured"].pop("fps", None)
        result = profiling_mod.validate_snapshot(snapshot)
        self.assertEqual(result["status"], "failed")

    def test_live_dev_not_acceptance(self):
        snapshot = profiling_mod.synthetic_snapshot(source="live-dev")
        self.assertFalse(profiling_mod.acceptance_eligible(snapshot)["eligible"])

    def test_azahar_not_acceptance(self):
        snapshot = profiling_mod.synthetic_snapshot(source="azahar")
        self.assertFalse(profiling_mod.acceptance_eligible(snapshot)["eligible"])

    def test_estimated_snapshot(self):
        report = fixture_report()
        snapshot = profiling_mod.estimated_snapshot(
            report, report["estimated"])
        self.assertEqual(snapshot["identity"]["source"], "estimated")
        self.assertGreater(snapshot["measured"]["frame_ms"], 0)
        self.assertFalse(profiling_mod.acceptance_eligible(snapshot)["eligible"])


class ImportTests(unittest.TestCase):
    def test_import_perf_lines(self):
        text = "\n".join(
            f"perf: frame={i} time_ms={40 + i * 0.1:.2f} "
            f"fps={1000 / (40 + i * 0.1):.2f} gpu_ms=20.0 draw_calls=120 "
            f"tris=100000 linear_free=1600000 vram_free=800000"
            for i in range(100))
        snapshot = profiling_mod.import_text(
            text, source="hardware-offline", location="Goodsprings")
        self.assertGreater(snapshot["measured"]["frame_ms"], 40)
        self.assertEqual(snapshot["measured"]["frames"], 100)
        self.assertEqual(snapshot["identity"]["source"], "hardware-offline")

    def test_import_csv_text(self):
        text = "frame,time_ms,fps,draw_calls,gpu_ms\n1,41.0,24.4,120,29\n2,42.0,23.8,121,30\n"
        rows = profiling_mod._frame_rows_from_csv(text)
        snapshot = profiling_mod.snapshot_from_frames(
            rows, identity=profiling_mod._default_identity(
                location="Goodsprings", source="hardware-offline"))
        self.assertAlmostEqual(snapshot["measured"]["frame_ms"], 41.5, places=1)
        self.assertGreater(snapshot["measured"]["fps_1pct_low"], 0)

    def test_import_json_frames(self):
        path = os.path.join(temp_dir(), "perf_report.json")
        try:
            from helpers import write_json
            write_json(path, {"frames": [
                {"frame_ms": 40.0, "fps": 25.0, "draw_calls": 100},
                {"frame_ms": 60.0, "fps": 16.6, "draw_calls": 101},
            ]})
            snapshot = profiling_mod.import_snapshot(
                path, identity={"location": "Goodsprings",
                                "source": "hardware-offline"})
            self.assertEqual(snapshot["measured"]["frames"], 2)
            self.assertAlmostEqual(snapshot["measured"]["worst_ms"], 60.0)
        finally:
            remove_dir(os.path.dirname(path))

    def test_import_full_snapshot(self):
        path = os.path.join(temp_dir(), "snapshot.json")
        try:
            from helpers import write_json
            write_json(path, profiling_mod.synthetic_snapshot())
            snapshot = profiling_mod.import_snapshot(path)
            self.assertEqual(snapshot["identity"]["location"], "Goodsprings")
        finally:
            remove_dir(os.path.dirname(path))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.root = temp_dir()
        self.store = profiling_mod.ProfilingStore(self.root)

    def tearDown(self):
        self.store.clear()
        remove_dir(self.root)

    def test_import_and_history(self):
        first = self.store.import_snapshot(
            profiling_mod.synthetic_snapshot(source="estimated"))
        second = self.store.import_snapshot(
            profiling_mod.synthetic_snapshot(source="hardware-offline"))
        self.assertNotEqual(first["sha256"], second["sha256"])
        history = self.store.history()
        self.assertEqual([entry["sequence"] for entry in history], [1, 2])
        self.assertEqual(history[-1]["source"], "hardware-offline")
        self.assertEqual(self.store.latest()["identity"]["source"],
                         "hardware-offline")

    def test_same_snapshot_is_not_duplicated(self):
        snapshot = profiling_mod.synthetic_snapshot()
        self.store.import_snapshot(snapshot)
        self.store.import_snapshot(snapshot)
        self.assertEqual(len(self.store.history()), 1)

    def test_snapshot_lookup(self):
        result = self.store.import_snapshot(
            profiling_mod.synthetic_snapshot(source="hardware-offline"))
        loaded = self.store.snapshot(result["sha256"])
        self.assertEqual(loaded["identity"]["source"], "hardware-offline")

    def test_deterministic_hash(self):
        first = profiling_mod.synthetic_snapshot()
        second = profiling_mod.synthetic_snapshot()
        self.assertEqual(profiling_mod.snapshot_sha256(first),
                         profiling_mod.snapshot_sha256(second))


if __name__ == "__main__":
    unittest.main()
