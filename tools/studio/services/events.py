"""Append-only run event journal used by SSE and the UI."""

from __future__ import annotations

import json

from ..util import new_id, utcnow

MAX_PAYLOAD_BYTES = 64 * 1024
MAX_EVENT_ROWS = 100_000


class EventService:
    def __init__(self, db):
        self.db = db

    def append(self, run_id: str, event_type: str, payload: dict | None = None,
               *, task_id: str | None = None,
               attempt_id: str | None = None) -> dict:
        with self.db.transaction() as db:
            return append_in_transaction(
                db, run_id, event_type, payload, task_id=task_id,
                attempt_id=attempt_id)

    def list(self, run_id: str, *, after: int = 0,
             limit: int = 500) -> list[dict]:
        rows = self.db.query(
            "SELECT * FROM events WHERE run_id = ? AND id > ? "
            "ORDER BY id LIMIT ?", (run_id, int(after), int(limit)))
        return [self._decode(row) for row in rows]

    def latest_id(self, run_id: str) -> int:
        row = self.db.one(
            "SELECT COALESCE(MAX(id), 0) AS id FROM events WHERE run_id = ?",
            (run_id,))
        return int(row["id"]) if row else 0

    def first_id(self, run_id: str) -> int:
        row = self.db.one(
            "SELECT COALESCE(MIN(id), 0) AS id FROM events WHERE run_id = ?",
            (run_id,))
        return int(row["id"]) if row else 0

    def _decode(self, row) -> dict:
        return {
            "id": int(row["id"]),
            "run_id": row["run_id"],
            "task_id": row["task_id"],
            "attempt_id": row["attempt_id"],
            "type": row["type"],
            "payload": json.loads(row["payload_json"]),
            "created_at": row["created_at"],
        }

    def cursor_event(self, run_id: str) -> dict:
        return {
            "id": self.latest_id(run_id),
            "run_id": run_id,
            "task_id": None,
            "attempt_id": None,
            "type": "snapshot_cursor",
            "payload": {"reason": "requested cursor is outside the retained "
                                  "journal"},
            "created_at": utcnow(),
        }


def append_in_transaction(db, run_id: str, event_type: str,
                          payload: dict | None = None, *,
                          task_id: str | None = None,
                          attempt_id: str | None = None) -> dict:
    """Append an event using an existing transaction."""
    payload = payload or {}
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    if len(encoded.encode("utf-8")) > MAX_PAYLOAD_BYTES:
        payload = {"truncated": True,
                   "reason": "event payload exceeded the 64 KiB limit"}
        encoded = json.dumps(payload, sort_keys=True)
    created = utcnow()
    db.insert("events", {
        "run_id": run_id,
        "task_id": task_id,
        "attempt_id": attempt_id,
        "type": event_type,
        "payload_json": encoded,
        "created_at": created,
    })
    row = db.one("SELECT last_insert_rowid() AS id")
    event_id = int(row["id"])
    if event_id % 1000 == 0:
        db.execute("DELETE FROM events WHERE id <= ?",
                   (max(0, event_id - MAX_EVENT_ROWS),))
    return {"id": event_id, "run_id": run_id, "task_id": task_id,
            "attempt_id": attempt_id, "type": event_type,
            "payload": payload, "created_at": created}
