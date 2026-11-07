"""Build the model catalog by scanning the ``models/`` directory.

The model list is *plug-and-play*: every subfolder of ``models/`` that contains
supported weights becomes a catalog entry. The backend family (Whisper /
Parakeet), the availability flag and a display label are all inferred from disk
(see :mod:`transcride.engine.discovery`). There is no configuration file — drop
weights in and they appear; delete a folder and it disappears.
"""
from __future__ import annotations

from pathlib import Path

from ..errors import ConfigError
from ..model import ModelCatalog, ModelInfo
from .discovery import discover_models
from .registry import EngineRegistry


def build_catalog(
    registry: EngineRegistry,
    models_root: Path,
    default_override: str | None = None,
) -> ModelCatalog:
    """Build the catalog from the models in ``models_root``.

    ``default_override`` (e.g. from ``TRANSCRIDE_MODEL``) wins over the first
    *available* discovered model.
    """
    specs = discover_models(models_root, registry)
    if not specs:
        raise ConfigError(
            "no models found — drop weights into the `models/` directory "
            "(e.g. `models/mlx--parakeet-tdt-0.6b-v3`)"
        )

    info_list = [
        ModelInfo(
            id=s.id,
            label=s.label,
            tagline=s.tagline,
            device=s.device,
            backend=s.backend,
            languages=s.languages,
            available=s.available,
            available_reason=s.available_reason,
            params=dict(s.params),
        )
        for s in specs
    ]

    default = default_override or (next((m.id for m in info_list if m.available), None) or info_list[0].id)
    if default not in {m.id for m in info_list}:
        raise ConfigError(f"default model `{default}` was not found in models/")

    return ModelCatalog(models=tuple(info_list), default=default)
