"""Automatic model discovery — drop weights in ``models/`` and they just work.

This is the *plug-and-play* core of the engine layer. Instead of requiring a
hand-written catalog, the panel scans ``models/`` at startup and turns every
subfolder that looks like a supported speech model into a catalog entry:

* the backend family is inferred from the folder's ``config.json`` (Whisper vs
  Parakeet);
* the ``available`` flag is probed from the weights on disk (and whether the
  matching MLX package is importable);
* a human-readable **label** and **tagline** are derived from the folder name
  and the config (``Whisper Large v3 · multilingual``).

There is no configuration file. A :class:`ModelSpec` carries everything that
can be inferred from disk; the catalog builder turns it into a :class:`ModelInfo`.

Keeping discovery isolated from the catalog builder means each concern is
testable on its own, and adding a new engine family only means teaching
:func:`infer_family` about one more ``config.json`` signature.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from .registry import EngineRegistry

# HuggingFace snapshot folders are named ``org--name`` (or ``org--name--version``).
_HF_NAME = re.compile(r"^(?:[a-z0-9_.-]+--)+([a-z0-9_.-]+)$")
_WHISPER_LANGUAGES = {
    "whisper-large-v3-lv-late-cv19": "lv",
    "whisper-large-v3-russian-mlx": "ru",
}
_LANGUAGE_NAMES = {"lv": "Latvian", "ru": "Russian", "multi": "multilingual"}


@dataclass(frozen=True)
class ModelSpec:
    """A discovered model, as far as it can be known from disk alone."""

    id: str
    backend: str
    label: str
    tagline: str
    device: str
    languages: tuple[str, ...]
    available: bool
    available_reason: str | None
    params: Mapping[str, Any] = field(default_factory=dict)
    model_dir: Path | None = None


def infer_family(model_dir: Path) -> tuple[str, list[str], dict[str, Any]]:
    """Infer ``(backend, default languages, default params)`` from a model folder.

    Reads ``config.json`` (falling back to the on-disk weights / the folder
    name) to decide which engine family the weights belong to.
    """
    cfg: dict[str, Any] = {}
    cfg_path = model_dir / "config.json"
    if cfg_path.exists():
        try:
            cfg = json.loads(cfg_path.read_text(encoding="utf-8")) or {}
        except (OSError, json.JSONDecodeError):
            cfg = {}

    archs = cfg.get("architectures") or []
    arch = str(archs[0]) if archs else ""
    has_safetensors = (model_dir / "model.safetensors").exists() or (
        model_dir / "weights.safetensors"
    ).exists()
    name = model_dir.name

    if "Parakeet" in arch or "parakeet" in name or (arch and "Whisper" not in arch):
        return "parakeet", ["multi"], {"chunk_s": 60, "overlap_s": 15}

    if "Whisper" in arch or "whisper" in name or has_safetensors:
        language = _WHISPER_LANGUAGES.get(_model_name(name))
        return (
            "whisper",
            [language or "multi"],
            {
                "language": language,
                "chunk_s": 30,
                "rms_floor": 0.006,
                "rep_ratio": 0.6,
                "fp16": True,
                "no_speech_threshold": 0.6,
                "compression_ratio_threshold": 2.4,
                "logprob_threshold": -1.0,
                "hallucination_silence_threshold": 2.0,
            },
        )

    return "", ["multi"], {}


def _model_name(folder_name: str) -> str:
    """The human model name from a ``mlx--org--name`` style folder.

    HuggingFace snapshot folders drop the name into the *last* ``--`` segment,
    so ``mlx--mlx-community--whisper-large-v3-turbo`` -> ``whisper-large-v3-turbo``.
    """
    match = _HF_NAME.match(folder_name)
    if match:
        return match.group(1)
    return folder_name.replace("--", "-")


def _size_from_name(name: str) -> str:
    """Extract a parameter size (``0.6B``) from a model name, if present."""
    match = re.search(r"(\d+(?:\.\d+)?)\s*b\b", name, re.IGNORECASE)
    return match.group(1) + "B" if match else ""


def _label_and_tagline(folder_name: str, family: str, language: str) -> tuple[str, str]:
    """Build the short model label and the language-qualified picker label."""
    name = _model_name(folder_name)
    family_name = "Parakeet" if family == "parakeet" else "Whisper"

    size = _size_from_name(name)
    label = f"{family_name} ({size})" if size else family_name

    tagline = f"{label} · {_LANGUAGE_NAMES[language]}"
    return label, tagline


def discover_models(models_dir: Path, registry: EngineRegistry | None = None) -> list[ModelSpec]:
    """Scan ``models_dir`` and return one :class:`ModelSpec` per discovered model.

    Order is stable (sorted by folder name) so the picker is deterministic.
    Folders that can't be mapped to a known engine family are skipped — they
    simply don't appear and never crash startup.
    """
    registry = registry or EngineRegistry()
    if not models_dir.is_dir():
        return []

    specs: list[ModelSpec] = []
    for entry in sorted(models_dir.iterdir(), key=lambda p: p.name):
        if not entry.is_dir():
            continue
        family, languages, params = infer_family(entry)
        if not family:
            continue
        try:
            backend = registry.create(family, entry.name, entry, dict(params))
            available, reason = backend.available()
        except Exception as exc:  # noqa: BLE001 - a bad folder must not kill startup
            available, reason = False, str(exc)
        label, tagline = _label_and_tagline(entry.name, family, languages[0])
        specs.append(
            ModelSpec(
                id=entry.name,
                backend=family,
                label=label,
                tagline=tagline,
                device="mlx" if family in ("whisper", "parakeet") else "cpu",
                languages=tuple(languages),
                available=available,
                available_reason=reason,
                params=dict(params),
                model_dir=entry,
            )
        )
    return specs


__all__ = ["ModelSpec", "discover_models", "infer_family"]
