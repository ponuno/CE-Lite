"""Local FastAPI application over the studio services.

Security model:

* bind is loopback (enforced by the CLI launcher);
* every request checks ``Host`` and, when present, ``Origin``;
* mutations require the per-process CSRF token from the same-origin page;
* artifacts are resolved only by project-owned ids;
* there is no wildcard CORS and no telemetry.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import mimetypes
import os
import secrets
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, Header, HTTPException, Request
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse,
                               Response, StreamingResponse)
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..capabilities import capabilities
from ..errors import Forbidden, PayloadTooLarge, StudioError, Unsupported
from ..paths import recent_projects
from ..services.agent_loop import TERMINAL_AGENT_STATES
from ..util import export_directory, open_directory, redact

STUDIO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UI_DIR = os.path.join(STUDIO_DIR, "ui")
MAX_BODY_BYTES = 2 * 1024 * 1024


def create_app(runtime, *, allowed_hosts=(), allow_testclient: bool = False,
               ui_dir: str | None = None, desktop: dict | None = None,
               on_project_open=None) -> FastAPI:
    token = secrets.token_urlsafe(32)
    app = FastAPI(title="CELite Studio", version=__version__,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.runtime = runtime
    app.state.token = token
    app.state.allowed_hosts = {
        "127.0.0.1", "localhost", "::1", *[h.lower() for h in allowed_hosts]}
    app.state.allow_testclient = bool(allow_testclient)
    app.state.ui_dir = os.path.abspath(ui_dir or UI_DIR)
    app.state.desktop = dict(desktop or {"enabled": False})
    app.state.on_project_open = on_project_open

    @app.middleware("http")
    async def guard(request: Request, call_next):
        try:
            _check_host(request, app)
            _check_origin(request, app)
            length = request.headers.get("content-length")
            if length and int(length) > MAX_BODY_BYTES:
                raise PayloadTooLarge("request body is too large")
            if request.method in ("POST", "PUT", "PATCH", "DELETE"):
                received = await request.body()
                if len(received) > MAX_BODY_BYTES:
                    raise PayloadTooLarge("request body is too large")
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                supplied = request.headers.get("x-studio-token", "")
                if not hmac.compare_digest(supplied, token):
                    raise Forbidden("missing or invalid studio CSRF token")
            if request.method == "OPTIONS":
                raise Forbidden("cross-origin CORS is not enabled")
        except StudioError as exc:
            return _error_response(exc)
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; "
            "style-src 'self' 'unsafe-inline'; script-src 'self'; "
            "connect-src 'self'; frame-ancestors 'none'")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        elif request.url.path.startswith("/static/"):
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    @app.exception_handler(StudioError)
    async def studio_error(_request: Request, exc: StudioError):
        return _error_response(exc)

    @app.exception_handler(Exception)
    async def unexpected(_request: Request, exc: Exception):
        text = redact(f"{type(exc).__name__}: {exc}")
        return JSONResponse({"error": "internal_error", "message": text},
                            status_code=500)

    @app.get("/", response_class=HTMLResponse)
    async def index(request: Request):
        path = os.path.join(app.state.ui_dir, "index.html")
        with open(path, "r", encoding="utf-8") as handle:
            html = handle.read()
        html = html.replace("__STUDIO_TOKEN__", token)
        html = html.replace("__STUDIO_VERSION__", __version__)
        return HTMLResponse(html, headers={"Cache-Control": "no-store"})

    app.mount("/static", StaticFiles(directory=os.path.join(
        app.state.ui_dir, "static")), name="static")

    # -- session / capabilities -----------------------------------------
    @app.get("/api/v1/session")
    async def session():
        projects = runtime.list()
        return {
            "token": token,
            "studio_version": __version__,
            "capabilities": capabilities(),
            "projects": projects,
            "default_project": projects[0]["id"] if len(projects) == 1 else None,
            "desktop": app.state.desktop,
        }

    @app.get("/api/v1/capabilities")
    async def get_capabilities():
        return capabilities()

    # -- projects --------------------------------------------------------
    @app.post("/api/v1/projects", status_code=201)
    async def create_project(payload: dict = Body(...)):
        root = _required(payload, "root")
        kind = payload.get("kind", "single_asset")
        source = payload.get("source_path")
        if kind != "asset_pack" and not source:
            raise StudioError("missing required field 'source_path'")
        project = runtime.create(
            root, name=payload.get("name") or "",
            source_path=source, kind=kind,
            sources=payload.get("sources"),
            profile=payload.get("profile", "static_prop"),
            policy=payload.get("policy"), target=payload.get("target", "new3ds"),
            workers=int(payload.get("workers", 1)))
        _notify_opened(app, project.root)
        return project.info()

    @app.post("/api/v1/projects/open")
    async def open_project(payload: dict = Body(...)):
        root = _required(payload, "root")
        project = runtime.open(root)
        _notify_opened(app, project.root)
        return project.info()

    @app.get("/api/v1/projects")
    async def list_projects():
        return {"projects": runtime.list()}

    @app.get("/api/v1/projects/{project_id}")
    async def get_project(project_id: str):
        return runtime.get(project_id).info()

    @app.post("/api/v1/projects/{project_id}/scan")
    async def scan_project(project_id: str):
        return runtime.get(project_id).scan()

    @app.get("/api/v1/projects/{project_id}/catalog")
    async def project_catalog(project_id: str, query: str = "",
                              offset: int = 0, limit: int = 100):
        project = runtime.get(project_id)
        if project.settings.get("kind") != "asset_pack":
            raise Unsupported("the asset catalog is only available for packs")
        return project.packs.catalog(query=query, offset=offset, limit=limit)

    @app.patch("/api/v1/projects/{project_id}")
    async def update_project(project_id: str, payload: dict = Body(...)):
        return runtime.get(project_id).update_settings(
            policy=payload.get("policy"), profile=payload.get("profile"),
            workers=payload.get("workers"), provider=payload.get("provider"))

    # -- runs ------------------------------------------------------------
    @app.post("/api/v1/projects/{project_id}/runs", status_code=202)
    async def create_run(project_id: str, payload: dict = Body(...),
                         idempotency_key: str | None = Header(
                             None, alias="Idempotency-Key")):
        project = runtime.get(project_id)
        run = project.runs.create(
            ratios=payload.get("ratios"),
            weight_scales=payload.get("weight_scales"),
            profile=payload.get("profile") or project.settings.get(
                "profile", "static_prop"),
            policy=payload.get("policy"),
            idempotency_key=idempotency_key,
            views=payload.get("views"),
            size=int(payload.get("size", 384)),
            ai=payload.get("ai"),
            limit=int(payload.get("limit", 8)),
            assets=payload.get("assets"))
        return {"run_id": run["id"], "run": run}

    @app.get("/api/v1/projects/{project_id}/runs")
    async def list_runs(project_id: str, limit: int = 50):
        return {"runs": runtime.get(project_id).runs.list(limit=limit)}

    @app.get("/api/v1/runs/{run_id}")
    async def get_run(run_id: str):
        project = runtime.project_for_run(run_id)
        return project.runs.detail(run_id)

    @app.get("/api/v1/runs/{run_id}/tasks")
    async def run_tasks(run_id: str):
        project = runtime.project_for_run(run_id)
        return {"tasks": project.runs.detail(run_id)["tasks"]}

    @app.get("/api/v1/runs/{run_id}/candidates")
    async def run_candidates(run_id: str):
        project = runtime.project_for_run(run_id)
        return {"candidates": project.candidates.list(run_id=run_id)}

    @app.get("/api/v1/runs/{run_id}/proposals")
    async def run_proposals(run_id: str):
        project = runtime.project_for_run(run_id)
        project.runs.detail(run_id)
        return {"proposals": project.agents.list(run_id)}

    @app.get("/api/v1/runs/{run_id}/usage")
    async def run_usage(run_id: str):
        project = runtime.project_for_run(run_id)
        project.runs.detail(run_id)
        return project.agents.usage.summary(run_id=run_id)

    @app.get("/api/v1/projects/{project_id}/usage")
    async def project_usage(project_id: str):
        project = runtime.get(project_id)
        return project.agents.usage.summary()

    @app.post("/api/v1/runs/{run_id}/pause")
    async def pause_run(run_id: str):
        project = runtime.project_for_run(run_id)
        return project.runs.pause(run_id)

    @app.post("/api/v1/runs/{run_id}/resume")
    async def resume_run(run_id: str):
        project = runtime.project_for_run(run_id)
        return project.runs.resume(run_id)

    @app.post("/api/v1/runs/{run_id}/cancel")
    async def cancel_run(run_id: str):
        project = runtime.project_for_run(run_id)
        return project.runs.cancel(run_id)

    @app.get("/api/v1/runs/{run_id}/events")
    async def run_events(run_id: str, request: Request, after: int = 0,
                         last_event_id: str | None = Header(
                             None, alias="Last-Event-ID")):
        project = runtime.project_for_run(run_id)
        cursor = int(last_event_id) if last_event_id and \
            last_event_id.isdigit() else int(after or 0)
        return StreamingResponse(
            _event_stream(project, run_id, cursor, request),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store",
                     "X-Accel-Buffering": "no"})

    # -- candidates ------------------------------------------------------
    @app.get("/api/v1/candidates/{candidate_id}")
    async def get_candidate(candidate_id: str):
        project = runtime.project_for_candidate(candidate_id)
        value = project.candidates.get(candidate_id)
        value["decisions"] = project.candidates.decisions(candidate_id)
        value["exportable"] = (
            value["validation"].get("status") == "passed"
            and value["review"].get("status") in ("approved",
                                                  "approved_by_policy"))
        return value

    @app.get("/api/v1/assets/{asset_id}/candidates")
    async def asset_candidates(asset_id: str):
        project = runtime.project_for_asset(asset_id)
        return {"asset_id": asset_id,
                "candidates": [c for c in project.candidates.list()
                               if c["asset_id"] == asset_id]}

    @app.post("/api/v1/candidates/{candidate_id}/decision")
    async def decide(candidate_id: str, payload: dict = Body(...)):
        project = runtime.project_for_candidate(candidate_id)
        return project.candidates.decide(
            candidate_id, _required(payload, "action"),
            actor=payload.get("actor") or "local-user",
            note=payload.get("note") or "",
            expected_policy_version=payload.get("expected_policy_version"))

    # -- exports ---------------------------------------------------------
    @app.post("/api/v1/runs/{run_id}/exports", status_code=202)
    async def export_run(run_id: str, payload: dict = Body(...),
                         idempotency_key: str | None = Header(
                             None, alias="Idempotency-Key")):
        project = runtime.project_for_run(run_id)
        if payload.get("pack"):
            export = project.builds.export_pack(
                run_id, idempotency_key=idempotency_key,
                actor=payload.get("actor") or "local-user")
            return {"export_id": export["id"], "export": export}
        candidate_id = _required(payload, "candidate_id")
        candidate = project.candidates.get(candidate_id)
        if candidate["run_id"] != run_id:
            raise Unsupported("candidate does not belong to this run")
        export = project.builds.export(
            candidate_id, idempotency_key=idempotency_key,
            actor=payload.get("actor") or "local-user")
        return {"export_id": export["id"], "export": export}

    @app.get("/api/v1/projects/{project_id}/exports")
    async def list_exports(project_id: str, limit: int = 50):
        return {"exports": runtime.get(project_id).builds.list(limit=limit)}

    @app.get("/api/v1/exports/{export_id}")
    async def get_export(export_id: str):
        _project, export = runtime.export(export_id)
        return export

    @app.post("/api/v1/exports/{export_id}/open-folder")
    async def open_export_folder(export_id: str):
        project, export = runtime.export(export_id)
        path = export_directory(project.root, export["path"])
        open_directory(path)
        return {"export_id": export["id"], "opened": True}

    @app.post("/api/v1/exports/{export_id}/verify", status_code=202)
    async def verify_export(export_id: str, payload: dict = Body(default={})):
        project, export = runtime.export(export_id)
        project.builds.verify(export_id)
        return {"export_id": export_id, "state": export["state"]}

    # -- artifacts -------------------------------------------------------
    @app.get("/api/v1/artifacts/{artifact_id}")
    async def artifact(artifact_id: str):
        _project, value = runtime.artifact(artifact_id)
        path = _project.artifacts.path_for(value)
        media = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if value["kind"] in ("preview", "difference") or path.endswith(".png"):
            media = "image/png"
        return FileResponse(
            path, media_type=media,
            headers={"Cache-Control": "public, max-age=31536000, immutable",
                     "Content-Disposition":
                         f'inline; filename="{value["id"]}"'})

    # -- providers / secrets --------------------------------------------
    @app.get("/api/v1/providers/catalog")
    async def provider_catalog():
        from ..providers.registry import descriptors
        return {"providers": descriptors()}

    @app.get("/api/v1/providers/{provider_id}")
    async def provider_state(provider_id: str):
        supported = provider_id in ("none", "null", "openai")
        configured = (runtime.secrets.configured(provider_id)
                      if supported else False)
        return {"id": provider_id, "configured": configured,
                "value": None, "supported": supported,
                "persisted": runtime.secrets.persisted(provider_id)
                if supported and provider_id not in ("none", "null") else False,
                "vision": False,
                "note": "numeric evidence only; images are never uploaded"}

    @app.post("/api/v1/providers/{provider_id}/credentials")
    async def set_credentials(provider_id: str, payload: dict = Body(...)):
        if provider_id not in ("openai",):
            raise Unsupported(
                f"provider {provider_id!r} is not implemented")
        key = payload.get("api_key")
        if not isinstance(key, str) or not key.strip():
            raise StudioError("an API key is required")
        result = runtime.secrets.set(
            provider_id, key, persist=bool(payload.get("persist")))
        # The request body and the key are never returned or logged.
        return {**result, "value": None, "persisted": result["persisted"]}

    @app.delete("/api/v1/providers/{provider_id}/credentials")
    async def delete_credentials(provider_id: str):
        if provider_id in ("none", "null"):
            return {"id": provider_id, "configured": False}
        return runtime.secrets.delete(provider_id)

    @app.post("/api/v1/projects/{project_id}/provider/test")
    async def test_provider(project_id: str):
        project = runtime.get(project_id)
        provider = project.settings.get("provider") or {}
        provider_id = provider.get("id") or "none"
        model = provider.get("model") or ""
        if provider_id in ("none", "null"):
            raise Unsupported("no provider is configured")
        return project.agents.test_credentials(provider_id, model)

    # -- connections / provider catalog ---------------------------------
    @app.get("/api/v1/projects/{project_id}/connections")
    async def list_connections(project_id: str):
        return {"connections": runtime.get(project_id).connections.list()}

    @app.post("/api/v1/projects/{project_id}/connections", status_code=201)
    async def create_connection(project_id: str, payload: dict = Body(...)):
        project = runtime.get(project_id)
        return project.connections.create(
            provider=_required(payload, "provider"),
            model=str(payload.get("model") or ""),
            base_url=payload.get("base_url"),
            auth_kind=payload.get("auth_kind"),
            capabilities=payload.get("capabilities"),
            label=payload.get("label") or "",
            account=payload.get("account"),
            allow_http_local=payload.get("allow_http_local"),
            extra_headers=payload.get("extra_headers"))

    @app.get("/api/v1/connections/{connection_id}")
    async def get_connection(connection_id: str):
        return runtime.project_for_connection(connection_id).connections.get(
            connection_id)

    @app.patch("/api/v1/connections/{connection_id}")
    async def update_connection(connection_id: str, payload: dict = Body(...)):
        project = runtime.project_for_connection(connection_id)
        return project.connections.update(
            connection_id, model=payload.get("model"),
            base_url=payload.get("base_url"),
            capabilities=payload.get("capabilities"),
            label=payload.get("label"), account=payload.get("account"),
            allow_http_local=payload.get("allow_http_local"),
            extra_headers=payload.get("extra_headers"))

    @app.delete("/api/v1/connections/{connection_id}")
    async def delete_connection(connection_id: str):
        project = runtime.project_for_connection(connection_id)
        return project.connections.delete(connection_id)

    @app.post("/api/v1/connections/{connection_id}/credentials")
    async def set_connection_credentials(connection_id: str,
                                         payload: dict = Body(...)):
        project = runtime.project_for_connection(connection_id)
        key = payload.get("api_key")
        if not isinstance(key, str) or not key.strip():
            raise StudioError("an API key is required")
        result = project.connections.set_credential(
            connection_id, key, persist=bool(payload.get("persist")))
        return {**result, "value": None}

    @app.delete("/api/v1/connections/{connection_id}/credentials")
    async def delete_connection_credentials(connection_id: str):
        project = runtime.project_for_connection(connection_id)
        return project.connections.delete_credential(connection_id)

    @app.post("/api/v1/connections/{connection_id}/test")
    async def test_connection(connection_id: str):
        project = runtime.project_for_connection(connection_id)
        return project.connections.test(connection_id)

    @app.get("/api/v1/connections/{connection_id}/models")
    async def connection_models(connection_id: str):
        project = runtime.project_for_connection(connection_id)
        profile = project.connections.profile(connection_id)
        key = project.secrets.get(connection_id)
        if profile.auth_kind == "api_key" and not key:
            raise Unsupported("no API key is configured for this connection")
        from ..providers.registry import create
        adapter = create(profile)
        return {"connection_id": connection_id,
                "models": adapter.list_models(key),
                "note": "A missing model list does not prevent a manual id."}

    # -- agent runs ------------------------------------------------------
    @app.post("/api/v1/projects/{project_id}/agent-runs", status_code=202)
    async def create_agent_run(project_id: str, payload: dict = Body(...),
                               idempotency_key: str | None = Header(
                                   None, alias="Idempotency-Key")):
        project = runtime.get(project_id)
        return project.agent_loop.create_run(
            payload, idempotency_key=idempotency_key)

    @app.post("/api/v1/projects/{project_id}/agent-pack-runs",
              status_code=202)
    async def create_agent_pack_run(project_id: str, payload: dict = Body(...),
                                    idempotency_key: str | None = Header(
                                        None, alias="Idempotency-Key")):
        project = runtime.get(project_id)
        return project.agent_loop.create_pack_run(
            payload, idempotency_key=idempotency_key)

    @app.get("/api/v1/projects/{project_id}/agent-runs")
    async def list_agent_runs(project_id: str, limit: int = 50):
        return {"agent_runs": runtime.get(project_id).agent_loop.list(
            limit=limit)}

    @app.get("/api/v1/agent-runs/{agent_run_id}")
    async def get_agent_run(agent_run_id: str):
        project = runtime.project_for_agent_run(agent_run_id)
        return project.agent_loop.detail(agent_run_id)

    @app.get("/api/v1/agent-runs/{agent_run_id}/steps")
    async def agent_steps(agent_run_id: str):
        project = runtime.project_for_agent_run(agent_run_id)
        detail = project.agent_loop.detail(agent_run_id)
        return {"steps": detail["steps"], "tool_calls": detail["tool_calls"]}

    @app.post("/api/v1/agent-runs/{agent_run_id}/pause")
    async def pause_agent(agent_run_id: str):
        project = runtime.project_for_agent_run(agent_run_id)
        return project.agent_loop.pause(agent_run_id)

    @app.post("/api/v1/agent-runs/{agent_run_id}/resume")
    async def resume_agent(agent_run_id: str):
        project = runtime.project_for_agent_run(agent_run_id)
        return project.agent_loop.resume(agent_run_id)

    @app.post("/api/v1/agent-runs/{agent_run_id}/cancel")
    async def cancel_agent(agent_run_id: str):
        project = runtime.project_for_agent_run(agent_run_id)
        return project.agent_loop.cancel(agent_run_id)

    @app.get("/api/v1/agent-runs/{agent_run_id}/events")
    async def agent_events(agent_run_id: str, request: Request, after: int = 0,
                           last_event_id: str | None = Header(
                               None, alias="Last-Event-ID")):
        project = runtime.project_for_agent_run(agent_run_id)
        cursor = int(last_event_id) if last_event_id and \
            last_event_id.isdigit() else int(after or 0)
        return StreamingResponse(
            _agent_event_stream(project, agent_run_id, cursor, request),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store",
                     "X-Accel-Buffering": "no"})

    return app


def _check_host(request: Request, app: FastAPI) -> None:
    host = request.headers.get("host", "")
    hostname = _hostname(host)
    allowed = set(app.state.allowed_hosts)
    if app.state.allow_testclient:
        allowed.update({"testserver", "testclient"})
    if not hostname or hostname.lower() not in allowed:
        raise Forbidden(f"untrusted Host header: {host!r}")


def _check_origin(request: Request, app: FastAPI) -> None:
    origin = request.headers.get("origin")
    if not origin:
        return
    parsed = urlsplit(origin)
    if parsed.scheme not in ("http", "https"):
        raise Forbidden("untrusted Origin scheme")
    hostname = (parsed.hostname or "").lower()
    allowed = set(app.state.allowed_hosts)
    if app.state.allow_testclient:
        allowed.update({"testserver", "testclient"})
    if hostname not in allowed:
        raise Forbidden(f"untrusted Origin: {origin!r}")


def _hostname(value: str) -> str:
    if not value:
        return ""
    parsed = urlsplit("//" + value)
    return (parsed.hostname or "").lower()


def _required(payload: dict, key: str):
    value = payload.get(key)
    if value in (None, ""):
        raise StudioError(f"missing required field {key!r}")
    return value


def _notify_opened(app: FastAPI, root: str) -> None:
    callback = getattr(app.state, "on_project_open", None)
    if callback is None:
        return
    try:
        callback(root)
    except Exception:  # noqa: BLE001 - bookkeeping must not fail a request
        pass
    try:
        app.state.desktop["recent_projects"] = recent_projects()
    except Exception:  # noqa: BLE001
        pass


def _error_response(exc: StudioError) -> JSONResponse:
    payload = {"error": type(exc).__name__, "message": str(exc),
               "detail": redact(exc.detail)}
    return JSONResponse(payload, status_code=getattr(exc, "status_code", 400))


async def _event_stream(project, run_id: str, cursor: int, request: Request):
    import time
    last_ping = time.monotonic()
    while True:
        if await request.is_disconnected():
            return
        payload = project.runs.events(run_id, after=cursor, limit=200)
        if payload.get("dropped") and payload.get("snapshot"):
            snapshot = payload["snapshot"]
            yield _sse(payload["cursor"], "snapshot", snapshot)
            cursor = payload["cursor"]
        for event in payload["events"]:
            cursor = max(cursor, int(event["id"]))
            yield _sse(event["id"], event["type"], event)
        run = project.runs.detail(run_id)
        if run["state"] in ("completed", "failed", "cancelled") and \
                not payload["events"]:
            yield _sse(cursor, "stream_end", {"run_id": run_id,
                                              "state": run["state"]})
            return
        now = time.monotonic()
        if now - last_ping > 15:
            last_ping = now
            yield ": ping\n\n"
        await asyncio.sleep(0.25)


async def _agent_event_stream(project, agent_run_id: str, cursor: int,
                              request: Request):
    import time
    last_ping = time.monotonic()
    while True:
        if await request.is_disconnected():
            return
        payload = project.agent_loop.events(agent_run_id, after=cursor,
                                            limit=200)
        for event in payload["events"]:
            cursor = max(cursor, int(event["id"]))
            yield _sse(event["id"], event["type"], event)
        detail = project.agent_loop.detail(agent_run_id)
        if detail["state"] in TERMINAL_AGENT_STATES and not payload["events"]:
            yield _sse(cursor, "stream_end", {
                "agent_run_id": agent_run_id, "state": detail["state"]})
            return
        now = time.monotonic()
        if now - last_ping > 15:
            last_ping = now
            yield ": ping\n\n"
        await asyncio.sleep(0.25)


def _sse(event_id: int, event_type: str, payload: dict) -> str:
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return f"id: {event_id}\nevent: {event_type}\ndata: {data}\n\n"
