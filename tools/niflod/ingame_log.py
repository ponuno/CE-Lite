"""Parse in-game LOD/profiling logs and produce A/B reports.

The runtime writes either CSV or JSON-lines with one row per frame. Recognised
columns (aliases in parentheses)::

    frame, time_ms (time, time_s), fps, frame_ms (frame_time_ms),
    draw_calls, cpu_ms, gpu_ms, vram_mb (vram), stream_stalls (stalls), lod

Unknown columns are ignored. ``summarize_log`` computes FPS/frame-time
statistics, draw calls, VRAM, streaming stalls and LOD transition/oscillation
counts. ``compare_logs`` compares two runs for an A/B report.
"""

from __future__ import annotations

import csv
import json
import os


class LogError(Exception):
    pass


ALIASES = {
    "frame": ("frame", "frame_index", "index"),
    "time_ms": ("time_ms", "time", "timestamp"),
    "fps": ("fps", "framerate"),
    "frame_ms": ("frame_ms", "frame_time_ms", "frametime_ms", "dt_ms"),
    "draw_calls": ("draw_calls", "drawcalls", "calls"),
    "cpu_ms": ("cpu_ms", "cpu"),
    "gpu_ms": ("gpu_ms", "gpu"),
    "vram_mb": ("vram_mb", "vram", "vram_mib"),
    "stream_stalls": ("stream_stalls", "stalls", "streaming_stalls"),
    "lod": ("lod", "lod_name", "lod_level"),
}


def _pick(row: dict, key: str):
    for alias in ALIASES[key]:
        if alias in row and row[alias] not in ("", None):
            return row[alias]
    return None


