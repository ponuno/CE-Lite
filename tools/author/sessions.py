"""Resumable authoring sessions and content-addressed caching.

Layout::

    session/<session-id>/
      session.json
      queue.json
      decisions.jsonl
      assets/<asset-id>/
      recipes/
      review/
      logs/
      cache/

All writes are atomic so a process failure cannot leave half a session.  The
queue is deterministic and resumable; cache keys include the target profile and
the AI template/model identity so a result is never silently reused elsewhere.
"""

from __future__ import annotations

import datetime
import json
import os
import shutil
import threading

from . import (AUTHOR_VERSION, CACHE_KEY_VERSION, SESSION_VERSION)
from .evidence import asset_kind, sha256_file
from .schemas import (AuthorSchemaError, decision_record, sha256_json,
                      validate_session_meta)


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(
        timespec="seconds")


def _atomic_json(value, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2, sort_keys=True)
        handle.write("\n")
    os.replace(temp, path)
    return path


def _read_json(path: str, default=None):
    if not os.path.isfile(path):
        return default
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _portable(path: str, root: str) -> str:
    try:
        value = os.path.relpath(os.path.abspath(path), os.path.abspath(root))
    except ValueError:
        value = os.path.basename(path)
    return value.replace("\\", "/")


DEFAULT_CONFIG = {
    "max_candidates": 6,
    "max_runtime_s": 120.0,
    "max_output_bytes": 8 * 1024 * 1024,
    "max_ai_requests": 8,
    "max_retries": 1,
    "per_asset_timeout_s": 300.0,
    "ai_rate_limit_per_minute": 30,
    "allow_ai": False,
    "human_only": False,
}


