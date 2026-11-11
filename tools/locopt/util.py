"""Small deterministic helpers shared by the locopt modules.

Everything here is dependency-light (standard library only) so the location
core can be imported without numpy, Pillow or FastAPI.  Content hashes never
include timestamps or random identifiers.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from typing import Any, Iterable


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def read_json(path: str, default: Any = None) -> Any:
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return default


def write_json(value: Any, path: str, *, indent: int = 2) -> str:
    """Write JSON atomically (``*.tmp`` then ``os.replace``)."""
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", newline="\n", delete=False,
        dir=parent or ".", prefix=".locopt-", suffix=".tmp")
    try:
        with handle:
            json.dump(value, handle, indent=indent, sort_keys=True,
                      ensure_ascii=False)
            handle.write("\n")
        os.replace(handle.name, path)
    except BaseException:
        try:
            os.unlink(handle.name)
        except OSError:
            pass
        raise
    return path


def write_text(text: str, path: str) -> str:
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", newline="\n", delete=False,
        dir=parent or ".", prefix=".locopt-", suffix=".tmp")
    try:
        with handle:
            handle.write(text)
        os.replace(handle.name, path)
    except BaseException:
        try:
            os.unlink(handle.name)
        except OSError:
            pass
        raise
    return path


def clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


def as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def rounded(value: float, digits: int = 3) -> float:
    return round(float(value), digits)


def form_id(value: int | str) -> str:
    """Canonical ``0x`` form id used by graphs, recipes and reports."""
    if isinstance(value, str):
        text = value.strip()
        if text.lower().startswith("0x"):
            return "0x" + text[2:].upper().rjust(8, "0")
        return "0x" + text.upper().rjust(8, "0")
    return f"0x{int(value) & 0xFFFFFFFF:08X}"


def normalized_relpath(value: str | None) -> str:
    if not value:
        return ""
    text = str(value).replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    return text.lstrip("/")


def stable_sort_dicts(items: Iterable[dict], key: str) -> list[dict]:
    return sorted(items, key=lambda item: str(item.get(key, "")).lower())


def safe_relpath(root: str, relative: str) -> str | None:
    """Resolve a user supplied relative path under ``root`` safely.

    Returns ``None`` when the path escapes the root or is absolute.
    """
    if not isinstance(relative, str) or not relative:
        return None
    text = relative.replace("\\", "/")
    if text.startswith("/") or (len(text) > 1 and text[1] == ":"):
        return None
    parts = [part for part in text.split("/") if part not in ("", ".")]
    if any(part == ".." for part in parts):
        return None
    root_abs = os.path.abspath(root)
    candidate = os.path.abspath(os.path.join(root_abs, *parts))
    if os.path.commonpath([root_abs, candidate]) != root_abs:
        return None
    return candidate


def directory_hashes(root: str) -> dict[str, str]:
    """Content hash for every regular file under ``root`` (relative names)."""
    out: dict[str, str] = {}
    if not os.path.isdir(root):
        return out
    for base, dirs, files in os.walk(root):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(base, name)
            rel = os.path.relpath(path, root).replace("\\", "/")
            out[rel] = sha256_file(path)
    return out


def directory_hash(root: str) -> str:
    return sha256_json(directory_hashes(root))
