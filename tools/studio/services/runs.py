"""Run lifecycle: snapshot, tasks, pause/resume/cancel, read models."""

from __future__ import annotations

import json

from ..errors import Conflict, NotFound, Unsupported, ValidationError
from ..models import DEFAULT_POLICY, validate_policy, validate_target
from ..util import new_id, sha256_json, utcnow
from .events import append_in_transaction


class RunService:
    def __init__(self, project):
        self.project = project

    @property
    def db(self):
        return self.project.db

    def create(self, *, ratios=None, weight_scales=None, profile="static_prop",
               policy=None, idempotency_key=None, views=None,
               size: int = 384, ai: dict | None = None,
               limit: int = 8, assets: list[str] | None = None) -> dict:
        if self.project.settings.get("kind") == "asset_pack":
            return self.project.packs.create_run(
                ratios=ratios, weight_scales=weight_scales,
                profile=profile, policy=policy,
                idempotency_key=idempotency_key, views=views, size=size,
                limit=int(limit), assets=assets, ai=ai)
        key = _idempotency_key(idempotency_key)
        if key:
            existing = self.db.one(
                "SELECT id FROM runs WHERE project_id = ? AND "
                "idempotency_key = ?", (self.project.project_id, key))
            if existing:
                return self.detail(existing["id"])
        snapshot = self.project.refresh_snapshot()
        if not snapshot.get("supported", False):
            raise Unsupported(
                "this source cannot be optimised: "
                + "; ".join(snapshot.get("blocking") or ["unsupported source"]),
                detail={"snapshot": snapshot})
        from niflod.recipes import load_profile
        try:
            load_profile(profile)
        except Exception as exc:  # noqa: BLE001
            raise ValidationError(f"unknown profile {profile!r}: {exc}") from exc
        policy_value = validate_policy(policy or self.project.settings.get(
            "policy") or DEFAULT_POLICY)
        target = validate_target(self.project.settings.get("target"))
        ai_value = self._prepare_ai(ai, policy_value)
        policy_value["ai"] = ai_value["budget"] if ai_value["enabled"] \
            else policy_value.get("ai")
        ratios = _ratios(ratios, profile)
        scales = _scales(weight_scales)
        if len(ratios) * len(scales) > int(policy_value["max_candidates"]):
            raise ValidationError(
                "the requested grid exceeds the policy candidate limit "
                f"({policy_value['max_candidates']})")
        run_id = new_id("run")
        now = utcnow()
        source_path = self.project.source_path
        game = self.project.source_game()
        payload_base = {
            "source_path": source_path,
            "profile": profile,
            "views": views or ["three_quarter", "front"],
            "size": max(128, min(1024, int(size))),
            "game": game,
        }
        input_hash = snapshot["source"]["sha256"]
        with self.db.transaction() as db:
            db.insert("runs", {
                "id": run_id,
                "project_id": self.project.project_id,
                "kind": "single_asset",
                "state": "running",
                "paused": 0,
                "input_snapshot_json": json.dumps(snapshot, sort_keys=True),
                "target_json": json.dumps(target, sort_keys=True),
                "policy_json": json.dumps(policy_value, sort_keys=True),
                "manifest_json": None,
                "summary_json": None,
                "created_at": now,
                "started_at": now,
                "finished_at": None,
                "error": None,
                "revision": 1,
                "idempotency_key": key,
                "ai_json": json.dumps(ai_value, sort_keys=True),
            })
            analyze_id = new_id("task")
            candidates_id = new_id("task")
            db.insert("tasks", {
                "id": analyze_id,
                "run_id": run_id,
                "kind": "analyze_asset",
                "state": "queued",
                "deps_json": "[]",
                "payload_json": json.dumps({
                    **payload_base,
                    "asset_id": snapshot.get("asset_id"),
                }, sort_keys=True),
                "input_hash": input_hash,
                "output_json": None,
                "progress": 0,
                "message": "queued",
                "attempts": 0,
                "max_attempts": 2,
                "idempotency_key": "analyze",
                "created_at": now,
                "started_at": None,
                "finished_at": None,
                "error": None,
            })
            db.insert("tasks", {
                "id": candidates_id,
                "run_id": run_id,
                "kind": "build_candidates",
                "state": "queued",
                "deps_json": json.dumps([analyze_id]),
                "payload_json": json.dumps({
                    **payload_base,
                    "ratios": ratios,
                    "weight_scales": scales,
                    "max_candidates": min(
                        int(policy_value["max_candidates"]),
                        len(ratios) * len(scales)),
                    "policy": policy_value,
                }, sort_keys=True),
                "input_hash": input_hash,
                "output_json": None,
                "progress": 0,
                "message": "waiting for analysis",
                "attempts": 0,
                "max_attempts": 2,
                "idempotency_key": "candidates",
                "created_at": now,
                "started_at": None,
                "finished_at": None,
                "error": None,
                "optional": 0,
            })
            if ai_value["enabled"]:
                agent_id = new_id("task")
                db.insert("tasks", {
                    "id": agent_id,
                    "run_id": run_id,
                    "kind": "rank_candidates",
                    "state": "queued",
                    "deps_json": json.dumps([candidates_id]),
                    "payload_json": json.dumps({
                        "run_id": run_id,
                        "provider": ai_value["provider"],
                        "model": ai_value["model"],
                        "connection_id": ai_value.get("connection_id"),
                        "budget": ai_value["budget"],
                    }, sort_keys=True),
                    "input_hash": input_hash,
                    "output_json": None,
                    "progress": 0,
                    "message": "waiting for candidates",
                    "attempts": 0,
                    "max_attempts": 1,
                    "idempotency_key": "agent",
                    "created_at": now,
                    "started_at": None,
                    "finished_at": None,
                    "error": None,
                    "optional": 1,
                })
            append_in_transaction(db, run_id, "run_started", {
                "kind": "single_asset", "profile": profile,
                "ratios": ratios, "weight_scales": scales,
                "source_sha256": input_hash,
                "ai": ai_value["enabled"],
            })
        self.project.scheduler.start()
        self.project.scheduler.wake()
        return self.detail(run_id)

    def _prepare_ai(self, ai: dict | None, policy: dict) -> dict:
        from .usage import normalize_budget
        value = dict(ai or {})
        if not value.get("enabled"):
            return {"enabled": False, "provider": "none", "model": None,
                    "budget": normalize_budget(policy.get("ai")),
                    "consent": False}
        if not value.get("consent"):
            raise ValidationError(
                "sending candidate evidence to a provider requires explicit "
                "consent")
        configured = self.project.settings.get("provider") or {}
        provider = (value.get("provider") or configured.get("id")
                    or "none")
        connection_id = value.get("connection_id") or configured.get(
            "connection_id")
        if connection_id:
            profile = self.project.connections.profile(str(connection_id))
            provider = profile.provider
            model = profile.model
            if profile.auth_kind != "none" and not self.project.secrets.get(
                    profile.id):
                raise Conflict(
                    "the connection API key is not configured; add it in "
                    "Settings or run without AI")
            budget = normalize_budget(value.get("budget") or policy.get("ai"))
            return {"enabled": True, "provider": provider, "model": model,
                    "connection_id": profile.id, "budget": budget,
                    "consent": True,
                    "data": "numeric evidence and candidate labels only"}
        if provider in ("none", "null", None):
            raise ValidationError("no AI provider is configured")
        if provider != "openai":
            raise Unsupported(f"provider {provider!r} is not implemented")
        model = str(value.get("model") or configured.get("model") or "").strip()
        if not model:
            raise ValidationError("an AI model id is required")
        if not self.project.secrets.get(provider):
            raise Conflict(
                "the provider API key is not configured; add it in Settings "
                "or run without AI")
        budget = normalize_budget(value.get("budget") or policy.get("ai"))
        return {"enabled": True, "provider": provider, "model": model,
                "connection_id": None, "budget": budget, "consent": True,
                "data": "numeric evidence and candidate labels only"}

    def detail(self, run_id: str) -> dict:
        run = self.db.one("SELECT * FROM runs WHERE id = ?", (run_id,))
        if run is None or run["project_id"] != self.project.project_id:
            raise NotFound(f"run {run_id!r} not found")
        tasks = []
        baseline = {}
        for row in self.db.query(
                "SELECT * FROM tasks WHERE run_id = ? ORDER BY created_at",
                (run_id,)):
            output = _json(row["output_json"], {})
            artifacts = output.get("artifacts") or {}
            if row["kind"] == "analyze_asset":
                baseline = {
                    key: value for key, value in artifacts.items()
                    if key.startswith(("three_quarter/", "front/",
                                       "baseline/"))
                }
            tasks.append({
                "id": row["id"],
                "kind": row["kind"],
                "state": row["state"],
                "progress": row["progress"],
                "message": row["message"],
                "attempts": row["attempts"],
                "deps": _json(row["deps_json"], []),
                "error": row["error"],
                "output": output,
                "created_at": row["created_at"],
                "started_at": row["started_at"],
                "finished_at": row["finished_at"],
            })
        candidates = self.project.candidates.list(run_id=run_id)
        policy_value = _json(run["policy_json"], {})
        from ..models import review_satisfied
        proposals = self.project.agents.list(run_id)
        usage = self.project.agents.usage.summary(run_id=run_id)
        return {
            "id": run["id"],
            "project_id": run["project_id"],
            "kind": run["kind"],
            "state": run["state"],
            "paused": bool(run["paused"]),
            "created_at": run["created_at"],
            "started_at": run["started_at"],
            "finished_at": run["finished_at"],
            "error": run["error"],
            "input_snapshot": _json(run["input_snapshot_json"], {}),
            "target": _json(run["target_json"], {}),
            "policy": _json(run["policy_json"], {}),
            "ai": _json(run["ai_json"], {"enabled": False}),
            "proposals": proposals,
            "usage": usage,
            "summary": _json(run["summary_json"], None),
            "tasks": tasks,
            "candidates": candidates,
            "baseline": baseline,
            "exportable": any(
                c["validation"].get("status") == "passed"
                and review_satisfied(c, policy_value)
                for c in candidates),
        }

    def list(self, *, limit: int = 50) -> list[dict]:
        rows = self.db.query(
            "SELECT id FROM runs WHERE project_id = ? "
            "ORDER BY created_at DESC LIMIT ?",
            (self.project.project_id, int(limit)))
        return [self.detail(row["id"]) for row in rows]

    def pause(self, run_id: str) -> dict:
        run = self._run(run_id)
        if run["state"] != "running":
            raise Conflict(f"cannot pause a run in state {run['state']!r}")
        with self.db.transaction() as db:
            db.update("runs", {"state": "paused", "paused": 1},
                      "id = ?", (run_id,))
            append_in_transaction(db, run_id, "run_paused", {})
        return self.detail(run_id)

    def resume(self, run_id: str) -> dict:
        run = self._run(run_id)
        if run["state"] != "paused":
            raise Conflict(f"cannot resume a run in state {run['state']!r}")
        with self.db.transaction() as db:
            db.update("runs", {"state": "running", "paused": 0},
                      "id = ?", (run_id,))
            append_in_transaction(db, run_id, "run_resumed", {})
        self.project.scheduler.start()
        self.project.scheduler.wake()
        return self.detail(run_id)

    def cancel(self, run_id: str) -> dict:
        run = self._run(run_id)
        if run["state"] in ("completed", "failed", "cancelled"):
            raise Conflict(f"run already finished ({run['state']})")
        self.project.scheduler.cancel_run(run_id)
        append_event = self.project.events.append
        append_event(run_id, "run_cancelled", {})
        return self.detail(run_id)

    def events(self, run_id: str, *, after: int = 0,
               limit: int = 500) -> dict:
        self._run(run_id)
        first = self.project.events.first_id(run_id)
        latest = self.project.events.latest_id(run_id)
        events = self.project.events.list(run_id, after=after, limit=limit)
        dropped = bool(after and first and after < first - 1)
        payload = {
            "run_id": run_id,
            "events": events,
            "cursor": latest,
            "dropped": dropped,
        }
        if dropped:
            payload["snapshot"] = self.detail(run_id)
        return payload

    def _run(self, run_id: str):
        run = self.db.one("SELECT * FROM runs WHERE id = ?", (run_id,))
        if run is None or run["project_id"] != self.project.project_id:
            raise NotFound(f"run {run_id!r} not found")
        return run

    def task(self, task_id: str) -> dict:
        row = self.db.one(
            "SELECT t.* FROM tasks t JOIN runs r ON r.id = t.run_id "
            "WHERE t.id = ? AND r.project_id = ?",
            (task_id, self.project.project_id))
        if row is None:
            raise NotFound(f"task {task_id!r} not found")
        return {
            "id": row["id"], "run_id": row["run_id"], "kind": row["kind"],
            "state": row["state"], "progress": row["progress"],
            "attempts": row["attempts"], "error": row["error"],
            "output": _json(row["output_json"], {}),
        }