class Session:
    def __init__(self, root: str):
        self.root = os.path.abspath(root)
        self._lock = threading.RLock()
        self.meta_path = os.path.join(self.root, "session.json")
        self.queue_path = os.path.join(self.root, "queue.json")
        self.decisions_path = os.path.join(self.root, "decisions.jsonl")
        self.meta = _read_json(self.meta_path, {})
        self.queue = _read_json(self.queue_path, {"jobs": []})
        report = validate_session_meta(self.meta) if self.meta else {
            "status": "failed", "errors": ["session.json missing"]}
        if report["errors"]:
            raise AuthorSchemaError("invalid session: "
                                    + "; ".join(report["errors"]))

    # -- creation/loading -------------------------------------------------
    @classmethod
    def create(cls, root: str, source: str, game: str = "fnv",
               platform: str = "n3ds-fnv", config: dict | None = None,
               session_id: str | None = None) -> "Session":
        root = os.path.abspath(root)
        os.makedirs(root, exist_ok=True)
        source = os.path.abspath(source)
        session_id = session_id or os.path.basename(root) or "session"
        meta = {
            "session_version": SESSION_VERSION,
            "session_id": session_id,
            "created": _now(),
            "tool_version": AUTHOR_VERSION,
            "source_root": _portable(source, root),
            "target": {"game": game, "platform": platform},
            "config": {**DEFAULT_CONFIG, **(config or {})},
            "assets": [],
            "counts": {"assets": 0, "pending": 0, "approved": 0},
        }
        report = validate_session_meta(meta)
        if report["errors"]:
            raise AuthorSchemaError("invalid session metadata: "
                                    + "; ".join(report["errors"]))
        _atomic_json(meta, os.path.join(root, "session.json"))
        _atomic_json({"jobs": []}, os.path.join(root, "queue.json"))
        for name in ("assets", "recipes", "review", "logs", "cache"):
            os.makedirs(os.path.join(root, name), exist_ok=True)
        session = cls(root)
        session.meta["source_local"] = source
        session.save()
        return session

    def save(self) -> str:
        with self._lock:
            self.meta["counts"] = {
                "assets": len(self.meta.get("assets") or []),
                "pending": sum(1 for job in self.queue.get("jobs") or []
                               if job.get("status") in ("pending", "running")),
                "approved": sum(1 for job in self.queue.get("jobs") or []
                                if job.get("status") == "approved"),
            }
            _atomic_json(self.meta, self.meta_path)
            _atomic_json(self.queue, self.queue_path)
        return self.meta_path

    # -- paths ------------------------------------------------------------
    @property
    def source_root(self) -> str:
        value = self.meta.get("source_local")
        if value:
            return value
        relative = self.meta.get("source_root") or "."
        path = os.path.abspath(os.path.join(self.root, relative))
        return path if os.path.isdir(path) else self.root

    @property
    def target(self) -> dict:
        return self.meta.get("target") or {}

    @property
    def config(self) -> dict:
        return self.meta.get("config") or {}

    def asset_dir(self, asset_id: str) -> str:
        return os.path.join(self.root, "assets", asset_id)

    def evidence_dir(self, asset_id: str) -> str:
        return os.path.join(self.asset_dir(asset_id), "evidence")

    def candidate_dir(self, asset_id: str) -> str:
        return os.path.join(self.asset_dir(asset_id), "candidates")

    def recipe_path(self, asset_id: str) -> str:
        return os.path.join(self.root, "recipes", f"{asset_id}.json")

    @property
    def review_dir(self) -> str:
        return os.path.join(self.root, "review")

    # -- queue ------------------------------------------------------------
    @property
    def jobs(self) -> list[dict]:
        with self._lock:
            return list(self.queue.get("jobs") or [])

    def job(self, asset_id: str) -> dict | None:
        with self._lock:
            for job in self.queue.get("jobs") or []:
                if job.get("asset_id") == asset_id:
                    return job
            return None

    def add_asset(self, path: str, kind: str | None = None,
                  asset_id: str | None = None, save: bool = True) -> dict:
        with self._lock:
            path = os.path.abspath(path)
            kind = kind or asset_kind(path)
            digest = sha256_file(path)
            asset_id = asset_id or self._asset_id(path, digest, kind)
            existing = self.job(asset_id)
            if existing:
                return existing
            relative = _portable(path, self.source_root)
            job = {
                "asset_id": asset_id,
                "kind": kind,
                "source": relative,
                "local_path": path,
                "source_sha256": digest,
                "status": "pending",
                "priority": 0,
                "estimated_cost": 0,
                "attempts": 0,
                "ai_requests": 0,
                "category": "",
                "state": "",
                "updated": _now(),
            }
            self.queue.setdefault("jobs", []).append(job)
            self.queue["jobs"] = sorted(
                self.queue["jobs"],
                key=lambda item: (int(item.get("estimated_cost") or 0),
                                  str(item.get("asset_id"))))
            assets = list(self.meta.get("assets") or [])
            if asset_id not in assets:
                assets.append(asset_id)
            self.meta["assets"] = sorted(assets)
            if save:
                self.save()
            return job

    @staticmethod
    def _asset_id(path: str, digest: str, kind: str) -> str:
        stem = os.path.splitext(os.path.basename(path))[0].lower()
        safe = "".join(ch if ch.isalnum() or ch in "-_" else "_"
                       for ch in stem)
        return f"{kind}_{safe}_{digest[:8]}"

    def next_jobs(self, limit: int | None = None,
                  include_failed: bool = False) -> list[dict]:
        allowed = {"pending", "running"}
        if include_failed:
            allowed.add("failed")
        jobs = [job for job in self.jobs if job.get("status") in allowed]
        jobs.sort(key=lambda item: (int(item.get("estimated_cost") or 0),
                                    str(item.get("asset_id"))))
        return jobs[:limit] if limit else jobs

    def update_job(self, asset_id: str, **values) -> dict:
        with self._lock:
            job = self.job(asset_id)
            if job is None:
                raise KeyError(f"unknown asset {asset_id!r}")
            job.update(values)
            job["updated"] = _now()
            self.save()
            return job

    def set_asset_state(self, asset_id: str, state: str, *,
                        actor: str = "", payload: dict | None = None,
                        job_status: str | None = None) -> dict:
        with self._lock:
            record = decision_record(asset_id, state, payload or {},
                                     actor=actor)
            os.makedirs(os.path.dirname(self.decisions_path) or ".",
                        exist_ok=True)
            with open(self.decisions_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, sort_keys=True) + "\n")
            values = {"state": state}
            if job_status:
                values["status"] = job_status
            self.update_job(asset_id, **values)
            return record

    def decisions(self, asset_id: str | None = None) -> list[dict]:
        with self._lock:
            if not os.path.isfile(self.decisions_path):
                return []
            result = []
            with open(self.decisions_path, "r", encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if asset_id is None or record.get("asset_id") == asset_id:
                        result.append(record)
            return result

    # -- artifact helpers -------------------------------------------------
    def write_json(self, asset_id: str, name: str, value) -> str:
        with self._lock:
            return _atomic_json(value, os.path.join(self.asset_dir(asset_id),
                                                    name))

    def read_json(self, asset_id: str, name: str, default=None):
        with self._lock:
            return _read_json(os.path.join(self.asset_dir(asset_id), name),
                              default)

    def log(self, name: str, value: dict) -> str:
        with self._lock:
            directory = os.path.join(self.root, "logs")
            os.makedirs(directory, exist_ok=True)
            path = os.path.join(directory, name)
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(value, sort_keys=True) + "\n")
            return path

    # -- cache ------------------------------------------------------------
    def cache_key(self, *, source_sha256: str, normalized_hash: str,
                  settings: dict, profile: str, profile_version,
                  prompt_version: str, model: str) -> str:
        payload = {
            "cache_key_version": CACHE_KEY_VERSION,
            "tool_version": AUTHOR_VERSION,
            "source_sha256": source_sha256,
            "normalized_hash": normalized_hash,
            "settings": settings,
            "profile": profile,
            "profile_version": profile_version,
            "target": self.target,
            "prompt_version": prompt_version,
            "model": model,
        }
        return sha256_json(payload)

    def cache_lookup(self, key: str) -> dict | None:
        with self._lock:
            path = os.path.join(self.root, "cache", key[:2], key + ".json")
            return _read_json(path)

    def cache_store(self, key: str, value: dict) -> str:
        with self._lock:
            path = os.path.join(self.root, "cache", key[:2], key + ".json")
            return _atomic_json(value, path)

    # -- maintenance ------------------------------------------------------
    def copy_asset_dir(self, asset_id: str, destination: str) -> str:
        source = self.asset_dir(asset_id)
        if not os.path.isdir(source):
            raise FileNotFoundError(source)
        os.makedirs(destination, exist_ok=True)
        target = os.path.join(destination, asset_id)
        if os.path.exists(target):
            shutil.rmtree(target)
        shutil.copytree(source, target)
        return target
