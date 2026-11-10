"""Small dependency-free helpers shared by the converter modules."""

from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any

_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_BAD_CHARS = set('<>:"|?*')
_ABS_IN_TEXT_RE = re.compile(
    r"(?i)(?:[A-Za-z]:[\\/]|\\\\[^\\\s]+\\|/(?:home|mnt|Users|opt)/)"
    r"[^\s\"'<>]*")


class PathError(ValueError):
    """A virtual path violates the portable path contract."""


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_json(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def load_json(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def dump_json(value: Any, path: str, *, sort_keys: bool = False) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2, sort_keys=sort_keys)
        handle.write("\n")
    os.replace(temp, path)
    return path


def normalize_virtual(path: str) -> str:
    """Return a safe ``a/b/c`` virtual path.

    Absolute paths, drive letters, UNC paths, ``..`` components and characters
    that are invalid on Windows are rejected.  The returned path keeps the
    case of the winning file; callers use ``path.lower()`` for identity.
    """
    if not isinstance(path, str) or not path.strip():
        raise PathError("virtual path is empty")
    value = path.replace("\\", "/").strip()
    if value.startswith("//"):
        raise PathError(f"UNC path is not a virtual path: {path!r}")
    if value.startswith("/"):
        raise PathError(f"absolute path is not a virtual path: {path!r}")
    if _DRIVE_RE.match(value):
        raise PathError(f"drive path is not a virtual path: {path!r}")
    parts: list[str] = []
    for part in value.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise PathError(f"virtual path escapes its root: {path!r}")
        if any(char in _BAD_CHARS for char in part):
            raise PathError(f"virtual path has an invalid character: {path!r}")
        if any(ord(char) < 32 for char in part):
            raise PathError(f"virtual path has a control character: {path!r}")
        if part.endswith((" ", ".")):
            raise PathError(f"virtual path component ends with a dot/space: "
                            f"{path!r}")
        parts.append(part)
    if not parts:
        raise PathError(f"virtual path is empty: {path!r}")
    return "/".join(parts)


def is_safe_relative(path: str) -> bool:
    try:
        normalize_virtual(path)
    except PathError:
        return False
    return True


def safe_join(root: str, virtual_path: str) -> str:
    """Join ``virtual_path`` to ``root`` and prove the result stays inside."""
    relative = normalize_virtual(virtual_path)
    root_abs = os.path.abspath(root)
    result = os.path.abspath(os.path.join(root_abs, *relative.split("/")))
    if result != root_abs and not result.startswith(root_abs + os.sep):
        raise PathError(f"path escapes output root: {virtual_path!r}")
    return result


def relpath(path: str, root: str) -> str:
    return os.path.relpath(path, root).replace("\\", "/")


def within(path: str, root: str) -> bool:
    path_abs = os.path.abspath(path)
    root_abs = os.path.abspath(root)
    return path_abs == root_abs or path_abs.startswith(root_abs + os.sep)


def file_kind(path: str) -> str | None:
    lower = path.lower()
    if lower.endswith(".nif"):
        return "model"
    if lower.endswith((".dds", ".png", ".tga")):
        return "texture"
    if lower.endswith(".kf"):
        return "animation"
    return None


def human_bytes(value: int | float) -> str:
    number = float(value or 0)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(number) < 1024.0 or unit == "TiB":
            return f"{number:.1f} {unit}" if unit != "B" else f"{int(number)} B"
        number /= 1024.0
    return f"{number:.1f} TiB"


def version_tuple(value: str) -> tuple[int, ...]:
    parts = []
    for item in str(value or "").split("."):
        digits = "".join(ch for ch in item if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts) if parts else (0,)


def version_gte(actual: str, required: str) -> bool:
    left = list(version_tuple(actual))
    right = list(version_tuple(required))
    width = max(len(left), len(right))
    left += [0] * (width - len(left))
    right += [0] * (width - len(right))
    return tuple(left) >= tuple(right)


def portable(value: Any) -> Any:
    """Strip local absolute-path keys and values from report-ready structures.

    Build artifacts may contain local host paths for diagnostics.  Reports are
    shared, so they only keep virtual paths.  The function is recursive to make
    accidental leaks harder.
    """
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if key in ("abs_path", "source_path", "root", "out", "inputs",
                       "game_path", "data_dir", "mods_dir"):
                continue
            result[key] = portable(item)
        return result
    if isinstance(value, list):
        return [portable(item) for item in value]
    if isinstance(value, str):
        return _ABS_IN_TEXT_RE.sub("<local-path>", value)
    return value
