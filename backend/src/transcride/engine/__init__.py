"""Transcription engine layer.

This layer is where the *plug-and-play model list* lives. ``discovery.py``
scans the ``models/`` directory and infers each model's backend, availability
and label from disk; ``catalog.py`` turns that into a
:class:`~transcride.model.models.ModelCatalog`. ``registry.py`` maps a backend
name to an engine class. Concrete engines live in ``backends/`` and implement
:class:`BaseBackend`.

Design notes
------------
* Plug-and-play: adding a new speech model means dropping its weights into
  ``models/`` — no configuration. Adding a *new engine family* means adding one
  class under ``backends/`` and registering it in ``registry.py``.
* Dependency Inversion: the job service depends on the :class:`BaseBackend`
  abstraction (via the registry), never on a concrete Whisper/Parakeet class.
* Single Responsibility: each engine does exactly one thing — transcribe audio
  for its family — while shared concerns (audio decode, subtitle writing,
  cancellation) are isolated in their own helpers.
"""
from __future__ import annotations

from .base import BaseBackend, TranscribeResult
from .catalog import build_catalog
from .discovery import ModelSpec, discover_models, infer_family
from .registry import EngineRegistry

__all__ = [
    "BaseBackend",
    "TranscribeResult",
    "build_catalog",
    "discover_models",
    "infer_family",
    "ModelSpec",
    "EngineRegistry",
]
