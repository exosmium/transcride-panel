"""Domain model layer.

Pure, framework-agnostic data types: a transcription job and its transcript.
These types are shared by the engine layer (which produces them), the
repository layer (which persists them) and the HTTP layer (which exposes
them). They depend on nothing outside the standard library, so the rest of the
application is built *around* them — the core of the architecture.
"""
from __future__ import annotations

from .jobs import Job, JobStatus, Segment
from .models import ModelCatalog, ModelInfo

__all__ = [
    "Job",
    "JobStatus",
    "Segment",
    "ModelCatalog",
    "ModelInfo",
]
