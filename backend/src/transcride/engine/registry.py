"""Engine registry — maps a configured ``backend`` name to a factory.

This is the *Open/Closed* seam for new engines. To add a new engine family:

1. Add a class under ``backends/`` that subclasses :class:`BaseBackend`.
2. Add one line to :data:`_FAMILIES`.

Everything else (catalog loading, the job service, the web layer) is
unaffected. The registry hands out *factories* (callables returning a fresh
backend instance) rather than singletons, because a backend instance is
stateful (it loads its own model weights) and different catalog entries of the
same family must be independent.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from ..errors import ConfigError
from .backends import MockBackend, ParakeetBackend, WhisperBackend
from .base import BaseBackend

BackendFactory = Callable[[str, Path, dict[str, Any]], BaseBackend]


class EngineRegistry:
    """Holds the ``name -> factory`` mapping and constructs backends."""

    def __init__(self, families: dict[str, BackendFactory] | None = None) -> None:
        self._families = families if families is not None else _default_families()

    def get(self, name: str) -> BackendFactory:
        try:
            return self._families[name]
        except KeyError:
            known = ", ".join(sorted(self._families))
            raise ConfigError(f"unknown backend `{name}` (known: {known})") from None

    def names(self) -> list[str]:
        return sorted(self._families)

    def create(self, name: str, model_id: str, model_dir: Path, params: dict[str, Any]) -> BaseBackend:
        return self.get(name)(model_id, model_dir, params)


def _default_families() -> dict[str, BackendFactory]:
    return {
        "whisper": WhisperBackend,
        "parakeet": ParakeetBackend,
        "mock": MockBackend,
    }


def default_registry() -> EngineRegistry:
    return EngineRegistry()
