"""Content-addressed cache for deterministic conversion outputs.

The cache key contains the source hash, recipe/content hash, converter and tool
versions.  A hit is only accepted after the cached output hash is rechecked.
The cache never stores source assets; it stores derived outputs and small JSON
metadata.
"""

from __future__ import annotations

import os
import shutil

from .util import dump_json, load_json, sha256_file, sha256_json


class ContentCache:
    def __init__(self, root: str | None):
        self.root = os.path.abspath(root) if root else None
        self.hits = 0
        self.misses = 0

    @property
    def enabled(self) -> bool:
        return bool(self.root)

    def key(self, value: dict) -> str:
        return sha256_json(value)

    def _paths(self, key: str) -> tuple[str, str]:
        assert self.root is not None
        base = os.path.join(self.root, key[:2], key)
        return base, os.path.join(base, "meta.json")

    def lookup(self, key: str, destination: str) -> dict | None:
        if not self.enabled:
            return None
        base, meta_path = self._paths(key)
        if not os.path.isfile(meta_path):
            self.misses += 1
            return None
        try:
            meta = load_json(meta_path)
            output = os.path.join(base, meta["output_name"])
            expected = str(meta.get("output_sha256") or "")
            if not os.path.isfile(output) or not expected:
                self.misses += 1
                return None
            if sha256_file(output) != expected:
                self.misses += 1
                return None
            cached_ext = os.path.splitext(str(meta["output_name"]))[1].lower()
            wanted_ext = os.path.splitext(destination)[1].lower()
            if cached_ext and wanted_ext and cached_ext != wanted_ext:
                # Never hand back a payload in a container the caller did not
                # ask for: a PNG copied to ``texture.dds`` would corrupt the
                # overlay while still passing the extension guard downstream.
                self.misses += 1
                return None
            os.makedirs(os.path.dirname(os.path.abspath(destination)) or ".",
                        exist_ok=True)
            shutil.copyfile(output, destination)
            self.hits += 1
            return meta
        except Exception:  # noqa: BLE001 - a corrupt cache entry is a miss
            self.misses += 1
            return None

    def store(self, key: str, output: str, meta: dict) -> bool:
        if not self.enabled or not os.path.isfile(output):
            return False
        base, meta_path = self._paths(key)
        new_extension = os.path.splitext(output)[1].lower()
        if os.path.isfile(meta_path):
            try:
                existing = load_json(meta_path)
            except Exception:  # noqa: BLE001 - treat unreadable meta as absent
                existing = {}
            existing_extension = os.path.splitext(
                str(existing.get("output_name") or ""))[1].lower()
            if existing_extension == new_extension:
                return False
        os.makedirs(base, exist_ok=True)
        extension = new_extension
        output_name = "output" + extension
        temp_dir = base + ".tmp"
        if os.path.isdir(temp_dir):
            shutil.rmtree(temp_dir)
        os.makedirs(temp_dir)
        try:
            shutil.copyfile(output, os.path.join(temp_dir, output_name))
            payload = dict(meta)
            payload["output_name"] = output_name
            payload["output_sha256"] = sha256_file(output)
            payload["output_bytes"] = os.path.getsize(output)
            dump_json(payload, os.path.join(temp_dir, "meta.json"),
                      sort_keys=True)
            if os.path.isdir(base):
                shutil.rmtree(base)
            os.replace(temp_dir, base)
            return True
        finally:
            if os.path.isdir(temp_dir):
                shutil.rmtree(temp_dir, ignore_errors=True)

    def summary(self) -> dict:
        return {
            "enabled": self.enabled,
            "root": self.root,
            "hits": self.hits,
            "misses": self.misses,
        }
