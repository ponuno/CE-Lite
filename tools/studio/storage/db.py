"""SQLite repository for project, run, task, event and review state.

SQLite is the canonical state.  JSON files are portable manifests and reports.
Every mutation goes through a transaction; callers never edit the database from
an HTTP handler directly.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading

from ..errors import Conflict
from ..util import read_json, write_json_atomic

MIGRATIONS: list[tuple[int, list[str]]] = [
    (1, [
        """
        CREATE TABLE meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        )
        """,
        """
        CREATE TABLE projects (
            id TEXT PRIMARY KEY,
            schema_version INTEGER NOT NULL,
            name TEXT NOT NULL,
            kind TEXT NOT NULL,
            source_path TEXT NOT NULL,
            target_json TEXT NOT NULL,
            policy_json TEXT NOT NULL,
            input_snapshot_json TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 1
        )
        """,
        """
        CREATE TABLE runs (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL REFERENCES projects(id),
            kind TEXT NOT NULL,
            state TEXT NOT NULL,
            paused INTEGER NOT NULL DEFAULT 0,
            input_snapshot_json TEXT NOT NULL,
            target_json TEXT NOT NULL,
            policy_json TEXT NOT NULL,
            manifest_json TEXT,
            summary_json TEXT,
            created_at TEXT NOT NULL,
            started_at TEXT,
            finished_at TEXT,
            error TEXT,
            revision INTEGER NOT NULL DEFAULT 1,
            idempotency_key TEXT
        )
        """,
        "CREATE UNIQUE INDEX runs_idem ON runs(project_id, idempotency_key) "
        "WHERE idempotency_key IS NOT NULL",
        "CREATE INDEX runs_project ON runs(project_id, created_at)",
        """
        CREATE TABLE tasks (
            id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL REFERENCES runs(id),
            kind TEXT NOT NULL,
            state TEXT NOT NULL,
            deps_json TEXT NOT NULL DEFAULT '[]',
            payload_json TEXT NOT NULL,
            input_hash TEXT,
            output_json TEXT,
            progress REAL NOT NULL DEFAULT 0,
            message TEXT NOT NULL DEFAULT '',
            attempts INTEGER NOT NULL DEFAULT 0,
            max_attempts INTEGER NOT NULL DEFAULT 2,
            idempotency_key TEXT,
            created_at TEXT NOT NULL,
            started_at TEXT,
            finished_at TEXT,
            error TEXT
        )
        """,
        "CREATE UNIQUE INDEX tasks_idem ON tasks(run_id, idempotency_key) "
        "WHERE idempotency_key IS NOT NULL",
        "CREATE INDEX tasks_state ON tasks(run_id, state)",
        """
        CREATE TABLE attempts (
            id TEXT PRIMARY KEY,
            task_id TEXT NOT NULL REFERENCES tasks(id),
            state TEXT NOT NULL,
            worker TEXT,
            pid INTEGER,
            staging_rel TEXT NOT NULL,
            started_at TEXT NOT NULL,
            finished_at TEXT,
            lease_until TEXT,
            error TEXT
        )
        """,
        "CREATE INDEX attempts_task ON attempts(task_id, started_at)",
        """
        CREATE TABLE events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT NOT NULL,
            task_id TEXT,
            attempt_id TEXT,
            type TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX events_run ON events(run_id, id)",
        """
        CREATE TABLE artifacts (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            run_id TEXT,
            task_id TEXT,
            kind TEXT NOT NULL,
            name TEXT NOT NULL,
            sha256 TEXT NOT NULL,
            size INTEGER NOT NULL,
            rel_path TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX artifacts_run ON artifacts(run_id, kind)",
        """
        CREATE TABLE candidates (
            id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL REFERENCES runs(id),
            asset_id TEXT NOT NULL,
            parent_id TEXT,
            label TEXT NOT NULL,
            status TEXT NOT NULL,
            evidence TEXT NOT NULL DEFAULT 'built',
            settings_json TEXT NOT NULL,
            operations_json TEXT NOT NULL DEFAULT '[]',
            risks_json TEXT NOT NULL DEFAULT '[]',
            metrics_json TEXT NOT NULL,
            validation_json TEXT NOT NULL,
            review_json TEXT NOT NULL DEFAULT '{"status":"pending"}',
            policy_json TEXT NOT NULL DEFAULT '{}',
            artifacts_json TEXT NOT NULL DEFAULT '{}',
            recipe_artifact_id TEXT,
            created_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX candidates_run ON candidates(run_id, created_at)",
        """
        CREATE TABLE decisions (
            id TEXT PRIMARY KEY,
            candidate_id TEXT NOT NULL REFERENCES candidates(id),
            actor TEXT NOT NULL,
            action TEXT NOT NULL,
            scope TEXT NOT NULL,
            evidence_json TEXT NOT NULL,
            policy_version TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX decisions_candidate ON decisions(candidate_id, created_at)",
        """
        CREATE TABLE exports (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            candidate_id TEXT NOT NULL,
            state TEXT NOT NULL,
            rel_path TEXT NOT NULL,
            manifest_json TEXT NOT NULL,
            verify_json TEXT,
            created_at TEXT NOT NULL,
            finished_at TEXT,
            error TEXT,
            idempotency_key TEXT
        )
        """,
        "CREATE UNIQUE INDEX exports_idem ON exports(project_id, idempotency_key) "
        "WHERE idempotency_key IS NOT NULL",
    ]),
    # Additive columns introduced while the application layer was being built.
    # Existing development projects must keep opening; fresh databases already
    # have the columns from version 1 and this migration is a no-op for them.
    (2, []),
    (3, [
        """
        CREATE TABLE provider_usage (            id TEXT PRIMARY KEY,            project_id TEXT NOT NULL,
            run_id TEXT,
            task_id TEXT,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            state TEXT NOT NULL,
            input_tokens INTEGER,
            output_tokens INTEGER,
            total_tokens INTEGER,
            cost_status TEXT NOT NULL DEFAULT 'unknown',
            cost_value REAL,
            currency TEXT,
            request_id TEXT,
            error TEXT,
            created_at TEXT NOT NULL,
            finished_at TEXT
        )
        """,
        "CREATE INDEX provider_usage_run ON provider_usage(run_id, created_at)",
        """
        CREATE TABLE proposals (
            id TEXT PRIMARY KEY,
            run_id TEXT NOT NULL,
            candidate_id TEXT,
            selected_label TEXT,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            decision TEXT NOT NULL,
            explanation TEXT NOT NULL,
            confidence REAL,
            evidence_hash TEXT NOT NULL,
            usage_id TEXT,
            created_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX proposals_run ON proposals(run_id, created_at)",
    ]),
    # Asset-pack candidate provenance (virtual path and private source path).
    (4, []),
    # Bounded AI reservations.
    (5, []),
    # Provider-neutral connections and the durable agent loop.
    (6, [
        """
        CREATE TABLE connections (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            provider TEXT NOT NULL,
            protocol TEXT NOT NULL,
            base_url TEXT NOT NULL,
            auth_kind TEXT NOT NULL,
            model TEXT NOT NULL,
            label TEXT NOT NULL DEFAULT '',
            account TEXT,
            capabilities_json TEXT NOT NULL,
            allow_http_local INTEGER NOT NULL DEFAULT 0,
            extra_headers_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX connections_project ON connections(project_id, created_at)",
        """
        CREATE TABLE agent_runs (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            connection_id TEXT,
            provider TEXT NOT NULL,
            protocol TEXT NOT NULL,
            model TEXT NOT NULL,
            state TEXT NOT NULL,
            goal_json TEXT NOT NULL,
            scope_json TEXT NOT NULL,
            policy_json TEXT NOT NULL,
            budget_json TEXT NOT NULL,
            capabilities_json TEXT NOT NULL,
            profile_json TEXT NOT NULL DEFAULT '{}',
            images_consent INTEGER NOT NULL DEFAULT 0,
            mock INTEGER NOT NULL DEFAULT 0,
            snapshot_hash TEXT,
            stop_reason TEXT,
            summary_json TEXT,
            idempotency_key TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            finished_at TEXT,
            revision INTEGER NOT NULL DEFAULT 1
        )
        """,
        "CREATE UNIQUE INDEX agent_runs_idem ON agent_runs(project_id, "
        "idempotency_key) WHERE idempotency_key IS NOT NULL",
        "CREATE INDEX agent_runs_project ON agent_runs(project_id, created_at)",
        "CREATE INDEX agent_runs_run ON agent_runs(run_id)",
        """
        CREATE TABLE agent_steps (
            id TEXT PRIMARY KEY,
            agent_run_id TEXT NOT NULL,
            index_no INTEGER NOT NULL,
            kind TEXT NOT NULL,
            state TEXT NOT NULL,
            input_hash TEXT,
            output_json TEXT,
            usage_id TEXT,
            created_at TEXT NOT NULL,
            finished_at TEXT
        )
        """,
        "CREATE INDEX agent_steps_run ON agent_steps(agent_run_id, index_no)",
        """
        CREATE TABLE agent_tool_calls (
            id TEXT PRIMARY KEY,
            agent_run_id TEXT NOT NULL,
            step_id TEXT NOT NULL,
            tool TEXT NOT NULL,
            args_json TEXT NOT NULL,
            state TEXT NOT NULL,
            result_json TEXT,
            artifacts_json TEXT NOT NULL DEFAULT '{}',
            tool_version TEXT NOT NULL DEFAULT '1',
            error TEXT,
            idempotency_key TEXT,
            created_at TEXT NOT NULL,
            finished_at TEXT
        )
        """,
        "CREATE INDEX agent_tool_calls_run ON agent_tool_calls(agent_run_id, created_at)",
        """
        CREATE TABLE agent_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            agent_run_id TEXT NOT NULL,
            type TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """,
        "CREATE INDEX agent_events_run ON agent_events(agent_run_id, id)",
    ]),
]

_ADDITIVE_COLUMNS = {
    "runs": {
        "idempotency_key": "TEXT",
        "ai_json": "TEXT",
    },
    "tasks": {
        "optional": "INTEGER NOT NULL DEFAULT 0",
    },
    "projects": {
        "provider_json": "TEXT NOT NULL DEFAULT '{\"id\":\"none\"}'",
    },
    "candidates": {
        "operations_json": "TEXT NOT NULL DEFAULT '[]'",
        "risks_json": "TEXT NOT NULL DEFAULT '[]'",
        "virtual_path": "TEXT",
        "source_path": "TEXT",
        "agent_run_id": "TEXT",
        "texture_support": "TEXT",
    },
    "exports": {
        "idempotency_key": "TEXT",
    },
    "provider_usage": {
        "reserved_tokens": "INTEGER NOT NULL DEFAULT 0",
        "images": "INTEGER NOT NULL DEFAULT 0",
        "reasoning_tokens": "INTEGER",
        "cached_tokens": "INTEGER",
        "usage_source": "TEXT NOT NULL DEFAULT 'unknown'",
    },
    "agent_runs": {
        "connection_id": "TEXT",
        "profile_json": "TEXT NOT NULL DEFAULT '{}'",
        "images_consent": "INTEGER NOT NULL DEFAULT 0",
        "idempotency_key": "TEXT",
        "mock": "INTEGER NOT NULL DEFAULT 0",
        "pack_agent_run_id": "TEXT",
    },
    "agent_tool_calls": {
        "tool_version": "TEXT NOT NULL DEFAULT '1'",
    },
    "proposals": {
        "agent_run_id": "TEXT",
    },
}


class Database:
    """Thread-safe SQLite access for one project.

    A single connection is intentional: it keeps the scheduler, API and CLI in
    one writer order without the cross-process write races a pool would add.
    """

    def __init__(self, path: str):
        self.path = os.path.abspath(path)
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False,
                                     isolation_level=None, timeout=30)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA journal_mode = WAL")
        self._conn.execute("PRAGMA synchronous = FULL")
        self._conn.execute("PRAGMA busy_timeout = 30000")
        self._closed = False
        self.migrate()

    # -- migration -------------------------------------------------------
    def migrate(self) -> int:
        with self._lock:
            self._conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)")
            row = self._conn.execute(
                "SELECT COALESCE(MAX(version), 0) AS version "
                "FROM schema_migrations").fetchone()
            current = int(row["version"])
            for version, statements in MIGRATIONS:
                if version <= current:
                    continue
                self._conn.execute("BEGIN IMMEDIATE")
                try:
                    for statement in statements:
                        self._conn.execute(statement)
                    if version >= 2:
                        self._ensure_columns()
                    self._conn.execute(
                        "INSERT INTO schema_migrations(version, applied_at) "
                        "VALUES (?, datetime('now'))", (version,))
                    self._conn.execute("COMMIT")
                except Exception:
                    self._conn.execute("ROLLBACK")
                    raise
                current = version
            return current

    def _ensure_columns(self) -> None:
        for table, columns in _ADDITIVE_COLUMNS.items():
            exists = self._conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                (table,)).fetchone()
            if not exists:
                continue
            existing = {
                row["name"] for row in self._conn.execute(
                    f"PRAGMA table_info({table})").fetchall()}
            for name, declaration in columns.items():
                if name not in existing:
                    self._conn.execute(
                        f"ALTER TABLE {table} ADD COLUMN {name} {declaration}")

    # -- primitives ------------------------------------------------------
    def execute(self, sql: str, params=()):
        with self._lock:
            self._ensure_open()
            return self._conn.execute(sql, params)

    def query(self, sql: str, params=()) -> list[sqlite3.Row]:
        with self._lock:
            self._ensure_open()
            return list(self._conn.execute(sql, params).fetchall())

    def one(self, sql: str, params=()):
        with self._lock:
            self._ensure_open()
            return self._conn.execute(sql, params).fetchone()

    def insert(self, table: str, values: dict) -> None:
        columns = list(values)
        placeholders = ", ".join("?" for _ in columns)
        sql = (f"INSERT INTO {table} ({', '.join(columns)}) "
               f"VALUES ({placeholders})")
        with self._lock:
            self._ensure_open()
            self._conn.execute(sql, [values[c] for c in columns])

    def update(self, table: str, values: dict, where: str, params=()) -> int:
        columns = list(values)
        assignments = ", ".join(f"{c} = ?" for c in columns)
        with self._lock:
            self._ensure_open()
            cursor = self._conn.execute(
                f"UPDATE {table} SET {assignments} WHERE {where}",
                [values[c] for c in columns] + list(params))
            return cursor.rowcount

    def transaction(self):
        return _Transaction(self)

    def next_event_id(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(id), 0) + 1 AS n FROM events").fetchone()
            return int(row["n"])

    def set_meta(self, key: str, value) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO meta(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value, sort_keys=True)))

    def get_meta(self, key: str, default=None):
        row = self.one("SELECT value FROM meta WHERE key = ?", (key,))
        return json.loads(row["value"]) if row else default

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._conn.close()
                self._closed = True

    def _ensure_open(self) -> None:
        if self._closed:
            raise Conflict("project database is closed")

    # -- diagnostics -----------------------------------------------------
    def integrity_check(self) -> str:
        row = self.one("PRAGMA integrity_check")
        return str(row[0]) if row else "unknown"


class _Transaction:
    def __init__(self, db: Database):
        self.db = db

    def __enter__(self):
        self.db._lock.acquire()
        self.db._ensure_open()
        self.db._conn.execute("BEGIN IMMEDIATE")
        return self.db

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self.db._conn.execute("COMMIT")
            else:
                self.db._conn.execute("ROLLBACK")
        finally:
            self.db._lock.release()
        return False


def row_to_dict(row) -> dict | None:
    return dict(row) if row is not None else None


def rows_to_dicts(rows) -> list[dict]:
    return [dict(row) for row in rows]
