"""OpenAI-compatible Chat Completions adapter.

Used for custom endpoints, local servers (Ollama/LM Studio) and hosted
aggregators that implement the documented Chat Completions shape.  Capabilities
are never inferred from a model name: the connection profile states them.
"""

from __future__ import annotations

import json

from .base import (AgentMessage, ConnectionProfile, ModelResponse,
                   ProviderAuthError, ProviderConfig, ProviderError,
                   ProviderInvalidResponse, ProviderRateLimited,
                   ProviderUnavailable, ToolCall, ToolSpec, normalize_usage)
from .http import (auth_headers, decode_json, default_transport,
                   error_message, retry_after)

DEFAULT_HEADERS = {"User-Agent": "CELiteStudio/0.1"}


class OpenAICompatibleProvider:
    def __init__(self, profile: ConnectionProfile | ProviderConfig, *,
                 transport=None, extra_headers: dict | None = None):
        if isinstance(profile, ConnectionProfile):
            self.profile = profile
            self.config = ProviderConfig(
                provider_id=profile.provider, model=profile.model,
                endpoint=profile.base_url,
                models_endpoint=_models_endpoint(profile.base_url),
                max_output_tokens=(
                    profile.capabilities.max_output_tokens or 1200),
                vision=profile.capabilities.images,
                profile_id=profile.id,
                capabilities=profile.capabilities,
                headers={**DEFAULT_HEADERS, **profile.extra_headers,
                         **(extra_headers or {})},
                allow_http_local=profile.allow_http_local)
        else:
            self.profile = None
            self.config = profile
        self.transport = transport or default_transport

    def test_credentials(self, api_key: str | None) -> dict:
        if not self.config.model:
            raise ProviderAuthError("a model id is required")
        response = self._send(self.config.models_endpoint, api_key, None)
        status = response["status"]
        if status in (401, 403):
            raise ProviderAuthError("the provider rejected the API key",
                                    status=status)
        if status == 429:
            raise ProviderRateLimited("provider rate limit", retryable=True,
                                      status=status)
        if status in (404, 405):
            return {"ok": True, "model": self.config.model, "listed": False,
                    "models": [],
                    "note": "the endpoint has no model-list API; the manual "
                            "model id is accepted"}
        if status >= 400:
            raise ProviderUnavailable(
                f"provider returned HTTP {status}", retryable=status >= 500,
                status=status)
        models = _models(response.get("body"))
        if models and self.config.model not in models:
            # A missing model-list entry is not proof of failure for local
            # servers, but it is useful information for the caller.
            return {"ok": True, "model": self.config.model,
                    "listed": False, "models": models[:50]}
        return {"ok": True, "model": self.config.model, "listed": bool(models),
                "models": models[:50]}

    def list_models(self, api_key: str | None) -> list[dict]:
        response = self._send(self.config.models_endpoint, api_key, None)
        if response["status"] >= 400:
            return []
        payload = decode_json(response.get("body"))
        return [{"id": item.get("id"), "name": item.get("id")}
                for item in payload.get("data") or [] if item.get("id")]

    def generate(self, messages: list[AgentMessage],
                 tools: list[ToolSpec], *, max_output_tokens: int,
                 model: str | None = None,
                 api_key: str | None = None) -> ModelResponse:
        model = model or self.config.model
        if not model:
            raise ProviderAuthError("a model id is required")
        if tools and not (self.config.capabilities and
                          self.config.capabilities.tool_calls):
            raise ProviderError(
                "this connection does not declare native tool calling")
        body_value = {
            "model": model,
            "messages": _messages(messages),
            "max_tokens": int(max_output_tokens),
        }
        if tools:
            body_value["tools"] = [{
                "type": "function",
                "function": {
                    "name": spec.name,
                    "description": spec.description,
                    "parameters": spec.parameters,
                },
            } for spec in tools]
            body_value["tool_choice"] = "auto"
        body = json.dumps(body_value, ensure_ascii=False).encode("utf-8")
        response = self._send(self.config.endpoint, api_key, body)
        status = response["status"]
        if status in (401, 403):
            raise ProviderAuthError("the provider rejected the API key",
                                    status=status)
        if status == 429:
            raise ProviderRateLimited(
                "provider rate limit", retryable=True,
                retry_after=retry_after(response["headers"]), status=status)
        if status >= 400:
            message = error_message(response.get("body"), api_key)
            raise ProviderUnavailable(
                f"provider returned HTTP {status}"
                + (f": {message}" if message else ""),
                retryable=status >= 500 or status in (408, 409), status=status)
        payload = decode_json(response.get("body"))
        choices = payload.get("choices") or []
        if not choices:
            raise ProviderInvalidResponse(
                "provider returned no choices", usage_unknown=True,
                status=status)
        choice = choices[0] or {}
        message = choice.get("message") or {}
        text = message.get("content")
        if isinstance(text, list):
            text = "".join(str(part.get("text") or "")
                           for part in text if isinstance(part, dict))
        calls: list[ToolCall] = []
        for index, call in enumerate(message.get("tool_calls") or []):
            function = call.get("function") or {}
            name = function.get("name")
            if not isinstance(name, str) or not name:
                raise ProviderInvalidResponse(
                    "provider returned a tool call without a name",
                    usage_unknown=True, status=status)
            arguments = function.get("arguments")
            if isinstance(arguments, dict):
                parsed = arguments
            else:
                try:
                    parsed = json.loads(arguments or "{}")
                except json.JSONDecodeError as exc:
                    raise ProviderInvalidResponse(
                        "provider returned invalid tool arguments",
                        usage_unknown=True, status=status) from exc
            if not isinstance(parsed, dict):
                raise ProviderInvalidResponse(
                    "provider tool arguments are not an object",
                    usage_unknown=True, status=status)
            calls.append(ToolCall(
                id=str(call.get("id") or f"call_{index}"), name=name,
                arguments=parsed))
        raw_usage = payload.get("usage") or {}
        usage = normalize_usage({
            "input_tokens": raw_usage.get("prompt_tokens"),
            "output_tokens": raw_usage.get("completion_tokens"),
            "total_tokens": raw_usage.get("total_tokens"),
            "cached_tokens": (raw_usage.get("prompt_tokens_details") or {}).get(
                "cached_tokens"),
            "reasoning_tokens": (
                raw_usage.get("completion_tokens_details") or {}).get(
                    "reasoning_tokens"),
        })
        return ModelResponse(
            text=str(text or "").strip(), tool_calls=calls, usage=usage,
            request_id=response["headers"].get("x-request-id"),
            finish_reason=choice.get("finish_reason"), raw=payload)

    def _send(self, url: str, api_key: str | None, body: bytes | None):
        headers = auth_headers(api_key, extra=self.config.headers)
        return self.transport(url, headers, body, self.config.timeout_s,
                              self.config.max_response_bytes)


