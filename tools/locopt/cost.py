"""Deterministic cost model for New 3DS locations.

The model is a planning tool, not an acceptance gate.  Hardware ``perf_report``
measurements are final.  Constants are versioned and may be calibrated from a
hardware baseline; calibration never changes a recipe or a validation result.

GPU model
    ``triangles * 0.225 us`` (docs/OPTIMIZATION-REPORT.md) plus per-draw,
    state-change and alpha/overdraw overhead.

CPU model
    actor AI/animation/script, physics bodies, streaming, UI and CPU draw
    submission.  Frame time is bounded below by the GPU and grows with the CPU
    portion that cannot overlap.
"""

from __future__ import annotations

from typing import Any

from .util import as_float, as_int, rounded

COST_MODEL_VERSION = "1"

DEFAULT_CONSTANTS = {
    # GPU (microseconds)
    "triangle_us": 0.225,
    "draw_call_us": 28.0,
    "state_change_us": 8.0,
    "alpha_surface_us": 20.0,
    "gpu_fixed_us": 250.0,
    # CPU (milliseconds)
    "cpu_update_base_ms": 4.0,
    "actor_update_ms": 0.21,
    "physics_base_ms": 1.0,
    "physics_body_ms": 0.04,
    "ai_base_ms": 0.8,
    "actor_ai_ms": 0.035,
    "anim_base_ms": 0.2,
    "actor_anim_ms": 0.04,
    "script_base_ms": 0.3,
    "actor_script_ms": 0.006,
    "cpu_draw_ms_per_call": 0.021,
    "ui_update_ms": 0.2,
    "ui_draw_base_ms": 0.6,
    "ui_draw_per_draw_ms": 0.0008,
    "stream_ms_per_mb": 0.30,
    "stream_open_ms": 0.02,
    "stream_stall_ms": 3.0,
    # Frame composition
    "frame_overhead_ms": 9.5,
    "cpu_overlap_share": 0.55,
    "cpu_overlap_start_ms": 10.0,
    # Memory
    "vertex_bytes": 32,
    "index_bytes_per_triangle": 6,
    "collision_bytes_per_triangle": 40,
    "runtime_overhead_bytes": 1_500_000,
}

# Measured Goodsprings baseline (docs fixture): used only to sanity-check the
# default constants and to document the calibration source.
CALIBRATION_REFERENCES = {
    "goodsprings_hardware_offline": {
        "triangles": 109003,
        "draw_calls": 124,
        "state_changes": 44,
        "transparent_surfaces": 37,
        "actors": 18,
        "physics_bodies": 30,
        "stream_bytes": 3_400_000,
        "streaming_stalls": 0,
        "measured_frame_ms": 41.2,
        "measured_fps": 24.3,
        "measured_gpu_ms": 29.4,
    }
}

SOURCE_CONFIDENCE = {
    "hardware-offline": 0.90,
    "azahar": 0.65,
    "estimated": 0.45,
    "fixture": 0.40,
    "live-dev": 0.35,
}


def constants() -> dict:
    return dict(DEFAULT_CONSTANTS)


