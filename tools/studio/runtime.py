"""Runtime registry for open studio projects.

A lock is held per project directory for the whole lifetime of the service.
The API can create a project or open an existing one; every endpoint resolves
the project by its studio id, never by a host path supplied in the request.
"""

from __future__ import annotations

import os
import threading

from .errors import Conflict, NotFound
from .services.projects import ProjectService
from .services.secrets import SecretStore


class StudioRuntime:
    def __init__(self, *, inline_workers: bool = False,
                 secrets: SecretStore | None = None):
        self.inline_workers = bool(inline_workers)
        self.secrets = secrets or SecretStore()
        self._projects: dict[str, ProjectService] = {}
        self._roots: dict[str, str] = {}
        self._lock = threading.RLock()

    def open(self, root: str) -> ProjectService:
        absolute = os.path.abspath(root)
        key = os.path.normcase(os.path.realpath(absolute))
        with self._lock:
            for project in self._projects.values():
                if os.path.normcase(os.path.realpath(project.root)) == key:
                    return project
            project = ProjectService.open(
                absolute, inline_workers=self.inline_workers,
                secrets=self.secrets)
            self._projects[project.project_id] = project
            self._roots[key] = project.project_id
            return project

    def create(self, root: str, **kwargs) -> ProjectService:
        absolute = os.path.abspath(root)
        key = os.path.normcase(os.path.realpath(absolute))
        with self._lock:
            if key in self._roots:
                raise Conflict("this project is already open")
            project = ProjectService.create(
                absolute, inline_workers=self.inline_workers,
                secrets=self.secrets, **kwargs)
            self._projects[project.project_id] = project
            self._roots[key] = project.project_id
            return project

    def get(self, project_id: str) -> ProjectService:
        with self._lock:
            project = self._projects.get(project_id)
        if project is None:
            raise NotFound(f"project {project_id!r} is not open")
        return project

    def list(self) -> list[dict]:
        with self._lock:
            projects = list(self._projects.values())
        return [project.info() for project in projects]

    def project_for_run(self, run_id: str) -> ProjectService:
        with self._lock:
            values = list(self._projects.values())
        for project in values:
            row = project.db.one("SELECT project_id FROM runs WHERE id = ?",
                                 (run_id,))
            if row:
                return project
        raise NotFound(f"run {run_id!r} not found")

    def project_for_candidate(self, candidate_id: str) -> ProjectService:
        with self._lock:
            values = list(self._projects.values())
        for project in values:
            row = project.db.one(
                "SELECT r.project_id FROM candidates c JOIN runs r "
                "ON r.id = c.run_id WHERE c.id = ?", (candidate_id,))
            if row:
                return project
        raise NotFound(f"candidate {candidate_id!r} not found")

    def project_for_asset(self, asset_id: str) -> ProjectService:
        with self._lock:
            values = list(self._projects.values())
        for project in values:
            row = project.db.one(
                "SELECT r.project_id FROM candidates c JOIN runs r "
                "ON r.id = c.run_id WHERE c.asset_id = ? LIMIT 1",
                (asset_id,))
            if row:
                return project
        raise NotFound(f"asset {asset_id!r} not found")

    def project_for_agent_run(self, agent_run_id: str) -> ProjectService:
        with self._lock:
            values = list(self._projects.values())
        for project in values:
            row = project.db.one(
                "SELECT project_id FROM agent_runs WHERE id = ?",
                (agent_run_id,))
            if row:
                return project
        raise NotFound(f"agent run {agent_run_id!r} not found")

    def project_for_connection(self, connection_id: str) -> ProjectService:
        with self._lock:
            values = list(self._projects.values())
        for project in values:
            row = project.db.one(
                "SELECT project_id FROM connections WHERE id = ?",
                (connection_id,))
            if row:
                return project
        raise NotFound(f"connection {connection_id!r} not found")

    def artifact(self, artifact_id: str):
        with self._lock:
            values = list(self._projects.values())
        for project in values:
            try:
                artifact = project.artifacts.get(artifact_id)
                return project, artifact
            except NotFound:
                continue
        raise NotFound(f"artifact {artifact_id!r} not found")

    def export(self, export_id: str):
        with self._lock:
            values = list(self._projects.values())
        for project in values:
            try:
                return project, project.builds.get(export_id)
            except NotFound:
                continue
        raise NotFound(f"export {export_id!r} not found")

    def close(self) -> None:
        with self._lock:
            values = list(self._projects.values())
            self._projects.clear()
            self._roots.clear()
        for project in values:
            try:
                project.close()
            except Exception:  # noqa: BLE001
                pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False
