"""FastAPI backend for the locopt dashboard.

Binds to localhost only.  Mutating requests need the per-process CSRF token
returned by ``GET /api/state`` (``X-Locopt-Token`` header or ``?token=``).
Artifact reads are path-traversal safe.  Every long action is a background job;
``GET /api/events`` streams job log lines as Server-Sent Events.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import os
import secrets
from typing import Any

from fastapi import Body, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, \
    StreamingResponse
from fastapi.staticfiles import StaticFiles

from .. import LOCATION_VERSION
from .. import candidates as candidates_mod
from .. import changes as changes_mod
from .. import cost as cost_mod
from .. import metrics as metrics_mod
from .. import recipes as recipes_mod
from .. import validate as validate_mod
from ..agent_api import fallback_decision
from ..fixture import build_session
from ..location_graph import LocationGraph, LocationError, scan_location
from ..profile import budget_for, profile_graph
from ..util import read_json, safe_relpath, write_json
from . import GUI_VERSION
from .agent_bridge import AgentBridge, BridgeConfig, config_from_dict
from .jobs import Job, JobRunner
from .profiling import ProfilingStore, import_snapshot

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
ADMIN_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


class SessionStore:
    def __init__(self, root: str, *, fixture: bool = False):
        self.root = os.path.abspath(root)
        self.fixture_mode = bool(fixture)
        self.state_path = os.path.join(self.root, "state.json")
        self.jobs = JobRunner()
        if not os.path.isfile(self.state_path):
            graph_path = os.path.join(self.root, "location_graph.json")
            if os.path.isfile(graph_path):
                self._synthesize_state()
            elif fixture:
                os.makedirs(self.root, exist_ok=True)
                build_session(self.root)
            else:
                raise FileNotFoundError(
                    f"no state.json or location_graph.json in {self.root}")
        self.state = read_json(self.state_path, {})
        self.profiling = ProfilingStore(os.path.join(self.root, "profiling"))
        self.bridge: AgentBridge | None = None
        self._agent_history: list[dict] = []
        self._load_agent_history()

    # -- state -----------------------------------------------------------
    def _synthesize_state(self) -> None:
        state = {
            "schema_version": 1,
            "tool_version": LOCATION_VERSION,
            "fixture": False,
            "location": "location",
            "target": {"game": "Fallout: New Vegas",
                       "platform": "Nintendo 3DS"},
            "budget": budget_for(20),
            "selected_candidate": None,
            "recipe_state": "pending",
            "approval": "pending",
            "files": {
                "graph": "location_graph.json",
                "report": "location_report.json",
                "cameras": "cameras.json",
                "candidates": "candidates/candidates.json",
                "profiling": "profiling/latest.json",
                "profiling_history": "profiling/index.json",
                "renders": "renders",
                "pack": "pack",
                "runtime_index": "pack/runtime/world.idx",
            },
        }
        report = read_json(os.path.join(self.root, "location_report.json"))
        if isinstance(report, dict):
            state["location"] = report.get("location") or "location"
            state["budget"] = report.get("budget") or state["budget"]
        selected_dir = os.path.join(self.root, "selected")
        selected_files = {
            "summary": "selected/simplification_summary.json",
            "summary_markdown": "selected/simplification_summary.md",
            "metrics": "selected/metrics.json",
            "change_log": "selected/change_log.json",
            "validation": "selected/validation.json",
            "recipe": "selected/recipe.json",
            "plan": "selected/plan.json",
        }
        for key, relative in selected_files.items():
            if os.path.isfile(os.path.join(self.root, relative)):
                state["files"][key] = relative
        if os.path.isfile(os.path.join(
                self.root, "selected", "location_recipe.json")):
            state["files"]["recipe"] = "selected/location_recipe.json"
        recipe = read_json(os.path.join(
            self.root, "selected", "recipe.json")) or read_json(os.path.join(
                self.root, "selected", "location_recipe.json"))
        if isinstance(recipe, dict):
            state["selected_candidate"] = recipe.get("candidate_id")
            state["recipe_state"] = (recipe.get("result") or {}).get(
                "validation", "pending")
        write_json(state, self.state_path)

    def reload(self) -> dict:
        self.state = read_json(self.state_path, {})
        return self.state

    def persist(self) -> None:
        write_json(self.state, self.state_path)

    @property
    def location(self) -> str:
        return str(self.state.get("location") or "location")

    def path(self, key: str) -> str | None:
        relative = (self.state.get("files") or {}).get(key)
        return self.artifact(relative) if relative else None

    def artifact(self, relative: str | None) -> str | None:
        if not relative:
            return None
        return safe_relpath(self.root, str(relative))

    def load(self, key: str, default: Any = None) -> Any:
        path = self.path(key)
        if not path or not os.path.isfile(path):
            return default
        return read_json(path, default)

    def save(self, key: str, value: Any) -> str:
        relative = (self.state.get("files") or {}).get(key)
        if not relative:
            raise KeyError(f"no artifact slot {key!r}")
        target = safe_relpath(self.root, str(relative))
        if not target:
            raise ValueError(f"unsafe artifact path for {key!r}")
        write_json(value, target)
        return target

    def ensure_profile_store(self) -> None:
        os.makedirs(os.path.join(self.root, "profiling"), exist_ok=True)

    # -- domain helpers --------------------------------------------------
    def graph(self) -> LocationGraph:
        value = self.load("graph")
        if not isinstance(value, dict):
            raise FileNotFoundError("location_graph.json is missing")
        return LocationGraph.from_dict(value)

    def report(self, target_fps: int = 20) -> dict:
        value = self.load("report")
        if isinstance(value, dict):
            return value
        return profile_graph(
            self.graph(), target_fps=target_fps,
            budget_override=self.state.get("budget_override"))

    def candidate_result(self) -> dict:
        value = self.load("candidates")
        return value if isinstance(value, dict) else {"candidates": []}

    def summary(self) -> dict | None:
        value = self.load("summary")
        return value if isinstance(value, dict) else None

    def validation(self) -> dict | None:
        value = self.load("validation")
        return value if isinstance(value, dict) else None

    def selected(self) -> str | None:
        return self.state.get("selected_candidate")

    def find_candidate(self, candidate_id: str | None = None) -> dict | None:
        candidate_id = candidate_id or self.selected()
        for candidate in self.candidate_result().get("candidates") or []:
            if candidate.get("candidate_id") == candidate_id:
                return candidate
        return None

    def candidate_spec(self, candidate_id: str | None = None) -> dict | None:
        candidate = self.find_candidate(candidate_id)
        if candidate:
            return candidate.get("spec")
        return None

    def evaluate(self, candidate_id: str | None = None) -> dict:
        graph = self.graph()
        report = self.report()
        budget = report.get("budget") or budget_for(20)
        candidate_id = candidate_id or self.selected()
        spec = self.candidate_spec(candidate_id)
        if spec is None:
            raise ValueError(f"candidate {candidate_id!r} not found")
        chosen = candidates_mod.apply_plan(graph, spec, budget=budget)
        summary = changes_mod.build_summary(graph, chosen, report)
        recipe = candidates_mod.build_location_recipe(
            graph, spec, budget, chosen)
        validation = validate_mod.validate_candidate(
            graph, report, chosen, recipe=recipe, summary=summary)
        recipe["result"]["validation"] = validation["status"]
        recipe["recipe_sha256"] = recipes_mod.location_recipe_sha256(recipe)
        folder = os.path.join(self.root, "selected")
        os.makedirs(folder, exist_ok=True)
        write_json({
            "schema_version": 1,
            "tool_version": LOCATION_VERSION,
            "location": graph.location,
            "candidate_id": chosen["candidate_id"],
            "before": chosen["before"],
            "after": chosen["after"],
            "delta": chosen["delta"],
            "budget_compliance": chosen["budget_compliance"],
            "estimated": chosen["estimated"],
            "cuts_total": chosen["cuts_total"],
            "by_operation": chosen["by_operation"],
            "visual_error": chosen["visual_error"],
        }, os.path.join(folder, "metrics.json"))
        write_json({
            "schema_version": 1,
            "tool_version": LOCATION_VERSION,
            "location": graph.location,
            "candidate_id": chosen["candidate_id"],
            "before": chosen["before"],
            "after": chosen["after"],
            "cuts": chosen["cuts"],
        }, os.path.join(folder, "change_log.json"))
        changes_mod.write_summary(summary, folder)
        write_json(validation, os.path.join(folder, "validation.json"))
        write_json(recipe, os.path.join(folder, "recipe.json"))
        write_json(candidates_mod.build_plan(graph, spec, budget, chosen),
                   os.path.join(folder, "plan.json"))
        self.state["selected_candidate"] = chosen["candidate_id"]
        self.state["recipe_state"] = validation["status"] if \
            validation["status"] != "passed" else "validated"
        self.state["approval"] = "pending"
        self.state["files"].update({
            "summary": "selected/simplification_summary.json",
            "summary_markdown": "selected/simplification_summary.md",
            "metrics": "selected/metrics.json",
            "change_log": "selected/change_log.json",
            "validation": "selected/validation.json",
            "recipe": "selected/recipe.json",
            "plan": "selected/plan.json",
        })
        self.persist()
        return {"candidate_id": chosen["candidate_id"],
                "summary": summary, "validation": validation,
                "recipe": recipe}

    def apply(self, *, dry_run: bool = False, backup: bool = False) -> dict:
        recipe = self.load("recipe")
        if not isinstance(recipe, dict):
            raise ValueError("no evaluated recipe; run evaluate first")
        summary = self.summary()
        metrics = self.load("metrics")
        report = self.load("report")
        plan = self.load("plan")
        change_log = self.load("change_log")
        validation = self.validation()
        out_dir = os.path.join(self.root, "pack")
        result = recipes_mod.apply_recipe(
            recipe, out_dir=out_dir, report=report, metrics=metrics,
            summary=summary, plan=plan, change_log=change_log,
            validation=validation, dry_run=dry_run, backup=backup)
        if not dry_run:
            self.state["files"]["pack"] = "pack"
            self.state["files"]["runtime_index"] = "pack/runtime/world.idx"
            self.state["recipe_state"] = "applied"
            self.persist()
        return result

    def verify(self) -> dict:
        recipe = self.load("recipe")
        if not isinstance(recipe, dict):
            raise ValueError("no recipe to verify")
        out_dir = os.path.join(self.root, "pack")
        result = recipes_mod.verify_recipe(
            recipe, out_dir=out_dir, report=self.load("report"),
            metrics=self.load("metrics"), summary=self.summary(),
            plan=self.load("plan"), change_log=self.load("change_log"),
            validation=self.validation())
        self.state["verification"] = result
        self.persist()
        return result

    def _load_agent_history(self) -> None:
        value = self.load("agent_history")
        if isinstance(value, list):
            self._agent_history = value

    def record_agent_decision(self, record: dict) -> dict:
        self._agent_history.append(record)
        self.state["files"]["agent_history"] = "agent/history.json"
        write_json(self._agent_history,
                   os.path.join(self.root, "agent", "history.json"))
        write_json(record, os.path.join(self.root, "agent", "decision.json"))
        self.persist()
        return record

    def agent_history(self) -> list[dict]:
        return list(self._agent_history)

    def approve(self, actor: str) -> dict:
        if self.validation() is None:
            raise ValueError("validate the candidate before approval")
        if (self.validation() or {}).get("status") == "failed":
            raise ValueError("a failed validation cannot be approved")
        self.state["approval"] = "approved"
        self.state["recipe_state"] = "approved"
        self.state["approved_by"] = actor or "human"
        self.persist()
        return {"status": "approved", "actor": self.state["approved_by"],
                "recipe_state": self.state["recipe_state"]}

    def reject(self, reason: str, actor: str) -> dict:
        self.state["approval"] = "rejected"
        self.state["recipe_state"] = "needs_review"
        self.state["rejected_reason"] = reason
        self.state["rejected_by"] = actor or "human"
        self.persist()
        return {"status": "rejected", "reason": reason}


def _state_payload(store: SessionStore, token: str) -> dict:
    state = dict(store.state)
    state["server"] = {
        "gui_version": GUI_VERSION,
        "tool_version": LOCATION_VERSION,
        "fixture": bool(state.get("fixture")),
        "root": ".",
        "csrf_token": token,
        "artifact_base": "/api/artifacts/",
    }
    state["report"] = store.load("report")
    state["candidates"] = store.candidate_result()
    state["summary"] = store.summary()
    state["validation"] = store.validation()
    state["profiling"] = store.profiling.latest()
    state["profiling_history"] = store.profiling.history()
    state["agent"] = {
        "timeline": store.load("agent_timeline") or [],
        "decision": store.load("agent_decision"),
        "history": store.agent_history(),
    }
    state["jobs"] = store.jobs.list()
    state["renders"] = (state.get("files") or {}).get("renders_map") or {}
    return state


def create_app(session_dir: str, *, fixture: bool = False) -> FastAPI:
    store = SessionStore(session_dir, fixture=fixture)
    token = secrets.token_urlsafe(24)
    app = FastAPI(title="CELite locopt", version=GUI_VERSION,
                  docs_url=None, redoc_url=None)
    app.state.store = store
    app.state.token = token

    @app.middleware("http")
    async def localhost_only(request: Request, call_next):
        host = request.client.host if request.client else ""
        if host not in ADMIN_HOSTS:
            return JSONResponse({"error": "localhost only"}, status_code=403)
        return await call_next(request)

    def require_token(request: Request,
                      x_locopt_token: str = Header(default="")) -> None:
        supplied = x_locopt_token or request.query_params.get("token", "")
        if not supply_ok(supplied):
            raise HTTPException(status_code=403, detail="invalid CSRF token")

    def supply_ok(supplied: str) -> bool:
        return bool(supplied) and hmac.compare_digest(str(supplied), token)

    def submit(kind: str, fn) -> dict:
        job = store.jobs.submit(kind, fn)
        return {"job_id": job.id, "status": job.status}

    @app.get("/api/health")
    def health():
        return {"status": "ok", "gui_version": GUI_VERSION,
                "tool_version": LOCATION_VERSION,
                "location": store.location}

    @app.get("/api/state")
    def api_state():
        return _state_payload(store, token)

    @app.get("/api/jobs")
    def api_jobs():
        return {"jobs": store.jobs.list()}

    @app.get("/api/jobs/{job_id}")
    def api_job(job_id: str):
        job = store.jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job not found")
        return job.to_dict()

    @app.post("/api/jobs/{job_id}/cancel")
    def api_cancel(job_id: str, request: Request,
                   x_locopt_token: str = Header(default="")):
        require_token(request, x_locopt_token)
        return store.jobs.cancel(job_id)

    # -- core jobs -------------------------------------------------------
    @app.post("/api/scan")
    def api_scan(request: Request, payload: dict = Body(default={}),
             x_locopt_token: str = Header(default="")):
        require_token(request, x_locopt_token)

        def run(job: Job):
            game = str(payload.get("game") or "")
            cell = str(payload.get("cell") or "")
            if not game or not cell:
                raise ValueError("scan needs game and cell")
            job.set_progress(0.1, f"scanning {cell}")
            graph = scan_location(game, cell, kind=str(
                payload.get("kind") or "cell"),
                radius=int(payload.get("radius") or 1))
            job.set_progress(0.7, "profiling")
            report = profile_graph(graph, target_fps=int(
                payload.get("target_fps") or 20))
            folder = os.path.join(store.root, "scan")
            os.makedirs(folder, exist_ok=True)
            write_json(graph.to_dict(),
                       os.path.join(folder, "location_graph.json"))
            write_json(report, os.path.join(folder, "location_report.json"))
            store.state["files"]["graph"] = "scan/location_graph.json"
            store.state["files"]["report"] = "scan/location_report.json"
            store.state["location"] = graph.location
            store.persist()
            return {"location": graph.location,
                    "status": report["status"],
                    "refs": len(graph.refs)}
        return submit("scan", run)

    @app.post("/api/profile")
    def api_profile(request: Request, payload: dict = Body(default={}),
                x_locopt_token: str = Header(default="")):
        require_token(request, x_locopt_token)

        def run(job: Job):
            job.set_progress(0.2, "profiling location")
            override = payload.get("budget_override")
            if not isinstance(override, dict):
                override = store.state.get("budget_override")
            report = profile_graph(store.graph(), target_fps=int(
                payload.get("target_fps") or 20),
                profile=str(payload.get("profile") or "balanced"),
                budget_override=override)
            report["estimated"] = cost_mod.estimate_report(report)
            store.save("report", report)
            job.set_progress(1.0, f"status {report['status']}")
            return {"status": report["status"],
                    "hotspots": report["hotspots"]}
        return submit("profile", run)

    @app.post("/api/candidates")
    def api_candidates(request: Request, payload: dict = Body(default={}),
                   x_locopt_token: str = Header(default="")):
        require_token(request, x_locopt_token)

        def run(job: Job):
            report = store.report(int(payload.get("target_fps") or 20))
            budget = report.get("budget") or budget_for(20)
            job.set_progress(0.2, "generating candidates")
            result = candidates_mod.generate_candidates(
                store.graph(), budget=budget,
                out_dir=os.path.join(store.root, "candidates"))
            store.save("candidates", result)
            job.set_progress(1.0, f"{len(result['candidates'])} candidates")
            return {"candidates": len(result["candidates"]),
                    "eligible": [item["candidate_id"]
                                 for item in result["candidates"]
                                 if item["status"] == "validated"]}
        return submit("candidates", run)

    @app.post("/api/evaluate")
    def api_evaluate(request: Request, payload: dict = Body(default={}),
                 x_locopt_token: str = Header(default="")):
        require_token(request, x_locopt_token)

        def run(job: Job):
            job.set_progress(0.2, "evaluating candidate")
            result = store.evaluate(payload.get("candidate_id"))
            job.set_progress(1.0, f"budget {result['recipe']['result']}")
            return {"candidate_id": result["candidate_id"],
                    "validation": result["validation"]["status"],
                    "summary_sha256": result["summary"]["summary_sha256"]}
        return submit("evaluate", run)

    @app.post("/api/validate")
    def api_validate(request: Request, payload: dict = Body(default={}),
                 x_locopt_token: str = Header(default="")):
        require_token(request, x_locopt_token)

        def run(job: Job):
            job.set_progress(0.2, "validating")
            result = store.evaluate(payload.get("candidate_id"))
            job.set_progress(1.0, f"validation {result['validation']['status']}")
            return {"status": result["validation"]["status"],
                    "failed": result["validation"]["failed"]}
        return submit("validate", run)

    @app.post("/api/apply")
    def api_apply(request: Request, payload: dict = Body(default={}),
              x_locopt_token: str = Header(default="")):
        require_token(request, x_locopt_token)

        def run(job: Job):
            job.set_progress(0.2, "applying location recipe")
            result = store.apply(dry_run=bool(payload.get("dry_run")),
                                 backup=bool(payload.get("backup")))
            job.set_progress(1.0, f"status {result['status']}")
            return result
        return submit("apply", run)

    @app.post("/api/verify")
    def api_verify(request: Request, payload: dict = Body(default={}),
               x_locopt_token: str = Header(default="")):
        require_token(request, x_locopt_token)

        def run(job: Job):
            job.set_progress(0.2, "re-applying recipe")
            result = store.verify()
            job.set_progress(1.0, f"verify {result['status']}")
            return result
        return submit("verify", run)

    @app.post("/api/rollback")
    def api_rollback(request: Request, payload: dict = Body(default={}),
                 x_locopt_token: str = Header(default="")):
        require_token(request, x_locopt_token)

        def run(job: Job):
            result = recipes_mod.rollback_output(
                os.path.join(store.root, "pack"))
            result["pack_restored"] = result.get("status") == "rolled_back"
            return result
        return submit("rollback", run)

    # -- candidate selection --------------------------------------------
    @app.post("/api/candidates/{candidate_id}/select")
    def api_select(candidate_id: str, request: Request,
                   x_locopt_token: str = Header(default="")):
        require_token(request, x_locopt_token)

        def run(job: Job):
            job.set_progress(0.2, f"selecting {candidate_id}")
            result = store.evaluate(candidate_id)
            job.set_progress(1.0, f"selected {candidate_id}")
            return {"candidate_id": candidate_id,
                    "validation": result["validation"]["status"]}
        return submit("select", run)

    @app.get("/api/candidates/{candidate_id}")
    def api_candidate(candidate_id: str):
        candidate = store.find_candidate(candidate_id)
        if candidate is None:
            raise HTTPException(status_code=404, detail="candidate not found")
        return candidate

    # -- profiling -------------------------------------------------------
    @app.get("/api/profiling/latest")
    def api_profiling_latest():
        latest = store.profiling.latest()
        if latest is None:
            raise HTTPException(status_code=404, detail="no profiling snapshot")
        return latest

    @app.get("/api/profiling/history")
    def api_profiling_history():
        return {"history": store.profiling.history()}

    @app.get("/api/profiling/snapshot/{digest}")
    def api_profiling_snapshot(digest: str):
        snapshot = store.profiling.snapshot(digest)
        if snapshot is None:
            raise HTTPException(status_code=404, detail="snapshot not found")
        return snapshot

    @app.post("/api/profiling/import")
    def api_profiling_import(request: Request,
                         payload: dict = Body(default={}),
                         x_locopt_token: str = Header(default="")):
        require_token(request, x_locopt_token)
        path = payload.get("path")
        if path and os.path.isabs(str(path)):
            # A local GUI may import an SD/log file; the path never enters a
            # recipe or a provider request.
            source_path = str(path)
        elif path:
            source_path = store.artifact(str(path))
        else:
            raise HTTPException(status_code=400, detail="path is required")
        if not source_path or not os.path.isfile(source_path):
            raise HTTPException(status_code=404, detail="profiling file not found")
        snapshot = import_snapshot(
            source_path,
            identity=payload.get("identity") or None,
            budget=payload.get("budget") or None,
            source=payload.get("source") or None)
        result = store.profiling.import_snapshot(snapshot)
        return {**result, "snapshot": snapshot}

    # -- agent -----------------------------------------------------------
    def _bridge(provider: dict | None) -> AgentBridge:
        if provider:
            if "api_key" in provider:
                raise HTTPException(
                    status_code=400,
                    detail="API keys must be set in the environment, never in "
                           "the browser payload")
            config = config_from_dict(provider)
        else:
            config = BridgeConfig(kind="null", name="null",
                                  model="deterministic")
        return AgentBridge(config, log_dir=os.path.join(store.root, "logs"))

    @app.post("/api/agent/plan")
    def api_agent_plan(request: Request, payload: dict = Body(default={}),
                   x_locopt_token: str = Header(default="")):
        require_token(request, x_locopt_token)
        bridge = _bridge(payload.get("provider"))
        recorded = store.load("agent_decision")
        if bridge.config.kind in ("null", "static") and isinstance(
                recorded, dict) and not payload.get("refresh"):
            result = {
                "status": "recorded" if bridge.config.kind == "static"
                else "recorded-fixture",
                "applied": False,
                "decision": recorded,
                "provenance": {
                    "provider": recorded.get("provider"),
                    "prompt_hash": recorded.get("prompt_hash"),
                    "response_hash": recorded.get("response_hash"),
                    "source": "recorded fixture",
                },
            }
        else:
            result = bridge.plan(
                location_report=store.report(), candidates=store.candidate_result(),
                profiling=store.profiling.latest(),
                constraints={"protected_refs":
                             store.report().get("manual_review") or []})
        store.record_agent_decision({
            "kind": "plan",
            "status": result.get("status"),
            "decision": result.get("decision"),
            "provenance": result.get("provenance"),
            "validation": result.get("validation"),
        })
        return result

    @app.get("/api/agent/history")
    def api_agent_history():
        return {"history": store.agent_history(),
                "timeline": store.load("agent_timeline") or [],
                "decision": store.load("agent_decision")}

    @app.post("/api/agent/decision")
    def api_agent_decision(request: Request, payload: dict = Body(default={}),
                       x_locopt_token: str = Header(default="")):
        require_token(request, x_locopt_token)
        decision = str(payload.get("decision") or "")
        candidate_id = payload.get("candidate_id")
        if decision not in ("select_candidate", "request_review", "preserve"):
            raise HTTPException(status_code=400, detail="invalid decision")
        record = {
            "kind": "human_decision",
            "decision": decision,
            "candidate_id": candidate_id,
            "reason": str(payload.get("reason") or ""),
            "actor": str(payload.get("actor") or "human"),
        }
        if decision == "select_candidate":
            if store.find_candidate(candidate_id) is None:
                raise HTTPException(status_code=400,
                                    detail="unknown candidate_id")
            store.state["selected_candidate"] = candidate_id
            store.state["approval"] = "pending"
            store.state["recipe_state"] = "needs_review"
            store.persist()
        store.record_agent_decision(record)
        return record

    @app.post("/api/recipe/approve")
    def api_approve(request: Request, payload: dict = Body(default={}),
                x_locopt_token: str = Header(default="")):
        require_token(request, x_locopt_token)
        return store.approve(str(payload.get("actor") or "human"))

    @app.post("/api/recipe/reject")
    def api_reject(request: Request, payload: dict = Body(default={}),
               x_locopt_token: str = Header(default="")):
        require_token(request, x_locopt_token)
        return store.reject(str(payload.get("reason") or ""),
                            str(payload.get("actor") or "human"))

    # -- summaries -------------------------------------------------------
    @app.get("/api/summary")
    def api_summary():
        summary = store.summary()
        if summary is None:
            raise HTTPException(status_code=404, detail="no summary")
        return summary

    @app.get("/api/summary/export")
    def api_summary_export(format: str = "json"):
        summary = store.summary()
        if summary is None:
            raise HTTPException(status_code=404, detail="no summary")
        if format == "md":
            return PlainTextResponse(
                metrics_mod.summary_markdown(summary),
                media_type="text/markdown",
                headers={"Content-Disposition":
                         "attachment; filename=simplification_summary.md"})
        return JSONResponse(summary, headers={
            "Content-Disposition":
            "attachment; filename=simplification_summary.json"})

    @app.get("/api/artifacts/{path:path}")
    def api_artifact(path: str):
        target = safe_relpath(store.root, path)
        if not target or not os.path.isfile(target):
            raise HTTPException(status_code=404, detail="artifact not found")
        return FileResponse(target)

    # -- SSE -------------------------------------------------------------
    @app.get("/api/events")
    async def api_events(request: Request):
        async def generator():
            seen: dict[str, int] = {}
            last_beat = 0
            while True:
                if await request.is_disconnected():
                    break
                events = []
                for summary in store.jobs.list(limit=50):
                    job = store.jobs.get(summary["id"])
                    if job is None:
                        continue
                    start = seen.get(job.id, 0)
                    for entry in job.logs[start:]:
                        events.append({
                            "job": job.id,
                            "kind": job.kind,
                            "status": job.status,
                            "progress": job.progress,
                            "seq": entry["seq"],
                            "level": entry["level"],
                            "message": entry["message"],
                        })
                    seen[job.id] = len(job.logs)
                for event in events:
                    yield "event: log\ndata: " + json.dumps(event) + "\n\n"
                last_beat += 1
                if last_beat % 40 == 0:
                    yield "event: ping\ndata: {}\n\n"
                await asyncio.sleep(0.25)
        return StreamingResponse(generator(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache",
                                          "X-Accel-Buffering": "no"})

    @app.get("/api/profiling/stream")
    async def api_profiling_stream(request: Request):
        return await api_events(request)

    @app.get("/api/agent/stream")
    async def api_agent_stream(request: Request):
        return await api_events(request)

    # -- static UI -------------------------------------------------------
    if os.path.isdir(STATIC_DIR):
        app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/")
    def index():
        path = os.path.join(STATIC_DIR, "index.html")
        if not os.path.isfile(path):
            return PlainTextResponse("locopt UI is missing", status_code=500)
        return FileResponse(path)

    return app
