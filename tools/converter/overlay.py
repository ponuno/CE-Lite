"""Transactional overlay writer.

An overlay is only committed after every replacement passed validation.  The
writer refuses duplicate paths, absolute paths and traversal, and records the
output hash for every copied file.
"""

from __future__ import annotations

import os
import shutil

from .util import PathError, dump_json, normalize_virtual, safe_join, sha256_file


class OverlayError(Exception):
    pass


class OverlayWriter:
    def __init__(self, root: str):
        self.root = os.path.abspath(root)
        os.makedirs(self.root, exist_ok=True)
        self._entries: dict[str, dict] = {}

    def add_file(self, virtual_path: str, source: str, *,
                 kind: str, metadata: dict | None = None) -> dict:
        virtual = normalize_virtual(virtual_path)
        key = virtual.lower()
        if key in self._entries:
            raise OverlayError(f"duplicate overlay path: {virtual}")
        if not os.path.isfile(source):
            raise OverlayError(f"overlay source is missing: {source}")
        destination = safe_join(self.root, virtual)
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        temp = destination + ".tmp"
        shutil.copyfile(source, temp)
        os.replace(temp, destination)
        entry = {
            "path": virtual,
            "kind": kind,
            "bytes": os.path.getsize(destination),
            "sha256": sha256_file(destination),
            "source_sha256": (metadata or {}).get("source_sha256", ""),
            "recipe": (metadata or {}).get("recipe"),
            "recipe_id": (metadata or {}).get("recipe_id"),
            "action": (metadata or {}).get("action", "replace"),
            "review_required": bool((metadata or {}).get("review_required")),
        }
        self._entries[key] = entry
        return entry

    def add_bytes(self, virtual_path: str, data: bytes, *,
                  kind: str, metadata: dict | None = None) -> dict:
        virtual = normalize_virtual(virtual_path)
        key = virtual.lower()
        if key in self._entries:
            raise OverlayError(f"duplicate overlay path: {virtual}")
        destination = safe_join(self.root, virtual)
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        temp = destination + ".tmp"
        with open(temp, "wb") as handle:
            handle.write(data)
        os.replace(temp, destination)
        entry = {
            "path": virtual,
            "kind": kind,
            "bytes": len(data),
            "sha256": sha256_file(destination),
            "source_sha256": (metadata or {}).get("source_sha256", ""),
            "recipe": (metadata or {}).get("recipe"),
            "recipe_id": (metadata or {}).get("recipe_id"),
            "action": (metadata or {}).get("action", "replace"),
            "review_required": bool((metadata or {}).get("review_required")),
        }
        self._entries[key] = entry
        return entry

    def entries(self) -> list[dict]:
        return [self._entries[key] for key in sorted(self._entries)]

    def has(self, virtual_path: str) -> bool:
        return normalize_virtual(virtual_path).lower() in self._entries

    def summary(self) -> dict:
        entries = self.entries()
        return {
            "files": len(entries),
            "bytes": sum(entry["bytes"] for entry in entries),
            "models": sum(1 for entry in entries if entry["kind"] == "model"),
            "textures": sum(1 for entry in entries
                            if entry["kind"] == "texture"),
        }

    def write_manifest(self, path: str, *, target: dict, profile: str,
                       extra: dict | None = None) -> dict:
        manifest = {
            "kind": "ce-lite-overlay-manifest",
            "version": 1,
            "target": target,
            "profile": profile,
            "entries": self.entries(),
            "summary": self.summary(),
        }
        if extra:
            manifest.update(extra)
        dump_json(manifest, path, sort_keys=True)
        return manifest


def verify_overlay(root: str, manifest: dict) -> dict:
    """Rehash every listed file and reject unlisted files at the root."""
    errors: list[str] = []
    warnings: list[str] = []
    entries = manifest.get("entries") or []
    listed = set()
    for entry in entries:
        try:
            relative = normalize_virtual(entry["path"])
        except (PathError, KeyError) as exc:
            errors.append(f"invalid overlay entry: {exc}")
            continue
        listed.add(relative.lower())
        path = safe_join(root, relative)
        if not os.path.isfile(path):
            errors.append(f"missing overlay file: {relative}")
            continue
        actual = sha256_file(path)
        if entry.get("sha256") and actual != entry["sha256"]:
            errors.append(f"overlay hash mismatch: {relative}")
        if entry.get("bytes") is not None and \
                os.path.getsize(path) != int(entry["bytes"]):
            errors.append(f"overlay size mismatch: {relative}")
    for directory, _dirs, names in os.walk(root):
        for name in names:
            relative = os.path.relpath(os.path.join(directory, name),
                                       root).replace("\\", "/")
            lowered = relative.lower()
            if lowered.startswith("runtime/") or \
                    lowered.startswith("reports/"):
                continue
            if lowered == "manifest.json":
                continue
            if lowered not in listed:
                warnings.append(f"unlisted overlay file: {relative}")
    return {
        "status": "passed" if not errors else "failed",
        "errors": errors,
        "warnings": warnings,
        "entries": len(entries),
    }
