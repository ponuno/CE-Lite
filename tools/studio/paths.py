"""Host-local application paths for the desktop shell.

Read-only application resources live next to the executable (or in the source
tree).  Writable application state, logs and the suggested project directory
live under ``%LOCALAPPDATA%\\CELiteStudio``.  User projects are never created
inside the bundle, the extraction directory or the process working directory
unless the user explicitly chooses such a path.
"""

from __future__ import annotations

import os

from .util import read_json, write_json_atomic

APP_DIR_NAME = "CELiteStudio"


def local_app_data() -> str:
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        base = os.environ.get("APPDATA")
    if not base:
        base = os.path.join(os.path.expanduser("~"), "AppData", "Local")
    return os.path.abspath(base)


def app_data_dir() -> str:
    return os.path.join(local_app_data(), APP_DIR_NAME)


def logs_dir() -> str:
    return os.path.join(app_data_dir(), "logs")


def log_path() -> str:
    return os.path.join(logs_dir(), "studio.log")


def stdio_log_path() -> str:
    return os.path.join(logs_dir(), "studio-stdio.log")


def settings_path() -> str:
    return os.path.join(app_data_dir(), "settings.json")


def default_projects_dir() -> str:
    return os.path.join(app_data_dir(), "projects")


def default_project_root(name: str = "project") -> str:
    """A fresh, empty project directory suggestion.

    The caller must still let the user confirm or change it.  Nothing is
    created here.
    """
    root = os.path.join(default_projects_dir(), name)
    candidate = root
    index = 2
    while os.path.exists(candidate):
        candidate = f"{root}-{index}"
        index += 1
    return candidate


def load_settings() -> dict:
    value = read_json(settings_path(), {})
    return value if isinstance(value, dict) else {}


def save_settings(value: dict) -> str:
    return write_json_atomic(settings_path(), value)


def remember_project(root: str) -> None:
    absolute = os.path.abspath(root)
    settings = load_settings()
    recent = [item for item in settings.get("recent_projects") or []
              if isinstance(item, str)]
    key = os.path.normcase(os.path.realpath(absolute))
    recent = [item for item in recent
              if os.path.normcase(os.path.realpath(item)) != key]
    recent.insert(0, absolute)
    settings["recent_projects"] = recent[:12]
    try:
        save_settings(settings)
    except OSError:
        # Losing the recent-projects list must not stop the application.
        pass


def recent_projects(existing_only: bool = True) -> list[str]:
    value = []
    for item in load_settings().get("recent_projects") or []:
        if not isinstance(item, str) or not os.path.isabs(item):
            continue
        if existing_only and not os.path.isfile(
                os.path.join(item, "project.json")):
            continue
        value.append(item)
    return value
