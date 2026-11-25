"""Bounded provider usage ledger.

A request is reserved before it is sent. If the HTTP outcome is unknown (for
example a timeout after the request left the process), the row stays
``unknown`` and is never silently retried. Costs are reported as
``reported``/``estimated``/``unknown``; the studio does not invent a dollar cap
from an unknown tariff.
"""

from __future__ import annotations

import json

from ..errors import Conflict
from ..util import new_id, utcnow

DEFAULT_AI_BUDGET = {
    "max_requests": 3,
    "max_tokens": 30_000,
    "max_output_tokens": 1_200,
}

DEFAULT_AGENT_BUDGET = {
    **DEFAULT_AI_BUDGET,
    "max_requests": 12,
    "max_tokens": 120_000,
    "max_output_tokens": 1_500,
    "max_images": 12,
    "max_tool_calls": 20,
    "max_candidates": 4,
    "max_steps": 12,
    "max_wall_seconds": 900,
}


def normalize_agent_budget(value: dict | None) -> dict:
    result = dict(DEFAULT_AGENT_BUDGET)
    result.update(value or {})
    limits = {
        "max_requests": (1, 50),
        "max_tokens": (1_000, 2_000_000),
        "max_output_tokens": (128, 8_000),
        "max_images": (0, 50),
        "max_tool_calls": (1, 100),
        "max_candidates": (1, 8),
        "max_steps": (1, 40),
        "max_wall_seconds": (30, 7_200),
    }
    for key, (low, high) in limits.items():
        try:
            result[key] = int(result[key])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{key} must be an integer") from exc
        result[key] = max(low, min(high, result[key]))
    return result


def normalize_budget(value: dict | None) -> dict:
    result = dict(DEFAULT_AI_BUDGET)
    result.update(value or {})
    for key in ("max_requests", "max_tokens", "max_output_tokens"):
        try:
            result[key] = int(result[key])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{key} must be an integer") from exc
    result["max_requests"] = max(1, min(20, result["max_requests"]))
    result["max_tokens"] = max(256, min(500_000, result["max_tokens"]))
    result["max_output_tokens"] = max(
        64, min(8_000, result["max_output_tokens"]))
    return result