def _float(value):
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_log(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        text = f.read()
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise LogError(f"{path}: empty log")
    rows = []
    if lines[0].lstrip().startswith("{"):
        for line in lines:
            try:
                raw = json.loads(line)
            except ValueError as exc:
                raise LogError(f"{path}: invalid JSON line: {exc}") from exc
            rows.append(raw)
    else:
        reader = csv.DictReader(lines)
        if not reader.fieldnames:
            raise LogError(f"{path}: no CSV header")
        rows = list(reader)
    frames = []
    prev_time_ms = None
    for index, raw in enumerate(rows):
        row = {"index": index}
        frame = _float(_pick(raw, "frame"))
        row["frame"] = int(frame) if frame is not None else index
        time_ms = _float(_pick(raw, "time_ms"))
        if time_ms is None and raw.get("time_s") not in (None, ""):
            seconds = _float(raw.get("time_s"))
            time_ms = None if seconds is None else seconds * 1000.0
        row["time_ms"] = time_ms
        if row["time_ms"] is None and prev_time_ms is not None:
            frame_ms = _float(_pick(raw, "frame_ms"))
            row["time_ms"] = prev_time_ms + (frame_ms or 0.0)
        if row["time_ms"] is not None:
            prev_time_ms = row["time_ms"]
        for key in ("fps", "frame_ms", "draw_calls", "cpu_ms", "gpu_ms",
                    "vram_mb", "stream_stalls"):
            row[key] = _float(_pick(raw, key))
        if row["frame_ms"] is None and row["fps"]:
            row["frame_ms"] = 1000.0 / row["fps"]
        if row["fps"] is None and row["frame_ms"]:
            row["fps"] = 1000.0 / row["frame_ms"]
        lod = _pick(raw, "lod")
        row["lod"] = None if lod is None else str(lod).strip()
        frames.append(row)
    frames.sort(key=lambda item: (item["frame"], item["index"]))
    return frames


def _percentile(values, percent: float):
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = (len(ordered) - 1) * (percent / 100.0)
    low = int(pos)
    high = min(low + 1, len(ordered) - 1)
    frac = pos - low
    return ordered[low] * (1.0 - frac) + ordered[high] * frac


def _lod_stats(frames: list[dict]) -> dict:
    sequence = [row["lod"] for row in frames if row["lod"] is not None]
    counts = {}
    for value in sequence:
        counts[value] = counts.get(value, 0) + 1
    transitions = 0
    enters = {}
    exits = {}
    for a, b in zip(sequence, sequence[1:]):
        if a == b:
            continue
        transitions += 1
        enters[b] = enters.get(b, 0) + 1
        exits[a] = exits.get(a, 0) + 1
    oscillations = 0
    for i in range(len(sequence) - 2):
        if (sequence[i] == sequence[i + 2]
                and sequence[i] != sequence[i + 1]):
            oscillations += 1
    return {
        "levels": counts,
        "transitions": transitions,
        "oscillations": oscillations,
        "enters": enters,
        "exits": exits,
        "sequence_length": len(sequence),
    }


def summarize_log(path: str) -> dict:
    frames = parse_log(path)
    fps = [r["fps"] for r in frames if r["fps"] is not None]
    frame_ms = [r["frame_ms"] for r in frames if r["frame_ms"] is not None]
    draw_calls = [r["draw_calls"] for r in frames
                  if r["draw_calls"] is not None]
    cpu = [r["cpu_ms"] for r in frames if r["cpu_ms"] is not None]
    gpu = [r["gpu_ms"] for r in frames if r["gpu_ms"] is not None]
    vram = [r["vram_mb"] for r in frames if r["vram_mb"] is not None]
    stalls = [r["stream_stalls"] for r in frames
              if r["stream_stalls"] is not None]
    times = [r["time_ms"] for r in frames if r["time_ms"] is not None]
    duration_s = ((times[-1] - times[0]) / 1000.0
                  if len(times) >= 2 else None)
    summary = {
        "path": os.path.abspath(path),
        "frames": len(frames),
        "duration_s": duration_s,
        "fps": {
            "avg": sum(fps) / len(fps) if fps else None,
            "min": min(fps) if fps else None,
            "max": max(fps) if fps else None,
            "p1": _percentile(fps, 1.0),
        },
        "frame_ms": {
            "avg": sum(frame_ms) / len(frame_ms) if frame_ms else None,
            "p95": _percentile(frame_ms, 95.0),
            "max": max(frame_ms) if frame_ms else None,
        },
        "draw_calls": {
            "avg": sum(draw_calls) / len(draw_calls) if draw_calls else None,
            "max": max(draw_calls) if draw_calls else None,
        },
        "cpu_ms_avg": sum(cpu) / len(cpu) if cpu else None,
        "gpu_ms_avg": sum(gpu) / len(gpu) if gpu else None,
        "vram_mb_avg": sum(vram) / len(vram) if vram else None,
        "vram_mb_max": max(vram) if vram else None,
        "stream_stalls": sum(stalls) if stalls else 0,
        "stream_stalls_per_frame": (sum(stalls) / len(frames)
                                    if stalls else 0.0),
        "lod": _lod_stats(frames),
    }
    return summary


def _delta(a, b):
    if a is None or b is None:
        return None
    return b - a


def compare_logs(report_a: dict, report_b: dict,
                 label_a: str = "baseline", label_b: str = "candidate") -> dict:
    fps_a = report_a["fps"]["avg"]
    fps_b = report_b["fps"]["avg"]
    p95_a = report_a["frame_ms"]["p95"]
    p95_b = report_b["frame_ms"]["p95"]
    improved = None
    if fps_a is not None and fps_b is not None:
        improved = fps_b > fps_a and (p95_b or 0) <= (p95_a or 0) * 1.02
    report = {
        "a": {"label": label_a, **report_a},
        "b": {"label": label_b, **report_b},
        "delta": {
            "fps_avg": _delta(fps_a, fps_b),
            "frame_ms_p95": _delta(p95_a, p95_b),
            "draw_calls_avg": _delta(report_a["draw_calls"]["avg"],
                                     report_b["draw_calls"]["avg"]),
            "vram_mb_avg": _delta(report_a["vram_mb_avg"],
                                  report_b["vram_mb_avg"]),
            "stream_stalls": _delta(report_a["stream_stalls"],
                                    report_b["stream_stalls"]),
            "lod_transitions": _delta(report_a["lod"]["transitions"],
                                      report_b["lod"]["transitions"]),
            "lod_oscillations": _delta(report_a["lod"]["oscillations"],
                                       report_b["lod"]["oscillations"]),
        },
        "verdict": ("improved" if improved else
                    "neutral_or_worse" if improved is not None else "unknown"),
    }
    return report


def write_ingame_report(log_paths, out_path: str,
                        compare: tuple[str, str] | None = None) -> dict:
    reports = [summarize_log(path) for path in log_paths]
    payload = {"runs": reports}
    if compare:
        labels = list(compare)
        by_path = {report["path"]: report for report in reports}
        missing = [label for label in labels
                   if os.path.abspath(label) not in by_path]
        if missing:
            raise LogError("comparison log was not included: "
                           + ", ".join(missing))
        payload["comparison"] = compare_logs(
            by_path[os.path.abspath(labels[0])],
            by_path[os.path.abspath(labels[1])],
            label_a=labels[0], label_b=labels[1])
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".",
                exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    return payload
