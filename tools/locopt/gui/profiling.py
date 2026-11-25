"""Profiling snapshot schema, importers and a deterministic local store.

Supported sources:

``hardware-offline``
    SD-card ``perf_report`` JSON/CSV, ``perf:`` log lines or ``events.log``.
``azahar``
    Azahar logs (regression evidence only).
``estimated``
    ``locopt cost.py`` output.
``live-dev``
    Optional network telemetry.  Never used for acceptance.

A snapshot is rejected when identity, budget or frame measurements are missing.
"""

from __future__ import annotations

import csv
import io
import json
import os
import re
from typing import Any

from .. import PROFILING_SCHEMA_VERSION, LOCATION_VERSION
from ..util import (as_float, as_int, canonical_json, read_json, rounded,
                   sha256_json, sha256_text, write_json)

SOURCES = ("hardware-offline", "azahar", "estimated", "live-dev", "fixture")
MODES = SOURCES
ACCEPTANCE_SOURCES = ("hardware-offline",)

_NUMBER_RE = re.compile(r"[-+]?\d+(?:\.\d+)?")


class ProfilingError(RuntimeError):
    pass


def _default_budget(target_fps: int = 20) -> dict:
    from ..profile import budget_for
    return budget_for(target_fps)


def _default_identity(*, location: str, source: str,
                      build_id: str = "", baseline_id: str = "") -> dict:
    return {
        "build_id": build_id or "local",
        "baseline_id": baseline_id or "baseline",
        "location": location,
        "console": "New 3DS",
        "cpu_mode": "804 MHz + L2",
        "profile": "balanced",
        "source": source,
    }


def validate_snapshot(snapshot: dict) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    if not isinstance(snapshot, dict):
        return {"status": "failed", "errors": ["snapshot must be an object"],
                "warnings": []}
    if as_int(snapshot.get("schema_version")) != PROFILING_SCHEMA_VERSION:
        errors.append(f"schema_version must be {PROFILING_SCHEMA_VERSION}")
    identity = snapshot.get("identity")
    if not isinstance(identity, dict):
        errors.append("identity must be an object")
        identity = {}
    for key in ("build_id", "baseline_id", "location", "console", "cpu_mode",
                "profile", "source"):
        if not str(identity.get(key) or "").strip():
            errors.append(f"identity.{key} must be non-empty")
    if identity.get("source") and identity["source"] not in SOURCES:
        errors.append(f"identity.source must be one of {SOURCES}")
    budget = snapshot.get("budget")
    if not isinstance(budget, dict):
        errors.append("budget must be an object")
    else:
        if not as_int(budget.get("target_fps")):
            errors.append("budget.target_fps must be positive")
        if not as_float(budget.get("frame_ms")):
            errors.append("budget.frame_ms must be positive")
    measured = snapshot.get("measured")
    if not isinstance(measured, dict):
        errors.append("measured must be an object")
        measured = {}
    frame_ms = as_float(measured.get("frame_ms"))
    fps = as_float(measured.get("fps"))
    if frame_ms <= 0 and fps <= 0:
        errors.append("measured needs frame_ms or fps")
    if frame_ms <= 0 and fps > 0:
        measured["frame_ms"] = rounded(1000.0 / fps, 3)
    if fps <= 0 and frame_ms > 0:
        measured["fps"] = rounded(1000.0 / frame_ms, 3)
    for key in ("fps_1pct_low", "worst_ms", "gpu_ms", "linear_free",
                "vram_free", "streaming_stalls"):
        if key not in measured:
            warnings.append(f"measured.{key} is missing")
    validation = snapshot.get("validation")
    if not isinstance(validation, dict):
        warnings.append("validation block is missing")
    else:
        status = validation.get("status")
        if status not in ("passed", "failed", "pending", "unknown"):
            warnings.append(f"validation.status {status!r} is unusual")
        if status == "failed" and not validation.get("failed"):
            errors.append("validation failed without a failed check list")
    if identity.get("source") == "live-dev":
        warnings.append("live-dev telemetry is never used for acceptance")
    if as_int(measured.get("linear_free")) and \
            as_int(measured.get("linear_free")) < 1_500_000:
        warnings.append("linear_free below the 1.5 MiB target")
    if as_int(measured.get("vram_free")) and \
            as_int(measured.get("vram_free")) < 786_432:
        warnings.append("vram_free below the 768 KiB target")
    return {
        "status": "passed" if not errors else "failed",
        "errors": errors,
        "warnings": warnings,
    }


