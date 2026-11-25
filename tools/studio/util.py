"""Small, dependency-free helpers used across the studio."""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import os
import re
import tempfile
import uuid

from .errors import ValidationError

_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_DRIVE_RE = re.compile(r"^[A-Za-z]:")


def utcnow() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="milliseconds")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:20]}"


def canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def sha256_json(value) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def sha256_file(path: str, *, limit: int | None = None) -> str:
    digest = hashlib.sha256()
    total = 0
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if limit is not None and total > limit:
                raise ValidationError(f"file exceeds the {limit}-byte limit")
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: str, default=None):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError:
        return default


def write_json_atomic(path: str, value, *, indent: int = 2) -> str:
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".tmp-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(value, handle, indent=indent, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except OSError:
            pass
    return path


def write_bytes_atomic(path: str, data: bytes) -> str:
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".tmp-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except OSError:
            pass
    return path


def safe_relative(value: str) -> str:
    """Normalize a portable relative path and reject escapes."""
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("path must be a non-empty relative string")
    text = value.replace("\\", "/")
    if text.startswith("/") or text.startswith("//") or _DRIVE_RE.match(text):
        raise ValidationError(f"absolute paths are not allowed: {value!r}")
    parts = []
    for part in text.split("/"):
        if part in ("", "."):
            continue
        if part == "..":
            raise ValidationError(f"path traversal is not allowed: {value!r}")
        if part.endswith(" ") or part.endswith("."):
            raise ValidationError(
                f"Windows strips trailing dots/spaces from {part!r}")
        stem = part.split(".", 1)[0].upper()
        if stem in _WINDOWS_RESERVED:
            raise ValidationError(f"reserved Windows name: {part!r}")
        parts.append(part)
    if not parts:
        raise ValidationError(f"path has no file component: {value!r}")
    return "/".join(parts)


def safe_path(root: str, relative: str) -> str:
    """Join ``relative`` under ``root`` and prove it cannot escape.

    ``realpath`` resolves Windows junctions and POSIX symlinks, so a link
    inside the project cannot be used to read or write outside it.
    """
    normalized = safe_relative(relative)
    root_real = os.path.realpath(os.path.abspath(root))
    joined = os.path.realpath(os.path.join(root_real, *normalized.split("/")))
    if os.path.commonpath([root_real, joined]) != root_real:
        raise ValidationError(f"path escapes its root: {relative!r}")
    return joined


def is_within(path: str, root: str) -> bool:
    try:
        return os.path.commonpath(
            [os.path.realpath(os.path.abspath(path)),
             os.path.realpath(os.path.abspath(root))]) == os.path.realpath(
                 os.path.abspath(root))
    except (ValueError, OSError):
        return False


def redact(value, *, root: str | None = None):
    """Recursively remove secrets and host paths from diagnostics."""
    secret_keys = ("api_key", "apikey", "authorization", "bearer", "token",
                   "password", "secret", "credential", "cookie")
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if any(part in lowered for part in secret_keys):
                result[key] = "[redacted]"
            else:
                result[key] = redact(item, root=root)
        return result
    if isinstance(value, list):
        return [redact(item, root=root) for item in value]
    if isinstance(value, str):
        if root and root and root in value:
            value = value.replace(root, "<project>")
        return value
    return value


def redact_secret(text: str, secret: str | None) -> str:
    value = str(text or "")
    if secret:
        value = value.replace(secret, "[redacted]")
    value = re.sub(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]{8,}",
                   "Bearer [redacted]", value)
    value = re.sub(r"(?i)(api[_-]?key|authorization)\s*[:=]\s*\S+",
                   r"\1=[redacted]", value)
    return value


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def export_directory(project_root: str, export_rel_path: str) -> str:
    """Resolve one project-owned export directory, never an arbitrary path.

    ``export_rel_path`` comes from the exports table (``exports/<id>``), but it
    is still re-validated: the resolved directory must be a real directory under
    ``<project>/exports`` and must not be a junction/symlink escape.
    """
    root = os.path.realpath(os.path.abspath(project_root))
    exports_root = os.path.realpath(os.path.join(root, "exports"))
    candidate = safe_path(root, export_rel_path)
    if os.path.commonpath([exports_root, candidate]) != exports_root:
        raise ValidationError("export path is outside the project exports")
    if not os.path.isdir(candidate):
        raise ValidationError("the export directory does not exist")
    return candidate


def open_directory(path: str) -> None:
    """Open a directory with the platform file manager (no shell command)."""
    import subprocess
    import sys

    if os.name == "nt":
        os.startfile(os.path.abspath(path))  # type: ignore[attr-defined]
        return
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    subprocess.Popen([opener, os.path.abspath(path)], close_fds=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def strip_host_paths(value, *, root: str | None = None,
                     keep_files: bool = False):
    """Remove host-specific paths from a worker result before persisting it."""
    path_keys = {"path", "source_path", "export_dir", "manifest_path",
                 "staging", "work_dir", "game", "root", "exported",
                 "output", "recipe"}
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if key == "files" and not keep_files:
                continue
            if key in path_keys and isinstance(item, str):
                result[key] = os.path.basename(item.rstrip("\\/")) if item else ""
            else:
                result[key] = strip_host_paths(item, root=root,
                                               keep_files=keep_files)
        return result
    if isinstance(value, list):
        return [strip_host_paths(item, root=root, keep_files=keep_files)
                for item in value]
    if isinstance(value, str) and root:
        absolute = os.path.abspath(value) if os.path.isabs(value) else value
        if root and root in value:
            return value.replace(root, "<project>")
        if os.path.isabs(absolute):
            return os.path.basename(absolute)
    return value
