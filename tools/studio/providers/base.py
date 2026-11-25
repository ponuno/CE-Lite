"""Provider-neutral AI contracts for the studio.

The studio asks a provider for either an advisory decision over already-built
candidates or a bounded agent action.  A provider never receives shell access,
arbitrary file paths, or the ability to approve/export anything.

The contracts in this module are deliberately small and versioned.  Adapters
hide provider-specific JSON; the orchestrator only sees ``AgentMessage``,
``ToolCall`` and ``ModelResponse`` objects.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

CONTRACT_VERSION = 1


class ProviderError(RuntimeError):
    """A provider call failed. The deterministic run must still complete."""

    def __init__(self, message: str, *, retryable: bool = False,
                 usage_unknown: bool = False, retry_after: float | None = None,
                 status: int | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.usage_unknown = usage_unknown
        self.retry_after = retry_after
        self.status = status


class ProviderAuthError(ProviderError):
    pass


class ProviderRateLimited(ProviderError):
    pass


class ProviderUnavailable(ProviderError):
    pass


class ProviderInvalidResponse(ProviderError):
    pass


class ProviderCapabilityError(ProviderError):
    """The selected model cannot do what the run needs.

    This is never silently downgraded: the caller must either choose another
    model or explicitly accept a restricted mode.
    """


@dataclass
class ModelCapabilities:
    """What a model/connection is known to support.

    ``source`` records where the claim came from.  A capability is never
    inferred from a model name alone.
    """

    images: bool = False
    tool_calls: bool = False
    structured_output: bool = False
    streaming: bool = False
    cancellation: bool = False
    context_tokens: int | None = None
    max_output_tokens: int | None = None
    source: str = "declared"

    def to_dict(self) -> dict:
        return {
            "images": bool(self.images),
            "tool_calls": bool(self.tool_calls),
            "structured_output": bool(self.structured_output),
            "streaming": bool(self.streaming),
            "cancellation": bool(self.cancellation),
            "context_tokens": self.context_tokens,
            "max_output_tokens": self.max_output_tokens,
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, value: dict | None) -> "ModelCapabilities":
        value = value or {}
        return cls(
            images=bool(value.get("images")),
            tool_calls=bool(value.get("tool_calls")),
            structured_output=bool(value.get("structured_output")),
            streaming=bool(value.get("streaming")),
            cancellation=bool(value.get("cancellation")),
            context_tokens=_optional_int(value.get("context_tokens")),
            max_output_tokens=_optional_int(value.get("max_output_tokens")),
            source=str(value.get("source") or "declared"),
        )


@dataclass
class ConnectionProfile:
    """One user-configured connection.  Secrets are stored separately by id."""

    id: str
    provider: str
    protocol: str
    base_url: str
    auth_kind: str = "api_key"  # api_key | none | oauth
    model: str = ""
    capabilities: ModelCapabilities = field(default_factory=ModelCapabilities)
    label: str = ""
    account: str | None = None
    allow_http_local: bool = False
    extra_headers: dict = field(default_factory=dict)

    def to_dict(self, *, include_secret: bool = False) -> dict:
        value = {
            "id": self.id,
            "provider": self.provider,
            "protocol": self.protocol,
            "base_url": self.base_url,
            "auth_kind": self.auth_kind,
            "model": self.model,
            "label": self.label,
            "account": self.account,
            "allow_http_local": bool(self.allow_http_local),
            "capabilities": self.capabilities.to_dict(),
            "contract_version": CONTRACT_VERSION,
        }
        if include_secret:
            value["secret"] = None
        return value


@dataclass
class ProviderConfig:
    """Legacy advisory configuration kept for compatibility.

    New code should build a :class:`ConnectionProfile` and use the registry.
    """

    provider_id: str = "openai"
    model: str = ""
    endpoint: str = "https://api.openai.com/v1/responses"
    models_endpoint: str = "https://api.openai.com/v1/models"
    timeout_s: float = 45.0
    max_response_bytes: int = 2 * 1024 * 1024
    max_output_tokens: int = 1200
    vision: bool = False
    profile_id: str | None = None
    capabilities: ModelCapabilities | None = None
    headers: dict = field(default_factory=dict)
    allow_http_local: bool = False


@dataclass
class Advisory:
    decision: str
    candidate: str
    explanation: str
    confidence: float
    usage: dict = field(default_factory=dict)
    request_id: str | None = None

    def to_dict(self) -> dict:
        return {
            "decision": self.decision,
            "candidate": self.candidate,
            "explanation": self.explanation,
            "confidence": self.confidence,
            "usage": self.usage,
            "request_id": self.request_id,
        }


@dataclass
class ImagePart:
    """An image that has already been read from a project artifact.

    ``data`` is base64 without the data-URL prefix.  The orchestrator records
    ``artifact_id`` next to every visual conclusion.
    """

    artifact_id: str
    media_type: str
    data: str
    sha256: str | None = None

    def to_dict(self) -> dict:
        return {"artifact_id": self.artifact_id,
                "media_type": self.media_type,
                "sha256": self.sha256}


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name,
                "arguments": self.arguments}


@dataclass
class AgentMessage:
    role: str  # system | user | assistant | tool
    text: str = ""
    images: list[ImagePart] = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None
    name: str | None = None

    def to_dict(self, *, include_image_data: bool = False) -> dict:
        value = {"role": self.role, "text": self.text}
        if self.images:
            value["images"] = [
                ({**image.to_dict(), "data": image.data}
                 if include_image_data else image.to_dict())
                for image in self.images]
        if self.tool_calls:
            value["tool_calls"] = [call.to_dict()
                                   for call in self.tool_calls]
        if self.tool_call_id:
            value["tool_call_id"] = self.tool_call_id
        if self.name:
            value["name"] = self.name
        return value


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict

    def to_dict(self) -> dict:
        return {"name": self.name, "description": self.description,
                "parameters": self.parameters}


@dataclass
class ModelResponse:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    request_id: str | None = None
    finish_reason: str | None = None
    raw: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "tool_calls": [call.to_dict() for call in self.tool_calls],
            "usage": self.usage,
            "request_id": self.request_id,
            "finish_reason": self.finish_reason,
        }


def normalize_usage(raw: dict | None, *, images: int = 0,
                    source: str = "reported") -> dict:
    """Normalize provider usage without inventing zero for a missing value."""
    raw = raw or {}
    reported = bool(raw)
    input_tokens = _optional_int(raw.get("input_tokens"))
    output_tokens = _optional_int(raw.get("output_tokens"))
    total = _optional_int(raw.get("total_tokens"))
    if total is None and input_tokens is not None and output_tokens is not None:
        total = input_tokens + output_tokens
    return {
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": total,
        "reasoning_tokens": _optional_int(raw.get("reasoning_tokens")),
        "cached_tokens": _optional_int(raw.get("cached_tokens")),
        "images": int(images or 0),
        "cost_status": "unknown",
        "usage_source": source if reported else "unknown",
    }


def _optional_int(value) -> int | None:
    if value is None or value == "":
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


class ProviderAdapter:
    """Base adapter.  Subclasses implement ``generate`` and ``test_credentials``."""

    def __init__(self, profile: ConnectionProfile, *, transport=None):
        self.profile = profile
        self.transport = transport

    def generate(self, messages: list[AgentMessage],
                 tools: list[ToolSpec], *, max_output_tokens: int,
                 model: str | None = None) -> ModelResponse:
        raise NotImplementedError

    def test_credentials(self, api_key: str | None) -> dict:
        raise NotImplementedError

    def list_models(self, api_key: str | None) -> list[dict]:
        return []

    def supports(self, *, images: bool = False,
                 tools: bool = False) -> bool:
        capabilities = self.profile.capabilities
        if images and not capabilities.images:
            return False
        if tools and not capabilities.tool_calls:
            return False
        return True


def tool_schema_json(specs: list[ToolSpec]) -> str:
    return json.dumps([spec.to_dict() for spec in specs], sort_keys=True,
                      ensure_ascii=False)