def _measured_input(value: dict) -> dict:
    """Accept a graph measurement, a candidate metric or a profiling snapshot."""
    measured = value.get("measured") if isinstance(
        value.get("measured"), dict) else value
    return {
        "triangles": as_int(measured.get("triangles", measured.get("tris"))),
        "vertices": as_int(measured.get("vertices")),
        "draw_calls": as_int(measured.get("draw_calls", measured.get("draws"))),
        "state_changes": as_int(measured.get("state_changes"),
                                max(0, as_int(measured.get("draw_calls"))) // 3),
        "transparent_surfaces": as_int(measured.get("transparent_surfaces")),
        "texture_vram": as_int(measured.get("texture_vram")),
        "collision_triangles": as_int(measured.get("collision_triangles")),
        "actors": as_int(measured.get("actors")),
        "lights": as_int(measured.get("lights")),
        "stream_bytes": as_int(measured.get("stream_bytes")),
        "physics_bodies": as_int(measured.get("physics_bodies"), 30),
        "streaming_stalls": as_int(measured.get("streaming_stalls")),
        "file_opens": as_int(measured.get("file_opens")),
    }


def estimate(value: dict, *, constants_override: dict | None = None,
             source: str = "estimated") -> dict:
    """Estimate frame time, FPS and memory for a measurement-like mapping."""
    c = dict(DEFAULT_CONSTANTS)
    if constants_override:
        c.update({key: value for key, value in constants_override.items()
                  if key in c})
    m = _measured_input(value)

    gpu_tri_us = m["triangles"] * c["triangle_us"]
    gpu_draw_us = m["draw_calls"] * c["draw_call_us"]
    gpu_state_us = m["state_changes"] * c["state_change_us"]
    gpu_alpha_us = m["transparent_surfaces"] * c["alpha_surface_us"]
    gpu_ms = (gpu_tri_us + gpu_draw_us + gpu_state_us + gpu_alpha_us
              + c["gpu_fixed_us"]) / 1000.0

    actors = m["actors"]
    physics_bodies = max(0, m["physics_bodies"])
    stream_mb = m["stream_bytes"] / (1024.0 * 1024.0)
    cpu_update = c["cpu_update_base_ms"] + actors * c["actor_update_ms"]
    physics = c["physics_base_ms"] + physics_bodies * c["physics_body_ms"]
    ai = c["ai_base_ms"] + actors * c["actor_ai_ms"]
    anim = c["anim_base_ms"] + actors * c["actor_anim_ms"]
    script = c["script_base_ms"] + actors * c["actor_script_ms"]
    streaming = (stream_mb * c["stream_ms_per_mb"]
                 + m["file_opens"] * c["stream_open_ms"])
    cpu_draw = m["draw_calls"] * c["cpu_draw_ms_per_call"]
    ui_update = c["ui_update_ms"]
    ui_draw = c["ui_draw_base_ms"] + m["draw_calls"] * c["ui_draw_per_draw_ms"]
    cpu_total = (cpu_update + physics + ai + anim + script + streaming
                 + cpu_draw + ui_update + ui_draw)

    cpu_share = c["cpu_overlap_share"] * max(
        0.0, cpu_total - c["cpu_overlap_start_ms"])
    frame_ms = (gpu_ms + cpu_share + c["frame_overhead_ms"]
                + m["streaming_stalls"] * c["stream_stall_ms"])
    frame_ms = max(frame_ms, gpu_ms)
    fps = 1000.0 / frame_ms if frame_ms > 0 else 0.0
    # A deterministic proxy for 1% low: a 1.8x frame spike plus stalls.
    fps_1pct = 1000.0 / max(frame_ms * 1.8 + 4.0,
                            frame_ms + m["streaming_stalls"] * 8.0)

    geometry_bytes = (m["vertices"] * c["vertex_bytes"]
                      + m["triangles"] * c["index_bytes_per_triangle"])
    collision_bytes = (m["collision_triangles"]
                       * c["collision_bytes_per_triangle"])
    linear_bytes = (m["stream_bytes"] + collision_bytes
                    + c["runtime_overhead_bytes"])
    vram_total = m["texture_vram"] + geometry_bytes

    confidence = SOURCE_CONFIDENCE.get(str(source), 0.45)
    if m["triangles"] <= 0:
        confidence *= 0.5

    return {
        "cost_model_version": COST_MODEL_VERSION,
        "source": str(source),
        "constants": c,
        "measured_input": m,
        "gpu_ms": rounded(gpu_ms, 3),
        "cpu_ms": rounded(cpu_total, 3),
        "cpu_breakdown": {
            "update": rounded(cpu_update, 3),
            "physics": rounded(physics, 3),
            "ai": rounded(ai, 3),
            "anim": rounded(anim, 3),
            "script": rounded(script, 3),
            "streaming": rounded(streaming, 3),
            "draw": rounded(cpu_draw, 3),
            "ui_update": rounded(ui_update, 3),
            "ui_draw": rounded(ui_draw, 3),
        },
        "gpu_breakdown": {
            "triangles": rounded(gpu_tri_us / 1000.0, 3),
            "draw_calls": rounded(gpu_draw_us / 1000.0, 3),
            "state_changes": rounded(gpu_state_us / 1000.0, 3),
            "alpha_overdraw": rounded(gpu_alpha_us / 1000.0, 3),
            "fixed": rounded(c["gpu_fixed_us"] / 1000.0, 3),
        },
        "estimated_frame_ms": rounded(frame_ms, 3),
        "estimated_fps": rounded(fps, 2),
        "estimated_fps_1pct": rounded(fps_1pct, 2),
        "estimated_geometry_bytes": int(geometry_bytes),
        "estimated_collision_bytes": int(collision_bytes),
        "estimated_linear_bytes": int(linear_bytes),
        "estimated_vram_bytes": int(vram_total),
        "confidence": rounded(confidence, 2),
    }


def estimate_report(report: dict, *, source: str = "estimated") -> dict:
    """Estimate from ``location_report.json`` (measured totals in ``report``)."""
    value = dict(report.get("measured") or {})
    value["actors"] = as_int(value.get("actors"))
    return estimate(value, source=source)


def budget_compliance(estimate_value: dict, budget: dict,
                      measured: dict | None = None) -> dict:
    """Compare an estimate and, when present, measured totals to a budget."""
    checks: list[dict] = []
    frame_budget = as_float(budget.get("frame_ms"), 50.0)
    frame = as_float(estimate_value.get("estimated_frame_ms"))
    checks.append({
        "metric": "frame_ms",
        "limit": rounded(frame_budget, 3),
        "value": rounded(frame, 3),
        "passed": frame <= frame_budget,
    })
    if measured:
        for key in ("triangles", "draw_calls", "texture_vram", "actors",
                    "lights", "stream_bytes"):
            if key not in budget:
                continue
            value = as_int(measured.get(key))
            limit = as_int(budget.get(key))
            checks.append({
                "metric": key,
                "limit": limit,
                "value": value,
                "passed": value <= limit,
            })
    passed = all(check["passed"] for check in checks)
    return {
        "status": "passed" if passed else "failed",
        "target_fps": as_int(budget.get("target_fps"), 20),
        "checks": checks,
    }


def estimate_candidate(metrics: dict, budget: dict,
                       *, source: str = "estimated") -> dict:
    value = estimate(metrics, source=source)
    value["budget"] = budget_compliance(value, budget, metrics)
    return value


def calibrate(sample: dict) -> dict:
    """Return constant overrides that fit one hardware sample.

    The returned mapping is deliberately explicit: callers write it next to the
    report and must re-validate; the model never self-edits.
    """
    measured = dict(DEFAULT_CONSTANTS)
    m = _measured_input(sample)
    measured_frame = as_float(sample.get("measured_frame_ms"))
    measured_gpu = as_float(sample.get("measured_gpu_ms"))
    gpu = estimate(m, source="hardware-offline")
    out = {}
    if measured_gpu > 0 and gpu["gpu_ms"] > 0:
        gpu_scale = measured_gpu / gpu["gpu_ms"]
        out["triangle_us"] = rounded(measured["triangle_us"] * gpu_scale, 6)
        out["draw_call_us"] = rounded(measured["draw_call_us"] * gpu_scale, 6)
        out["state_change_us"] = rounded(
            measured["state_change_us"] * gpu_scale, 6)
        out["alpha_surface_us"] = rounded(
            measured["alpha_surface_us"] * gpu_scale, 6)
        out["gpu_fixed_us"] = rounded(measured["gpu_fixed_us"] * gpu_scale, 6)
    if measured_frame > 0:
        predicted = estimate(m, constants_override=out,
                             source="hardware-offline")["estimated_frame_ms"]
        out["frame_overhead_ms"] = rounded(
            measured["frame_overhead_ms"] + (measured_frame - predicted), 3)
    return {
        "cost_model_version": COST_MODEL_VERSION,
        "source": "hardware-offline",
        "sample_sha256": __import__("hashlib").sha256(
            str(sorted(sample.items())).encode("utf-8")).hexdigest(),
        "overrides": out,
        "measured_frame_ms": measured_frame,
        "predicted_frame_ms": estimate(
            m, constants_override=out, source="hardware-offline")[
                "estimated_frame_ms"],
    }