def normalize_snapshot(snapshot: dict) -> dict:
    report = validate_snapshot(snapshot)
    if report["errors"]:
        raise ProfilingError("; ".join(report["errors"]))
    value = json.loads(json.dumps(snapshot))
    measured = value.setdefault("measured", {})
    if as_float(measured.get("fps")) <= 0 and as_float(measured.get("frame_ms")):
        measured["fps"] = rounded(1000.0 / as_float(measured["frame_ms"]), 3)
    if as_float(measured.get("frame_ms")) <= 0 and as_float(measured.get("fps")):
        measured["frame_ms"] = rounded(1000.0 / as_float(measured["fps"]), 3)
    value.setdefault("hotspots", [])
    value.setdefault("validation", {"status": "unknown", "failed": []})
    value.setdefault("artifacts", {})
    value["snapshot_sha256"] = snapshot_sha256(value)
    return value


def snapshot_sha256(snapshot: dict) -> str:
    value = dict(snapshot)
    value.pop("snapshot_sha256", None)
    return sha256_json(value)


def acceptance_eligible(snapshot: dict) -> dict:
    identity = snapshot.get("identity") or {}
    source = str(identity.get("source") or "")
    status = (snapshot.get("validation") or {}).get("status")
    reasons = []
    if identity.get("synthetic"):
        reasons.append("synthetic snapshot is never hardware evidence")
    if source not in ACCEPTANCE_SOURCES:
        reasons.append(f"source {source!r} is not hardware-offline")
    if status != "passed":
        reasons.append("validation did not pass")
    measured = snapshot.get("measured") or {}
    # Zero is a real measurement ("no free memory"), not a missing value.  The
    # old truthiness checks skipped zero and let exhausted-memory snapshots
    # through.
    for key, floor, label in (
            ("linear_free", 1_500_000, "1.5 MiB"),
            ("vram_free", 786_432, "768 KiB")):
        if key not in measured:
            reasons.append(f"{key} was not measured")
        elif as_int(measured.get(key)) < floor:
            reasons.append(f"{key} below {label}")
    return {"eligible": not reasons, "reasons": reasons}


# ---------------------------------------------------------------------------
# Importers
# ---------------------------------------------------------------------------


def _frame_rows_from_csv(text: str) -> list[dict]:
    rows = []
    reader = csv.DictReader(io.StringIO(text))
    for row in reader:
        normalized = {str(key).strip().lower(): value
                      for key, value in row.items() if key}
        rows.append(normalized)
    return rows


def _frame_rows_from_lines(lines: list[str]) -> list[dict]:
    rows = []
    for line in lines:
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        match = re.search(r"perf:\s*(.*)$", text, re.IGNORECASE)
        if match:
            text = match.group(1)
        pairs = dict(re.findall(
            r"([A-Za-z_][A-Za-z0-9_]*)\s*=\s*([-+]?\d+(?:\.\d+)?)", text))
        if not pairs and "," in text and "=" not in text:
            # CSV row without a header.
            names = ("frame", "time_ms", "fps", "frame_ms", "draw_calls",
                     "cpu_ms", "gpu_ms", "vram_mb", "stream_stalls", "lod")
            values = [part.strip() for part in text.split(",")]
            pairs = dict(zip(names, values))
        if pairs:
            rows.append({key.lower(): value for key, value in pairs.items()})
    return rows


