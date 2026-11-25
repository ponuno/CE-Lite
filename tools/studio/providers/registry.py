"""Provider registry and honest capability matrix.

A new adapter is added here; the orchestrator and project schema do not change.
Every entry states whether it is implemented, mock-tested, live-tested or
blocked.  Nothing in the UI may present an unavailable entry as ready.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .anthropic import AnthropicMessagesProvider
from .base import (ConnectionProfile, ModelCapabilities, ProviderError,
                   ProviderInvalidResponse)
from .compatible import OpenAICompatibleProvider
from .http import validate_endpoint
from .openai import OpenAIResponsesProvider

OPENAI_BASE = "https://api.openai.com/v1/responses"
ANTHROPIC_BASE = "https://api.anthropic.com/v1/messages"
OPENCODE_GO_CHAT = (
    "https://opencode.ai/inference/go/openai/v1/chat/completions")
OPENCODE_GO_RESPONSES = (
    "https://opencode.ai/inference/go/openai/v1/responses")
OPENCODE_GO_ANTHROPIC = (
    "https://opencode.ai/inference/go/anthropic/v1/messages")
LOCAL_CHAT = "http://127.0.0.1:11434/v1/chat/completions"


@dataclass(frozen=True)
class ProviderDescriptor:
    id: str
    label: str
    protocol: str
    default_base_url: str
    auth_kinds: tuple[str, ...]
    capabilities: ModelCapabilities
    available: bool = True
    status: str = "implemented-mock-tested"
    notes: str = ""
    source: str = ""
    registration: str = ""
    billing: str = ""
    extra_headers: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "label": self.label,
            "protocol": self.protocol,
            "default_base_url": self.default_base_url,
            "auth_kinds": list(self.auth_kinds),
            "capabilities": self.capabilities.to_dict(),
            "available": self.available,
            "status": self.status,
            "notes": self.notes,
            "source": self.source,
            "registration": self.registration,
            "billing": self.billing,
            "extra_headers": dict(self.extra_headers),
        }


_OPENAI_CAPS = ModelCapabilities(
    images=True, tool_calls=True, structured_output=True, streaming=True,
    cancellation=True, context_tokens=400_000, max_output_tokens=16_384,
    source="declared by adapter; model-specific limits are user-confirmed")
_ANTHROPIC_CAPS = ModelCapabilities(
    images=True, tool_calls=True, structured_output=True, streaming=True,
    cancellation=True, context_tokens=200_000, max_output_tokens=8_192,
    source="declared by adapter; model-specific limits are user-confirmed")
_COMPATIBLE_CAPS = ModelCapabilities(
    images=False, tool_calls=False, structured_output=False, streaming=False,
    cancellation=False, context_tokens=None, max_output_tokens=4_096,
    source="user-declared; never inferred from the model name")
_LOCAL_CAPS = ModelCapabilities(
    images=False, tool_calls=False, structured_output=False, streaming=False,
    cancellation=False, context_tokens=None, max_output_tokens=4_096,
    source="user-declared local server capability")

DESCRIPTORS: dict[str, ProviderDescriptor] = {
    "openai": ProviderDescriptor(
        id="openai", label="OpenAI (Responses API)", protocol="responses",
        default_base_url=OPENAI_BASE, auth_kinds=("api_key",),
        capabilities=_OPENAI_CAPS,
        status="implemented-mock-tested",
        notes="Native Responses adapter with function tools and image input. "
              "Live calls are opt-in and cost tokens. ChatGPT-plan sign-in is "
              "not implemented: it requires a registered Sign in with ChatGPT "
              "client and is a separate auth path from an API key.",
        source="https://developers.openai.com/siwc",
        registration="API key from the OpenAI platform. Sign in with ChatGPT "
                     "needs a client ID request and open-source app review.",
        billing="Usage-based API billing. No dollar hard cap is claimed."),
    "anthropic": ProviderDescriptor(
        id="anthropic", label="Anthropic (Messages API)",
        protocol="messages", default_base_url=ANTHROPIC_BASE,
        auth_kinds=("api_key",), capabilities=_ANTHROPIC_CAPS,
        status="implemented-mock-tested",
        notes="Native Messages adapter with tool_use and image blocks. "
              "claude.ai subscription login is not implemented because the "
              "Agent SDK documentation requires prior approval to provide "
              "subscription login/rate limits to a third-party product.",
        source="https://platform.claude.com/docs/en/agent-sdk/overview",
        registration="API key from the Anthropic Console.",
        billing="Usage-based API billing. No dollar hard cap is claimed."),
    "openai_compatible": ProviderDescriptor(
        id="openai_compatible",
        label="OpenAI-compatible endpoint (Chat Completions)",
        protocol="chat_completions", default_base_url="",
        auth_kinds=("api_key", "none"), capabilities=_COMPATIBLE_CAPS,
        status="implemented-mock-tested",
        notes="Custom base URL and model. Capabilities must be declared by the "
              "user; the adapter does not guess images/tools from a name. "
              "Plain HTTP is limited to an explicitly allowed local/LAN host.",
        source="Protocol shape: OpenAI Chat Completions",
        registration="Depends on the endpoint operator.",
        billing="Depends on the endpoint operator."),
    "local": ProviderDescriptor(
        id="local", label="Local server (Ollama / LM Studio)",
        protocol="chat_completions", default_base_url=LOCAL_CHAT,
        auth_kinds=("none", "api_key"), capabilities=_LOCAL_CAPS,
        status="implemented-mock-tested",
        notes="Loopback HTTP endpoint, no key by default. Tool/image support "
              "must be declared by the user and is verified by a connection "
              "check before an agent run.",
        source="https://opencode.ai/docs/console/go (local mode is separate)",
        registration="None; the local server is run by the user.",
        billing="Local compute only."),
    "opencode_go": ProviderDescriptor(
        id="opencode_go", label="OpenCode Go (subscription API key)",
        protocol="chat_completions", default_base_url=OPENCODE_GO_CHAT,
        auth_kinds=("api_key",), capabilities=_COMPATIBLE_CAPS,
        status="preset-not-live-tested",
        notes="Subscription-backed API key, not OAuth and not an OpenAI key. "
              "The documented endpoints are for coding-agent traffic; asset "
              "and vision optimisation is not automatically approved. This "
              "preset does not silently switch to Extra Usage pay-as-you-go. "
              "Service confirmation is required before calling it supported.",
        source="https://opencode.ai/docs/console/go",
        registration="Subscribe in the OpenCode Console and copy the API key.",
        billing="Plan allowance is a monthly dollar amount; Extra Usage can "
                "charge the balance if enabled. CELite does not enable it.",
        extra_headers={"User-Agent": "CELiteStudio/0.1"}),
    "google_gemini": ProviderDescriptor(
        id="google_gemini", label="Google Gemini (native)", protocol="gemini",
        default_base_url="", auth_kinds=("api_key",),
        capabilities=ModelCapabilities(source="not implemented"),
        available=False, status="not-implemented",
        notes="A native Gemini adapter is not implemented in this build. The "
              "entry stays visible so the UI does not pretend it works.",
        source="", registration="", billing=""),
    "mock": ProviderDescriptor(
        id="mock", label="Scripted test provider", protocol="mock",
        default_base_url="", auth_kinds=("none",),
        capabilities=ModelCapabilities(
            images=True, tool_calls=True, source="test fixture"),
        available=False, status="test-only",
        notes="Only available to the automated test suite. It is never offered "
              "as a user connection and is never a substitute for a live run.",
        source="", registration="", billing=""),
}


def descriptors(*, include_unavailable: bool = True) -> list[dict]:
    values = [item.to_dict() for item in DESCRIPTORS.values()
              if include_unavailable or item.available]
    return values


def descriptor(provider_id: str) -> ProviderDescriptor:
    entry = DESCRIPTORS.get(str(provider_id or ""))
    if entry is None:
        raise ProviderError(f"unknown provider {provider_id!r}")
    return entry


def default_capabilities(provider_id: str) -> ModelCapabilities:
    return ModelCapabilities.from_dict(
        descriptor(provider_id).capabilities.to_dict())


def build_profile(*, profile_id: str, provider: str, model: str,
                  base_url: str | None = None,
                  auth_kind: str | None = None,
                  capabilities: dict | ModelCapabilities | None = None,
                  label: str = "", account: str | None = None,
                  allow_http_local: bool | None = None,
                  extra_headers: dict | None = None) -> ConnectionProfile:
    entry = descriptor(provider)
    if not entry.available:
        raise ProviderError(
            f"provider {provider!r} is not available in this build")
    protocol = entry.protocol
    url = (base_url or entry.default_base_url or "").strip()
    if not url:
        raise ProviderError(f"provider {provider!r} needs a base URL")
    if allow_http_local is None:
        allow_http_local = provider == "local"
    url = validate_endpoint(url, allow_http_local=bool(allow_http_local))
    auth = auth_kind or entry.auth_kinds[0]
    if auth not in entry.auth_kinds:
        raise ProviderError(
            f"auth method {auth!r} is not supported by {provider!r}")
    caps = (capabilities if isinstance(capabilities, ModelCapabilities)
            else ModelCapabilities.from_dict(
                capabilities if capabilities is not None
                else entry.capabilities.to_dict()))
    headers = {**entry.extra_headers, **(extra_headers or {})}
    return ConnectionProfile(
        id=profile_id, provider=provider, protocol=protocol, base_url=url,
        auth_kind=auth, model=str(model or "").strip(), capabilities=caps,
        label=label or entry.label, account=account,
        allow_http_local=bool(allow_http_local), extra_headers=headers)


def create(profile: ConnectionProfile, *, transport=None):
    if profile.protocol == "responses":
        return OpenAIResponsesProvider(profile, transport=transport)
    if profile.protocol == "messages":
        return AnthropicMessagesProvider(profile, transport=transport)
    if profile.protocol == "chat_completions":
        return OpenAICompatibleProvider(profile, transport=transport)
    raise ProviderError(
        f"protocol {profile.protocol!r} is not implemented by an adapter")


def check_capabilities(profile: ConnectionProfile, *, needs_images: bool,
                       needs_tools: bool) -> None:
    capabilities = profile.capabilities
    missing = []
    if needs_images and not capabilities.images:
        missing.append("image input")
    if needs_tools and not capabilities.tool_calls:
        missing.append("native tool calls")
    if missing:
        raise ProviderError(
            "the selected connection does not declare "
            + " and ".join(missing)
            + "; choose another model or explicitly run a restricted mode")


def opencode_go_profile(*, profile_id: str, model: str,
                        session_id: str,
                        protocol: str = "chat_completions") -> ConnectionProfile:
    """Build the documented Go preset without enabling Extra Usage."""
    base = {
        "chat_completions": OPENCODE_GO_CHAT,
        "responses": OPENCODE_GO_RESPONSES,
        "messages": OPENCODE_GO_ANTHROPIC,
    }.get(protocol)
    if base is None:
        raise ProviderInvalidResponse(
            f"unsupported OpenCode Go protocol {protocol!r}")
    entry = descriptor("opencode_go")
    capabilities = ModelCapabilities.from_dict(entry.capabilities.to_dict())
    if protocol in ("responses", "messages"):
        capabilities = ModelCapabilities(
            images=True, tool_calls=True, structured_output=True,
            streaming=True, cancellation=True, max_output_tokens=8_192,
            source="declared by Go endpoint family; model limits unconfirmed")
    return ConnectionProfile(
        id=profile_id, provider="opencode_go", protocol=protocol,
        base_url=base, auth_kind="api_key", model=model,
        capabilities=capabilities, label="OpenCode Go",
        extra_headers={"User-Agent": "CELiteStudio/0.1",
                       "x-opencode-session": session_id})
