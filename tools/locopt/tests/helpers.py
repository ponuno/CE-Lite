"""Shared test helpers for the locopt suite."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
_LOCAL = os.path.dirname(_HERE)
_TOOLS = os.path.dirname(_LOCAL)
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from locopt import candidates as candidates_mod  # noqa: E402
from locopt import cost as cost_mod  # noqa: E402
from locopt import fixture as fixture_mod  # noqa: E402
from locopt import metrics as metrics_mod  # noqa: E402
from locopt import profile as profile_mod  # noqa: E402
from locopt import validate as validate_mod  # noqa: E402


def temp_dir(prefix: str = "locopt-test-") -> str:
    return tempfile.mkdtemp(prefix=prefix)


def remove_dir(path: str) -> None:
    shutil.rmtree(path, ignore_errors=True)


def fixture_graph():
    return fixture_mod.fixture_graph()


def fixture_budget() -> dict:
    report = profile_mod.profile_graph(
        fixture_graph(), target_fps=20,
        budget_override={"lights": 2, "actors": 20})
    return report["budget"]


def selected_candidate(graph=None, budget=None) -> dict:
    graph = graph or fixture_graph()
    budget = budget or fixture_budget()
    spec = next(item for item in fixture_mod.fixture_grid()
                if item["id"] == fixture_mod.FIXTURE_CANDIDATE)
    return candidates_mod.apply_plan(graph, spec, budget=budget)


def fixture_report(graph=None) -> dict:
    graph = graph or fixture_graph()
    report = profile_mod.profile_graph(
        graph, target_fps=20,
        budget_override={"lights": 2, "actors": 20})
    report["estimated"] = cost_mod.estimate_report(report, source="fixture")
    return report


def fixture_summary(graph=None, candidate=None, report=None) -> dict:
    graph = graph or fixture_graph()
    candidate = candidate or selected_candidate(graph)
    report = report or fixture_report(graph)
    return metrics_mod.build_simplification_summary(
        graph=graph, candidate=candidate, report=report)


def fixture_validation(graph=None, candidate=None, report=None,
                       summary=None, recipe=None) -> dict:
    graph = graph or fixture_graph()
    candidate = candidate or selected_candidate(graph)
    report = report or fixture_report(graph)
    summary = summary or fixture_summary(graph, candidate, report)
    return validate_mod.validate_candidate(
        graph, report, candidate, recipe=recipe, summary=summary)


def write_json(path: str, value) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(value, handle, indent=1, sort_keys=True)
    return path