_ALIASES = {
    "frame_ms": ("frame_ms", "time_ms", "ms", "frame_time_ms"),
    "fps": ("fps", "framerate"),
    "gpu_ms": ("gpu_ms", "gpu", "gpu_time_ms"),
    "cpu_ms": ("cpu_ms", "cpu", "cpu_time_ms"),
    "draw_calls": ("draw_calls", "draws"),
    "tris": ("tris", "triangles"),
    "meshes": ("meshes",),
    "culled": ("culled",),
    "state_changes": ("state_changes",),
    "tex_binds": ("tex_binds",),
    "streaming_stalls": ("streaming_stalls", "stream_stalls"),
    "linear_free": ("linear_free",),
    "vram_free": ("vram_free",),
    "texture_vram": ("texture_vram", "vram"),
    "physics_ms": ("physics_ms",),
    "ai_ms": ("ai_ms",),
    "anim_ms": ("anim_ms",),
    "script_ms": ("script_ms",),
    "stream_ms": ("stream_ms",),
    "ui_update_ms": ("ui_update_ms",),
    "ui_draw_ms": ("ui_draw_ms",),
    "command_buffer_pct": ("command_buffer_pct",),
    "worst_ms": ("worst_ms",),
}


def _pick(row: dict, key: str) -> float | None:
    for alias in _ALIASES.get(key, (key,)):
        if alias in row and str(row[alias]).strip() != "":
            return as_float(row[alias])
    return None


def snapshot_from_frames(rows: list[dict], *, identity: dict,
                         budget: dict | None = None,
                         source: str | None = None) -> dict:
    if not rows:
        raise ProfilingError("no frame rows found")
    frame_values = []
    for row in rows:
        frame = _pick(row, "frame_ms")
        fps = _pick(row, "fps")
        if frame is None and fps:
            frame = 1000.0 / fps
        if frame and frame > 0:
            frame_values.append(frame)
    if not frame_values:
        raise ProfilingError("frame rows contain no frame_ms/fps values")
    sorted_desc = sorted(frame_values, reverse=True)
    count_1pct = max(1, int(round(len(sorted_desc) * 0.01)))
    worst = max(frame_values)
    mean = sum(frame_values) / len(frame_values)
    fps_values = [1000.0 / value for value in frame_values]
    fps_1pct = 1000.0 / (sum(sorted_desc[:count_1pct]) / count_1pct)

    def avg(key: str) -> float | None:
        values = [_pick(row, key) for row in rows]
        values = [value for value in values if value is not None]
        return sum(values) / len(values) if values else None

    def maximum(key: str) -> int | None:
        values = [_pick(row, key) for row in rows]
        values = [value for value in values if value is not None]
        return int(max(values)) if values else None

    def minimum(key: str) -> int | None:
        values = [_pick(row, key) for row in rows]
        values = [value for value in values if value is not None]
        return int(min(values)) if values else None

    stalls = sum(int(_pick(row, "streaming_stalls") or 0) for row in rows)
    measured = {
        "frame_ms": rounded(mean, 3),
        "fps": rounded(sum(fps_values) / len(fps_values), 3),
        "fps_1pct_low": rounded(fps_1pct, 3),
        "worst_ms": rounded(worst, 3),
        "gpu_ms": rounded(avg("gpu_ms") or 0.0, 3),
        "cpu_update_ms": rounded(avg("cpu_ms") or 0.0, 3),
        "physics_ms": rounded(avg("physics_ms") or 0.0, 3),
        "ai_ms": rounded(avg("ai_ms") or 0.0, 3),
        "anim_ms": rounded(avg("anim_ms") or 0.0, 3),
        "script_ms": rounded(avg("script_ms") or 0.0, 3),
        "stream_ms": rounded(avg("stream_ms") or 0.0, 3),
        "ui_update_ms": rounded(avg("ui_update_ms") or 0.0, 3),
        "ui_draw_ms": rounded(avg("ui_draw_ms") or 0.0, 3),
        "draws": maximum("draw_calls") or 0,
        "tris": maximum("tris") or 0,
        "meshes": maximum("meshes") or 0,
        "culled": maximum("culled") or 0,
        "state_changes": maximum("state_changes") or 0,
        "tex_binds": maximum("tex_binds") or 0,
        "streaming_stalls": stalls,
        "command_buffer_pct": maximum("command_buffer_pct") or 0,
        "linear_free": minimum("linear_free") or 0,
        "vram_free": minimum("vram_free") or 0,
        "texture_vram": maximum("texture_vram") or 0,
        "frames": len(rows),
    }
    if not measured["gpu_ms"]:
        measured["cpu_draw_ms"] = rounded(
            avg("cpu_ms") or 0.0, 3)
    identity = dict(identity)
    if source:
        identity["source"] = source
    snapshot = {
        "schema_version": PROFILING_SCHEMA_VERSION,
        "identity": identity,
        "budget": budget or _default_budget(identity.get("target_fps", 20)),
        "measured": measured,
        "hotspots": _hotspots(measured, budget or _default_budget()),
        "validation": {"status": "passed", "failed": []},
        "artifacts": {},
        "history": [{
            "frame_ms": rounded(value, 3),
            "fps": rounded(1000.0 / value, 3),
        } for value in frame_values[:2048]],
    }
    return normalize_snapshot(snapshot)


