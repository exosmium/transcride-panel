"""Typed application errors.

A small, closed error hierarchy keeps exception handling predictable at the
HTTP boundary: each subclass maps to a specific HTTP status, and handlers only
need to catch the top-level ``AppError`` to decide which status to emit.
"""
from __future__ import annotations


class AppError(Exception):
    """Base class for all expected, user-facing application errors."""

    status: int = 500
    message: str = "internal error"

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.message)
        self.message = message or self.message


class NotFoundError(AppError):
    status = 404
    message = "not found"


class ValidationError(AppError):
    status = 400
    message = "invalid request"


class ConfigError(AppError):
    """Raised when the application or model configuration is unusable."""

    status = 500
    message = "configuration error"


class UploadError(AppError):
    status = 400
    message = "invalid upload"


class TranscriptionError(AppError):
    """Raised by engine backends when a transcription job fails."""

    status = 502
    message = "transcription failed"


class CancelledError(TranscriptionError):
    """Raised when the caller cancels an in-flight transcription job."""

    status = 409
    message = "cancelled"
