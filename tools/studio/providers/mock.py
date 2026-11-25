"""Scripted provider used by the automated tests and the offline demo.

It is deliberately not registered as a user-selectable provider.  A scripted
run is labelled ``mock`` in the database and in the UI; it is never presented as
a live provider result.
"""

from __future__ import annotations

import json

from .base import (AgentMessage, ConnectionProfile, ModelCapabilities,
                   ModelResponse, ToolCall, ToolSpec, normalize_usage)


class ScriptedProvider:
    """A provider whose next response is chosen by a Python callable.

    ``policy(messages, tools, call_index)`` returns ``ModelResponse``.  The
    provider records every call so tests can assert what was actually sent,
    including image payloads.
    """

    is_mock = True

    def __init__(self, profile: ConnectionProfile, policy, *,
                 usage: dict | None = None):
        self.profile = profile
        self.policy = policy
        self.usage = usage or {"input_tokens": 100, "output_tokens": 20,
                               "total_tokens": 120}
        self.calls: list[dict] = []

    def generate(self, messages: list[AgentMessage],
                 tools: list[ToolSpec], *, max_output_tokens: int,
                 model: str | None = None,
                 api_key: str | None = None) -> ModelResponse:
        self.calls.append({
            "messages": [message.to_dict(include_image_data=False)
                         for message in messages],
            "images": sum(len(message.images) for message in messages),
            "tools": [spec.name for spec in tools],
            "model": model or self.profile.model,
        })
        response = self.policy(messages, tools, len(self.calls) - 1)
        if not isinstance(response, ModelResponse):
            raise TypeError("scripted policy must return ModelResponse")
        if not response.usage:
            response.usage = normalize_usage(self.usage)
        return response

    def test_credentials(self, api_key: str | None) -> dict:
        return {"ok": True, "model": self.profile.model, "mock": True}

    def list_models(self, api_key: str | None) -> list[dict]:
        return [{"id": self.profile.model or "mock-model", "name": "mock"}]


def mock_profile(*, model: str = "mock-vision-1") -> ConnectionProfile:
    return ConnectionProfile(
        id="mock", provider="mock", protocol="mock",
        base_url="mock://local", auth_kind="none", model=model,
        capabilities=ModelCapabilities(
            images=True, tool_calls=True, structured_output=True,
            streaming=False, cancellation=True, source="test fixture"),
        label="Scripted test provider")


def _result(messages: list[AgentMessage], tool: str) -> dict | None:
    for message in reversed(messages):
        if message.role == "tool" and message.name == tool:
            try:
                value = json.loads(message.text)
            except (TypeError, json.JSONDecodeError):
                return None
            return value.get("result") if isinstance(value, dict) else None
    return None


def _call(name: str, arguments: dict, index: int = 0) -> ModelResponse:
    return ModelResponse(
        text="", tool_calls=[ToolCall(id=f"mock_call_{index}_{name}",
                                      name=name, arguments=arguments)],
        usage=normalize_usage({"input_tokens": 100, "output_tokens": 20,
                               "total_tokens": 120}),
        request_id=f"mock_req_{index}", finish_reason="tool_calls")


def iterative_policy(messages: list[AgentMessage], tools: list[ToolSpec],
                     index: int) -> ModelResponse:
    """Two real experiments whose next step depends on measured evidence.

    1. inspect the asset;
    2. build a 0.6 candidate;
    3. if checks passed, build a 0.4 candidate (a second experiment);
       otherwise preserve;
    4. select the candidate with the larger measured reduction.
    """
    inspected = _result(messages, "inspect_asset")
    if inspected is None:
        return _call("inspect_asset", {}, index)
    builds = [message for message in messages
              if message.role == "tool" and message.name == "build_candidate"]
    if not builds:
        return _call("build_candidate",
                     {"ratio": 0.6, "weight_scale": 1.0,
                      "reason": "start with a conservative simplification"},
                     index)
    first = _result(messages, "build_candidate") or {}
    first_candidate = first.get("candidate") or {}
    first_validation = (first_candidate.get("validation") or {}).get("status")
    if first_validation != "passed":
        return _call("propose_result", {
            "decision": "preserve",
            "explanation": "the first candidate failed independent checks",
        }, index)
    if len(builds) == 1:
        reduction = float(first_candidate.get("metrics", {}).get(
            "triangle_reduction") or 0.0)
        if reduction < 0.5:
            return _call("build_candidate", {
                "ratio": 0.4, "weight_scale": 1.0,
                "reason": "the first reduction was below the goal; try a "
                          "stronger simplification",
            }, index)
        return _call("propose_result", {
            "decision": "select_candidate",
            "candidate_id": first_candidate.get("id"),
            "explanation": "the first candidate met the measured goal",
        }, index)
    second = _result(messages, "build_candidate") or {}
    second_candidate = second.get("candidate") or {}
    candidates = [first_candidate, second_candidate]
    passed = [candidate for candidate in candidates
              if (candidate.get("validation") or {}).get("status") == "passed"]
    if not passed:
        return _call("propose_result", {
            "decision": "preserve",
            "explanation": "no candidate passed independent checks",
        }, index)
    best = max(passed, key=lambda candidate: float(
        candidate.get("metrics", {}).get("triangle_reduction") or 0.0))
    return _call("propose_result", {
        "decision": "select_candidate",
        "candidate_id": best.get("id"),
        "explanation": "selected the passing candidate with the larger "
                       "measured triangle reduction",
    }, index)
