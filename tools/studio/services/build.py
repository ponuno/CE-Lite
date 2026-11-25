"""Transactional export and verification of an approved candidate."""

from __future__ import annotations

import json
import os
import shutil
import tempfile

from .. import __version__
from ..errors import Conflict, NotFound, ValidationError
from ..models import review_satisfied
from ..util import (new_id, safe_path, sha256_file, sha256_json, utcnow,
                    write_json_atomic)
from .events import append_in_transaction


class BuildService:
    def __init__(self, project):
        self.project = project

    @property
    def db(self):
        return self.project.db

    # -- export ----------------------------------------------------------
    def export(self, candidate_id: str, *, idempotency_key: str | None = None,
               actor: str = "user") -> dict:
        key = _key(idempotency_key)
        if key:
            existing = self.db.one(
                "SELECT id FROM exports WHERE project_id = ? AND "
                "idempotency_key = ?", (self.project.project_id, key))
            if existing:
                return self.get(existing["id"])
        candidate = self.project.candidates.get(candidate_id)
        if (candidate.get("validation") or {}).get("status") != "passed":
            raise Conflict("only a candidate whose checks passed can be exported")
        if not review_satisfied(candidate, candidate.get("policy") or {}):
            raise Conflict(
                "the candidate still needs review; approve it or use an "
                "explicit auto-safe policy")
        if candidate["review"].get("status") == "pending":
            # Auto-safe approval is an audited policy action, never a human
            # approval and never an AI decision.
            evidence = {
                "candidate": candidate_id,
                "checks": candidate["validation"].get("status"),
                "acceptance_level": candidate["validation"].get(
                    "acceptance_level"),
                "operations": candidate.get("operations"),
            }
            with self.db.transaction() as db:
                db.insert("decisions", {
                    "id": new_id("dec"),
                    "candidate_id": candidate_id,
                    "actor": "policy:auto-safe",
                    "action": "approve",
                    "scope": "candidate",
                    "evidence_json": json.dumps(
                        {**evidence, "hash": sha256_json(evidence)},
                        sort_keys=True),
                    "policy_version": str(
                        candidate["policy"].get("version", 1)),
                    "created_at": utcnow(),
                })
                db.update("candidates", {
                    "review_json": json.dumps({
                        "status": "approved_by_policy",
                        "actor": "policy:auto-safe",
                        "action": "approve",
                        "policy_version": candidate["policy"].get("version", 1),
                        "decided_at": utcnow(),
                    }, sort_keys=True),
                }, "id = ?", (candidate_id,))
            candidate = self.project.candidates.get(candidate_id)
        recipe = self.project.artifacts.get(candidate["recipe_artifact_id"])
        if self.project.settings.get("kind") == "asset_pack":
            row = self.db.one(
                "SELECT source_path, virtual_path FROM candidates WHERE id = ?",
                (candidate_id,))
            winner = self.project.packs.winner_source(row["virtual_path"])
            source_path = winner["source_path"]
            source_sha = winner["sha256"]
            if candidate.get("validation", {}).get("source_sha256") and \
                    candidate["validation"]["source_sha256"] != source_sha:
                raise Conflict(
                    "the winning source changed; rebuild the candidates")
            snapshot = {
                "source": {
                    "basename": os.path.basename(source_path),
                    "sha256": source_sha,
                    "size": os.path.getsize(source_path),
                    "virtual_path": row["virtual_path"],
                },
                "reader_versions": {"studio": "0.1.0"},
                "blocking": [], "warnings": [],
            }
            source_for_task = source_path
        else:
            snapshot = self.project.refresh_snapshot()
            if not snapshot.get("supported", False):
                raise Conflict("the source is no longer a supported asset")
            source_sha = snapshot["source"]["sha256"]
            source_for_task = self.project.source_path
        virtual = candidate.get("virtual_path") or snapshot.get(
            "source", {}).get("virtual_path")
        if virtual:
            output_relative = "Data/" + virtual
            product = "asset-overlay"
            placement = "game-relative"
        else:
            output_relative = "Data/" + os.path.basename(source_for_task)
            product = "single-asset"
            placement = "standalone"
        if candidate.get("validation", {}).get("source_sha256") and \
                candidate["validation"]["source_sha256"] != source_sha:
            raise Conflict("the source asset changed; rebuild the candidates")
        export_id = new_id("exp")
        run_id = new_id("run")
        task_id = new_id("task")
        now = utcnow()
        rel_path = f"exports/{export_id}"
        target = self.project.target
        policy = candidate.get("policy") or {}
        with self.db.transaction() as db:
            db.insert("exports", {
                "id": export_id,
                "project_id": self.project.project_id,
                "run_id": run_id,
                "candidate_id": candidate_id,
                "state": "queued",
                "rel_path": rel_path,
                "manifest_json": "{}",
                "verify_json": None,
                "created_at": now,
                "finished_at": None,
                "error": None,
                "idempotency_key": key,
            })
            db.insert("runs", {
                "id": run_id,
                "project_id": self.project.project_id,
                "kind": "export",
                "state": "running",
                "paused": 0,
                "input_snapshot_json": json.dumps(snapshot, sort_keys=True),
                "target_json": json.dumps(target, sort_keys=True),
                "policy_json": json.dumps(policy, sort_keys=True),
                "manifest_json": None,
                "summary_json": None,
                "created_at": now,
                "started_at": now,
                "finished_at": None,
                "error": None,
                "revision": 1,
                "idempotency_key": None,
            })
            db.insert("tasks", {
                "id": task_id,
                "run_id": run_id,
                "kind": "export_candidate",
                "state": "queued",
                "deps_json": "[]",
                "payload_json": json.dumps({
                    "source_path": source_for_task,
                    "game": self.project.source_game(),
                    "recipe_path": recipe["path"],
                    "expected_output_sha256": candidate.get(
                        "metrics", {}).get("output_sha256"),
                    "asset_id": candidate.get("asset_id"),
                    "export_id": export_id,
                    "candidate_id": candidate_id,
                    "actor": actor,
                    "output_relative": output_relative,
                }, sort_keys=True),
                "input_hash": source_sha,
                "output_json": None,
                "progress": 0,
                "message": "queued",
                "attempts": 0,
                "max_attempts": 1,
                "idempotency_key": f"export:{export_id}",
                "created_at": now,
                "started_at": None,
                "finished_at": None,
                "error": None,
            })
            append_in_transaction(db, run_id, "export_queued", {
                "export_id": export_id,
                "candidate_id": candidate_id,
            })
        self.project.scheduler.start()
        self.project.scheduler.wake()
        return self.get(export_id)

    def complete_export(self, task: dict, output: dict) -> None:
        export = self.db.one(
            "SELECT * FROM exports WHERE run_id = ?", (task["run_id"],))
        if export is None:
            return
        candidate = self.project.candidates.get(export["candidate_id"])
        artifact_map = output.get("artifacts") or {}
        staging = os.path.join(self.project.root, "staging",
                              task["attempt_id"])
        publish = os.path.join(staging, "publish")
        os.makedirs(publish, exist_ok=True)
        files = []
        for label, artifact_id in artifact_map.items():
            if label.startswith("Data/"):
                relative = label
                kind = "output"
            elif label == "recipe":
                relative = "recipe.json"
                kind = "recipe"
            elif label == "optimization_report":
                relative = "optimization_report.json"
                kind = "report"
            else:
                continue
            artifact = self.project.artifacts.get(artifact_id)
            check = self.project.artifacts.verify(artifact)
            if not check["ok"]:
                raise Conflict(f"artifact {artifact_id} did not verify")
            destination = safe_path(publish, relative)
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            shutil.copyfile(artifact["path"], destination)
            if sha256_file(destination) != artifact["sha256"]:
                raise Conflict(f"copied bytes differ for {relative}")
            files.append({
                "path": relative,
                "kind": kind,
                "sha256": artifact["sha256"],
                "size": artifact["size"],
                "artifact_id": artifact_id,
            })
        if not any(item["kind"] == "output" for item in files):
            raise ValidationError("export produced no output asset")
        if not any(item["kind"] == "recipe" for item in files):
            raise ValidationError("export produced no recipe")
        output_entry = next(item for item in files if item["kind"] == "output")
        recipe_entry = next(item for item in files if item["kind"] == "recipe")
        snapshot = json.loads(
            self.db.one("SELECT input_snapshot_json FROM runs WHERE id = ?",
                        (task["run_id"],))["input_snapshot_json"])
        virtual = (snapshot.get("source") or {}).get("virtual_path")
        if virtual:
            product = "asset-overlay"
            placement = "game-relative"
        else:
            product = "single-asset"
            placement = "standalone"
        manifest = {
            "schema_version": 1,
            "product": product,
            "placement": placement,
            "export_id": export["id"],
            "project_id": self.project.project_id,
            "run_id": task["run_id"],
            "candidate_id": export["candidate_id"],
            "created_at": utcnow(),
            "target": self.project.target,
            "policy": candidate.get("policy") or {},
            "source": snapshot.get("source"),
            "output": {
                "path": output_entry["path"],
                "sha256": output_entry["sha256"],
                "size": output_entry["size"],
            },
            "recipe": {
                "path": recipe_entry["path"],
                "sha256": recipe_entry["sha256"],
            },
            "versions": snapshot.get("reader_versions"),
            "evidence": {
                "output": "built",
                "metrics": "measured-offline",
                "hardware_fps": "not_checked",
                "gameplay": "not_checked",
            },
            "checks": {
                "status": (candidate.get("validation") or {}).get("status"),
                "failed": (candidate.get("validation") or {}).get("failed"),
                "not_checked": (candidate.get("validation") or {}).get(
                    "not_checked"),
                "acceptance_level": (candidate.get("validation") or {}).get(
                    "acceptance_level"),
            },
            "review": candidate.get("review"),
            "compatibility": {
                "blocking": snapshot.get("blocking") or [],
                "warnings": snapshot.get("warnings") or [],
                "scope": ("single static asset overlay only" if virtual
                          else "standalone asset; manual placement required"),
            },
            "files": files,
        }
        manifest_path = os.path.join(publish, "manifest.json")
        write_json_atomic(manifest_path, manifest)
        final = safe_path(self.project.root, export["rel_path"])
        if os.path.exists(final):
            old_manifest = os.path.join(final, "manifest.json")
            try:
                with open(old_manifest, "r", encoding="utf-8") as handle:
                    old = json.load(handle)
            except (OSError, json.JSONDecodeError):
                raise Conflict("an export directory already exists")
            if old.get("output", {}).get("sha256") != output_entry["sha256"]:
                raise Conflict(
                    "an export with different bytes already exists at "
                    f"{export['rel_path']}")
            # Keep the manifest that is actually on disk as canonical.
            manifest = old
            shutil.rmtree(publish, ignore_errors=True)
        else:
            os.makedirs(os.path.dirname(final), exist_ok=True)
            os.replace(publish, final)
        verify = self._verify_tree(final, manifest)
        if verify["status"] != "passed":
            raise Conflict("published export failed its own verification: "
                           + "; ".join(verify["failures"]))
        verify["evidence"] = "measured-offline"
        verify["source_sha256"] = snapshot.get("source", {}).get("sha256")
        with self.db.transaction() as db:
            db.update("exports", {
                "state": "ready",
                "manifest_json": json.dumps(manifest, sort_keys=True),
                "verify_json": json.dumps(verify, sort_keys=True),
                "finished_at": utcnow(),
                "error": None,
            }, "id = ?", (export["id"],))
            append_in_transaction(
                db, task["run_id"], "export_ready", {
                    "export_id": export["id"],
                    "path": export["rel_path"],
                    "output_sha256": output_entry["sha256"],
                }, task_id=task["id"], attempt_id=task["attempt_id"])

    def _approve_by_policy(self, candidate: dict) -> dict:
        if candidate["review"].get("status") != "pending":
            return candidate
        evidence = {
            "candidate": candidate["id"],
            "checks": candidate["validation"].get("status"),
            "acceptance_level": candidate["validation"].get(
                "acceptance_level"),
            "operations": candidate.get("operations"),
        }
        with self.db.transaction() as db:
            db.insert("decisions", {
                "id": new_id("dec"),
                "candidate_id": candidate["id"],
                "actor": "policy:auto-safe",
                "action": "approve",
                "scope": "candidate",
                "evidence_json": json.dumps(
                    {**evidence, "hash": sha256_json(evidence)},
                    sort_keys=True),
                "policy_version": str(
                    candidate["policy"].get("version", 1)),
                "created_at": utcnow(),
            })
            db.update("candidates", {
                "review_json": json.dumps({
                    "status": "approved_by_policy",
                    "actor": "policy:auto-safe",
                    "action": "approve",
                    "policy_version": candidate["policy"].get("version", 1),
                    "decided_at": utcnow(),
                }, sort_keys=True),
            }, "id = ?", (candidate["id"],))
        return self.project.candidates.get(candidate["id"])

    # -- pack export -----------------------------------------------------
    def export_pack(self, run_id: str, *, idempotency_key: str | None = None,
                    actor: str = "user") -> dict:
        key = _key(idempotency_key)
        if key:
            existing = self.db.one(
                "SELECT id FROM exports WHERE project_id = ? AND "
                "idempotency_key = ?", (self.project.project_id, key))
            if existing:
                return self.get(existing["id"])
        run = self.db.one(
            "SELECT * FROM runs WHERE id = ? AND project_id = ?",
            (run_id, self.project.project_id))
        if run is None or run["kind"] not in ("asset_pack", "agent_pack"):
            raise NotFound("asset-pack run not found")
        candidates = self.project.candidates.list(run_id=run_id)
        selected = []
        for candidate in candidates:
            if not candidate.get("virtual_path"):
                continue
            if (candidate.get("validation") or {}).get("status") != "passed":
                continue
            if not review_satisfied(candidate, candidate.get("policy") or {}):
                continue
            if candidate["review"].get("status") == "pending":
                candidate = self._approve_by_policy(candidate)
            row = self.db.one(
                "SELECT source_path FROM candidates WHERE id = ?",
                (candidate["id"],))
            winner = self.project.packs.winner_source(candidate["virtual_path"])
            source = winner["source_path"]
            if winner["sha256"] != candidate["validation"].get(
                    "source_sha256"):
                raise Conflict(
                    f"the source changed for {candidate['virtual_path']}")
            recipe = self.project.artifacts.get(
                candidate["recipe_artifact_id"])
            selected.append({
                "candidate_id": candidate["id"],
                "virtual_path": candidate["virtual_path"],
                "source_path": source,
                "recipe_path": recipe["path"],
                "expected_output_sha256": (candidate.get("metrics") or {}).get(
                    "output_sha256"),
                "source_sha256": candidate["validation"].get("source_sha256"),
                "review": candidate.get("review"),
            })
        if not selected:
            raise Conflict(
                "approve at least one passing candidate before exporting a pack")
        export_id = new_id("exp")
        export_run = new_id("run")
        task_id = new_id("task")
        now = utcnow()
        snapshot = json.loads(run["input_snapshot_json"])
        rel_path = f"exports/{export_id}"
        with self.db.transaction() as db:
            db.insert("exports", {
                "id": export_id, "project_id": self.project.project_id,
                "run_id": export_run, "candidate_id": "pack",
                "state": "queued", "rel_path": rel_path,
                "manifest_json": "{}", "verify_json": None,
                "created_at": now, "finished_at": None, "error": None,
                "idempotency_key": key,
            })
            db.insert("runs", {
                "id": export_run, "project_id": self.project.project_id,
                "kind": "export_pack", "state": "running", "paused": 0,
                "input_snapshot_json": json.dumps(snapshot, sort_keys=True),
                "target_json": run["target_json"],
                "policy_json": run["policy_json"],
                "manifest_json": None, "summary_json": None,
                "created_at": now, "started_at": now, "finished_at": None,
                "error": None, "revision": 1, "idempotency_key": None,
                "ai_json": "{}",
            })
            db.insert("tasks", {
                "id": task_id, "run_id": export_run,
                "kind": "export_pack", "state": "queued",
                "deps_json": "[]",
                "payload_json": json.dumps({
                    "assets": selected,
                    "game": self.project.source_game(),
                    "pack_run_id": run_id,
                }, sort_keys=True),
                "input_hash": None, "output_json": None, "progress": 0,
                "message": "queued", "attempts": 0, "max_attempts": 1,
                "idempotency_key": f"export-pack:{export_id}",
                "created_at": now, "started_at": None, "finished_at": None,
                "error": None, "optional": 0,
            })
            append_in_transaction(db, export_run, "export_queued", {
                "export_id": export_id, "pack_run_id": run_id,
                "assets": len(selected),
            })
        self.project.scheduler.start()
        self.project.scheduler.wake()
        return self.get(export_id)

    def complete_pack_export(self, task: dict, output: dict) -> None:
        export = self.db.one(
            "SELECT * FROM exports WHERE run_id = ?", (task["run_id"],))
        if export is None:
            return
        artifact_map = output.get("artifacts") or {}
        staging = os.path.join(self.project.root, "staging",
                              task["attempt_id"])
        publish = os.path.join(staging, "publish")
        os.makedirs(publish, exist_ok=True)
        files = []
        for label, artifact_id in artifact_map.items():
            if label.startswith("Data/"):
                relative, kind = label, "output"
            elif label.startswith("recipes/"):
                relative, kind = label, "recipe"
            elif label == "pack_report":
                relative, kind = "pack_report.json", "report"
            else:
                continue
            artifact = self.project.artifacts.get(artifact_id)
            check = self.project.artifacts.verify(artifact)
            if not check["ok"]:
                raise Conflict(f"artifact {artifact_id} did not verify")
            destination = safe_path(publish, relative)
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            shutil.copyfile(artifact["path"], destination)
            if sha256_file(destination) != artifact["sha256"]:
                raise Conflict(f"copied bytes differ for {relative}")
            files.append({
                "path": relative, "kind": kind,
                "sha256": artifact["sha256"], "size": artifact["size"],
                "artifact_id": artifact_id,
            })
        assets = output.get("assets") or []
        if not assets:
            raise ValidationError("pack export produced no assets")
        for asset in assets:
            if not any(item["path"] == asset.get("output_path")
                       for item in files):
                raise ValidationError(
                    f"missing published output for {asset.get('virtual_path')}")
        manifest = {
            "schema_version": 1,
            "product": "asset-overlay",
            "placement": "game-relative",
            "export_id": export["id"],
            "project_id": self.project.project_id,
            "run_id": task["run_id"],
            "pack_run_id": json.loads(
                self.db.one("SELECT payload_json FROM tasks WHERE id = ?",
                            (task["id"],))["payload_json"])["pack_run_id"],
            "candidate_id": "pack",
            "created_at": utcnow(),
            "target": self.project.target,
            "assets": assets,
            "versions": {
                "studio": __version__,
            },
            "evidence": {
                "output": "built",
                "metrics": "measured-offline",
                "hardware_fps": "not_checked",
                "gameplay": "not_checked",
            },
            "checks": {
                "status": "passed" if all(
                    (asset.get("validation") or {}).get("status") == "passed"
                    for asset in assets) else "failed",
                "not_checked": ["hardware_fps", "gameplay"],
            },
            "compatibility": {
                "scope": "loose/BSA file winners only; plugin records and "
                         "scene semantics are not resolved",
                "blocking": [],
            },
            "files": files,
        }
        manifest_path = os.path.join(publish, "manifest.json")
        write_json_atomic(manifest_path, manifest)
        final = safe_path(self.project.root, export["rel_path"])
        if os.path.exists(final):
            raise Conflict("an export directory already exists")
        os.makedirs(os.path.dirname(final), exist_ok=True)
        os.replace(publish, final)
        verify = self._verify_tree(final, manifest)
        if verify["status"] != "passed":
            raise Conflict("published pack failed its own verification: "
                           + "; ".join(verify["failures"]))
        verify["evidence"] = "measured-offline"
        with self.db.transaction() as db:
            db.update("exports", {
                "state": "ready",
                "manifest_json": json.dumps(manifest, sort_keys=True),
                "verify_json": json.dumps(verify, sort_keys=True),
                "finished_at": utcnow(), "error": None,
            }, "id = ?", (export["id"],))
            append_in_transaction(
                db, task["run_id"], "export_ready", {
                    "export_id": export["id"], "path": export["rel_path"],
                    "assets": len(assets),
                }, task_id=task["id"], attempt_id=task["attempt_id"])

    # -- verification ----------------------------------------------------
    def verify(self, export_id: str) -> dict:
        export = self.get(export_id)
        if export["state"] != "ready":
            raise Conflict("only a ready export can be verified")
        existing = self.db.one(
            "SELECT id FROM tasks WHERE kind = 'verify_export' "
            "AND state IN ('queued', 'running') AND payload_json LIKE ?",
            (f'%"export_id": "{export_id}"%',))
        if existing:
            return export
        snapshot = self.project.refresh_snapshot()
        run_id = new_id("run")
        task_id = new_id("task")
        now = utcnow()
        final = safe_path(self.project.root, export["path"])
        manifest_path = os.path.join(final, "manifest.json")
        canonical_manifest = export.get("manifest") or {}
        if not canonical_manifest.get("files"):
            raise Conflict("the published export has no canonical manifest")
        expected_manifest_sha = sha256_json(canonical_manifest)
        if self.project.settings.get("kind") == "asset_pack":
            manifest_assets = canonical_manifest.get("assets") or []
            sources_map = {}
            pack_winners = {}
            if manifest_assets:
                pack_winners = {}
                for asset in manifest_assets:
                    winner = self.project.packs.winner_source(
                        asset.get("virtual_path"))
                    sources_map[asset["virtual_path"]] = winner["source_path"]
                    pack_winners[asset["virtual_path"]] = winner["sha256"]
                source_for_verify = None
                snapshot = {
                    "schema_version": 1, "kind": "asset_pack",
                    "source": {"basename": "asset-pack", "sha256": None,
                               "size": None},
                    "reader_versions": {"studio": __version__},
                    "blocking": [], "warnings": [],
                }
            else:
                candidate_row = self.db.one(
                    "SELECT source_path, virtual_path FROM candidates "
                    "WHERE id = ?", (export["candidate_id"],))
                winner = self.project.packs.winner_source(
                    candidate_row["virtual_path"])
                source_for_verify = winner["source_path"]
                if not source_for_verify or not os.path.isfile(
                        source_for_verify):
                    raise Conflict("the winning source file is missing")
                sources_map = None
                pack_winners = {candidate_row["virtual_path"]:
                                winner["sha256"]}
                snapshot = {
                    "schema_version": 1,
                    "kind": "asset_pack",
                    "source": {
                        "basename": os.path.basename(source_for_verify),
                        "sha256": winner["sha256"],
                        "size": os.path.getsize(source_for_verify),
                    },
                    "reader_versions": {"studio": __version__},
                    "blocking": [], "warnings": [],
                }
        else:
            source_for_verify = self.project.source_path
            sources_map = None
            pack_winners = None
        with self.db.transaction() as db:
            db.insert("runs", {
                "id": run_id, "project_id": self.project.project_id,
                "kind": "verify", "state": "running", "paused": 0,
                "input_snapshot_json": json.dumps(snapshot, sort_keys=True),
                "target_json": json.dumps(self.project.target, sort_keys=True),
                "policy_json": json.dumps(export["manifest"].get("policy") or {},
                                          sort_keys=True),
                "manifest_json": None, "summary_json": None,
                "created_at": now, "started_at": now, "finished_at": None,
                "error": None, "revision": 1, "idempotency_key": None,
            })
            db.insert("tasks", {
                "id": task_id, "run_id": run_id, "kind": "verify_export",
                "state": "queued", "deps_json": "[]",
                "payload_json": json.dumps({
                    "source_path": source_for_verify,
                    "sources": sources_map,
                    "pack_winners": pack_winners,
                    "game": self.project.source_game(),
                    "export_dir": final,
                    "manifest_path": manifest_path,
                    "expected_manifest_sha256": expected_manifest_sha,
                    "export_id": export_id,
                }, sort_keys=True),
                "input_hash": snapshot["source"]["sha256"],
                "output_json": None, "progress": 0, "message": "queued",                "attempts": 0, "max_attempts": 1,
                "idempotency_key": f"verify:{run_id}", "created_at": now,
                "started_at": None, "finished_at": None, "error": None,
            })
            append_in_transaction(db, run_id, "verify_queued",
                                  {"export_id": export_id})
        self.project.scheduler.start()
        self.project.scheduler.wake()
        return export

    def complete_verify(self, task: dict, output: dict) -> None:
        export_id = None
        task_row = self.db.one("SELECT payload_json FROM tasks WHERE id = ?",
                               (task["id"],))
        if task_row:
            export_id = json.loads(task_row["payload_json"]).get("export_id")
        if not export_id:
            return
        verify = {
            "status": output.get("status"),
            "failures": output.get("failures") or [],
            "reproducible": output.get("reproducible"),
            "files_checked": output.get("files_checked"),
            "evidence": "measured-offline",
            "checked_at": utcnow(),
        }
        with self.db.transaction() as db:
            db.update("exports", {
                "verify_json": json.dumps(verify, sort_keys=True),
            }, "id = ?", (export_id,))
            append_in_transaction(
                db, task["run_id"], "export_verified",
                {"export_id": export_id, "status": verify["status"]},
                task_id=task["id"], attempt_id=task["attempt_id"])

    def on_task_failed(self, task: dict, message: str) -> None:
        if task["kind"] == "verify_export":
            task_row = self.db.one(
                "SELECT payload_json FROM tasks WHERE id = ?", (task["id"],))
            export_id = None
            if task_row:
                export_id = json.loads(task_row["payload_json"]).get(
                    "export_id")
            if not export_id:
                return
            verify = {
                "status": "failed",
                "failures": [str(message)[:4000]],
                "reproducible": None,
                "files_checked": 0,
                "evidence": "measured-offline",
                "checked_at": utcnow(),
            }
            with self.db.transaction() as db:
                db.update("exports", {
                    "verify_json": json.dumps(verify, sort_keys=True),
                }, "id = ?", (export_id,))
            return
        export = self.db.one("SELECT * FROM exports WHERE run_id = ?",
                             (task["run_id"],))
        if export is None:
            return
        with self.db.transaction() as db:
            db.update("exports", {
                "state": "failed", "error": str(message)[:4000],
                "finished_at": utcnow(),
            }, "id = ?", (export["id"],))

    # -- reads -----------------------------------------------------------
    def reconcile(self) -> None:
        """Resolve exports interrupted between publication and bookkeeping."""
        rows = self.db.query(
            "SELECT e.*, r.state AS run_state FROM exports e "
            "JOIN runs r ON r.id = e.run_id "
            "WHERE e.project_id = ? AND e.state = 'queued'",
            (self.project.project_id,))
        for row in rows:
            if row["run_state"] in ("running", "paused"):
                continue
            final = safe_path(self.project.root, row["rel_path"])
            manifest_path = os.path.join(final, "manifest.json")
            state = "failed"
            manifest = {}
            verify = {"status": "failed", "failures": [
                "studio exited before publication completed"],
                "reproducible": None, "files_checked": 0,
                "evidence": "measured-offline", "checked_at": utcnow()}
            if os.path.isdir(final) and os.path.isfile(manifest_path):
                try:
                    with open(manifest_path, "r", encoding="utf-8") as handle:
                        manifest = json.load(handle)
                    verify = self._verify_tree(final, manifest)
                    verify["evidence"] = "measured-offline"
                    verify["checked_at"] = utcnow()
                    if verify["status"] == "passed" and any(
                            item.get("kind") == "output"
                            for item in manifest.get("files") or []):
                        state = "ready"
                except Exception as exc:  # noqa: BLE001
                    verify["failures"].append(str(exc))
            with self.db.transaction() as db:
                db.update("exports", {
                    "state": state,
                    "manifest_json": json.dumps(manifest, sort_keys=True),
                    "verify_json": json.dumps(verify, sort_keys=True),
                    "finished_at": utcnow(),
                    "error": None if state == "ready"
                             else "interrupted before publication completed",
                }, "id = ?", (row["id"],))
                if state == "ready":
                    db.update("tasks", {
                        "state": "completed", "finished_at": utcnow(),
                        "message": "reconciled after crash",
                        "output_json": json.dumps(
                            {"reconciled": True, "export_id": row["id"],
                             "output_sha256": (manifest.get("output") or {}).get(
                                 "sha256")}, sort_keys=True),
                    }, "run_id = ? AND kind IN "
                       "('export_candidate','export_pack') "
                       "AND state IN ('queued','running','failed')",
                        (row["run_id"],))
                    db.update("runs", {
                        "state": "completed", "finished_at": utcnow(),
                        "error": None,
                    }, "id = ?", (row["run_id"],))
                append_in_transaction(
                    db, row["run_id"],
                    "export_reconciled" if state == "ready"
                    else "export_failed",
                    {"export_id": row["id"], "state": state})

    def get(self, export_id: str) -> dict:
        row = self.db.one(
            "SELECT * FROM exports WHERE id = ? AND project_id = ?",
            (export_id, self.project.project_id))
        if row is None:
            raise NotFound(f"export {export_id!r} not found")
        value = {
            "id": row["id"],
            "run_id": row["run_id"],
            "candidate_id": row["candidate_id"],
            "state": row["state"],
            "path": row["rel_path"],
            "created_at": row["created_at"],
            "finished_at": row["finished_at"],
            "error": row["error"],
            "manifest": _json(row["manifest_json"], {}),
            "verify": _json(row["verify_json"], None),
        }
        final = os.path.join(self.project.root, *row["rel_path"].split("/"))
        value["exists"] = os.path.isdir(final)
        return value

    def list(self, *, limit: int = 50) -> list[dict]:
        rows = self.db.query(
            "SELECT id FROM exports WHERE project_id = ? "
            "ORDER BY created_at DESC LIMIT ?",
            (self.project.project_id, int(limit)))
        return [self.get(row["id"]) for row in rows]

    # -- internal --------------------------------------------------------
    def _verify_tree(self, root: str, manifest: dict) -> dict:
        failures = []
        listed = set()
        for entry in manifest.get("files") or []:
            listed.add(str(entry.get("path", "")).replace("\\", "/"))
            try:
                path = safe_path(root, entry["path"])
            except ValidationError as exc:
                failures.append(f"unsafe manifest path: {exc}")
                continue
            if not os.path.isfile(path):
                failures.append(f"missing: {entry['path']}")
                continue
            if sha256_file(path) != entry["sha256"]:
                failures.append(f"hash mismatch: {entry['path']}")
            elif os.path.getsize(path) != entry["size"]:
                failures.append(f"size mismatch: {entry['path']}")
        for directory, _dirs, names in os.walk(root):
            for name in names:
                relative = os.path.relpath(
                    os.path.join(directory, name), root).replace("\\", "/")
                if relative == "manifest.json":
                    continue
                if relative not in listed:
                    failures.append(f"unlisted file: {relative}")
        outputs = [item for item in manifest.get("files") or []
                   if item.get("kind") == "output"]
        recipes = [item for item in manifest.get("files") or []
                   if item.get("kind") == "recipe"]
        if manifest.get("assets"):
            for asset in manifest["assets"]:
                if not any(item.get("path") == asset.get("output_path")
                           for item in outputs):
                    failures.append(
                        f"missing output for {asset.get('virtual_path')}")
                if not any(item.get("path") == asset.get("recipe_path")
                           for item in recipes):
                    failures.append(
                        f"missing recipe for {asset.get('virtual_path')}")
        else:
            if not outputs:
                failures.append("manifest has no output entry")
            if not recipes:
                failures.append("manifest has no recipe entry")
        return {
            "status": "passed" if not failures else "failed",
            "failures": failures,
            "files_checked": len(manifest.get("files") or []),
            "reproducible": None,
        }


def _json(value, default):
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def _key(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if len(text) > 200:
        raise ValidationError("idempotency key is too long")
    return text
