"""Runtime LOD export, hysteresis and in-game log analysis tests."""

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

from niflod.ingame_log import (compare_logs, parse_log, summarize_log,  # noqa: E402
                               write_ingame_report)
from niflod.runtime_lod import (LodStateMachine, export_runtime_lod,  # noqa: E402
                                levels_from_recipe, run_trace,
                                validate_levels)


def _recipe():
    return {
        "asset_id": "test_asset",
        "source_sha256": "0" * 64,
        "lods": [
            {"name": "LOD0", "ratio": 1.0, "enter_px": None,
             "exit_px": 250.0, "min_distance": None, "max_distance": 10.0},
            {"name": "LOD1", "ratio": 0.5, "enter_px": 200.0,
             "exit_px": 250.0, "min_distance": 10.0, "max_distance": 20.0},
            {"name": "LOD2", "ratio": 0.2, "enter_px": 100.0,
             "exit_px": 125.0, "min_distance": 20.0, "max_distance": 40.0},
            {"name": "LOD3", "ratio": 0.08, "enter_px": 40.0,
             "exit_px": 50.0, "min_distance": 40.0, "max_distance": None},
        ],
    }


class RuntimeLodTests(unittest.TestCase):
    def test_levels_and_validation(self):
        levels = levels_from_recipe(_recipe())
        self.assertEqual(len(levels), 4)
        self.assertEqual(levels[0]["enter_px"], 0.0)
        self.assertEqual(levels[0]["exit_px"], 250.0)
        self.assertEqual(validate_levels(levels), [])
        broken = [dict(level) for level in levels]
        broken[1]["exit_px"] = 150.0
        self.assertTrue(validate_levels(broken))

    def test_export_json_and_header(self):
        with tempfile.TemporaryDirectory() as td:
            result = export_runtime_lod(_recipe(), td, name="props")
            self.assertTrue(os.path.isfile(result["json"]))
            self.assertTrue(os.path.isfile(result["header"]))
            with open(result["json"], encoding="utf-8") as f:
                payload = json.load(f)
            self.assertEqual(payload["levels"][1]["enter_px"], 200.0)
            with open(result["header"], encoding="utf-8") as f:
                header = f.read()
            self.assertIn("NIFLOD_PROPS_LEVELS", header)
            self.assertIn("niflod_lod_select", header)
            self.assertIn("NIFLOD_PROPS_COUNT", header)

    def test_hysteresis_does_not_oscillate(self):
        levels = levels_from_recipe(_recipe())
        machine = LodStateMachine(levels)
        self.assertEqual(machine.select(300.0), 0)
        self.assertEqual(machine.select(190.0), 1)
        self.assertEqual(machine.select(205.0), 1)   # inside hysteresis
        self.assertEqual(machine.select(240.0), 1)
        self.assertEqual(machine.select(260.0), 0)
        self.assertEqual(machine.select(90.0), 2)
        self.assertEqual(machine.select(35.0), 3)
        self.assertEqual(machine.select(45.0), 3)
        self.assertEqual(machine.select(60.0), 2)
        trace = run_trace(levels, [300, 190, 205, 240, 260, 90, 35, 45])
        self.assertGreaterEqual(trace["transitions"], 4)
        self.assertEqual(trace["trace"][2]["name"], "LOD1")

    def test_trace_oscillation_detection(self):
        levels = levels_from_recipe(_recipe())
        trace = run_trace(levels, [210, 190, 210, 190, 210])
        self.assertGreaterEqual(trace["transitions"], 1)


class IngameLogTests(unittest.TestCase):
    def _csv(self, td, lod=None, fps=60.0, draw=100, stalls=0):
        path = os.path.join(td, "run.csv")
        rows = ["frame,time_ms,fps,frame_ms,draw_calls,cpu_ms,gpu_ms,"
                "vram_mb,stream_stalls,lod"]
        sequence = lod or ["LOD0"] * 8
        for i, level in enumerate(sequence):
            frame_ms = 1000.0 / fps
            rows.append(f"{i},{i * frame_ms:.3f},{fps},{frame_ms:.3f},"
                        f"{draw},4.0,8.0,64.0,{stalls},{level}")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(rows) + "\n")
        return path

    def test_csv_summary(self):
        with tempfile.TemporaryDirectory() as td:
            path = self._csv(td, lod=["LOD0", "LOD0", "LOD1", "LOD1",
                                      "LOD0", "LOD1", "LOD1", "LOD1"])
            frames = parse_log(path)
            self.assertEqual(len(frames), 8)
            self.assertAlmostEqual(frames[0]["frame_ms"], 1000.0 / 60.0,
                                   places=3)
            report = summarize_log(path)
            self.assertEqual(report["frames"], 8)
            self.assertAlmostEqual(report["fps"]["avg"], 60.0, places=3)
            self.assertEqual(report["lod"]["levels"]["LOD1"], 5)
            self.assertEqual(report["lod"]["transitions"], 3)
            self.assertEqual(report["lod"]["oscillations"], 1)

    def test_jsonl_and_compare(self):
        with tempfile.TemporaryDirectory() as td:
            a = os.path.join(td, "a.jsonl")
            b = os.path.join(td, "b.jsonl")
            for path, fps, draw in ((a, 30.0, 150), (b, 45.0, 90)):
                with open(path, "w", encoding="utf-8") as f:
                    for i in range(6):
                        f.write(json.dumps({
                            "frame": i, "time_ms": i * 33.0, "fps": fps,
                            "frame_ms": 1000.0 / fps, "draw_calls": draw,
                            "vram_mb": 64, "stream_stalls": 0,
                            "lod": "LOD0" if i < 3 else "LOD1",
                        }) + "\n")
            report_a = summarize_log(a)
            report_b = summarize_log(b)
            comparison = compare_logs(report_a, report_b)
            self.assertEqual(comparison["verdict"], "improved")
            self.assertEqual(comparison["delta"]["draw_calls_avg"], -60)
            out = os.path.join(td, "report.json")
            payload = write_ingame_report([a, b], out, compare=(a, b))
            self.assertEqual(payload["comparison"]["a"]["label"], a)
            self.assertTrue(os.path.isfile(out))

    def test_missing_compare_log_is_an_error(self):
        with tempfile.TemporaryDirectory() as td:
            a = self._csv(td)
            with self.assertRaises(Exception):
                write_ingame_report([a], os.path.join(td, "r.json"),
                                    compare=(a, os.path.join(td, "no.csv")))


if __name__ == "__main__":
    unittest.main()