def _hotspots(measured: dict, budget: dict) -> list[str]:
    hotspots = []
    for key, budget_key in (("tris", "triangles"),
                            ("draws", "draw_calls"),
                            ("texture_vram", "texture_vram")):
        limit = as_int(budget.get(budget_key))
        if limit and as_int(measured.get(key)) > limit * 0.8:
            hotspots.append("gpu_triangles" if key == "tris" else key)
    frame = as_float(measured.get("frame_ms"))
    if frame > as_float(budget.get("frame_ms")):
        hotspots.append("frame_ms")
    if as_float(measured.get("fps_1pct_low")) < 15:
        hotspots.append("fps_1pct_low")
    if as_int(measured.get("streaming_stalls")):
        hotspots.append("streaming_stalls")
    return sorted(set(hotspots))


def import_snapshot(path: str, *, identity: dict | None = None,
                    budget: dict | None = None,
                    source: str | None = None) -> dict:
    if not os.path.isfile(path):
        raise ProfilingError(f"profiling input not found: {path}")
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        text = handle.read()
    stripped = text.lstrip()
    identity = dict(identity or {})
    if stripped.startswith("{"):
        try:
            value = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ProfilingError(f"invalid JSON: {exc}") from exc
        if isinstance(value, dict) and "schema_version" in value and \
                "identity" in value:
            merged = json.loads(json.dumps(value))
            merged.setdefault("identity", {})
            for key, item in identity.items():
                merged["identity"].setdefault(key, item)
            if source:
                merged["identity"]["source"] = source
            if budget:
                merged["budget"] = budget
            return normalize_snapshot(merged)
        if isinstance(value, dict) and isinstance(value.get("perf_report"),
                                                   dict):
            value = value["perf_report"]
        if isinstance(value, dict) and isinstance(value.get("frames"), list):
            rows = value["frames"]
        elif isinstance(value, dict):
            rows = [value]
        else:
            raise ProfilingError("unsupported JSON profiling shape")
        rows = [_row_dict(row) for row in rows]
        resolved_identity = _default_identity(
            location=identity.get("location", "unknown"),
            source=source or identity.get("source", "hardware-offline"),
            build_id=identity.get("build_id", "local"),
            baseline_id=identity.get("baseline_id", "baseline"))
        resolved_identity.update(identity)
        return snapshot_from_frames(
            rows, identity=resolved_identity, budget=budget,
            source=resolved_identity.get("source"))
    lines = text.splitlines()
    if lines and "," in lines[0] and "=" not in lines[0]:
        rows = _frame_rows_from_csv(text)
        resolved_identity = _default_identity(
            location=identity.get("location", "unknown"),
            source=source or identity.get("source", "hardware-offline"),
            build_id=identity.get("build_id", "local"))
        resolved_identity.update(identity)
        return snapshot_from_frames(
            rows, identity=resolved_identity, budget=budget,
            source=resolved_identity.get("source"))
    rows = _frame_rows_from_lines(text.splitlines())
    resolved_identity = _default_identity(
        location=identity.get("location", "unknown"),
        source=source or identity.get("source", "azahar"),
        build_id=identity.get("build_id", "local"))
    resolved_identity.update(identity)
    return snapshot_from_frames(
        rows, identity=resolved_identity, budget=budget,
        source=resolved_identity.get("source"))


