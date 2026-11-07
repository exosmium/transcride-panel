"""Application layer — use-case services.

These classes orchestrate the domain and infrastructure. They depend on
*abstractions* (``BaseBackend``, ``JobRepository``, ``UploadStore``) injected
through the constructor — never on concrete classes — which is what makes them
unit-testable with fakes.
"""
from __future__ import annotations

from .job_service import JobService
from .upload_service import UploadService

__all__ = ["JobService", "UploadService"]
