"""Durable connection profiles.

A profile stores provider/protocol/base URL/model/capabilities and an auth
*reference*.  The secret itself lives in :class:`SecretStore` under the profile
id, so two accounts of the same provider never share a key slot.
"""

from __future__ import annotations

import json

from ..errors import Conflict, NotFound, ValidationError
from ..providers.base import (ConnectionProfile, ModelCapabilities,
                              ProviderError, ProviderUnavailable)
from ..providers.registry import (build_profile, create, default_capabilities,
                                  descriptor)
from ..util import new_id, utcnow

_SECRET_HEADER_NAMES = {
    "authorization", "proxy-authorization", "x-api-key", "api-key",
    "x-auth-token", "cookie", "set-cookie",
}


def _validate_headers(value: dict | None) -> dict:
    result = {}
    for name, header_value in (value or {}).items():
        text = str(name)
        if text.lower() in _SECRET_HEADER_NAMES:
            raise ValidationError(
                f"header {text!r} is not allowed here; secrets belong in the "
                "credential store")
        if "\r" in text or "\n" in text or "\r" in str(header_value) \
                or "\n" in str(header_value):
            raise ValidationError("header names/values must not contain "
                                  "line breaks")
        result[text] = str(header_value)
    return result


class ConnectionService:
    def __init__(self, project):
        self.project = project

    @property
    def db(self):
        return self.project.db

    # -- reads -----------------------------------------------------------
    def list(self) -> list[dict]:
        rows = self.db.query(
            "SELECT * FROM connections WHERE project_id = ? "
            "ORDER BY created_at", (self.project.project_id,))
        return [self._decode(row) for row in rows]

    def get(self, connection_id: str) -> dict:
        row = self.db.one(
            "SELECT * FROM connections WHERE id = ? AND project_id = ?",
            (connection_id, self.project.project_id))
        if row is None:
            raise NotFound(f"connection {connection_id!r} not found")
        return self._decode(row)

    def profile(self, connection_id: str) -> ConnectionProfile:
        value = self.get(connection_id)
        return ConnectionProfile(
            id=value["id"], provider=value["provider"],
            protocol=value["protocol"], base_url=value["base_url"],
            auth_kind=value["auth_kind"], model=value["model"],
            capabilities=ModelCapabilities.from_dict(value["capabilities"]),
            label=value["label"], account=value.get("account"),
            allow_http_local=bool(value.get("allow_http_local")),
            extra_headers=value.get("extra_headers") or {})

    def adapter(self, connection_id: str, *, transport=None):
        return create(self.profile(connection_id), transport=transport)

    # -- writes ----------------------------------------------------------
    def create(self, *, provider: str, model: str, base_url: str | None = None,
               auth_kind: str | None = None, capabilities=None,
               label: str = "", account: str | None = None,
               allow_http_local: bool | None = None,
               extra_headers: dict | None = None) -> dict:
        connection_id = new_id("conn")
        profile = build_profile(
            profile_id=connection_id, provider=provider, model=model,
            base_url=base_url, auth_kind=auth_kind, capabilities=capabilities,
            label=label, account=account,
            allow_http_local=allow_http_local,
            extra_headers=_validate_headers(extra_headers))
        now = utcnow()
        with self.db.transaction() as db:
            db.insert("connections", {
                "id": connection_id,
                "project_id": self.project.project_id,
                "provider": profile.provider,
                "protocol": profile.protocol,
                "base_url": profile.base_url,
                "auth_kind": profile.auth_kind,
                "model": profile.model,
                "label": profile.label,
                "account": profile.account,
                "capabilities_json": json.dumps(
                    profile.capabilities.to_dict(), sort_keys=True),
                "allow_http_local": 1 if profile.allow_http_local else 0,
                "extra_headers_json": json.dumps(
                    profile.extra_headers, sort_keys=True),
                "created_at": now,
                "updated_at": now,
            })
        return self.get(connection_id)

    def update(self, connection_id: str, *, model: str | None = None,
               base_url: str | None = None, capabilities=None,
               label: str | None = None, account: str | None = None,
               allow_http_local: bool | None = None,
               extra_headers: dict | None = None) -> dict:
        current = self.get(connection_id)
        profile = build_profile(
            profile_id=connection_id, provider=current["provider"],
            model=model if model is not None else current["model"],
            base_url=base_url if base_url is not None else current["base_url"],
            auth_kind=current["auth_kind"],
            capabilities=(capabilities if capabilities is not None
                          else current["capabilities"]),
            label=label if label is not None else current["label"],
            account=account if account is not None else current.get("account"),
            allow_http_local=(allow_http_local
                              if allow_http_local is not None
                              else current.get("allow_http_local")),
            extra_headers=(_validate_headers(extra_headers)
                           if extra_headers is not None
                           else current.get("extra_headers")))
        with self.db.transaction() as db:
            db.update("connections", {
                "base_url": profile.base_url,
                "model": profile.model,
                "label": profile.label,
                "account": profile.account,
                "capabilities_json": json.dumps(
                    profile.capabilities.to_dict(), sort_keys=True),
                "allow_http_local": 1 if profile.allow_http_local else 0,
                "extra_headers_json": json.dumps(
                    profile.extra_headers, sort_keys=True),
                "updated_at": utcnow(),
            }, "id = ?", (connection_id,))
        return self.get(connection_id)

    def delete(self, connection_id: str) -> dict:
        self.get(connection_id)
        with self.db.transaction() as db:
            db.execute("DELETE FROM connections WHERE id = ?",
                       (connection_id,))
        self.project.secrets.delete(connection_id)
        return {"id": connection_id, "deleted": True}

    # -- secrets ---------------------------------------------------------
    def set_credential(self, connection_id: str, api_key: str, *,
                       persist: bool = False) -> dict:
        profile = self.profile(connection_id)
        if profile.auth_kind == "none":
            raise ValidationError(
                "this connection does not use an API key")
        result = self.project.secrets.set(
            connection_id, api_key, persist=persist)
        return {**result, "connection_id": connection_id, "value": None}

    def delete_credential(self, connection_id: str) -> dict:
        self.get(connection_id)
        result = self.project.secrets.delete(connection_id)
        return {**result, "connection_id": connection_id}

    def configured(self, connection_id: str) -> bool:
        row = self.db.one(
            "SELECT auth_kind FROM connections WHERE id = ? AND "
            "project_id = ?", (connection_id, self.project.project_id))
        if row is None:
            return False
        if row["auth_kind"] == "none":
            return True
        return self.project.secrets.configured(connection_id)

    # -- connection check ------------------------------------------------
    def test(self, connection_id: str) -> dict:
        profile = self.profile(connection_id)
        key = self.project.secrets.get(connection_id)
        if profile.auth_kind == "api_key" and not key:
            raise ProviderUnavailable(
                "no API key is configured for this connection")
        adapter = create(profile)
        try:
            result = adapter.test_credentials(key)
        except ProviderError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ProviderUnavailable(
                f"connection check failed: {type(exc).__name__}: {exc}") from exc
        return {
            "ok": True,
            "connection_id": connection_id,
            "provider": profile.provider,
            "protocol": profile.protocol,
            "model": profile.model,
            "capabilities": profile.capabilities.to_dict(),
            "checked_at": utcnow(),
            "note": "A connection check is a minimal request; it does not "
                    "send project assets or images.",
            **result,
        }

    # -- compatibility ---------------------------------------------------
    def resolve(self, value: str | dict | None) -> ConnectionProfile:
        """Resolve a connection id or a legacy provider settings object."""
        if isinstance(value, dict):
            provider = str(value.get("id") or value.get("provider") or "none")
            model = str(value.get("model") or "")
            connection_id = value.get("connection_id")
            if connection_id:
                return self.profile(str(connection_id))
            if provider in ("none", "null", ""):
                raise ProviderUnavailable("no AI provider is configured")
            return build_profile(
                profile_id=provider, provider=provider, model=model)
        if value:
            return self.profile(str(value))
        settings = self.project.settings.get("provider") or {}
        if settings.get("connection_id"):
            return self.profile(str(settings["connection_id"]))
        provider = str(settings.get("id") or "none")
        if provider in ("none", "null", ""):
            raise ProviderUnavailable("no AI provider is configured")
        return build_profile(
            profile_id=provider, provider=provider,
            model=str(settings.get("model") or ""))

    def _decode(self, row) -> dict:
        capabilities = _json(row["capabilities_json"], {})
        return {
            "id": row["id"],
            "provider": row["provider"],
            "protocol": row["protocol"],
            "base_url": row["base_url"],
            "auth_kind": row["auth_kind"],
            "model": row["model"],
            "label": row["label"],
            "account": row["account"],
            "capabilities": capabilities,
            "allow_http_local": bool(row["allow_http_local"]),
            "extra_headers": _json(row["extra_headers_json"], {}),
            "configured": self.configured(row["id"]),
            "persisted": self.project.secrets.persisted(row["id"])
            if row["auth_kind"] != "none" else False,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }


def _json(value, default):
    if not value:
        return default
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return default
