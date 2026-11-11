"""Provider-neutral AI adapters.

The authoring core talks to ``RecipeAgent`` implementations through one strict
request/response contract.  Adapters may use JSON-lines, HTTP or a static test
transport.  They never receive source binaries unless the caller explicitly
builds such a request, and a bad response is rejected as a whole: no partial
AI response is ever applied.
"""

from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from .schemas import (AuthorSchemaError, canonical_json, has_absolute_path,
                      sha256_json, validate_request, validate_response)


class ProviderError(RuntimeError):
    pass


class ProviderUnavailable(ProviderError):
    pass


@dataclass
class ProviderConfig:
    name: str = "null"
    model: str = ""
    kind: str = "null"
    endpoint: str = ""
    command: list[str] = field(default_factory=list)
    timeout_s: float = 30.0
    max_retries: int = 1
    prompt_version: str = "recipe-agent-v1"
    retry_on_validation_error: bool = False
    api_key_env: str = ""
    extra_headers: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "model": self.model,
            "kind": self.kind,
            "endpoint": self.endpoint,
            "timeout_s": self.timeout_s,
            "max_retries": self.max_retries,
            "prompt_version": self.prompt_version,
            "retry_on_validation_error": self.retry_on_validation_error,
        }


class RecipeAgent:
    """Provider-neutral interface: classify/rank/annotate/review."""

    config: ProviderConfig

    def classify(self, request: dict) -> dict:
        return self._call("classify", request)

    def rank_candidates(self, request: dict) -> dict:
        return self._call("rank_candidates", request)

    def annotate_regions(self, request: dict) -> dict:
        return self._call("annotate_regions", request)

    def review_validation(self, request: dict) -> dict:
        return self._call("review_validation", request)

    def _call(self, operation: str, request: dict) -> dict:
        raise NotImplementedError

    def close(self) -> None:
        return None


def _envelope(operation: str, request: dict) -> dict:
    return {"operation": operation, "request": request}


class NullProvider(RecipeAgent):
    """Deterministic-only mode: no provider is configured or reachable."""

    def __init__(self, config: ProviderConfig | None = None):
        self.config = config or ProviderConfig(name="null", kind="null",
                                               model="deterministic")

    def _call(self, operation: str, request: dict) -> dict:
        raise ProviderUnavailable("no AI provider configured; deterministic "
                                  "candidates remain available")


class JsonlProvider(RecipeAgent):
    """One JSON line in, one JSON line out, via a local command."""

    def __init__(self, config: ProviderConfig):
        if not config.command:
            raise ValueError("jsonl provider needs a command")
        self.config = config

    def _call(self, operation: str, request: dict) -> dict:
        payload = json.dumps(_envelope(operation, request), ensure_ascii=False)
        try:
            completed = subprocess.run(
                list(self.config.command), input=payload + "\n",
                text=True, capture_output=True, timeout=self.config.timeout_s,
                check=False)
        except FileNotFoundError as exc:
            raise ProviderUnavailable(f"provider command not found: {exc}") \
                from exc
        except subprocess.TimeoutExpired as exc:
            raise ProviderError(
                f"provider timed out after {self.config.timeout_s}s") from exc
        if completed.returncode != 0:
            raise ProviderError(
                f"provider exited {completed.returncode}: "
                f"{completed.stderr.strip()[:400]}")
        lines = [line for line in completed.stdout.splitlines() if line.strip()]
        if not lines:
            raise ProviderError("provider produced no JSON line")
        try:
            return json.loads(lines[-1])
        except json.JSONDecodeError as exc:
            raise ProviderError(f"provider returned invalid JSON: {exc}") \
                from exc


