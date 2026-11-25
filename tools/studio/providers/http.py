"""Shared HTTP transport and endpoint policy for provider adapters.

Rules enforced here, not in the UI:

* TLS is the default; plain HTTP is accepted only for an explicitly allowed
  local/LAN endpoint.
* credentials in the URL are rejected;
* redirects are never followed, so ``Authorization`` cannot be forwarded to a
  different origin;
* the response body is size-capped;
* cloud metadata/link-local addresses are rejected even for a "local" endpoint.
"""

from __future__ import annotations

import ipaddress
import json
import socket
import urllib.error
import urllib.parse
import urllib.request

from .base import (ProviderError, ProviderInvalidResponse,
                   ProviderUnavailable)

_SECRET_QUERY_NAMES = {
    "api_key", "apikey", "key", "token", "access_token", "auth",
    "authorization", "secret", "password",
}
_METADATA_HOSTS = {"169.254.169.254", "metadata.google.internal",
                   "metadata.azure.com", "100.100.100.200"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        return None


def validate_endpoint(url: str, *, allow_http_local: bool = False) -> str:
    """Validate one provider endpoint and return its normalized form."""
    text = str(url or "").strip()
    if not text:
        raise ProviderError("a provider endpoint URL is required")
    parsed = urllib.parse.urlsplit(text)
    if parsed.scheme not in ("https", "http"):
        raise ProviderError("provider endpoint must use https or http")
    if parsed.username or parsed.password:
        raise ProviderError(
            "credentials must not be embedded in a provider URL")
    if parsed.fragment:
        raise ProviderError("provider endpoint must not contain a fragment")
    host = (parsed.hostname or "").lower()
    if not host:
        raise ProviderError("provider endpoint has no host")
    if host in _METADATA_HOSTS:
        raise ProviderError("cloud metadata endpoints are not allowed")
    for name, _value in urllib.parse.parse_qsl(parsed.query,
                                               keep_blank_values=True):
        if name.lower() in _SECRET_QUERY_NAMES:
            raise ProviderError(
                "secrets must not be placed in the endpoint query string")
    if parsed.scheme == "http":
        if not allow_http_local:
            raise ProviderError(
                "plain HTTP is only allowed for an explicitly selected local "
                "endpoint")
        if not _is_local_or_private(host):
            raise ProviderError(
                "plain HTTP is limited to loopback or private LAN addresses")
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, parsed.path or "/", parsed.query, ""))


def _is_local_or_private(host: str) -> bool:
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    if address.is_link_local or address.is_multicast or address.is_unspecified:
        return False
    return address.is_loopback or address.is_private


def endpoint_origin(url: str) -> tuple[str, str, int | None]:
    parsed = urllib.parse.urlsplit(url)
    port = parsed.port
    if port is None:
        port = 443 if parsed.scheme == "https" else 80
    return parsed.scheme, (parsed.hostname or "").lower(), port


def default_transport(url: str, headers: dict, body: bytes | None,
                      timeout: float, max_bytes: int):
    request = urllib.request.Request(
        url, data=body, headers=headers,
        method="POST" if body is not None else "GET")
    opener = urllib.request.build_opener(_NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            payload = response.read(max_bytes + 1)
            if len(payload) > max_bytes:
                raise ProviderInvalidResponse(
                    "provider response exceeded the size limit")
            return {
                "status": response.status,
                "headers": {key.lower(): value
                            for key, value in response.headers.items()},
                "body": payload,
            }
    except urllib.error.HTTPError as exc:
        payload = exc.read(max_bytes + 1)
        return {
            "status": exc.code,
            "headers": {key.lower(): value
                        for key, value in (exc.headers or {}).items()},
            "body": payload,
        }
    except urllib.error.URLError as exc:
        reason = exc.reason
        if isinstance(reason, (socket.timeout, TimeoutError)):
            raise ProviderUnavailable(
                "provider request timed out", retryable=True,
                usage_unknown=True) from exc
        raise ProviderUnavailable(
            f"provider network error: {reason}", retryable=True,
            usage_unknown=True) from exc
    except (socket.timeout, TimeoutError) as exc:
        raise ProviderUnavailable(
            "provider request timed out", retryable=True,
            usage_unknown=True) from exc
    except (ConnectionResetError, ConnectionAbortedError,
            BrokenPipeError) as exc:
        raise ProviderUnavailable(
            "provider connection was interrupted", retryable=True,
            usage_unknown=True) from exc


def decode_json(payload: bytes | None) -> dict:
    if not payload:
        return {}
    try:
        value = json.loads(payload.decode("utf-8", "replace"))
    except json.JSONDecodeError as exc:
        raise ProviderInvalidResponse(
            "provider response is not JSON", usage_unknown=True) from exc
    return value if isinstance(value, dict) else {}


def error_message(payload: bytes | None, api_key: str | None = None) -> str:
    if not payload:
        return ""
    try:
        value = json.loads(payload.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        return ""
    error = value.get("error") if isinstance(value, dict) else None
    if isinstance(error, dict):
        message = str(error.get("message") or "")[:300]
    elif isinstance(error, str):
        message = error[:300]
    else:
        message = ""
    return redact_secret(message, api_key)


def redact_secret(text: str, secret: str | None) -> str:
    value = str(text or "")
    if secret:
        value = value.replace(secret, "[redacted]")
    return value


def retry_after(headers: dict) -> float | None:
    value = headers.get("retry-after")
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None


def auth_headers(api_key: str | None, *, scheme: str = "Bearer",
                 extra: dict | None = None) -> dict:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "CELiteStudio/0.1",
    }
    if api_key:
        headers["Authorization"] = f"{scheme} {api_key}"
    headers.update(extra or {})
    return headers
