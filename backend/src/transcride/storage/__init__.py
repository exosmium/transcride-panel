"""Infrastructure layer — storage adapters.

The application layer depends on the :class:`JobRepository` abstraction, never
on MongoDB or the filesystem. The single concrete adapter is:

* :class:`MongoJobRepository` — a MongoDB collection. Results (jobs + rendered
  transcripts) are the only thing the panel persists; uploads are held in
  memory by the application layer, so no on-disk data directory is needed.

``MongoJobRepository`` is re-exported lazily so importing this package never
forces a ``pymongo`` import.
"""
from __future__ import annotations

from .repository import JobRepository, _inflight_to_error

__all__ = ["JobRepository", "MongoJobRepository"]


def __getattr__(name):
    """Lazily expose :class:`MongoJobRepository` so importing this package does
    not require ``pymongo`` to be installed."""
    if name == "MongoJobRepository":
        from .mongo_repository import MongoJobRepository

        return MongoJobRepository
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