def _row_dict(row: dict) -> dict:
    return {str(key).strip().lower(): value
            for key, value in (row or {}).items()}


def import_text(text: str, *, source: str = "azahar",
                location: str = "unknown",
                budget: dict | None = None) -> dict:
    """Import already-read log text (used by file watchers and tests)."""
    rows = _frame_rows_from_lines(text.splitlines())
    identity = _default_identity(location=location, source=source)
    return snapshot_from_frames(rows, identity=identity, budget=budget,
                                source=source)


def synthetic_snapshot(*, location: str = "Goodsprings",
                       target_fps: int = 20,
                       source: str = "fixture") -> dict:
    budget = _default_budget(target_fps)
    frame_ms = 41.2 if target_fps == 20 else 31.4
    identity = _default_identity(
        location=location, source=source, build_id="fixture-build",
        baseline_id="fixture-baseline")
    # Machine-readable marker: even if a caller overrides ``source`` to
    # hardware-offline, this snapshot is still not hardware evidence.
    identity["synthetic"] = True
    snapshot = {
        "schema_version": PROFILING_SCHEMA_VERSION,
        "identity": identity,
        "budget": budget,
        "measured": {
            "frame_ms": frame_ms,
            "fps": rounded(1000.0 / frame_ms, 2),
            "fps_1pct_low": 18.1,
            "worst_ms": 63.0,
            "gpu_ms": 29.4,
            "gpu_proc_ms": 2.1,
            "cpu_update_ms": 7.8,
            "cpu_draw_ms": 2.6,
            "physics_ms": 2.2,
            "ai_ms": 1.4,
            "anim_ms": 0.9,
            "script_ms": 0.4,
            "particle_ms": 0.2,
            "stream_ms": 1.1,
            "ui_update_ms": 0.3,
            "ui_draw_ms": 0.7,
            "draws": 124,
            "tris": 109003,
            "meshes": 87,
            "culled": 41,
            "state_changes": 44,
            "tex_binds": 51,
            "streaming_stalls": 0,
            "command_buffer_pct": 8,
            "linear_free": 1572864,
            "vram_free": 786432,
            "texture_vram": 3900000,
            "npc_full": 8,
            "npc_crowd": 10,
            "occlusion_culled": 24,
            "frames": 240,
        },
        "hotspots": ["gpu_triangles", "draw_calls"],
        "validation": {"status": "passed", "failed": []},
        "artifacts": {
            "report": "location_report.json",
            "recipe": "location_recipe.json",
            "views": ["front", "three_quarter", "gameplay_dense"],
            "events": "events.log",
        },
        "history": _fixture_history(frame_ms, 240),
    }
    return normalize_snapshot(snapshot)


def _fixture_history(base_ms: float, frames: int) -> list[dict]:
    out = []
    for index in range(frames):
        # Deterministic wave: no random module, no timestamp.
        wobble = ((index * 37) % 23 - 11) / 100.0
        spike = 18.0 if index % 97 == 0 else 0.0
        value = max(8.0, base_ms * (1.0 + wobble) + spike)
        out.append({"frame_ms": rounded(value, 3),
                    "fps": rounded(1000.0 / value, 3)})
    return out


