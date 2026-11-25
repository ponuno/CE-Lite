"""API-key storage.

Default is process memory. Optional persistence uses the Windows DPAPI
user-scoped secret store; there is no plaintext fallback on any platform.
"""

from __future__ import annotations

import ctypes
import os
import re
import threading

from ..errors import Unsupported, ValidationError
from ..util import write_bytes_atomic

_PROVIDER_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


class SecretStore:
    def __init__(self, root: str | None = None):
        self._memory: dict[str, str] = {}
        self._lock = threading.RLock()
        base = root or os.path.join(
            os.environ.get("LOCALAPPDATA", os.path.expanduser("~")),
            "CELiteStudio", "secrets")
        self.root = os.path.abspath(base)

    def set(self, provider: str, api_key: str, *, persist: bool = False) -> dict:
        provider = _provider(provider)
        key = str(api_key or "").strip()
        if not key or len(key) > 4096 or any(ch in key for ch in "\r\n\0"):
            raise ValidationError("the API key is empty or malformed")
        with self._lock:
            self._memory[provider] = key
            persisted = False
            if persist:
                self._persist(provider, key)
                persisted = True
            else:
                # Replacing a key must not leave an older remembered key that
                # would silently become active on the next launch.
                self._remove_persisted(provider)
        return {"provider": provider, "configured": True,
                "persisted": persisted}

    def get(self, provider: str) -> str | None:
        provider = _provider(provider)
        with self._lock:
            if provider in self._memory:
                return self._memory[provider]
            value = self._load_persisted(provider)
            if value:
                self._memory[provider] = value
            return value

    def configured(self, provider: str) -> bool:
        try:
            return bool(self.get(provider))
        except Exception:  # noqa: BLE001 - a broken store is not configured
            return False

    def delete(self, provider: str) -> dict:
        provider = _provider(provider)
        with self._lock:
            self._memory.pop(provider, None)
            self._remove_persisted(provider)
        return {"provider": provider, "configured": False}

    def _remove_persisted(self, provider: str) -> None:
        path = self._path(provider)
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise Unsupported(
                f"the stored secret could not be removed: {exc}") from exc

    def persisted(self, provider: str) -> bool:
        return os.path.isfile(self._path(_provider(provider)))

    def _path(self, provider: str) -> str:
        return os.path.join(self.root, provider + ".dpapi")

    def _persist(self, provider: str, value: str) -> None:
        if os.name != "nt":
            raise Unsupported(
                "system secret storage is only available on Windows; "
                "the key remains in memory for this session")
        os.makedirs(self.root, exist_ok=True)
        blob = _dpapi_protect(value.encode("utf-8"))
        write_bytes_atomic(self._path(provider), blob)

    def _load_persisted(self, provider: str) -> str | None:
        path = self._path(provider)
        if not os.path.isfile(path):
            return None
        if os.name != "nt":
            return None
        with open(path, "rb") as handle:
            blob = handle.read()
        try:
            return _dpapi_unprotect(blob).decode("utf-8")
        except OSError:
            return None


def _provider(value: str) -> str:
    text = str(value or "").strip().lower()
    if not _PROVIDER_RE.match(text):
        raise ValidationError("invalid provider id")
    return text


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32),
                ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes) -> tuple[_DataBlob, ctypes.Array]:
    buffer = ctypes.create_string_buffer(data, len(data))
    return _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(
        ctypes.c_char))), buffer


def _dpapi_protect(data: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob), ctypes.c_wchar_p,
        ctypes.POINTER(_DataBlob), ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_uint32, ctypes.POINTER(_DataBlob)]
    crypt32.CryptProtectData.restype = ctypes.c_int
    blob_in, keep_in = _blob(data)
    blob_out = _DataBlob()
    ok = crypt32.CryptProtectData(
        ctypes.byref(blob_in), "CELite Studio API key", None, None, None,
        0x1, ctypes.byref(blob_out))
    if not ok:
        raise Unsupported("Windows DPAPI failed to protect the secret")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _dpapi_unprotect(data: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob), ctypes.c_void_p,
        ctypes.POINTER(_DataBlob), ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_uint32, ctypes.POINTER(_DataBlob)]
    crypt32.CryptUnprotectData.restype = ctypes.c_int
    blob_in, keep_in = _blob(data)
    blob_out = _DataBlob()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(blob_in), None, None, None, None, 0x1,
        ctypes.byref(blob_out))
    if not ok:
        raise OSError("Windows DPAPI failed to unprotect the secret")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)
