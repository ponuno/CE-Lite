"""Filesystem lock plus project JSON layout.

One process owns a project for mutation.  Other copies get a clear
``ProjectInUse`` error instead of two writers racing SQLite and the artifact
store.
"""

from __future__ import annotations

import os
import threading

from ..errors import ProjectInUse
from ..util import read_json

_LOCAL_REGISTRY: dict[str, str] = {}
_REGISTRY_LOCK = threading.Lock()


class ProjectLock:
    def __init__(self, root: str):
        self.root = os.path.abspath(root)
        self.path = os.path.join(self.root, ".studio.lock")
        self._handle = None
        self._key = os.path.normcase(os.path.realpath(self.root))

    def acquire(self) -> None:
        with _REGISTRY_LOCK:
            owner = _LOCAL_REGISTRY.get(self._key)
            if owner is not None:
                raise ProjectInUse(
                    "the project is already open in another studio instance "
                    f"(pid {owner})")
            os.makedirs(self.root, exist_ok=True)
            handle = open(self.path, "a+b")
            try:
                _lock_handle(handle)
            except OSError as exc:
                handle.close()
                raise ProjectInUse(
                    "the project is already used by another process") from exc
            _LOCAL_REGISTRY[self._key] = str(os.getpid())
            self._handle = handle
            handle.seek(0)
            handle.truncate()
            handle.write(str(os.getpid()).encode("ascii"))
            handle.flush()

    def release(self) -> None:
        with _REGISTRY_LOCK:
            if self._handle is not None:
                try:
                    _unlock_handle(self._handle)
                finally:
                    self._handle.close()
                    self._handle = None
            _LOCAL_REGISTRY.pop(self._key, None)

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.release()
        return False


def _lock_handle(handle) -> None:
    if os.name == "nt":
        import msvcrt
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock_handle(handle) -> None:
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


def project_json(root: str) -> str:
    return os.path.join(os.path.abspath(root), "project.json")


def project_local_json(root: str) -> str:
    return os.path.join(os.path.abspath(root), "project.local.json")


def database_path(root: str) -> str:
    return os.path.join(os.path.abspath(root), "studio.sqlite")


def load_settings(root: str) -> dict:
    return read_json(project_json(root)) or {}


def load_local(root: str) -> dict:
    return read_json(project_local_json(root)) or {}