def _json(value, default):
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default


def _idempotency_key(value) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if len(text) > 200:
        raise ValidationError("idempotency key is too long")
    return text


def _ratios(value, profile: str) -> list[float]:
    if value is None:
        from niflod.recipes import load_profile
        value = (load_profile(profile).get("candidate_ratios")
                 or [0.6, 0.5, 0.4])
    if not isinstance(value, (list, tuple)) or not value:
        raise ValidationError("ratios must be a non-empty list")
    result = []
    for item in value:
        try:
            ratio = float(item)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"invalid ratio {item!r}") from exc
        if not 0.02 <= ratio <= 0.98:
            raise ValidationError("ratios must be between 0.02 and 0.98")
        result.append(round(ratio, 4))
    return result[:4]


def _scales(value) -> list[float]:
    if value is None:
        return [1.0]
    if not isinstance(value, (list, tuple)) or not value:
        raise ValidationError("weight_scales must be a non-empty list")
    result = []
    for item in value:
        try:
            scale = float(item)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"invalid weight scale {item!r}") from exc
        if not 0.25 <= scale <= 2.0:
            raise ValidationError("weight scales must be between 0.25 and 2.0")
        result.append(round(scale, 4))
    return result[:3]


def source_fingerprint(snapshot: dict) -> str:
    return sha256_json(snapshot)
