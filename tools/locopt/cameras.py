"""Deterministic player routes and worst-case camera views.

The camera list is derived from the location graph (cell bounds, door
placements, ref density) and is stable for the same graph.  Visual metrics and
the GUI compare renders from these cameras.
"""

from __future__ import annotations

from typing import Any

from .location_graph import LocationGraph
from .util import as_float, rounded

CAMERA_SCHEMA_VERSION = 1

VIEW_NAMES = ("front", "three_quarter", "gameplay_dense", "gameplay_medium",
              "worst_case")


def _bounds(graph: LocationGraph) -> dict:
    points = []
    for ref in graph.refs:
        position = ref.get("position") or [0, 0, 0]
        if len(position) >= 3:
            points.append((as_float(position[0]), as_float(position[1]),
                           as_float(position[2])))
    if not points:
        return {"min": [-2048.0, -2048.0, -512.0],
                "max": [2048.0, 2048.0, 512.0],
                "center": [0.0, 0.0, 0.0],
                "radius": 2048.0}
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    zs = [point[2] for point in points]
    center = [(min(xs) + max(xs)) / 2.0,
              (min(ys) + max(ys)) / 2.0,
              (min(zs) + max(zs)) / 2.0]
    radius = max(256.0, max(max(xs) - min(xs), max(ys) - min(ys)) / 2.0)
    return {
        "min": [rounded(min(xs)), rounded(min(ys)), rounded(min(zs))],
        "max": [rounded(max(xs)), rounded(max(ys)), rounded(max(zs))],
        "center": [rounded(value) for value in center],
        "radius": rounded(radius),
    }


def _camera(view_id: str, name: str, position: list[float],
            target: list[float], fov: float = 60.0,
            distance: float = 0.0) -> dict:
    return {
        "id": view_id,
        "name": name,
        "position": [rounded(value) for value in position],
        "target": [rounded(value) for value in target],
        "fov": rounded(fov, 1),
        "distance": rounded(distance, 1),
        "space": "world",
    }


def build_cameras(graph: LocationGraph) -> dict:
    bounds = _bounds(graph)
    cx, cy, cz = bounds["center"]
    radius = max(256.0, bounds["radius"])
    views = [
        _camera("front", "front", [cx, cy - radius * 2.0, cz + radius * 0.4],
                [cx, cy, cz], 55.0, radius * 2.0),
        _camera("three_quarter",
                "three_quarter",
                [cx + radius * 1.5, cy - radius * 1.5, cz + radius * 0.7],
                [cx, cy, cz], 60.0, radius * 2.1),
        _camera("gameplay_dense", "gameplay_dense",
                [cx - radius * 0.3, cy - radius * 0.55, cz + 160.0],
                [cx + radius * 0.2, cy + radius * 0.2, cz + 120.0],
                70.0, radius * 0.65),
        _camera("gameplay_medium", "gameplay_medium",
                [cx - radius * 0.8, cy - radius * 1.2, cz + 240.0],
                [cx, cy, cz + 100.0], 65.0, radius * 1.4),
        _camera("worst_case", "worst_case",
                [cx + radius * 0.6, cy - radius * 0.4, cz + radius * 0.9],
                [cx - radius * 0.2, cy + radius * 0.3, cz + 80.0],
                75.0, radius * 0.9),
    ]
    doors = sorted(
        (ref for ref in graph.refs if ref.get("kind") == "door"),
        key=lambda ref: ref["ref"])
    transitions = [{
        "from_cell": ref.get("cell"),
        "ref": ref["ref"],
        "to": (ref.get("teleport") or {}).get("dest"),
        "type": "door",
    } for ref in doors]
    route_points = [[cx, cy - radius, cz + 128.0],
                    [cx - radius * 0.2, cy, cz + 128.0],
                    [cx + radius * 0.3, cy + radius * 0.4, cz + 128.0]]
    routes = [
        {"id": "route-main", "name": "main approach",
         "points": [[rounded(v) for v in point] for point in route_points],
         "views": ["front", "three_quarter", "gameplay_dense"]},
        {"id": "route-transition", "name": "door transition",
         "points": [[rounded(v) for v in point] for point in route_points[:2]],
         "views": ["gameplay_medium", "worst_case"]},
    ]
    return {
        "schema_version": CAMERA_SCHEMA_VERSION,
        "location": graph.location,
        "bounds": bounds,
        "views": views,
        "routes": routes,
        "transitions": transitions,
        "notes": [
            "Worst-case views are sampled from the graph, not from a hardware "
            "capture.",
            "Renders are comparison evidence; they are not an FPS claim.",
        ],
    }


def view_names(cameras: dict) -> list[str]:
    return [view["id"] for view in cameras.get("views") or []]
