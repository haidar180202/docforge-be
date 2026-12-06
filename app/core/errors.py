"""Typed application errors mapped to the uniform error envelope."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """Base class for all handled application errors."""

    code: str = "internal_error"
    status_code: int = 500
    message: str = "Internal server error"

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        details: Any | None = None,
    ) -> None:
        self.message = message or self.message
        self.code = code or self.code
        self.details = details
        super().__init__(self.message)


class UnauthenticatedError(AppError):
    code = "unauthenticated"
    status_code = 401
    message = "Authentication required"


class ForbiddenError(AppError):
    code = "forbidden"
    status_code = 403
    message = "You do not have access to this resource"


class NotFoundError(AppError):
    code = "not_found"
    status_code = 404
    message = "Resource not found"


class ConflictError(AppError):
    code = "conflict"
    status_code = 409
    message = "Resource is in a conflicting state"


class DuplicateResourceError(ConflictError):
    code = "conflict"
    message = "Resource already exists"


class ValidationAppError(AppError):
    code = "validation_error"
    status_code = 422
    message = "Request validation failed"


class PayloadTooLargeError(AppError):
    code = "payload_too_large"
    status_code = 413
    message = "Uploaded payload exceeds the size limit"


class UnsupportedMediaTypeError(AppError):
    code = "unsupported_media_type"
    status_code = 415
    message = "Unsupported file type"


class AiUnavailableError(AppError):
    code = "ai_unavailable"
    status_code = 502
    message = "AI gateway is unavailable"


class AiInvalidOutputError(AppError):
    code = "ai_invalid_output"
    status_code = 502
    message = "AI gateway returned output that could not be validated"


class RenderFailedError(AppError):
    code = "render_failed"
    status_code = 500
    message = "Document rendering failed"


class StorageError(AppError):
    code = "storage_error"
    status_code = 500
    message = "Storage operation failed"
