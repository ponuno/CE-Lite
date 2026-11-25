"""Advisory AI over deterministic candidates.

The provider receives only an allowlisted, numeric evidence package. It cannot
build candidates, call tools, approve, export or modify measurements. Its
answer is stored as an advisory proposal for a human; a failed provider call is
an optional task failure and never corrupts the deterministic run.
"""

from __future__ import annotations

import json
import threading

from ..errors import NotFound, ValidationError
from ..providers.base import (ProviderConfig, ProviderError,
                              ProviderInvalidResponse, ProviderUnavailable)
from ..providers.openai import OpenAIResponsesProvider
from ..providers.registry import create
from ..util import new_id, redact_secret, sha256_json, utcnow
from .events import append_in_transaction
from .usage import UsageService, normalize_budget

EVIDENCE_FIELDS = (
    "label", "status", "triangles_before", "triangles_after",
    "triangle_reduction", "silhouette_error", "silhouette_error_max",
    "normal_error", "visible_area_difference", "uv_error",
    "bounding_box_error", "material_changes", "texture_changes",
    "hole_edges_delta", "new_uv_seams", "draw_calls_estimate",
)


class AgentService:
    def __init__(self, project, *, provider_factory=None):
        self.project = project
        self.usage = UsageService(project)
        self.provider_factory = provider_factory or self._default_provider

    def _default_provider(self, profile):
        return create(profile)

    def rank(self, payload: dict) -> dict:
        run_id = payload.get("run_id")
        provider_id = payload.get("provider") or "openai"
        model = payload.get("model") or ""
        budget = normalize_budget(payload.get("budget"))
        candidates = [
            candidate for candidate in
            self.project.candidates.list(run_id=run_id)
            if candidate.get("status") == "ready"
            and (candidate.get("validation") or {}).get("status") == "passed"
        ]
        labels = [candidate["label"] for candidate in candidates]
        evidence = [_evidence(candidate) for candidate in candidates]
        if not candidates:
            proposal = self._store_proposal(
                run_id, None, "", "none", "none", "preserve",
                "No candidate passed the deterministic checks; preserving the "
                "original is the only safe advisory.", 1.0, evidence)
            self.project.events.append(run_id, "agent_summary", {
                "proposal_id": proposal["id"], "decision": "preserve",
                "candidate": None, "label": "",
                "explanation": proposal["explanation"], "usage": None,
            })
            return {"proposal": proposal, "usage": None,
                    "decision": "preserve"}
        profile = self._profile(payload, provider_id, model)
        key = (self.project.secrets.get(profile.id)
               or self.project.secrets.get(profile.provider))
        if profile.auth_kind != "none" and not key:
            raise ProviderUnavailable(
                "no API key is configured for this provider")
        usage_id = self.usage.reserve(
            provider=profile.provider, model=profile.model, run_id=run_id,
            task_id=payload.get("task_id"), budget=budget,
            estimated_input_tokens=max(
                256, len(json.dumps(evidence, sort_keys=True)) // 3))
        provider = (self.provider_factory(profile)
                    if self.provider_factory else create(profile))
        if not hasattr(provider, "rank"):
            self.usage.fail(usage_id, "advisory is not implemented for this "
                            "protocol")
            raise ProviderUnavailable(
                "this connection has no advisory adapter; use an agent run")
        try:
            advisory = provider.rank(
                evidence, labels, api_key=key or "", model=profile.model,
                max_output_tokens=int(budget["max_output_tokens"]))
        except ProviderError as exc:
            message = redact_secret(str(exc), key)
            self.usage.fail(usage_id, message,
                            unknown=bool(exc.usage_unknown))
            self.project.events.append(
                run_id, "agent_unavailable",
                {"provider": profile.provider, "error": message[:500]})
            raise type(exc)(message, retryable=exc.retryable,
                            usage_unknown=exc.usage_unknown,
                            retry_after=exc.retry_after,
                            status=exc.status) from exc
        except Exception as exc:  # noqa: BLE001
            message = redact_secret(f"{type(exc).__name__}: {exc}", key)
            self.usage.fail(usage_id, message, unknown=True)
            raise ProviderUnavailable(message) from exc
        self.usage.complete(usage_id, advisory.usage, advisory.request_id)
        run = self.project.db.one("SELECT state FROM runs WHERE id = ?",
                                  (run_id,))
        if run is None or run["state"] == "cancelled":
            raise ProviderUnavailable("the run was cancelled")
        selected_id = None
        if advisory.decision == "select_candidate":
            match = next((candidate for candidate in candidates
                          if candidate["label"] == advisory.candidate), None)
            if match is None:
                self.usage.fail(usage_id, "selected candidate is not eligible")
                raise ProviderInvalidResponse(
                    "provider selected a candidate that is not eligible")
            selected_id = match["id"]
        proposal = self._store_proposal(
            run_id, selected_id, advisory.candidate, profile.provider,
            profile.model, advisory.decision, advisory.explanation,
            advisory.confidence, evidence, usage_id=usage_id)
        self.project.events.append(
            run_id, "agent_summary", {
                "proposal_id": proposal["id"],
                "decision": advisory.decision,
                "candidate": selected_id,
                "label": advisory.candidate,
                "explanation": advisory.explanation[:500],
                "usage": advisory.usage,
                "request_id": advisory.request_id,
            })
        return {
            "proposal": proposal,
            "usage": advisory.usage,
            "decision": advisory.decision,
        }

    def _profile(self, payload: dict, provider_id: str, model: str):
        connection_id = payload.get("connection_id")
        if connection_id:
            return self.project.connections.profile(str(connection_id))
        from ..providers.registry import build_profile
        return build_profile(profile_id=provider_id, provider=provider_id,
                             model=model)

    def _store_proposal(self, run_id, candidate_id, label, provider, model,
                        decision, explanation, confidence, evidence,
                        usage_id=None) -> dict:
        proposal_id = new_id("prop")
        created = utcnow()
        evidence_hash = sha256_json(evidence)
        with self.project.db.transaction() as db:
            run = db.one("SELECT state FROM runs WHERE id = ?", (run_id,))
            if run is None or run["state"] == "cancelled":
                raise ProviderUnavailable("the run was cancelled")
            db.insert("proposals", {
                "id": proposal_id,
                "run_id": run_id,
                "candidate_id": candidate_id,
                "selected_label": label,
                "provider": provider,
                "model": model,
                "decision": decision,
                "explanation": explanation[:4000],
                "confidence": float(confidence),
                "evidence_hash": evidence_hash,
                "usage_id": usage_id,
                "created_at": created,
            })
            append_in_transaction(db, run_id, "proposal_created", {
                "proposal_id": proposal_id,
                "decision": decision,
                "label": label,
            })
        return self.get(proposal_id)

    def get(self, proposal_id: str) -> dict:
        row = self.project.db.one(
            "SELECT p.* FROM proposals p JOIN runs r ON r.id = p.run_id "
            "WHERE p.id = ? AND r.project_id = ?",
            (proposal_id, self.project.project_id))
        if row is None:
            raise NotFound(f"proposal {proposal_id!r} not found")
        return _proposal(row)

    def list(self, run_id: str, *, agent_run_id: str | None = None) -> list[dict]:
        if agent_run_id:
            rows = self.project.db.query(
                "SELECT p.* FROM proposals p JOIN runs r ON r.id = p.run_id "
                "WHERE p.run_id = ? AND r.project_id = ? "
                "AND p.agent_run_id = ? ORDER BY p.created_at",
                (run_id, self.project.project_id, agent_run_id))
        else:
            rows = self.project.db.query(
                "SELECT p.* FROM proposals p JOIN runs r ON r.id = p.run_id "
                "WHERE p.run_id = ? AND r.project_id = ? "
                "ORDER BY p.created_at", (run_id, self.project.project_id))
        return [_proposal(row) for row in rows]

    def test_credentials(self, provider_id: str, model: str,
                         connection_id: str | None = None) -> dict:
        if connection_id:
            return self.project.connections.test(connection_id)
        if provider_id != "openai":
            raise ProviderUnavailable(
                f"provider {provider_id!r} needs a saved connection profile")
        key = self.project.secrets.get(provider_id)
        if not key:
            raise ProviderUnavailable(
                "no API key is configured for this provider")
        provider = self.provider_factory(ProviderConfig(
            provider_id=provider_id, model=model))
        return provider.test_credentials(key)


def _evidence(candidate: dict) -> dict:
    metrics = candidate.get("metrics") or {}
    validation = candidate.get("validation") or {}
    value = {
        "label": candidate["label"],
        "status": candidate.get("status"),
        "checks": validation.get("status"),
        "acceptance_level": validation.get("acceptance_level"),
        "not_checked": list(validation.get("not_checked") or []),
        "risks": list(candidate.get("risks") or []),
        "evidence": candidate.get("evidence"),
        "confidence_note": "AI confidence is not acceptance evidence",
    }
    for field in EVIDENCE_FIELDS:
        if field in metrics and metrics[field] is not None:
            value[field] = metrics[field]
    for key in ("triangles_before", "triangles_after",
                "triangle_reduction", "silhouette_error", "normal_error",
                "uv_error", "bounding_box_error", "material_changes",
                "texture_changes", "hole_edges_delta", "new_uv_seams",
                "draw_calls_estimate"):
        if key in metrics and key not in value:
            value[key] = metrics[key]
    return value


def _proposal(row) -> dict:
    return {
        "id": row["id"],
        "run_id": row["run_id"],
        "candidate_id": row["candidate_id"],
        "selected_label": row["selected_label"],
        "provider": row["provider"],
        "model": row["model"],
        "decision": row["decision"],
        "explanation": row["explanation"],
        "confidence": row["confidence"],
        "evidence_hash": row["evidence_hash"],
        "usage_id": row["usage_id"],
        "agent_run_id": row["agent_run_id"],
        "created_at": row["created_at"],
    }


class AgentRunner:
    """In-process advisory runner. Holds the key in memory only."""

    def __init__(self, *, kind: str, payload: dict, staging: str,
                 on_event, agent_service: AgentService, **_kwargs):
        self.kind = kind
        self.payload = payload
        self.staging = staging
        self.on_event = on_event
        self.agent = agent_service
        self._cancel = threading.Event()

    def request_cancel(self) -> None:
        self._cancel.set()

    def force_terminate(self) -> None:
        self._cancel.set()

    def run(self) -> dict:
        try:
            result = self.agent.rank(self.payload)
            return {"ok": True, "result": result}
        except Exception as exc:  # noqa: BLE001 - becomes an optional failure
            return {"ok": False,
                    "error": f"{type(exc).__name__}: {exc}"}
