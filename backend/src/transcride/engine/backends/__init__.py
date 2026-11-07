"""Concrete transcription backends, one module per engine family.

Each class is a thin adapter over an MLX library. They deliberately do *not*
know about the catalog, the job service or MongoDB — they take a model dir +
params and return a :class:`~transcride.engine.base.TranscribeResult`.
"""
from __future__ import annotations

from .whisper import WhisperBackend
from .parakeet import ParakeetBackend
from .mock import MockBackend

__all__ = ["WhisperBackend", "ParakeetBackend", "MockBackend"]
