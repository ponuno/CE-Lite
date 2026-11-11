"""Provider-neutral AI bridge for the location GUI.

Reuses ``tools/author/providers.py``.  The bridge builds portable evidence,
calls the provider, validates the response with ``tools/author/schemas.py``,
records provenance and falls back to a deterministic decision on failure.
Provider failure never applies a partial response and never changes a recipe.

Remote providers receive metrics and relative identifiers only.  Renders and
textures are sent only to local providers or shown to a human reviewer.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from typing import Any

from .. import LOCATION_VERSION
from ..agent_api import (build_agent_request, comment_cuts_request,
                         decision_record, fallback_decision,
                         validate_agent_response, validate_comments)
from ..util import canonical_json, read_json, sha256_json, write_json

BRIDGE_VERSION = "1"
TERMINAL_STATUSES = ("accepted", "needs_review", "rejected")


class BridgeError(RuntimeError):
    pass


def _author_modules():
    try:
        from author import providers as providers_mod  # type: ignore
        from author import schemas as schemas_mod  # type: ignore
        return providers_mod, schemas_mod
    except Exception:  # noqa: BLE001
        tools = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))
        if tools not in sys.path:
            sys.path.insert(0, tools)
        from author import providers as providers_mod  # type: ignore
        from author import schemas as schemas_mod  # type: ignore
        return providers_mod, schemas_mod


@dataclass
class BridgeConfig:
    kind: str = "null"
    name: str = "null"
    model: str = "deterministic"
    endpoint: str = ""
    command: list[str] = field(default_factory=list)
    timeout_s: float = 30.0
    max_retries: int = 1
    api_key_env: str = ""
    allow_renders: bool = False
    prompt_version: str = "locopt-agent-v1"

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "name": self.name,
            "model": self.model,
            "endpoint": self.endpoint,
            "command": list(self.command),
            "timeout_s": self.timeout_s,
            "max_retries": self.max_retries,
            "api_key_env": self.api_key_env,
            "allow_renders": self.allow_renders,
            "prompt_version": self.prompt_version,
        }


def config_from_dict(value: dict) -> BridgeConfig:
    value = value or {}
    return BridgeConfig(
        kind=str(value.get("kind") or "null"),
        name=str(value.get("name") or value.get("kind") or "null"),
        model=str(value.get("model") or "deterministic"),
        endpoint=str(value.get("endpoint") or ""),
        command=[str(item) for item in value.get("command") or []],
        timeout_s=float(value.get("timeout_s") or 30.0),
        max_retries=int(value.get("max_retries") or 1),
        api_key_env=str(value.get("api_key_env") or ""),
        allow_renders=bool(value.get("allow_renders")),
        prompt_version=str(value.get("prompt_version") or "locopt-agent-v1"),
    )


def config_from_env() -> BridgeConfig:
    return BridgeConfig(
        kind=os.environ.get("LOCOPT_PROVIDER", "null"),
        name=os.environ.get("LOCOPT_PROVIDER_NAME",
                            os.environ.get("LOCOPT_PROVIDER", "null")),
        model=os.environ.get("LOCOPT_MODEL", "deterministic"),
        endpoint=os.environ.get("LOCOPT_ENDPOINT", ""),
        command=[item for item in os.environ.get(
            "LOCOPT_PROVIDER_COMMAND", "").split("\x1f") if item],
        timeout_s=float(os.environ.get("LOCOPT_TIMEOUT", "30") or 30),
        max_retries=int(os.environ.get("LOCOPT_RETRIES", "1") or 1),
        api_key_env=os.environ.get("LOCOPT_API_KEY_ENV", ""),
        allow_renders=os.environ.get("LOCOPT_ALLOW_RENDERS", "") == "1",
    )


def _provider_config(config: BridgeConfig):
    providers_mod, _schemas = _author_modules()
    return providers_mod.ProviderConfig(
        name=config.name,
        model=config.model,
        kind=config.kind,
        endpoint=config.endpoint,
        command=list(config.command),
        timeout_s=config.timeout_s,
        max_retries=config.max_retries,
        prompt_version=config.prompt_version,
        api_key_env=config.api_key_env,
    )


def _strip_absolute(value: Any) -> Any:
    if isinstance(value, str):
        text = value.replace("\\", "/")
        if len(text) > 1 and text[1] == ":":
            return os.path.basename(text)
        if text.startswith("/") and not text.startswith("//"):
            return text.rsplit("/", 1)[-1]
        return value
    if isinstance(value, dict):
        return {key: _strip_absolute(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_strip_absolute(item) for item in value]
    return value


def redact_request(request: dict, *, remote: bool,
                   allow_renders: bool) -> dict:
    """Strip absolute paths and, for remote providers, render evidence."""
    value = _strip_absolute(json.loads(json.dumps(request)))
    if remote and not allow_renders:
        value["views"] = []
        for candidate in value.get("candidates") or []:
            candidate["views"] = []
        constraints = value.get("constraints") or {}
        profiling = constraints.get("profiling")
        if isinstance(profiling, dict):
            # Keep measured metrics, drop history arrays and artifact paths.
            profiling.pop("history", None)
            artifacts = profiling.get("artifacts")
            if isinstance(artifacts, dict):
                profiling["artifacts"] = {
                    key: value for key, value in artifacts.items()
                    if key in ("views", "events")
                }
                if isinstance(profiling["artifacts"].get("views"), list):
                    profiling["artifacts"]["views"] = []
        constraints.pop("renders", None)
    return value


class AgentBridge:
    def __init__(self, config: BridgeConfig | None = None, *,
                 responses: dict | None = None,
                 log_dir: str | None = None):
        self.config = config or config_from_env()
        self.responses = responses or {}
        self.log_dir = os.path.abspath(log_dir) if log_dir else ""
        self._providers = _author_modules()[0]
        self._agent = self._make_agent()
        self._calls: list[dict] = []
        if self.log_dir:
            os.makedirs(self.log_dir, exist_ok=True)

    @property
    def remote(self) -> bool:
        return self.config.kind in ("http", "jsonl")

    def _make_agent(self):
        provider_config = _provider_config(self.config)
        return self._providers.provider_from_config(
            provider_config, responses=self.responses)

    def _log_call(self, record: dict) -> None:
        self._calls.append(record)
        if self.log_dir:
            path = os.path.join(self.log_dir, "ai_calls.jsonl")
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(canonical_json(record) + "\n")

    def plan(self, *, location_report: dict, candidates: dict,
             profiling: dict | None = None,
             constraints: dict | None = None,
             operation: str = "plan_location") -> dict:
        view = build_agent_request(
            location_report=location_report, candidates=candidates,
            profiling=profiling, constraints=constraints)
        request = redact_request(view["request"], remote=self.remote,
                                 allow_renders=self.config.allow_renders)
        prompt_hash = sha256_json({"operation": operation, "request": request})
        record = {
            "operation": operation,
            "provider": {"name": self.config.name,
                         "model": self.config.model},
            "prompt_hash": prompt_hash,
            "request_views": len(request.get("views") or []),
            "remote": self.remote,
            "status": "pending",
        }
        try:
            agent_client = self._providers.AgentClient(
                self._agent, require_eligible_candidates=True)
            call = agent_client.call(operation, request)
        except Exception as exc:  # noqa: BLE001 - provider boundary
            record.update({"status": "failed",
                           "error": f"{type(exc).__name__}: {exc}"})
            self._log_call(record)
            fallback = fallback_decision(
                candidates, reason="provider failed; deterministic fallback")
            return {
                "status": "needs_review",
                "applied": False,
                "response": fallback,
                "provenance": record,
                "validation": {"status": "failed",
                               "errors": [record["error"]]},
            }
        record["attempts"] = call.attempts
        record["request_sha256"] = call.request_sha256
        record["response_sha256"] = call.response_sha256
        if not call.ok:
            record.update({
                "status": "failed",
                "error": call.error,
                "errors": list(call.errors),
            })
            self._log_call(record)
            fallback = fallback_decision(
                candidates,
                reason="provider response rejected; deterministic fallback")
            return {
                "status": "needs_review",
                "applied": False,
                "response": fallback,
                "provenance": record,
                "validation": {"status": "failed",
                               "errors": list(call.errors)},
            }
        validation = validate_agent_response(call.response, request)
        decision = decision_record(
            call.response, request,
            provider={"name": self.config.name,
                      "model": self.config.model})
        if validation["status"] != "passed":
            record.update({"status": "rejected",
                           "errors": validation["errors"]})
            self._log_call(record)
            return {
                "status": "rejected",
                "applied": False,
                "response": call.response,
                "provenance": record,
                "validation": validation,
                "decision": decision,
            }
        record.update({
            "status": "accepted",
            "confidence": decision.get("confidence"),
            "decision": decision.get("decision"),
            "candidate_id": decision.get("candidate_id"),
            "requires_human_review": decision.get(
                "requires_human_review"),
        })
        self._log_call(record)
        status = "needs_review" if decision.get("requires_human_review") \
            else "accepted"
        return {
            "status": status,
            "applied": False,  # a human or the deterministic core applies it
            "response": call.response,
            "decision": decision,
            "provenance": record,
            "validation": validation,
        }

    def comment(self, summary: dict) -> dict:
        payload = comment_cuts_request(summary)
        prompt_hash = sha256_json(payload)
        record = {
            "operation": "comment_cuts",
            "provider": {"name": self.config.name,
                         "model": self.config.model},
            "prompt_hash": prompt_hash,
            "remote": self.remote,
            "status": "pending",
        }
        try:
            response = self._agent._call("comment_cuts", payload)
        except Exception as exc:  # noqa: BLE001
            record.update({"status": "unavailable",
                           "error": f"{type(exc).__name__}: {exc}"})
            self._log_call(record)
            return {"status": "unavailable", "comments": [],
                    "provenance": record}
        record["response_sha256"] = sha256_json(response)
        comments = response.get("comments") if isinstance(response, dict) \
            else None
        validation = validate_comments(summary, comments or [])
        if validation["status"] != "passed":
            record.update({"status": "rejected",
                           "errors": validation["errors"]})
            self._log_call(record)
            return {"status": "rejected", "comments": [],
                    "provenance": record, "validation": validation}
        commentary = {
            "summary": str(response.get("summary") or ""),
            "provider": {"name": self.config.name,
                         "model": self.config.model},
        }
        record.update({"status": "accepted",
                       "comments": len(comments),
                       "summary": commentary["summary"]})
        self._log_call(record)
        return {"status": "accepted", "comments": comments,
                "commentary": commentary, "provenance": record,
                "validation": validation}

    def history(self) -> list[dict]:
        return list(self._calls)

    def provenance(self) -> dict:
        return {
            "bridge_version": BRIDGE_VERSION,
            "tool_version": LOCATION_VERSION,
            "config": self.config.to_dict(),
            "calls": len(self._calls),
            "last": self._calls[-1] if self._calls else None,
        }
