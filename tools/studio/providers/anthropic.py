"""Anthropic Messages API adapter (native tools and images).

Verified against the public Messages API shape on 2026-11-13.  Authentication
is the API key header (``x-api-key``); subscription login is not implemented
because Anthropic's Agent SDK documentation requires prior approval to provide
claude.ai login/rate limits to a third-party product.
"""

from __future__ import annotations

import json

from .base import (AgentMessage, ConnectionProfile, ModelResponse,
                   ProviderAuthError, ProviderConfig, ProviderError,
                   ProviderInvalidResponse, ProviderRateLimited,
                   ProviderUnavailable, ToolCall, ToolSpec, normalize_usage)
from .http import (auth_headers, decode_json, default_transport,
                   error_message, retry_after, validate_endpoint)

API_VERSION = "2023-06-01"


class AnthropicMessagesProvider:
    def __init__(self, profile: ConnectionProfile | ProviderConfig, *,
                 transport=None):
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
                allow_http_local=profile.allow_http_local)
        else:
            self.profile = None
            self.config = profile
        self.transport = transport or default_transport

    def test_credentials(self, api_key: str | None) -> dict:
        if not self.config.model:
            raise ProviderAuthError("a model id is required")
        url = f"{self.config.models_endpoint.rstrip('/')}/{self.config.model}"
        response = self._send(url, api_key, None)
        status = response["status"]
        if status in (401, 403):
            raise ProviderAuthError("the provider rejected the API key",
                                    status=status)
        if status == 404:
            raise ProviderAuthError(
                "the provider did not recognise the configured model",
                status=status)
        if status == 429:
            raise ProviderRateLimited("provider rate limit", retryable=True,
                                      status=status)
        if status >= 400:
            raise ProviderUnavailable(
                f"provider returned HTTP {status}", retryable=status >= 500,
                status=status)
        return {"ok": True, "model": self.config.model}

    def list_models(self, api_key: str | None) -> list[dict]:
        response = self._send(self.config.models_endpoint, api_key, None)
        if response["status"] >= 400:
            return []
        payload = decode_json(response.get("body"))
        return [{"id": item.get("id"), "name": item.get("display_name")}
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
        system, converted = _messages(messages)
        body_value = {
            "model": model,
            "max_tokens": int(max_output_tokens),
            "messages": converted,
        }
        if system:
            body_value["system"] = system
        if tools:
            body_value["tools"] = [{
                "name": spec.name,
                "description": spec.description,
                "input_schema": spec.parameters,
            } for spec in tools]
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
        texts: list[str] = []
        calls: list[ToolCall] = []
        for block in payload.get("content") or []:
            block_type = block.get("type")
            if block_type == "text":
                texts.append(str(block.get("text") or ""))
            elif block_type == "tool_use":
                name = block.get("name")
                if not isinstance(name, str) or not name:
                    raise ProviderInvalidResponse(
                        "provider returned a tool call without a name",
                        usage_unknown=True, status=status)
                arguments = block.get("input") or {}
                if not isinstance(arguments, dict):
                    raise ProviderInvalidResponse(
                        "provider tool input is not an object",
                        usage_unknown=True, status=status)
                calls.append(ToolCall(id=str(block.get("id") or ""),
                                      name=name, arguments=arguments))
        raw_usage = payload.get("usage") or {}
        usage = normalize_usage({
            "input_tokens": raw_usage.get("input_tokens"),
            "output_tokens": raw_usage.get("output_tokens"),
            "cached_tokens": raw_usage.get("cache_read_input_tokens"),
        })
        return ModelResponse(
            text="".join(texts).strip(), tool_calls=calls, usage=usage,
            request_id=response["headers"].get("request-id"),
            finish_reason=payload.get("stop_reason"), raw=payload)

    def _send(self, url: str, api_key: str | None, body: bytes | None):
        headers = auth_headers(api_key, scheme="", extra={
            "x-api-key": api_key or "",
            "anthropic-version": API_VERSION,
            **self.config.headers,
        })
        # ``auth_headers`` would add an empty "Bearer " header; remove it.
        headers.pop("Authorization", None)
        return self.transport(url, headers, body, self.config.timeout_s,
                              self.config.max_response_bytes)


def _messages(messages: list[AgentMessage]) -> tuple[str, list[dict]]:
    system_parts: list[str] = []
    converted: list[dict] = []
    for message in messages:
        if message.role == "system":
            if message.text:
                system_parts.append(message.text)
            continue
        if message.role == "tool":
            converted.append({
                "role": "user",
                "content": [{
                    "type": "tool_result",
                    "tool_use_id": message.tool_call_id or message.name or "",
                    "content": message.text,
                }],
            })
            continue
        if message.role == "assistant":
            content: list[dict] = []
            if message.text:
                content.append({"type": "text", "text": message.text})
            for call in message.tool_calls:
                content.append({
                    "type": "tool_use", "id": call.id, "name": call.name,
                    "input": call.arguments,
                })
            if content:
                converted.append({"role": "assistant", "content": content})
            continue
        content = []
        if message.text:
            content.append({"type": "text", "text": message.text})
        for image in message.images:
            content.append({
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": image.media_type,
                    "data": image.data,
                },
            })
        if content:
            converted.append({"role": "user", "content": content})
    return "\n\n".join(system_parts), converted


def _models_endpoint(base: str) -> str:
    text = base.rstrip("/")
    if text.endswith("/messages"):
        return text[:-len("/messages")] + "/models"
    return text + "/models"