class UsageService:
    def __init__(self, project):
        self.project = project

    @property
    def db(self):
        return self.project.db

    def reserve(self, *, provider: str, model: str, run_id: str | None,
                task_id: str | None, budget: dict,
                estimated_input_tokens: int = 0,
                estimated_images: int = 0) -> str:
        reserved = max(0, int(estimated_input_tokens)) + int(
            budget.get("max_output_tokens") or 0)
        with self.db.transaction() as db:
            rows = db.query(
                "SELECT state, total_tokens, reserved_tokens FROM provider_usage "
                "WHERE project_id = ? AND (run_id = ? OR ? IS NULL)",
                (self.project.project_id, run_id, run_id))
            requests = len(rows)
            used_tokens = sum(
                int(row["total_tokens"] or row["reserved_tokens"] or 0)
                for row in rows)
            if requests >= int(budget["max_requests"]):
                raise Conflict(
                    "the AI request budget for this run is exhausted "
                    f"({requests}/{budget['max_requests']})")
            if used_tokens + reserved > int(budget["max_tokens"]):
                raise Conflict(
                    "the AI token budget for this run would be exceeded")
            usage_id = new_id("use")
            db.insert("provider_usage", {
                "id": usage_id,
                "project_id": self.project.project_id,
                "run_id": run_id,
                "task_id": task_id,
                "provider": provider,
                "model": model,
                "state": "reserved",
                "input_tokens": None,
                "output_tokens": None,
                "total_tokens": None,
                "reserved_tokens": reserved,
                "images": max(0, int(estimated_images)),
                "reasoning_tokens": None,
                "cached_tokens": None,
                "usage_source": "unknown",
                "cost_status": "unknown",
                "cost_value": None,
                "currency": None,
                "request_id": None,
                "error": None,
                "created_at": utcnow(),
                "finished_at": None,
            })
        return usage_id

    def complete(self, usage_id: str, usage: dict,
                 request_id: str | None = None) -> None:
        self.db.update("provider_usage", {
            "state": "completed",
            "input_tokens": _int_or_none(usage.get("input_tokens")),
            "output_tokens": _int_or_none(usage.get("output_tokens")),
            "total_tokens": _int_or_none(usage.get("total_tokens")),
            "reserved_tokens": 0,
            "images": max(0, int(usage.get("images") or 0)),
            "reasoning_tokens": _int_or_none(usage.get("reasoning_tokens")),
            "cached_tokens": _int_or_none(usage.get("cached_tokens")),
            "usage_source": usage.get("usage_source") or "unknown",
            "cost_status": usage.get("cost_status") or "unknown",
            "request_id": request_id,
            "finished_at": utcnow(),
        }, "id = ?", (usage_id,))

    def reconcile(self) -> None:
        """Anything reserved by a dead process has unknown usage.

        The reservation is deliberately kept: an unknown paid request must not
        free token budget for an unbounded retry loop.  The request count also
        remains consumed.
        """
        rows = self.db.query(
            "SELECT id FROM provider_usage WHERE project_id = ? "
            "AND state = 'reserved'", (self.project.project_id,))
        for row in rows:
            self.db.update("provider_usage", {
                "state": "unknown",
                "cost_status": "unknown",
                "error": "studio exited while the request outcome was unknown",
                "finished_at": utcnow(),
            }, "id = ?", (row["id"],))

    def fail(self, usage_id: str, message: str, *,
             unknown: bool = False) -> None:
        values = {
            "state": "unknown" if unknown else "failed",
            "error": str(message)[:1000],
            "cost_status": "unknown",
            "finished_at": utcnow(),
        }
        if not unknown:
            values["reserved_tokens"] = 0
        self.db.update("provider_usage", values, "id = ?", (usage_id,))

    def summary(self, *, run_id: str | None = None) -> dict:
        if run_id:
            rows = self.db.query(
                "SELECT * FROM provider_usage WHERE project_id = ? "
                "AND run_id = ? ORDER BY created_at",
                (self.project.project_id, run_id))
        else:
            rows = self.db.query(
                "SELECT * FROM provider_usage WHERE project_id = ? "
                "ORDER BY created_at", (self.project.project_id,))
        input_tokens = sum(int(row["input_tokens"] or 0) for row in rows)
        output_tokens = sum(int(row["output_tokens"] or 0) for row in rows)
        total_tokens = sum(int(row["total_tokens"] or 0) for row in rows)
        images = sum(int(row["images"] or 0) for row in rows)
        reasoning = sum(int(row["reasoning_tokens"] or 0) for row in rows)
        cached = sum(int(row["cached_tokens"] or 0) for row in rows)
        reserved = sum(int(row["reserved_tokens"] or 0) for row in rows)
        states: dict[str, int] = {}
        for row in rows:
            states[row["state"]] = states.get(row["state"], 0) + 1
        return {
            "requests": len(rows),
            "states": states,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": total_tokens,
            "images": images,
            "reasoning_tokens": reasoning,
            "cached_tokens": cached,
            "reserved_tokens": reserved,
            "reported": sum(1 for row in rows
                            if row["usage_source"] == "reported"),
            "unknown": sum(1 for row in rows
                           if row["usage_source"] == "unknown"
                           or row["state"] == "unknown"),
            "cost_status": "unknown",
            "note": "no tariff is configured; token counts are reported by "
                    "the provider and unknown outcomes are counted separately",
            "rows": [{
                "id": row["id"],
                "run_id": row["run_id"],
                "task_id": row["task_id"],
                "provider": row["provider"],
                "model": row["model"],
                "state": row["state"],
                "input_tokens": row["input_tokens"],
                "output_tokens": row["output_tokens"],
                "total_tokens": row["total_tokens"],
                "images": row["images"],
                "reasoning_tokens": row["reasoning_tokens"],
                "cached_tokens": row["cached_tokens"],
                "usage_source": row["usage_source"],
                "cost_status": row["cost_status"],
                "request_id": row["request_id"],
                "error": row["error"],
                "created_at": row["created_at"],
                "finished_at": row["finished_at"],
            } for row in rows],
        }


def _int_or_none(value) -> int | None:
    if value is None or value == "":
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def safety_record(value: dict) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))