def _messages(messages: list[AgentMessage]) -> list[dict]:
    converted: list[dict] = []
    for message in messages:
        if message.role == "tool":
            converted.append({
                "role": "tool",
                "tool_call_id": message.tool_call_id or message.name or "",
                "content": message.text,
            })
            continue
        if message.role == "assistant":
            value: dict = {"role": "assistant",
                           "content": message.text or None}
            if message.tool_calls:
                value["tool_calls"] = [{
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": json.dumps(call.arguments,
                                                sort_keys=True),
                    },
                } for call in message.tool_calls]
            converted.append(value)
            continue
        if message.role == "system":
            converted.append({"role": "system", "content": message.text})
            continue
        if message.images:
            content: list[dict] = []
            if message.text:
                content.append({"type": "text", "text": message.text})
            for image in message.images:
                content.append({
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:{image.media_type};base64,{image.data}",
                    },
                })
            converted.append({"role": "user", "content": content})
        else:
            converted.append({"role": "user", "content": message.text})
    return converted


def _models_endpoint(base: str) -> str:
    text = base.rstrip("/")
    if text.endswith("/chat/completions"):
        return text[:-len("/chat/completions")] + "/models"
    if text.endswith("/completions"):
        return text[:-len("/completions")] + "/models"
    return text + "/models"


def _models(payload: bytes | None) -> list[str]:
    if not payload:
        return []
    try:
        value = json.loads(payload.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        return []
    data = value.get("data") if isinstance(value, dict) else None
    if not isinstance(data, list):
        return []
    return [str(item.get("id")) for item in data
            if isinstance(item, dict) and item.get("id")]
