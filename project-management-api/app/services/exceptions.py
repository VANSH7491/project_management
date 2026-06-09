from __future__ import annotations


class ServiceError(Exception):
    """Base class for domain errors, mapped to HTTP responses in routes."""

    status_code = 400

    def __init__(self, message: str, detail: dict | None = None):
        super().__init__(message)
        self.message = message
        self.detail = detail or {}


class NotFoundError(ServiceError):
    status_code = 404


class ConflictError(ServiceError):
    """Optimistic-locking / state conflicts -> HTTP 409."""

    status_code = 409


class WorkflowViolationError(ServiceError):
    """Disallowed transition or unmet validation hook -> HTTP 422."""

    status_code = 422


class ValidationError(ServiceError):
    status_code = 422


class PermissionError_(ServiceError):
    status_code = 403
