"""Error types shared by the studio services, API and CLI."""

from __future__ import annotations


class StudioError(RuntimeError):
    """Base class for expected, user-facing failures."""

    status_code = 400

    def __init__(self, message: str, *, detail: dict | None = None):
        super().__init__(message)
        self.detail = detail or {}


class NotFound(StudioError):
    status_code = 404


class Conflict(StudioError):
    status_code = 409


class ProjectInUse(Conflict):
    status_code = 423


class Unsupported(StudioError):
    status_code = 422


class ValidationError(StudioError):
    status_code = 422


class Forbidden(StudioError):
    status_code = 403


class PayloadTooLarge(StudioError):
    status_code = 413


class Interrupted(StudioError):
    """Raised by a worker when a cooperative cancel was observed."""

    status_code = 499
