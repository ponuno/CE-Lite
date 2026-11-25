"""Project creation, opening, snapshots and service composition."""

from __future__ import annotations

import json
import os
import shutil

from .. import PROJECT_FORMAT, PROJECT_FORMAT_VERSION, SCHEMA_VERSION
from ..adapters import ensure_tools_path, inspect_source, source_snapshot, \
    tool_versions
from ..errors import Conflict, NotFound, Unsupported, ValidationError
from ..models import DEFAULT_POLICY, validate_policy, validate_target
from ..storage.artifacts import ArtifactStore
from ..storage.db import Database
from ..storage.lock import (ProjectLock, database_path, load_local,
                            load_settings, project_json, project_local_json)
from ..util import (new_id, read_json, strip_host_paths, utcnow,
                    write_json_atomic)
from .agents import AgentRunner, AgentService
from .agent_loop import AgentLoopService
from .build import BuildService
from .candidates import CandidateService
from .connections import ConnectionService
from .events import EventService
from .packs import PackService
from .runs import RunService
from .secrets import SecretStore


class ProjectService:
    def __init__(self, *, root: str, settings: dict, local: dict,
                 db: Database, lock: ProjectLock, inline_workers: bool = False,
                 start_workers: bool = True, secrets: SecretStore | None = None):
        self.root = os.path.abspath(root)
        self.settings = settings
        self.local = local
        self.db = db
        self.lock = lock
        self.secrets = secrets or SecretStore()
        self.inline_workers = bool(inline_workers)
        self.project_id = settings["id"]
        self.artifacts = ArtifactStore(
            db, self.project_id, os.path.join(self.root, "artifacts"))
        self.events = EventService(db)
        self.candidates = CandidateService(self)
        self.packs = PackService(self)
        self.runs = RunService(self)
        self.builds = BuildService(self)
        self.connections = ConnectionService(self)
        self.agents = AgentService(self)
        self.agent_loop = AgentLoopService(self)
        self.agents.usage.reconcile()
        from ..jobs.scheduler import Scheduler
        self.scheduler = Scheduler(
            db=db, root=self.root, project_id=self.project_id,
            artifacts=self.artifacts, events=self.events,
            max_workers=int(settings.get("workers", 1) or 1),
            inline=self.inline_workers,
            on_task_result=self._on_task_result,
            on_task_failed=self._on_task_failed)
        self.scheduler.special_runners["rank_candidates"] = self._agent_runner
        self.scheduler.special_runners["agent_loop"] = self._agent_loop_runner
        self.scheduler.special_runners["agent_pack_loop"] = \
            self._agent_pack_runner
        self.builds.reconcile()
        self.agent_loop.reconcile()
        if start_workers and self._has_pending_work():
            self.scheduler.start()

    # -- construction ----------------------------------------------------
    @classmethod
    def create(cls, root: str, *, name: str, source_path: str | None = None,
               kind: str = "single_asset", profile: str = "static_prop",
               policy: dict | None = None, target: str | dict = "new3ds",
               workers: int = 1, inline_workers: bool = False,
               secrets: SecretStore | None = None,
               sources: dict | None = None) -> "ProjectService":
        from ..models import KINDS
        if kind not in KINDS:
            raise ValidationError(f"unknown project kind {kind!r}")
        if not KINDS[kind]["supported"]:
            raise Unsupported(
                f"{KINDS[kind]['name']} is not available in this release: "
                f"{KINDS[kind].get('reason', 'not implemented')}")
        root = os.path.abspath(root)
        if os.path.exists(project_json(root)):
            raise Conflict(f"a studio project already exists in {root}")
        from ..adapters.sources import normalize_sources
        if kind == "asset_pack":
            sources = normalize_sources(sources)
            source = sources.get("data") or sources.get("mo2") or ""
            for input_root in [sources.get("data"), *sources.get("mods", [])]:
                if input_root and _is_within(root, input_root):
                    raise ValidationError(
                        "the project root must be outside the pack's input "
                        "roots")
            if sources.get("mo2") and _is_within(root, sources["mo2"]):
                raise ValidationError(
                    "the project root must be outside the MO2 profile")
        else:
            if not source_path:
                raise ValidationError("a source asset is required")
            source = os.path.abspath(os.path.expanduser(source_path))
            if not os.path.isfile(source):
                raise ValidationError(f"source asset does not exist: {source}")
            if source.lower().endswith((".esp", ".esm", ".bsa", ".ba2")):
                raise Unsupported(
                    "plugins and archives are not a single-asset source")
        if os.path.isdir(root) and source and _is_within(
                root, os.path.dirname(source)) \
                and os.path.basename(root).lower() == "data":
            raise ValidationError(
                "the project must not be created inside the game's Data folder")
        os.makedirs(root, exist_ok=True)
        free = shutil.disk_usage(root).free
        if free < 64 * 1024 * 1024:
            raise ValidationError(
                "at least 64 MiB of free space is required in the project root")
        policy_value = validate_policy(policy or DEFAULT_POLICY)
        target_value = validate_target(target)
        ensure_tools_path()
        from niflod.recipes import load_profile
        try:
            load_profile(profile)
        except Exception as exc:  # noqa: BLE001
            raise ValidationError(f"unknown profile {profile!r}: {exc}") from exc
        lock = ProjectLock(root)
        lock.acquire()
        try:
            project_id = new_id("prj")
            now = utcnow()
            settings = {
                "format": PROJECT_FORMAT,
                "format_version": PROJECT_FORMAT_VERSION,
                "schema_version": SCHEMA_VERSION,
                "id": project_id,
                "name": (name or os.path.splitext(os.path.basename(source))[0])[:200],
                "kind": kind,
                "target": target_value,
                "policy": policy_value,
                "profile": profile,
                "workers": max(1, min(4, int(workers))),
                "provider": {"id": "none", "model": None,
                             "configured": False},
                "created_at": now,
                "updated_at": now,
            }
            local = {
                "format": PROJECT_FORMAT,
                "format_version": PROJECT_FORMAT_VERSION,
                "project_id": project_id,
                "source_path": source,
                "sources": sources if kind == "asset_pack" else None,
                "created_on": os.name,
            }
            write_json_atomic(project_json(root), settings)
            write_json_atomic(project_local_json(root), local)
            db = Database(database_path(root))
            db.insert("projects", {
                "id": project_id,
                "schema_version": SCHEMA_VERSION,
                "name": settings["name"],
                "kind": kind,
                "source_path": source,
                "target_json": json.dumps(target_value, sort_keys=True),
                "policy_json": json.dumps(policy_value, sort_keys=True),
                "provider_json": json.dumps(settings["provider"],
                                            sort_keys=True),
                "input_snapshot_json": None,
                "created_at": now,
                "updated_at": now,
                "revision": 1,
            })
            service = cls(root=root, settings=settings, local=local, db=db,
                          lock=lock, inline_workers=inline_workers,
                          secrets=secrets)
            service.refresh_snapshot()
            return service
        except Exception:
            lock.release()
            raise

    @classmethod
    def open(cls, root: str, *, inline_workers: bool = False,
             start_workers: bool = True,
             secrets: SecretStore | None = None) -> "ProjectService":
        root = os.path.abspath(root)
        settings = load_settings(root)
        if not settings:
            raise NotFound(f"no studio project in {root}")
        if settings.get("format") != PROJECT_FORMAT:
            raise Unsupported("unrecognised project format")
        if int(settings.get("format_version", 0)) > PROJECT_FORMAT_VERSION:
            raise Unsupported(
                "this project was created by a newer studio version")
        local = load_local(root)
        if not local.get("source_path"):
            raise Conflict("project.local.json has no source path")
        lock = ProjectLock(root)
        lock.acquire()
        try:
            db = Database(database_path(root))
            row = db.one("SELECT * FROM projects WHERE id = ?",
                         (settings.get("id"),))
            if row is None:
                raise Conflict("project database does not match project.json")
            try:
                stored_provider = json.loads(row["provider_json"] or "{}")
            except (TypeError, json.JSONDecodeError):
                stored_provider = {}
            if stored_provider:
                settings = dict(settings)
                settings["provider"] = stored_provider
            service = cls(root=root, settings=settings, local=local, db=db,
                          lock=lock, inline_workers=inline_workers,
                          start_workers=start_workers, secrets=secrets)
            return service
        except Exception:
            lock.release()
            raise

    def close(self) -> None:
        # Keep the project lock until every child this studio started is gone.
        self.scheduler.stop()
        try:
            self.db.close()
        finally:
            self.lock.release()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    # -- state -----------------------------------------------------------
    @property
    def source_path(self) -> str:
        if self.settings.get("kind") == "asset_pack":
            sources = self.local.get("sources") or {}
            return os.path.abspath(
                sources.get("data") or sources.get("mo2")
                or self.local.get("source_path") or ".")
        return os.path.abspath(self.local["source_path"])

    @property
    def target(self) -> dict:
        return validate_target(self.settings.get("target"))

    @property
    def policy(self) -> dict:
        return validate_policy(self.settings.get("policy"))

    def source_game(self) -> str:
        if self.settings.get("kind") == "asset_pack":
            data = (self.local.get("sources") or {}).get("data")
            if data and os.path.basename(data.rstrip("\\/")).lower() == "data":
                return os.path.dirname(data)
            return ""
        ensure_tools_path()
        from niflod.importer import detect_game
        return detect_game(self.source_path) or ""

    def refresh_snapshot(self) -> dict:
        if self.settings.get("kind") == "asset_pack":
            snapshot = self.packs.snapshot()
            self.db.update("projects", {
                "input_snapshot_json": json.dumps(snapshot, sort_keys=True),
                "updated_at": utcnow(),
                "revision": int(self.db.one(
                    "SELECT revision FROM projects WHERE id = ?",
                    (self.project_id,))["revision"]) + 1,
            }, "id = ?", (self.project_id,))
            return snapshot
        path = self.source_path
        if not os.path.isfile(path):
            snapshot = {
                "schema_version": 1, "kind": "single_asset",
                "source": {"basename": os.path.basename(path),
                           "extension": os.path.splitext(path)[1].lower(),
                           "sha256": None, "size": 0},
                "asset_id": None, "supported": False,
                "blocking": ["the source asset is missing"],
                "warnings": [], "reader_versions": tool_versions(),
                "target": "new3ds",
            }
        else:
            snapshot = source_snapshot(path)
        self.db.update("projects", {
            "input_snapshot_json": json.dumps(snapshot, sort_keys=True),
            "updated_at": utcnow(),
            "revision": int(self.db.one(
                "SELECT revision FROM projects WHERE id = ?",
                (self.project_id,))["revision"]) + 1,
        }, "id = ?", (self.project_id,))
        return snapshot

    def info(self) -> dict:
        row = self.db.one("SELECT * FROM projects WHERE id = ?",
                          (self.project_id,))
        snapshot = json.loads(row["input_snapshot_json"] or "{}")
        provider = dict(self.settings.get("provider") or {"id": "none"})
        if provider.get("connection_id"):
            provider["configured"] = self.connections.configured(
                str(provider["connection_id"]))
        else:
            provider["configured"] = bool(
                provider.get("id") not in (None, "none", "null")
                and self.secrets.configured(provider.get("id")))
        info = {
            "id": self.project_id,
            "schema_version": row["schema_version"],
            "name": row["name"],
            "kind": row["kind"],
            "target": json.loads(row["target_json"]),
            "policy": json.loads(row["policy_json"]),
            "profile": self.settings.get("profile", "static_prop"),
            "workers": int(self.settings.get("workers", 1) or 1),
            "source": {
                "basename": snapshot.get("source", {}).get("basename")
                or os.path.basename(self.source_path),
                "sha256": snapshot.get("source", {}).get("sha256"),
                "size": snapshot.get("source", {}).get("size"),
            },
            "snapshot": snapshot,
            "provider": provider,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "revision": row["revision"],
            "paths": {
                "project": self.root,
                "artifacts": "artifacts",
                "exports": "exports",
                "staging": "staging",
            },
            "counts": {
                "runs": self.db.one(
                    "SELECT COUNT(*) AS n FROM runs WHERE project_id = ?",
                    (self.project_id,))["n"],
                "candidates": self.db.one(
                    "SELECT COUNT(*) AS n FROM candidates c JOIN runs r "
                    "ON r.id = c.run_id WHERE r.project_id = ?",
                    (self.project_id,))["n"],
                "exports": self.db.one(
                    "SELECT COUNT(*) AS n FROM exports WHERE project_id = ?",
                    (self.project_id,))["n"],
            },
        }
        return strip_host_paths(info, root=self.root)

    def scan(self) -> dict:
        if self.settings.get("kind") == "asset_pack":
            return strip_host_paths(self.packs.scan(), root=self.root,
                                    keep_files=True)
        snapshot = self.refresh_snapshot()
        if os.path.isfile(self.source_path):
            info = inspect_source(self.source_path)
            value = {
                "snapshot": snapshot,
                "source": {
                    "basename": info["basename"],
                    "extension": info["extension"],
                    "supported": info["supported"],
                    "blocking": info["blocking"],
                    "warnings": info["warnings"],
                    "health": info["health"],
                },
            }
        else:
            value = {"snapshot": snapshot,
                     "source": {"basename": os.path.basename(
                         self.source_path), "supported": False,
                         "blocking": ["the source asset is missing"],
                         "warnings": []}}
        return strip_host_paths(value, root=self.root)

    def update_settings(self, *, policy=None, profile=None, workers=None,
                        provider=None) -> dict:
        if policy is not None:
            self.settings["policy"] = validate_policy(policy)
        if profile is not None:
            ensure_tools_path()
            from niflod.recipes import load_profile
            try:
                load_profile(profile)
            except Exception as exc:  # noqa: BLE001
                raise ValidationError(
                    f"unknown profile {profile!r}: {exc}") from exc
            self.settings["profile"] = profile
        if workers is not None:
            self.settings["workers"] = max(1, min(4, int(workers)))
            self.scheduler.max_workers = self.settings["workers"]
        if provider is not None:
            if isinstance(provider, str):
                provider = {"id": provider}
            provider = dict(provider or {})
            provider_id = provider.get("id") or "none"
            connection_id = provider.get("connection_id")
            if connection_id:
                profile = self.connections.profile(str(connection_id))
                self.settings["provider"] = {
                    "id": profile.provider, "model": profile.model,
                    "connection_id": profile.id,
                    "configured": self.connections.configured(profile.id),
                }
            elif provider_id in ("none", "null"):
                self.settings["provider"] = {"id": "none", "model": None,
                                             "configured": False}
            else:
                from ..providers.registry import descriptor
                entry = descriptor(provider_id)
                if not entry.available:
                    raise Unsupported(
                        f"provider {provider_id!r} is not available in this "
                        "build")
                model = str(provider.get("model") or "").strip()
                if not model or len(model) > 200:
                    raise ValidationError(
                        f"a model id is required for {provider_id}")
                self.settings["provider"] = {
                    "id": provider_id, "model": model,
                    "configured": self.secrets.configured(provider_id),
                }
        self.settings["updated_at"] = utcnow()
        write_json_atomic(project_json(self.root), self.settings,
                          indent=2)
        self.db.update("projects", {
            "policy_json": json.dumps(self.settings["policy"], sort_keys=True),
            "target_json": json.dumps(self.settings["target"], sort_keys=True),
            "provider_json": json.dumps(self.settings["provider"],
                                        sort_keys=True),
            "updated_at": self.settings["updated_at"],
        }, "id = ?", (self.project_id,))
        return self.info()

    # -- callbacks -------------------------------------------------------
    def _on_task_result(self, task: dict, output: dict) -> None:
        if task["kind"] == "export_candidate":
            self.builds.complete_export(task, output)
        elif task["kind"] == "export_pack":
            self.builds.complete_pack_export(task, output)
        elif task["kind"] == "verify_export":
            self.builds.complete_verify(task, output)

    def _on_task_failed(self, task: dict, message: str) -> None:
        if task["kind"] in ("export_candidate", "export_pack",
                            "verify_export"):
            self.builds.on_task_failed(task, message)

    def _agent_runner(self, *, kind, payload, staging, on_event, **_kwargs):
        payload = dict(payload)
        payload.setdefault("task_id", None)
        return AgentRunner(kind=kind, payload=payload, staging=staging,
                           on_event=on_event, agent_service=self.agents)

    def _agent_loop_runner(self, *, kind, payload, staging, on_event,
                           **_kwargs):
        from .agent_loop import AgentLoopRunner
        return AgentLoopRunner(
            kind=kind, payload=payload, staging=staging, on_event=on_event,
            agent_service=self.agent_loop)

    def _agent_pack_runner(self, *, kind, payload, staging, on_event,
                           **_kwargs):
        from .agent_loop import AgentPackLoopRunner
        return AgentPackLoopRunner(
            kind=kind, payload=payload, staging=staging, on_event=on_event,
            agent_service=self.agent_loop)

    def _has_pending_work(self) -> bool:
        row = self.db.one(
            "SELECT COUNT(*) AS n FROM tasks WHERE state IN "
            "('queued','running')")
        return bool(row and row["n"])


def _is_within(path: str, root: str) -> bool:
    try:
        return os.path.commonpath(
            [os.path.realpath(path), os.path.realpath(root)]) == \
            os.path.realpath(root)
    except (ValueError, OSError):
        return False
