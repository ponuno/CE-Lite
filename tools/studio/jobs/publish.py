"""Shared candidate publication used by the scheduler and the agent loop."""

from __future__ import annotations

import json

from ..util import new_id, utcnow
from ..services.events import append_in_transaction


def insert_candidates(db, *, run_id: str, policy: dict, result: dict,
                      artifact_map: dict, task_id: str | None = None,
                      attempt_id: str | None = None,
                      parent_id: str | None = None,
                      agent_run_id: str | None = None) -> list[str]:
    """Insert every candidate from a ``build_candidates`` result.

    The caller has already ingested the worker files into the artifact store.
    Candidate evidence and metrics come only from the worker result.
    """
    created: list[str] = []
    with db.transaction() as tx:
        for entry in result.get("candidates") or []:
            candidate_id = new_id("cand")
            label = entry.get("label") or candidate_id
            recipe_label = f"{label}/recipe"
            prefix = f"{label}/"
            asset_prefix = (label.rsplit("/", 1)[0] + "/"
                            if "/" in label else "")
            candidate_artifacts = {
                key: value for key, value in artifact_map.items()
                if key.startswith(prefix)
                or key.startswith(asset_prefix + "source_")
            }
            review = {"status": "pending", "actor": None,
                      "policy_version": policy.get("version", 1)}
            values = {
                "id": candidate_id,
                "run_id": run_id,
                "asset_id": entry.get("asset_id")
                or result.get("asset_id") or "",
                "parent_id": entry.get("parent_id") or parent_id,
                "label": label,
                "status": entry.get("status", "created"),
                "evidence": entry.get("evidence", "built"),
                "settings_json": json.dumps(entry.get("settings") or {},
                                            sort_keys=True),
                "operations_json": json.dumps(
                    entry.get("operations") or [{"type": "simplify"}],
                    sort_keys=True),
                "risks_json": json.dumps(
                    entry.get("risks") or [], sort_keys=True),
                "metrics_json": json.dumps(entry.get("metrics") or {},
                                           sort_keys=True),
                "validation_json": json.dumps(
                    entry.get("validation") or {}, sort_keys=True),
                "review_json": json.dumps(review, sort_keys=True),
                "policy_json": json.dumps(policy, sort_keys=True),
                "artifacts_json": json.dumps(candidate_artifacts,
                                             sort_keys=True),
                "recipe_artifact_id": artifact_map.get(recipe_label),
                "virtual_path": entry.get("virtual_path"),
                "source_path": entry.get("source_path"),
                "texture_support": entry.get("texture_support"),
                "created_at": utcnow(),
            }
            if agent_run_id:
                values["agent_run_id"] = agent_run_id
            tx.insert("candidates", values)
            append_in_transaction(
                tx, run_id, "candidate_built", {
                    "candidate_id": candidate_id,
                    "label": label,
                    "status": entry.get("status"),
                    "triangles_before": (entry.get("metrics") or {}).get(
                        "triangles_before"),
                    "triangles_after": (entry.get("metrics") or {}).get(
                        "triangles_after"),
                    "validation": (entry.get("validation") or {}).get(
                        "status"),
                }, task_id=task_id, attempt_id=attempt_id)
            if (entry.get("validation") or {}).get("status") == "passed":
                append_in_transaction(
                    tx, run_id, "review_required",
                    {"candidate_id": candidate_id, "label": label},
                    task_id=task_id, attempt_id=attempt_id)
            created.append(candidate_id)
    return created
