"""Immutable, content-addressed artifact store.

Workers write into ``staging/<attempt-id>/``.  The main process is the only
writer of the canonical store: it checks that every returned path is inside the
attempt staging directory, hashes the bytes, copies them, re-hashes the copy and
only then records the artifact.  A recorded artifact is never modified.
"""

from __future__ import annotations

import os
import shutil
import tempfile

from ..errors import Conflict, NotFound, ValidationError
from ..util import is_within, new_id, safe_path, sha256_file, utcnow


class ArtifactStore:
    def __init__(self, db, project_id: str, root: str, *,
                 max_bytes: int = 512 * 1024 * 1024):
        self.db = db
        self.project_id = project_id
        self.root = os.path.abspath(root)
        self.max_bytes = int(max_bytes)
        os.makedirs(self.root, exist_ok=True)

    def _blob_path(self, sha: str) -> str:
        return os.path.join(self.root, sha[:2], sha)

    def ingest(self, path: str, *, kind: str, name: str, staging_dir: str,
               run_id: str | None = None, task_id: str | None = None) -> dict:
        absolute = os.path.abspath(path)
        if not os.path.isfile(absolute):
            raise ValidationError(f"worker returned a missing file: {name}")
        if not is_within(absolute, staging_dir):
            raise ValidationError(
                f"worker returned a path outside its staging directory: {name}")
        size = os.path.getsize(absolute)
        if size > self.max_bytes:
            raise ValidationError(
                f"{name} is {size} bytes; the artifact limit is "
                f"{self.max_bytes} bytes")
        sha = sha256_file(absolute, limit=self.max_bytes)
        target = self._blob_path(sha)
        if os.path.isfile(target):
            if sha256_file(target, limit=self.max_bytes) != sha:
                raise Conflict(
                    f"content-addressed artifact {sha[:12]} is corrupt")
        else:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            fd, temporary = tempfile.mkstemp(
                prefix=".ingest-", dir=os.path.dirname(target))
            try:
                with os.fdopen(fd, "wb") as out, open(absolute, "rb") as src:
                    shutil.copyfileobj(src, out, 1024 * 1024)
                    out.flush()
                    os.fsync(out.fileno())
                if sha256_file(temporary, limit=self.max_bytes) != sha:
                    raise Conflict("artifact changed while it was copied")
                os.replace(temporary, target)
            finally:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass

        artifact_id = self._artifact_id(sha, kind, name)
        row = self.db.one("SELECT * FROM artifacts WHERE id = ?", (artifact_id,))
        if row is None:
            self.db.insert("artifacts", {
                "id": artifact_id,
                "project_id": self.project_id,
                "run_id": run_id,
                "task_id": task_id,
                "kind": kind,
                "name": name,
                "sha256": sha,
                "size": size,
                "rel_path": os.path.relpath(target, self.root).replace(
                    os.sep, "/"),
                "created_at": utcnow(),
            })
        elif row["sha256"] != sha:
            raise Conflict(f"artifact id collision: {artifact_id}")
        return self.get(artifact_id)

    def _artifact_id(self, sha: str, kind: str, name: str) -> str:
        import hashlib
        suffix = hashlib.sha256(f"{kind}:{name}".encode("utf-8")).hexdigest()[:8]
        project = "".join(ch for ch in self.project_id if ch.isalnum())[-8:]
        return f"art_{project}_{sha[:12]}_{suffix}"

    def get(self, artifact_id: str) -> dict:
        row = self.db.one("SELECT * FROM artifacts WHERE id = ?",
                          (artifact_id,))
        if row is None or row["project_id"] != self.project_id:
            raise NotFound(f"artifact {artifact_id!r} not found")
        value = dict(row)
        value["path"] = self.path_for(value)
        return value

    def path_for(self, artifact: dict) -> str:
        try:
            path = safe_path(self.root, artifact["rel_path"])
        except ValidationError as exc:
            raise Conflict(f"invalid artifact path: {exc}") from exc
        if not os.path.isfile(path):
            raise Conflict(
                f"artifact bytes are missing: {artifact['id']}")
        return path

    def verify(self, artifact: dict | str) -> dict:
        if isinstance(artifact, str):
            artifact = self.get(artifact)
        path = self.path_for(artifact)
        actual = sha256_file(path)
        return {
            "id": artifact["id"],
            "sha256": actual,
            "expected": artifact["sha256"],
            "size": os.path.getsize(path),
            "ok": (actual == artifact["sha256"]
                   and os.path.getsize(path) == artifact["size"]),
        }

    def list(self, *, run_id: str | None = None,
             kind: str | None = None) -> list[dict]:
        sql = "SELECT * FROM artifacts WHERE project_id = ?"
        params: list = [self.project_id]
        if run_id:
            sql += " AND run_id = ?"
            params.append(run_id)
        if kind:
            sql += " AND kind = ?"
            params.append(kind)
        sql += " ORDER BY created_at"
        return [self.get(row["id"])
                for row in self.db.query(sql, params)]
