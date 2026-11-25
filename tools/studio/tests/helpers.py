"""Shared fixtures for studio tests (synthetic NIFs, no game data)."""

from __future__ import annotations

import os
import sys

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
_NIFLOD_TESTS = os.path.join(_TOOLS, "niflod", "tests")

import importlib.util  # noqa: E402

_NIF_HELPERS = os.path.join(_NIFLOD_TESTS, "helpers.py")
_spec = importlib.util.spec_from_file_location("niflod_test_helpers",
                                               _NIF_HELPERS)
nif_helpers = importlib.util.module_from_spec(_spec)
assert _spec.loader is not None
_spec.loader.exec_module(nif_helpers)

from studio.services.projects import ProjectService  # noqa: E402
from studio.services.secrets import SecretStore  # noqa: E402


def make_nif(directory: str, name: str = "grid.nif", **kwargs) -> str:
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(directory, name)
    nif_helpers.write_nif(path, **kwargs)
    return path


def make_project(temp: str, *, inline: bool = True, policy=None,
                 workers: int = 1) -> ProjectService:
    source = make_nif(os.path.join(temp, "source"))
    return ProjectService.create(
        os.path.join(temp, "project"), name="Test",
        source_path=source, profile="static_prop",
        policy=policy or {"name": "safe"}, workers=workers,
        inline_workers=inline, secrets=SecretStore(
            os.path.join(temp, "secrets")))


def wait(project: ProjectService, timeout: float = 120.0) -> bool:
    return project.scheduler.wait_idle(timeout)


def run_once(project: ProjectService, ratio: float = 0.5, size: int = 96):
    run = project.runs.create(ratios=[ratio], weight_scales=[1.0], size=size)
    assert wait(project), "run did not finish"
    return project.runs.detail(run["id"])
