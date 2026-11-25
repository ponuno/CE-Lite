"""End-to-end single-asset flow: analyse, build, review, export, verify."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from studio.errors import Conflict  # noqa: E402

import helpers  # noqa: E402


class FlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = helpers.make_project(self.temp.name)
        self.addCleanup(self._close)

    def _close(self):
        try:
            self.project.close()
        except Exception:  # noqa: BLE001
            pass

    def _run(self):
        run = helpers.run_once(self.project, ratio=0.5)
        self.assertEqual(run["state"], "completed", run)
        self.assertTrue(run["candidates"])
        candidate = run["candidates"][0]
        self.assertEqual(candidate["validation"]["status"], "passed",
                         candidate["validation"].get("errors"))
        self.assertEqual(candidate["evidence"], "built")
        self.assertIn(f"{candidate['label']}/three_quarter/shaded",
                      candidate["artifacts"])
        self.assertIn("three_quarter/shaded", run["baseline"])
        return run, candidate

    def test_full_flow_export_and_verify(self):
        source_hash = self.project.info()["source"]["sha256"]
        run, candidate = self._run()
        self.assertGreater(candidate["metrics"]["triangle_reduction"], 0.4)
        self.assertFalse(os.path.exists(os.path.join(
            self.project.root, "exports")))
        with self.assertRaises(Conflict):
            self.project.builds.export(candidate["id"])
        approved = self.project.candidates.decide(
            candidate["id"], "approve", actor="unit-test")
        self.assertEqual(approved["review"]["status"], "approved")
        export = self.project.builds.export(candidate["id"],
                                            idempotency_key="exp-key-1")
        self.assertTrue(helpers.wait(self.project))
        export = self.project.builds.get(export["id"])
        self.assertEqual(export["state"], "ready", export)
        self.assertEqual(export["verify"]["status"], "passed")
        final = os.path.join(self.project.root, "exports", export["id"])
        manifest_path = os.path.join(final, "manifest.json")
        self.assertTrue(os.path.isfile(manifest_path))
        with open(manifest_path, "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        self.assertEqual(manifest["product"], "single-asset")
        self.assertEqual(manifest["placement"], "standalone")
        self.assertEqual(manifest["checks"]["status"], "passed")
        self.assertEqual(manifest["evidence"]["hardware_fps"], "not_checked")
        self.assertEqual(manifest["source"]["sha256"], source_hash)
        for entry in manifest["files"]:
            path = os.path.join(final, *entry["path"].split("/"))
            self.assertTrue(os.path.isfile(path), entry["path"])
            from studio.util import sha256_file
            self.assertEqual(sha256_file(path), entry["sha256"])
        # Idempotent export request reuses the resource.
        same = self.project.builds.export(candidate["id"],
                                          idempotency_key="exp-key-1")
        self.assertEqual(same["id"], export["id"])
        # The original file is byte-identical.
        from studio.util import sha256_file
        self.assertEqual(sha256_file(self.project.source_path), source_hash)
        # No host path leaked into portable export JSON, including nested
        # fields that would be hidden by a raw-text search.
        def assert_portable(value, trail=""):
            if isinstance(value, dict):
                for key, item in value.items():
                    assert_portable(item, f"{trail}/{key}")
            elif isinstance(value, list):
                for index, item in enumerate(value):
                    assert_portable(item, f"{trail}/{index}")
            elif isinstance(value, str):
                self.assertFalse(
                    value.startswith(("\\\\", "/home/", "/tmp/"))
                    or (len(value) > 2 and value[1] == ":" and value[2] in "\\/"),
                    f"absolute path at {trail}: {value}")

        for root, _dirs, files in os.walk(final):
            for name in files:
                if not name.endswith(".json"):
                    continue
                with open(os.path.join(root, name), "r", encoding="utf-8") as handle:
                    parsed = json.load(handle)
                assert_portable(parsed, name)
        # A second verification re-applies the recipe.
        self.project.builds.verify(export["id"])
        self.assertTrue(helpers.wait(self.project))
        again = self.project.builds.get(export["id"])
        self.assertEqual(again["verify"]["status"], "passed")
        self.assertTrue(again["verify"]["reproducible"])
        # Tampering is detected by a fresh verify.
        output = next(item for item in manifest["files"]
                      if item["kind"] == "output")
        target = os.path.join(final, *output["path"].split("/"))
        with open(target, "ab") as handle:
            handle.write(b"tamper")
        self.project.builds.verify(export["id"])
        self.assertTrue(helpers.wait(self.project))
        tampered = self.project.builds.get(export["id"])
        self.assertEqual(tampered["verify"]["status"], "failed")
        self.assertTrue(any("hash mismatch" in item
                            for item in tampered["verify"]["failures"]))

    def test_run_idempotency_and_candidate_grid(self):
        first = self.project.runs.create(
            ratios=[0.5], weight_scales=[1.0], size=96,
            idempotency_key="same-run")
        second = self.project.runs.create(
            ratios=[0.5], weight_scales=[1.0], size=96,
            idempotency_key="same-run")
        self.assertEqual(first["id"], second["id"])
        self.assertTrue(helpers.wait(self.project))
        detail = self.project.runs.detail(first["id"])
        self.assertEqual(len([t for t in detail["tasks"]
                              if t["kind"] == "analyze_asset"]), 1)
        self.assertEqual(len(detail["candidates"]), 1)

    def test_auto_safe_policy_records_a_policy_actor(self):
        root = os.path.join(self.temp.name, "auto-project")
        source = os.path.join(self.temp.name, "source", "grid.nif")
        project = helpers.ProjectService.create(
            root, name="Auto", source_path=source,
            policy={"name": "auto-safe"}, inline_workers=True)
        try:
            run = helpers.run_once(project)
            self.assertTrue(run["exportable"])
            candidate = run["candidates"][0]
            export = project.builds.export(candidate["id"])
            self.assertTrue(helpers.wait(project))
            export = project.builds.get(export["id"])
            self.assertEqual(export["state"], "ready", export)
            review = export["manifest"]["review"]
            self.assertEqual(review["status"], "approved_by_policy")
            self.assertEqual(review["actor"], "policy:auto-safe")
            decisions = project.candidates.decisions(candidate["id"])
            self.assertEqual(decisions[-1]["actor"], "policy:auto-safe")
        finally:
            project.close()

    def test_precise_ratios_get_distinct_candidate_labels(self):
        run = self.project.runs.create(ratios=[0.5, 0.5004],
                                       weight_scales=[1.0], size=96)
        self.assertTrue(helpers.wait(self.project))
        detail = self.project.runs.detail(run["id"])
        labels = {c["label"]: c for c in detail["candidates"]}
        self.assertEqual(len(labels), 2)
        for candidate in detail["candidates"]:
            self.assertAlmostEqual(candidate["settings"]["target_ratio"],
                                   candidate["ratio"], places=6)
        self.assertNotEqual(detail["candidates"][0]["recipe_artifact_id"],
                            detail["candidates"][1]["recipe_artifact_id"])

    def test_failed_candidate_cannot_be_approved(self):
        _run, candidate = self._run()
        validation = dict(candidate["validation"])
        validation["status"] = "failed"
        self.project.db.update("candidates", {
            "validation_json": json.dumps(validation),
            "status": "failed",
        }, "id = ?", (candidate["id"],))
        with self.assertRaises(Conflict):
            self.project.candidates.decide(
                candidate["id"], "approve", actor="unit-test")

    def test_failed_verification_keeps_the_export_ready(self):
        _run, candidate = self._run()
        self.project.candidates.decide(candidate["id"], "approve",
                                       actor="unit-test")
        export = self.project.builds.export(candidate["id"])
        self.assertTrue(helpers.wait(self.project))
        export = self.project.builds.get(export["id"])
        self.assertEqual(export["state"], "ready")
        os.unlink(self.project.source_path)
        self.project.builds.verify(export["id"])
        self.assertTrue(helpers.wait(self.project))
        after = self.project.builds.get(export["id"])
        self.assertEqual(after["state"], "ready")
        self.assertEqual(after["verify"]["status"], "failed")
        self.assertTrue(after["exists"])

    def test_verify_rejects_extra_files_and_manifest_tampering(self):
        _run, candidate = self._run()
        self.project.candidates.decide(candidate["id"], "approve",
                                       actor="unit-test")
        export = self.project.builds.export(candidate["id"])
        self.assertTrue(helpers.wait(self.project))
        export = self.project.builds.get(export["id"])
        self.assertEqual(export["state"], "ready")
        final = os.path.join(self.project.root, "exports", export["id"])
        with open(os.path.join(final, "extra.dll"), "wb") as handle:
            handle.write(b"not part of the manifest")
        self.project.builds.verify(export["id"])
        self.assertTrue(helpers.wait(self.project))
        failed = self.project.builds.get(export["id"])
        self.assertEqual(failed["verify"]["status"], "failed")
        self.assertTrue(any("unlisted file" in item
                            for item in failed["verify"]["failures"]))
        os.unlink(os.path.join(final, "extra.dll"))
        manifest_path = os.path.join(final, "manifest.json")
        with open(manifest_path, "r", encoding="utf-8") as handle:
            manifest = json.load(handle)
        manifest["tampered"] = True
        with open(manifest_path, "w", encoding="utf-8") as handle:
            json.dump(manifest, handle)
        self.project.builds.verify(export["id"])
        self.assertTrue(helpers.wait(self.project))
        failed = self.project.builds.get(export["id"])
        self.assertEqual(failed["verify"]["status"], "failed")
        self.assertTrue(any("manifest" in item.lower()
                            for item in failed["verify"]["failures"]))

    def test_virtual_path_is_preserved_as_asset_overlay(self):
        source = helpers.make_nif(
            os.path.join(self.temp.name, "Game", "Data", "meshes",
                         "architecture"))
        root = os.path.join(self.temp.name, "virtual-project")
        project = helpers.ProjectService.create(
            root, name="Virtual", source_path=source, inline_workers=True)
        try:
            run = helpers.run_once(project)
            candidate = run["candidates"][0]
            project.candidates.decide(candidate["id"], "approve",
                                      actor="unit-test")
            export = project.builds.export(candidate["id"])
            self.assertTrue(helpers.wait(project))
            export = project.builds.get(export["id"])
            self.assertEqual(export["state"], "ready", export)
            manifest = export["manifest"]
            self.assertEqual(manifest["product"], "asset-overlay")
            self.assertEqual(manifest["placement"], "game-relative")
            output = next(item for item in manifest["files"]
                          if item["kind"] == "output")
            self.assertEqual(
                output["path"],
                "Data/meshes/architecture/grid.nif")
            self.assertTrue(os.path.isfile(os.path.join(
                project.root, "exports", export["id"], *output["path"].split("/"))))
        finally:
            project.close()

    def test_cancel_during_artifact_ingestion_discards_candidates(self):
        original = self.project.artifacts.ingest
        entered = threading.Event()
        release = threading.Event()

        def slow_ingest(path, **kwargs):
            if kwargs.get("kind") == "output":
                entered.set()
                release.wait(20)
            return original(path, **kwargs)

        self.project.artifacts.ingest = slow_ingest
        try:
            run = self.project.runs.create(ratios=[0.5], weight_scales=[1.0],
                                           size=96)
            self.assertTrue(entered.wait(30), "candidate output was never ingested")
            cancelled = self.project.runs.cancel(run["id"])
            self.assertEqual(cancelled["state"], "cancelled")
            release.set()
            self.assertTrue(helpers.wait(self.project))
            detail = self.project.runs.detail(run["id"])
            self.assertEqual(detail["state"], "cancelled")
            self.assertEqual(detail["candidates"], [])
            staging = os.path.join(self.project.root, "staging")
            leftovers = [] if not os.path.isdir(staging) else os.listdir(staging)
            self.assertEqual(leftovers, [])
        finally:
            release.set()
            self.project.artifacts.ingest = original

    def test_interrupted_export_is_reconciled_on_open(self):
        _run, candidate = self._run()
        self.project.candidates.decide(candidate["id"], "approve",
                                       actor="unit-test")
        export = self.project.builds.export(candidate["id"])
        self.assertTrue(helpers.wait(self.project))
        export = self.project.builds.get(export["id"])
        self.assertEqual(export["state"], "ready")
        # Simulate a crash after the tree was published but before the export
        # row/task were committed.
        self.project.db.update("exports", {"state": "queued"},
                               "id = ?", (export["id"],))
        self.project.db.update("runs", {"state": "interrupted"},
                               "id = ?", (export["run_id"],))
        root = self.project.root
        self.project.close()
        self.project = helpers.ProjectService.open(
            root, inline_workers=True, start_workers=False)
        recovered = self.project.builds.get(export["id"])
        self.assertEqual(recovered["state"], "ready")
        self.assertEqual(recovered["verify"]["status"], "passed")

    def test_interrupted_export_with_extra_file_is_not_certified(self):
        _run, candidate = self._run()
        self.project.candidates.decide(candidate["id"], "approve",
                                       actor="unit-test")
        export = self.project.builds.export(candidate["id"])
        self.assertTrue(helpers.wait(self.project))
        export = self.project.builds.get(export["id"])
        self.project.db.update("exports", {"state": "queued"},
                               "id = ?", (export["id"],))
        self.project.db.update("runs", {"state": "interrupted"},
                               "id = ?", (export["run_id"],))
        final = os.path.join(self.project.root, "exports", export["id"])
        with open(os.path.join(final, "extra.dll"), "wb") as handle:
            handle.write(b"extra")
        root = self.project.root
        self.project.close()
        self.project = helpers.ProjectService.open(
            root, inline_workers=True, start_workers=False)
        recovered = self.project.builds.get(export["id"])
        self.assertEqual(recovered["state"], "failed")
        self.assertIn("unlisted file", " ".join(
            recovered["verify"]["failures"]))

    def test_source_change_invalidates_export(self):
        _run, candidate = self._run()
        self.project.candidates.decide(candidate["id"], "approve",
                                       actor="unit-test")
        with open(self.project.source_path, "ab") as handle:
            handle.write(b"\0")
        with self.assertRaises(Conflict):
            self.project.builds.export(candidate["id"])

    def test_process_worker_runs_the_same_flow(self):
        # A second project with real child processes; the deterministic bytes
        # must be identical to the inline run for the same source.
        inline_run, inline_candidate = self._run()
        self.project.close()
        proc_root = os.path.join(self.temp.name, "proc-project")
        proc = helpers.ProjectService.create(
            proc_root, name="Proc", source_path=self.project.source_path,
            workers=1, inline_workers=False)
        try:
            proc_run = helpers.run_once(proc, ratio=0.5)
            self.assertEqual(proc_run["state"], "completed")
            proc_candidate = proc_run["candidates"][0]
            self.assertEqual(proc_candidate["metrics"]["output_sha256"],
                             inline_candidate["metrics"]["output_sha256"])
            self.assertEqual(proc_candidate["validation"]["status"], "passed")
        finally:
            proc.close()
            # Reopen the inline project so addCleanup can close it.
            self.project = helpers.ProjectService.open(
                os.path.join(self.temp.name, "project"), inline_workers=True)


class CameraTests(unittest.TestCase):
    def test_candidate_and_source_share_the_exact_camera(self):
        import numpy as np
        from niflod.importer import import_nif
        from niflod.optimizer import SimplifySettings, simplify_model
        from niflod.renderer import camera_for, render

        with tempfile.TemporaryDirectory() as temp:
            source = helpers.make_nif(temp)
            model = import_nif(source)
            candidate, _stats = simplify_model(
                model, SimplifySettings(target_ratio=0.5))
            camera = camera_for(model, "three_quarter", 96)
            before = render(model, "three_quarter", size=96, camera=camera)
            after = render(candidate, "three_quarter", size=96, camera=camera)
            self.assertIs(before["camera"], camera)
            self.assertIs(after["camera"], camera)
            self.assertEqual(before["rgba"].shape, after["rgba"].shape)
            self.assertGreater(int(before["coverage"].sum()), 0)
            self.assertGreater(int(after["coverage"].sum()), 0)


if __name__ == "__main__":
    unittest.main()
