"""Candidate reads and human/policy review decisions."""

from __future__ import annotations

import json

from ..errors import Conflict, NotFound, ValidationError
from ..util import new_id, sha256_json, utcnow
from .events import append_in_transaction


class CandidateService:
    def __init__(self, project):
        self.project = project

    @property
    def db(self):
        return self.project.db

    def list(self, *, run_id: str | None = None,
             agent_run_id: str | None = None) -> list[dict]:
        if run_id:
            self._run(run_id)
            if agent_run_id:
                rows = self.db.query(
                    "SELECT * FROM candidates WHERE run_id = ? "
                    "AND agent_run_id = ? ORDER BY created_at",
                    (run_id, agent_run_id))
            else:
                rows = self.db.query(
                    "SELECT * FROM candidates WHERE run_id = ? "
                    "ORDER BY created_at", (run_id,))
        else:
            rows = self.db.query(
                "SELECT c.* FROM candidates c JOIN runs r ON r.id = c.run_id "
                "WHERE r.project_id = ? ORDER BY c.created_at DESC LIMIT 500",
                (self.project.project_id,))
        return [self._decode(row) for row in rows]

    def get(self, candidate_id: str) -> dict:
        row = self.db.one(
            "SELECT c.* FROM candidates c JOIN runs r ON r.id = c.run_id "
            "WHERE c.id = ? AND r.project_id = ?",
            (candidate_id, self.project.project_id))
        if row is None:
            raise NotFound(f"candidate {candidate_id!r} not found")
        return self._decode(row)

    def decide(self, candidate_id: str, action: str, *, actor: str,
               note: str = "", expected_policy_version=None) -> dict:
        candidate = self.get(candidate_id)
        if action not in ("approve", "reject", "preserve"):
            raise ValidationError("action must be approve, reject or preserve")
        if not actor or not str(actor).strip():
            raise ValidationError("a review decision needs an actor")
        if action == "approve":
            checks = (candidate.get("validation") or {}).get("status")
            if checks != "passed":
                raise Conflict(
                    "a candidate whose checks did not pass cannot be approved")
            if candidate["review"]["status"] in ("approved",
                                                 "approved_by_policy"):
                raise Conflict("candidate is already approved")
        policy_version = candidate["policy"].get("version", 1)
        if expected_policy_version is not None and \
                int(expected_policy_version) != int(policy_version):
            raise Conflict("the candidate policy version changed; reload first")
        status = {"approve": "approved", "reject": "rejected",
                  "preserve": "rejected"}[action]
        review = {
            "status": status,
            "actor": str(actor)[:120],
            "action": action,
            "note": str(note)[:1000],
            "policy_version": policy_version,
            "decided_at": utcnow(),
        }
        artifact_hashes = {}
        for artifact_id in (candidate.get("artifacts") or {}).values():
            try:
                artifact = self.project.artifacts.get(artifact_id)
            except NotFound:
                continue
            artifact_hashes[artifact_id] = artifact["sha256"]
        evidence = {
            "source_sha256": (candidate.get("validation") or {}).get(
                "source_sha256"),
            "checks": (candidate.get("validation") or {}).get("status"),
            "artifacts": artifact_hashes,
        }
        evidence_hash = sha256_json(evidence)
        decision_id = new_id("dec")
        with self.db.transaction() as db:
            db.insert("decisions", {
                "id": decision_id,
                "candidate_id": candidate_id,
                "actor": str(actor)[:120],
                "action": action,
                "scope": "candidate",
                "evidence_json": json.dumps({
                    **evidence, "hash": evidence_hash}, sort_keys=True),
                "policy_version": str(policy_version),
                "created_at": utcnow(),
            })
            db.update("candidates", {
                "review_json": json.dumps(review, sort_keys=True),
            }, "id = ?", (candidate_id,))
            append_in_transaction(
                db, candidate["run_id"], "review_decided", {
                    "candidate_id": candidate_id,
                    "action": action,
                    "actor": review["actor"],
                    "evidence_hash": evidence_hash,
                })
        return self.get(candidate_id)

    def decisions(self, candidate_id: str) -> list[dict]:
        self.get(candidate_id)
        rows = self.db.query(
            "SELECT * FROM decisions WHERE candidate_id = ? "
            "ORDER BY created_at", (candidate_id,))
        return [{
            "id": row["id"], "actor": row["actor"], "action": row["action"],
            "scope": row["scope"], "policy_version": row["policy_version"],
            "evidence": json.loads(row["evidence_json"]),
            "created_at": row["created_at"],
        } for row in rows]

    def _decode(self, row) -> dict:
        settings = json.loads(row["settings_json"])
        return {
            "id": row["id"],
            "run_id": row["run_id"],
            "asset_id": row["asset_id"],
            "label": row["label"],
            "ratio": settings.get("target_ratio"),
            "weight_scale": settings.get("weight_scale", 1.0),
            "virtual_path": row["virtual_path"],
            "status": row["status"],
            "evidence": row["evidence"],
            "texture_support": row["texture_support"],
            "settings": settings,
            "operations": json.loads(row["operations_json"]),
            "risks": json.loads(row["risks_json"]),
            "metrics": json.loads(row["metrics_json"]),
            "validation": json.loads(row["validation_json"]),
            "review": json.loads(row["review_json"]),
            "policy": json.loads(row["policy_json"]),
            "artifacts": json.loads(row["artifacts_json"]),
            "recipe_artifact_id": row["recipe_artifact_id"],
            "created_at": row["created_at"],
        }

    def _run(self, run_id: str) -> None:
        row = self.db.one(
            "SELECT id FROM runs WHERE id = ? AND project_id = ?",
            (run_id, self.project.project_id))
        if row is None:
            raise NotFound(f"run {run_id!r} not found")
