"""Asset-pack resolution and batch candidate runs (M2 file layer only).

This is not a plugin resolver. It uses the existing converter VFS to select the
winning loose/BSA file for each virtual path, then builds one deterministic
candidate per selected NIF. Effective ESM/ESP records and scene semantics are
explicitly outside this milestone.
"""

from __future__ import annotations

import json
import os
import shutil

from ..adapters.sources import (model_sources, normalize_sources,
                                portable_snapshot, resolve_pack)
from ..errors import Conflict, Unsupported, ValidationError
from ..models import validate_policy, validate_target
from ..util import (new_id, safe_path, sha256_file, sha256_json, utcnow,
                    write_bytes_atomic)
from .events import append_in_transaction
from .usage import normalize_budget

MAX_TEXTURE_BYTES = 64 * 1024 * 1024


class PackService:
    def __init__(self, project):
        self.project = project

    @property
    def db(self):
        return self.project.db

    def sources(self) -> dict:
        value = (self.project.local.get("sources") or {})
        return normalize_sources(value)

    def snapshot(self) -> dict:
        resolved = resolve_pack(self.sources(), hash_files=False)
        value = portable_snapshot(resolved)
        value["supported"] = bool(value.get("files"))
        value["blocking"] = [] if value.get("files") else [
            "no static NIF files were found in the resolved pack"]
        value["reader_versions"] = {
            "studio": _studio_version(), "converter": resolved["vfs"].get(
                "converter_version")}
        return value

    def scan(self) -> dict:
        snapshot = self.snapshot()
        return {
            "snapshot": snapshot,
            "source": {
                "basename": _pack_name(self.project),
                "supported": snapshot["supported"],
                "blocking": snapshot["blocking"],
                "warnings": snapshot.get("warnings") or [],
                "layers": snapshot.get("layers") or [],
                "counts": snapshot.get("counts") or {},
                "files": snapshot.get("files") or [],
            },
        }

    def catalog(self, *, query: str = "", offset: int = 0,
                limit: int = 100) -> dict:
        """Searchable, paginated list of winning static NIFs.

        This is the explicit selection surface; ``limit`` is a safety cap, not
        the user's scope choice.
        """
        resolved = resolve_pack(self.sources(), hash_files=False)
        models = [item for item in resolved["files"]
                  if item.get("kind") == "model"]
        text = str(query or "").strip().lower()
        if text:
            models = [item for item in models
                      if text in item["virtual_path"].lower()]
        models.sort(key=lambda item: item["virtual_path"].lower())
        total = len(models)
        offset = max(0, int(offset))
        limit = max(1, min(200, int(limit)))
        page = models[offset:offset + limit]
        return {
            "total": total,
            "offset": offset,
            "limit": limit,
            "query": text,
            "assets": [{
                "virtual_path": item["virtual_path"],
                "bytes": item.get("bytes"),
                "sha256": item.get("sha256"),
                "source_layer": item.get("source_mod"),
                "source_type": item.get("source_type"),
                "archive": item.get("archive"),
                "shadowed_by": list(item.get("shadowed_by") or []),
            } for item in page],
            "note": "Search and select explicit virtual paths; the batch cap "
                    "remains a protective limit.",
        }

    def select_assets(self, resolved: dict, *,
                      assets: list[str] | None = None,
                      limit: int = 8) -> list[dict]:
        selected = [str(value).strip() for value in (assets or [])
                    if str(value).strip()]
        if selected:
            wanted = {value.replace("\\", "/").lower() for value in selected}
            found = [item for item in resolved["files"]
                     if item.get("kind") == "model"
                     and item["virtual_path"].lower() in wanted]
            order = {value.replace("\\", "/").lower(): index
                     for index, value in enumerate(selected)}
            found.sort(key=lambda item: order.get(
                item["virtual_path"].lower(), 10_000))
            if not found:
                raise ValidationError(
                    "none of the selected virtual paths is a winning static "
                    "NIF in this snapshot")
            return found[:max(1, min(32, int(limit)))]
        return model_sources(resolved, limit=limit)

    def _texture_index(self, resolved: dict) -> dict[str, dict]:
        return {item["virtual_path"].lower(): item
                for item in resolved["files"]
                if item.get("kind") == "texture"}

    def _nif_textures(self, source_path: str) -> list[str]:
        from ..adapters import ensure_tools_path
        ensure_tools_path()
        import nif as nif_mod
        try:
            with open(source_path, "rb") as handle:
                data = handle.read(MAX_TEXTURE_BYTES)
            scene = nif_mod.NifFile(data).scene()
        except Exception:  # noqa: BLE001 - a broken NIF is handled elsewhere
            return []
        values = []
        for path in (list(scene.textures) + list(scene.normal_textures)
                     + list(getattr(scene, "shader_textures", []))):
            if path and path not in values:
                values.append(path)
        return values

    def _texture_candidates(self, path: str) -> list[str]:
        value = str(path or "").replace("\\", "/").lstrip("/")
        if value.lower().startswith("data/"):
            value = value[5:]
        candidates = [value]
        if not value.lower().startswith("textures/"):
            candidates.insert(0, "textures/" + value)
        return candidates

    def _materialize_texture(self, item: dict, cache_root: str) -> dict:
        virtual = item["virtual_path"]
        destination = safe_path(cache_root, "Data/" + virtual)
        sidecar = destination + ".sha256"
        os.makedirs(os.path.dirname(destination), exist_ok=True)
        if os.path.isfile(destination) and os.path.isfile(sidecar):
            try:
                with open(sidecar, "r", encoding="ascii") as handle:
                    expected = handle.read().strip()
                if expected and sha256_file(destination) == expected:
                    return {"virtual_path": virtual, "sha256": expected,
                            "source_type": item.get("source_type"),
                            "bytes": os.path.getsize(destination),
                            "cached": True}
            except OSError:
                pass
        if item.get("source_type") == "bsa":
            data = self._read_bsa_entry(item)
        else:
            source = item.get("source_path")
            if not source or not os.path.isfile(source):
                raise ValidationError(
                    f"{virtual}: the winning texture file is missing")
            if os.path.getsize(source) > MAX_TEXTURE_BYTES:
                raise ValidationError(
                    f"{virtual}: texture exceeds the {MAX_TEXTURE_BYTES}-byte "
                    "limit")
            with open(source, "rb") as handle:
                data = handle.read()
        if len(data) > MAX_TEXTURE_BYTES:
            raise ValidationError(
                f"{virtual}: texture exceeds the {MAX_TEXTURE_BYTES}-byte "
                "limit")
        write_bytes_atomic(destination, data)
        digest = sha256_file(destination)
        write_bytes_atomic(sidecar, digest.encode("ascii"))
        return {"virtual_path": virtual, "sha256": digest,
                "source_type": item.get("source_type"),
                "bytes": len(data), "cached": False}

    def _read_bsa_entry(self, item: dict) -> bytes:
        from ..adapters import ensure_tools_path
        ensure_tools_path()
        import bsa as bsa_mod
        archive = bsa_mod.Bsa(item["source_path"])
        wanted = (item.get("inner") or item["virtual_path"]).replace(
            "\\", "/").lower()
        entry = next((candidate for candidate in archive.entries
                      if candidate.path.replace("\\", "/").lower() == wanted),
                     None)
        if entry is None:
            raise ValidationError(
                f"{item['virtual_path']}: BSA entry disappeared")
        return archive.read(entry, max_output_bytes=MAX_TEXTURE_BYTES)

    def resolve_textures(self, item: dict, resolved: dict,
                         signature: str) -> dict:
        """Materialize the winning textures for one NIF from the same snapshot."""
        cache_root = os.path.join(
            self.project.root, "cache", "pack", str(signature)[:16])
        index = self._texture_index(resolved)
        report = []
        missing = []
        for texture in self._nif_textures(item["source_path"]):
            winner = None
            for candidate in self._texture_candidates(texture):
                winner = index.get(candidate.lower())
                if winner is not None:
                    break
            if winner is None:
                missing.append(texture)
                continue
            try:
                report.append(self._materialize_texture(winner, cache_root))
            except Exception as exc:  # noqa: BLE001 - one texture must not
                missing.append(f"{texture}: {exc}")
        if not report and not missing:
            support = "not_applicable"
        elif report and not missing:
            support = "resolved"
        elif report:
            support = "partial"
        else:
            support = "not_resolved"
        return {
            "root": cache_root,
            "support": support,
            "textures": report,
            "missing": missing,
        }

    def create_run(self, *, ratios=None, weight_scales=None, profile=None,
                   policy=None, idempotency_key=None, views=None,
                   size: int = 384, limit: int = 8,
                   assets: list[str] | None = None,
                   ai: dict | None = None) -> dict:
        if ai and ai.get("enabled"):
            raise Unsupported(
                "AI advisory for a whole asset pack is not implemented yet; "
                "use the batch agent or optimize one asset project")
        key = _key(idempotency_key)
        if key:
            existing = self.db.one(
                "SELECT id FROM runs WHERE project_id = ? AND "
                "idempotency_key = ?", (self.project.project_id, key))
            if existing:
                return self.project.runs.detail(existing["id"])
        resolved = resolve_pack(self.sources(), hash_files=False)
        selected_assets = self.select_assets(
            resolved, assets=assets, limit=limit)
        if not selected_assets:
            raise ValidationError(
                "the resolved pack has no supported static NIF files")
        skipped = []
        texture_reports = {}
        for item in list(selected_assets):
            try:
                if item.get("source_type") == "bsa":
                    item["source_path"] = self._materialize_bsa(item)
                item["sha256"] = sha256_file(item["source_path"])
                texture = self.resolve_textures(
                    item, resolved, resolved["vfs"].get("signature") or "")
                item["_texture"] = texture
                texture_reports[item["virtual_path"]] = {
                    "support": texture["support"],
                    "textures": texture["textures"],
                    "missing": texture["missing"],
                }
            except Exception as exc:  # noqa: BLE001 - one bad archive entry
                skipped.append(f"{item['virtual_path']}: {exc}")
                selected_assets.remove(item)
        if not selected_assets:
            raise ValidationError(
                "no readable static NIF assets remained: "
                + "; ".join(skipped[:3]))
        ratio = float((ratios or [0.5])[0])
        if not 0.02 <= ratio <= 0.98:
            raise ValidationError("ratio must be between 0.02 and 0.98")
        profile_name = profile or self.project.settings.get(
            "profile", "static_prop")
        from niflod.recipes import load_profile
        try:
            load_profile(profile_name)
        except Exception as exc:  # noqa: BLE001
            raise ValidationError(f"unknown profile {profile_name!r}: {exc}") \
                from exc
        policy_value = validate_policy(policy or self.project.settings.get(
            "policy"))
        policy_value["ai"] = normalize_budget(policy_value.get("ai"))
        target = validate_target(self.project.settings.get("target"))
        snapshot = portable_snapshot(
            resolved, selected=[item["virtual_path"]
                                for item in selected_assets])
        snapshot["supported"] = True
        snapshot["blocking"] = []
        snapshot["reader_versions"] = {
            "studio": _studio_version(),
            "converter": resolved["vfs"].get("converter_version")}
        snapshot.setdefault("warnings", []).extend(skipped)
        supports = [value["support"] for value in texture_reports.values()]
        if supports and all(value in ("resolved", "not_applicable")
                            for value in supports):
            snapshot["texture_support"] = "resolved"
        elif any(value in ("resolved", "partial") for value in supports):
            snapshot["texture_support"] = "partial"
        else:
            snapshot["texture_support"] = "not_resolved"
        snapshot["textures"] = texture_reports
        if snapshot["texture_support"] not in ("resolved",):
            snapshot.setdefault("warnings", []).append(
                "some preview textures could not be resolved from the same "
                "winning VFS snapshot")
        run_id = new_id("run")
        now = utcnow()
        views_value = views or ["three_quarter", "front"]
        with self.db.transaction() as db:
            db.insert("runs", {
                "id": run_id, "project_id": self.project.project_id,
                "kind": "asset_pack", "state": "running", "paused": 0,
                "input_snapshot_json": json.dumps(snapshot, sort_keys=True),
                "target_json": json.dumps(target, sort_keys=True),
                "policy_json": json.dumps(policy_value, sort_keys=True),
                "manifest_json": None, "summary_json": None,
                "created_at": now, "started_at": now, "finished_at": None,
                "error": None, "revision": 1, "idempotency_key": key,
                "ai_json": json.dumps({"enabled": False}, sort_keys=True),
            })
            for item in selected_assets:
                virtual = item["virtual_path"]
                asset_id = "asset_" + sha256_json([
                    virtual.lower(), item.get("sha256") or ""])[:16]
                slug = _slug(virtual) + "_" + asset_id[-6:]
                analyze_id = new_id("task")
                candidates_id = new_id("task")
                texture = item.get("_texture") or {
                    "root": "", "support": "not_resolved",
                    "textures": [], "missing": []}
                base = {
                    "source_path": item["source_path"],
                    "profile": profile_name,
                    "views": views_value,
                    "size": max(128, min(1024, int(size))),
                    "game": texture["root"],
                    "texture_support": texture["support"],
                    "texture_report": texture["textures"],
                    "asset_id": asset_id,
                    "virtual_path": virtual,
                    "label_prefix": slug + "/",
                }
                db.insert("tasks", {
                    "id": analyze_id, "run_id": run_id,
                    "kind": "analyze_asset", "state": "queued",
                    "deps_json": "[]",
                    "payload_json": json.dumps(base, sort_keys=True),
                    "input_hash": item.get("sha256"),
                    "output_json": None, "progress": 0,
                    "message": "queued", "attempts": 0, "max_attempts": 1,
                    "idempotency_key": f"analyze:{asset_id}",
                    "created_at": now, "started_at": None,
                    "finished_at": None, "error": None, "optional": 1,
                })
                db.insert("tasks", {
                    "id": candidates_id, "run_id": run_id,
                    "kind": "build_candidates", "state": "queued",
                    "deps_json": json.dumps([analyze_id]),
                    "payload_json": json.dumps({
                        **base,
                        "ratios": [ratio],
                        "weight_scales": [1.0],
                        "max_candidates": 1,
                        "policy": policy_value,
                    }, sort_keys=True),
                    "input_hash": item.get("sha256"),
                    "output_json": None, "progress": 0,
                    "message": "waiting for analysis", "attempts": 0,
                    "max_attempts": 2,
                    "idempotency_key": f"candidates:{asset_id}",
                    "created_at": now, "started_at": None,
                    "finished_at": None, "error": None, "optional": 1,
                })
            append_in_transaction(db, run_id, "run_started", {
                "kind": "asset_pack", "assets": len(selected_assets),
                "ratio": ratio, "profile": profile_name,
                "vfs_signature": snapshot.get("signature"),
                "texture_support": snapshot.get("texture_support"),
            })
        self.project.scheduler.start()
        self.project.scheduler.wake()
        return self.project.runs.detail(run_id)

    def source_for(self, virtual_path: str):
        resolved = resolve_pack(self.sources(), hash_files=False)
        for item in resolved["files"]:
            if item["virtual_path"].lower() == virtual_path.lower():
                return item
        return None

    def winner_source(self, virtual_path: str) -> dict:
        item = self.source_for(virtual_path)
        if item is None:
            raise Conflict(
                f"{virtual_path}: the virtual path is no longer provided")
        source = item["source_path"]
        if item.get("source_type") == "bsa":
            source = self._materialize_bsa(item)
        from ..util import sha256_file
        return {"source_path": source, "sha256": sha256_file(source),
                "item": item}

    def _materialize_bsa(self, item: dict) -> str:
        import sys
        tools = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))
        assets = os.path.join(tools, "assets")
        if assets not in sys.path:
            sys.path.insert(0, assets)
        import bsa as bsa_mod
        archive = bsa_mod.Bsa(item["source_path"])
        wanted = (item.get("inner") or item["virtual_path"]).lower()
        entry = next((candidate for candidate in archive.entries
                      if candidate.path.replace("\\", "/").lower() == wanted),
                     None)
        if entry is None:
            raise ValidationError(
                f"{item['virtual_path']}: BSA entry disappeared")
        data = archive.read(entry, max_output_bytes=64 * 1024 * 1024)
        cache = os.path.join(self.project.root, "cache", "pack")
        os.makedirs(cache, exist_ok=True)
        from ..util import sha256_file, write_bytes_atomic
        digest = sha256_json([sha256_file(item["source_path"]),
                              item["virtual_path"]])[:24]
        path = os.path.join(cache, digest + ".bin")
        sidecar = path + ".sha256"
        if os.path.isfile(path) and os.path.isfile(sidecar):
            try:
                with open(sidecar, "r", encoding="ascii") as handle:
                    expected = handle.read().strip()
                if expected and sha256_file(path) == expected:
                    return path
            except OSError:
                pass
        data = archive.read(entry, max_output_bytes=64 * 1024 * 1024)
        write_bytes_atomic(path, data)
        write_bytes_atomic(sidecar, sha256_file(path).encode("ascii"))
        return path


def _pack_name(project) -> str:
    data = (project.local.get("sources") or {}).get("data")
    if data:
        return os.path.basename(os.path.dirname(data.rstrip("\\/"))) or "Data"
    return "MO2 profile"


def _slug(virtual: str) -> str:
    stem = virtual.replace("\\", "/").rsplit("/", 1)[-1]
    stem = os.path.splitext(stem)[0].lower()
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in stem)
    return safe[:40] or "asset"


def _key(value):
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    if len(text) > 200:
        raise ValidationError("idempotency key is too long")
    return text


def _studio_version() -> str:
    from .. import __version__
    return __version__