class HttpProvider(RecipeAgent):
    """Minimal provider-neutral HTTP JSON adapter."""

    def __init__(self, config: ProviderConfig):
        if not config.endpoint:
            raise ValueError("http provider needs an endpoint")
        self.config = config

    def _call(self, operation: str, request: dict) -> dict:
        body = json.dumps(_envelope(operation, request),
                          ensure_ascii=False).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        headers.update(self.config.extra_headers or {})
        if self.config.api_key_env:
            key = os.environ.get(self.config.api_key_env, "")
            if key:
                headers["Authorization"] = f"Bearer {key}"
        http_request = urllib.request.Request(
            self.config.endpoint, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(
                    http_request, timeout=self.config.timeout_s) as response:
                raw = response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            raise ProviderError(
                f"provider HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise ProviderError(f"provider request failed: {exc}") from exc
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ProviderError(f"provider returned invalid JSON: {exc}") \
                from exc


class StaticProvider(RecipeAgent):
    """Deterministic test/offline transport.

    ``responses`` maps an operation to a response dict (or callable taking the
    request).  This is what the fixture suite and CLI dry-runs use; it is not a
    vendor adapter.
    """

    def __init__(self, responses: dict, config: ProviderConfig | None = None):
        self.responses = dict(responses or {})
        self.config = config or ProviderConfig(
            name="static", kind="static", model="static-fixture")

    def _call(self, operation: str, request: dict) -> dict:
        value = self.responses.get(operation)
        if callable(value):
            return value(request)
        if isinstance(value, dict):
            return dict(value)
        raise ProviderUnavailable(
            f"static provider has no response for {operation!r}")


def provider_from_config(config: ProviderConfig,
                         responses: dict | None = None) -> RecipeAgent:
    kind = str(config.kind or "null").lower()
    if kind == "null":
        return NullProvider(config)
    if kind == "jsonl":
        return JsonlProvider(config)
    if kind == "http":
        return HttpProvider(config)
    if kind == "static":
        return StaticProvider(responses or {}, config)
    raise ValueError(f"unknown provider kind {config.kind!r}")


@dataclass
class AgentCall:
    ok: bool
    operation: str
    provider: str = ""
    model: str = ""
    prompt_version: str = ""
    request_sha256: str = ""
    response_sha256: str = ""
    response: dict | None = None
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    attempts: int = 0
    error: str = ""

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "operation": self.operation,
            "provider": self.provider,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "request_sha256": self.request_sha256,
            "response_sha256": self.response_sha256,
            "response": self.response,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
            "attempts": self.attempts,
            "error": self.error,
        }


class AgentClient:
    """Strict, retrying client around a ``RecipeAgent``."""

    def __init__(self, agent: RecipeAgent, *,
                 require_eligible_candidates: bool = True):
        self.agent = agent
        self.require_eligible_candidates = require_eligible_candidates

    def call(self, operation: str, request: dict) -> AgentCall:
        config = self.agent.config
        request_report = validate_request(request)
        request_sha = sha256_json(_envelope(operation, request))
        call = AgentCall(
            ok=False, operation=operation, provider=config.name,
            model=config.model, prompt_version=config.prompt_version,
            request_sha256=request_sha)
        if request_report["errors"]:
            call.errors = list(request_report["errors"])
            call.error = "request failed schema validation"
            return call
        if has_absolute_path(request):
            call.errors = ["request contains an absolute path; rerun "
                           "inspection with portable evidence"]
            call.error = "request contains an absolute path; request is not " \
                         "portable"
            return call

        max_attempts = max(1, int(config.max_retries) + 1)
        last_error = ""
        for attempt in range(1, max_attempts + 1):
            call.attempts = attempt
            try:
                response = self.agent._call(operation, request)
            except ProviderUnavailable as exc:
                call.error = str(exc)
                call.errors = [str(exc)]
                return call
            except ProviderError as exc:
                last_error = str(exc)
                if attempt < max_attempts:
                    continue
                call.error = last_error
                call.errors = [last_error]
                return call
            call.response_sha256 = sha256_json(response)
            report = validate_response(response, request, strict=True)
            if report["errors"]:
                last_error = "; ".join(report["errors"])
                if config.retry_on_validation_error and attempt < max_attempts:
                    continue
                call.error = "provider response failed schema validation"
                call.errors = list(report["errors"])
                return call
            selection_error = self._selection_error(response, request)
            if selection_error:
                call.error = selection_error
                call.errors = [selection_error]
                return call
            call.ok = True
            call.response = response
            call.warnings = list(report["warnings"])
            return call
        call.error = last_error or "provider failed"
        call.errors = [call.error]
        return call

    def _selection_error(self, response: dict, request: dict) -> str:
        if response.get("decision") != "select_candidate":
            return ""
        cid = response.get("candidate_id")
        candidates = {
            candidate.get("candidate_id"): candidate
            for candidate in request.get("candidates") or []
            if isinstance(candidate, dict)
        }
        candidate = candidates.get(cid)
        if candidate is None:
            return f"candidate {cid!r} is not in the request"
        if self.require_eligible_candidates:
            status = candidate.get("status")
            if status not in ("validated", "eligible"):
                return (f"candidate {cid!r} failed deterministic hard gates "
                        f"(status {status!r}); AI cannot promote it")
            gates = candidate.get("hard_gates")
            if isinstance(gates, dict) and not all(gates.values()):
                return f"candidate {cid!r} has a failed hard gate"
        return ""


def load_responses(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise AuthorSchemaError("response file must contain an object")
    if "response_version" in value:
        # A single response file is a convenience for one decision type.
        return {"rank_candidates": value}
    return value


def write_call_log(call: AgentCall, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(canonical_json(call.to_dict()) + "\n")
    return path
