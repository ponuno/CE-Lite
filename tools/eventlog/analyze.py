#!/usr/bin/env python3
"""Summarise an fnvload events.log run.

Usage:
    python tools/eventlog/analyze.py sdmc/3ds/fnv/events.log
    python tools/eventlog/analyze.py events.log --json report.json
    python tools/eventlog/analyze.py events.log --tail 40

The event log is written by platform/fnvload/event_log.c.  This script is
deliberately dependency-free so it can be copied next to the log on the PC
that analyses a hardware run.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

LINE_RE = re.compile(r"^t=(\d+)\s+f=(\d+)\s+cat=(\w+)\s+(.*)$")
KV_RE = re.compile(r"([A-Za-z0-9_]+)=([^\s]+)")


@dataclass
class Event:
    t: int
    f: int
    cat: str
    message: str
    values: dict[str, str]


@dataclass
class Report:
    lines: int = 0
    bad_lines: int = 0
    first_t: int | None = None
    last_t: int | None = None
    last_frame: int = 0
    categories: Counter = field(default_factory=Counter)
    events: Counter = field(default_factory=Counter)
    errors: list[Event] = field(default_factory=list)
    memory_samples: list[Event] = field(default_factory=list)
    perf_samples: list[Event] = field(default_factory=list)
    cell_loads: list[dict] = field(default_factory=list)
    texture_imports: list[dict] = field(default_factory=list)
    last_events: list[Event] = field(default_factory=list)


def parse(path: Path) -> tuple[Report, list[Event]]:
    report = Report()
    events: list[Event] = []
    with path.open("r", encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            raw = raw.rstrip("\n")
            m = LINE_RE.match(raw)
            if not m:
                if raw:
                    report.bad_lines += 1
                continue
            t, f, cat, message = int(m.group(1)), int(m.group(2)), m.group(3), m.group(4)
            values = {k: v for k, v in KV_RE.findall(message)}
            ev = Event(t, f, cat, message, values)
            events.append(ev)
            report.lines += 1
            if report.first_t is None:
                report.first_t = t
            report.last_t = t
            report.last_frame = max(report.last_frame, f)
            report.categories[cat] += 1
            report.events[values.get("event", "?")] += 1
            if cat == "ERROR" or "failed" in values.get("event", ""):
                report.errors.append(ev)
            if cat == "MEM":
                report.memory_samples.append(ev)
            if cat == "PERF":
                report.perf_samples.append(ev)
            if values.get("event") == "cell_loaded":
                report.cell_loads.append({"t": t, "f": f, **values})
            if values.get("event") == "texture_import":
                report.texture_imports.append({"t": t, "f": f, **values})
    report.last_events = events[-40:]
    return report, events


def as_int(values: dict[str, str], key: str, default: int = 0) -> int:
    try:
        return int(values.get(key, default))
    except (TypeError, ValueError):
        return default


def as_float(values: dict[str, str], key: str, default: float = 0.0) -> float:
    try:
        return float(values.get(key, default))
    except (TypeError, ValueError):
        return default


def fmt_bytes(n: int | float) -> str:
    n = float(n)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if abs(n) < 1024.0 or unit == "GiB":
            return f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} GiB"


def _cell_label(values: dict[str, str]) -> str:
    path = values.get("path", "")
    if path:
        name = path.rsplit("/", 1)[-1]
        if name.endswith(".f3m"):
            name = name[:-4]
        if name:
            return name
    gx = values.get("gx")
    gy = values.get("gy")
    if gx is not None and gy is not None:
        return f"{gx},{gy}"
    return values.get("name", "?")


def summarise(report: Report, events: list[Event], tail: int = 20) -> dict:
    mem = report.memory_samples
    perf = report.perf_samples
    summary: dict = {
        "lines": report.lines,
        "bad_lines": report.bad_lines,
        "duration_ms": (report.last_t or 0) - (report.first_t or 0),
        "last_frame": report.last_frame,
        "categories": dict(report.categories),
        "events": dict(report.events.most_common()),
        "errors": [
            {"t": e.t, "f": e.f, "message": e.message} for e in report.errors
        ],
    }

    mem_like = [e for e in events if "linear_free" in e.values]
    if mem_like:
        linear_samples = [as_int(e.values, "linear_free") for e in mem_like]
        vram_samples = [as_int(e.values, "vram_free") for e in mem_like if "vram_free" in e.values]
        heap_used = [as_int(e.values, "heap_used") for e in mem_like if "heap_used" in e.values]
        heap_free = [as_int(e.values, "heap_free") for e in mem_like if "heap_free" in e.values]
        summary["memory"] = {
            "linear_free_min": min(linear_samples) if linear_samples else 0,
            "vram_free_min": min(vram_samples) if vram_samples else 0,
            "heap_used_max": max(heap_used) if heap_used else 0,
            "heap_free_min": min(heap_free) if heap_free else 0,
            "samples": len(mem_like),
        }
    if perf:
        fps = [as_float(e.values, "fps") for e in perf if as_float(e.values, "fps") > 0.0]
        upd = [as_float(e.values, "update_ms") for e in perf]
        draw = [as_float(e.values, "draw_ms") for e in perf]
        summary["perf"] = {
            "samples": len(perf),
            "fps_avg": sum(fps) / len(fps) if fps else 0.0,
            "fps_min": min(fps) if fps else 0.0,
            "update_ms_max": max(upd),
            "draw_ms_max": max(draw),
            "cells_max": max(as_int(e.values, "cells") for e in perf),
            "lod_max": max(as_int(e.values, "lod") for e in perf),
            "textures_max": max(as_int(e.values, "textures") for e in perf),
            "bodies_max": max(as_int(e.values, "bodies") for e in perf),
        }

    loads = report.cell_loads
    if loads:
        slow = sorted(loads, key=lambda x: as_float(x, "ms"), reverse=True)[:10]
        summary["cells"] = {
            "loaded": len(loads),
            "gpu_bytes_max": max(as_int(x, "gpu_bytes") for x in loads),
            "gpu_bytes_total": sum(as_int(x, "gpu_bytes") for x in loads),
            "slowest": [
                {
                    "name": _cell_label(x),
                    "ms": as_float(x, "ms"),
                    "gpu_bytes": as_int(x, "gpu_bytes"),
                    "f": x["f"],
                }
                for x in slow
            ],
        }

    tex = report.texture_imports
    if tex:
        vram = sum(as_int(x, "bytes") for x in tex if x.get("where") == "vram")
        linear = sum(as_int(x, "bytes") for x in tex if x.get("where") == "linear")
        vram_free = [
            as_int(x, "vram_free") for x in tex if "vram_free" in x
        ]
        summary["textures"] = {
            "imports": len(tex),
            "vram_bytes": vram,
            "linear_bytes": linear,
            "vram_free_min": min(vram_free) if vram_free else 0,
            "linear_free_min": min(as_int(x, "linear_free") for x in tex),
            "fallbacks": sum(1 for x in tex if x.get("where") == "linear"),
        }

    summary["tail"] = [
        {"t": e.t, "f": e.f, "cat": e.cat, "message": e.message}
        for e in events[-tail:]
    ]
    return summary


def print_report(summary: dict) -> None:
    print(f"lines: {summary['lines']} (bad {summary['bad_lines']})")
    print(f"duration: {summary['duration_ms'] / 1000.0:.1f} s, last frame {summary['last_frame']}")
    print("categories:", ", ".join(f"{k}={v}" for k, v in sorted(summary["categories"].items())))
    if summary.get("memory"):
        m = summary["memory"]
        print(
            "memory: linear_free_min={} vram_free_min={} heap_used_max={} heap_free_min={} samples={}".format(
                fmt_bytes(m["linear_free_min"]),
                fmt_bytes(m["vram_free_min"]),
                fmt_bytes(m["heap_used_max"]),
                fmt_bytes(m["heap_free_min"]),
                m["samples"],
            )
        )
    if summary.get("perf"):
        p = summary["perf"]
        print(
            "perf: fps avg={:.1f} min={:.1f}; update_max={:.1f} ms draw_max={:.1f} ms; "
            "cells_max={} lod_max={} textures_max={} bodies_max={}".format(
                p["fps_avg"],
                p["fps_min"],
                p["update_ms_max"],
                p["draw_ms_max"],
                p["cells_max"],
                p["lod_max"],
                p["textures_max"],
                p["bodies_max"],
            )
        )
    if summary.get("cells"):
        c = summary["cells"]
        print(
            "cells: loaded={} gpu_total={} gpu_max={} slowest={}".format(
                c["loaded"],
                fmt_bytes(c["gpu_bytes_total"]),
                fmt_bytes(c["gpu_bytes_max"]),
                ", ".join(f"{x['name']}@{x['ms']:.0f}ms" for x in c["slowest"][:5]),
            )
        )
    if summary.get("textures"):
        t = summary["textures"]
        print(
            "textures: imports={} vram={} linear={} fallbacks={} vram_free_min={}".format(
                t["imports"],
                fmt_bytes(t["vram_bytes"]),
                fmt_bytes(t["linear_bytes"]),
                t["fallbacks"],
                fmt_bytes(t["vram_free_min"]),
            )
        )
    if summary["errors"]:
        print(f"errors: {len(summary['errors'])}")
        for e in summary["errors"][:10]:
            print(f"  t={e['t']} f={e['f']} {e['message']}")
    print("tail:")
    for e in summary["tail"]:
        print(f"  t={e['t']:>7} f={e['f']:>5} {e['cat']:<7} {e['message']}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("log", type=Path)
    ap.add_argument("--json", type=Path, help="write the summary as JSON")
    ap.add_argument("--tail", type=int, default=20)
    args = ap.parse_args()
    report, events = parse(args.log)
    summary = summarise(report, events, args.tail)
    print_report(summary)
    if args.json:
        args.json.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(f"wrote {args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