def estimated_snapshot(report: dict, estimate: dict) -> dict:
    budget = report.get("budget") or _default_budget()
    measured = {
        "frame_ms": as_float(estimate.get("estimated_frame_ms")),
        "fps": as_float(estimate.get("estimated_fps")),
        "fps_1pct_low": as_float(estimate.get("estimated_fps_1pct")),
        "worst_ms": rounded(as_float(estimate.get("estimated_frame_ms")) * 1.8,
                            3),
        "gpu_ms": as_float(estimate.get("gpu_ms")),
        "cpu_update_ms": as_float(
            (estimate.get("cpu_breakdown") or {}).get("update")),
        "draws": as_int((estimate.get("measured_input") or {}).get(
            "draw_calls")),
        "tris": as_int((estimate.get("measured_input") or {}).get(
            "triangles")),
        "linear_free": max(0, 20 * 1024 * 1024 - as_int(
            estimate.get("estimated_linear_bytes"))),
        "vram_free": max(0, 6 * 1024 * 1024 - as_int(
            estimate.get("estimated_vram_bytes"))),
        "texture_vram": as_int((estimate.get("measured_input") or {}).get(
            "texture_vram")),
        "streaming_stalls": 0,
    }
    snapshot = {
        "schema_version": PROFILING_SCHEMA_VERSION,
        "identity": _default_identity(location=str(report.get("location")),
                                      source="estimated",
                                      build_id="estimated",
                                      baseline_id="estimated"),
        "budget": budget,
        "measured": measured,
        "hotspots": list(report.get("hotspots") or []),
        "validation": {"status": "pending", "failed": []},
        "artifacts": {},
        "history": [],
    }
    return normalize_snapshot(snapshot)


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------


class ProfilingStore:
    """Latest snapshot plus append-only, content-addressed history."""

    def __init__(self, root: str):
        self.root = os.path.abspath(root)
        self.history_dir = os.path.join(self.root, "history")
        self.latest_path = os.path.join(self.root, "latest.json")
        self.index_path = os.path.join(self.root, "index.json")

    def _index(self) -> dict:
        value = read_json(self.index_path, {"entries": []})
        if not isinstance(value, dict):
            value = {"entries": []}
        value.setdefault("entries", [])
        return value

    def import_snapshot(self, snapshot: dict) -> dict:
        snapshot = normalize_snapshot(snapshot)
        digest = snapshot_sha256(snapshot)
        os.makedirs(self.history_dir, exist_ok=True)
        history_path = os.path.join(self.history_dir, digest + ".json")
        if not os.path.isfile(history_path):
            write_json(snapshot, history_path)
        write_json(snapshot, self.latest_path)
        index = self._index()
        entries = index["entries"]
        existing = {entry.get("sha256") for entry in entries}
        if digest not in existing:
            identity = snapshot.get("identity") or {}
            measured = snapshot.get("measured") or {}
            entries.append({
                "sequence": len(entries) + 1,
                "sha256": digest,
                "file": f"history/{digest}.json",
                "source": identity.get("source"),
                "location": identity.get("location"),
                "build_id": identity.get("build_id"),
                "frame_ms": measured.get("frame_ms"),
                "fps": measured.get("fps"),
                "fps_1pct_low": measured.get("fps_1pct_low"),
                "worst_ms": measured.get("worst_ms"),
                "acceptance": acceptance_eligible(snapshot)["eligible"],
            })
            index["entries"] = sorted(entries,
                                      key=lambda entry: entry["sequence"])
            write_json(index, self.index_path)
        return {"status": "imported", "sha256": digest,
                "history_path": history_path,
                "latest_path": self.latest_path}

    def latest(self) -> dict | None:
        value = read_json(self.latest_path)
        if not isinstance(value, dict):
            return None
        return value

    def history(self) -> list[dict]:
        return list(self._index()["entries"])

    def snapshot(self, digest: str) -> dict | None:
        value = read_json(os.path.join(self.history_dir, digest + ".json"))
        return value if isinstance(value, dict) else None

    def clear(self) -> None:
        import shutil
        if os.path.isdir(self.history_dir):
            shutil.rmtree(self.history_dir)
        for path in (self.latest_path, self.index_path):
            if os.path.isfile(path):
                os.unlink(path)
