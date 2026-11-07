"""Application configuration.

Pure, read-only settings resolved once at startup. Values come from the
environment (``TRANSCRIDE_*``) with sensible defaults. No side effects are
performed here.

The panel keeps no on-disk data directory: uploaded audio lives in memory and
results live in MongoDB, so there is nothing to create or persist to a
``userdata/`` tree of any kind. The only path derived from the project layout
is the model weights directory (``models/``), which is a plug-and-play input,
not stored data.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent


def _find_project_root() -> Path:
    """Walk up from the package to the repo root (the dir holding ``pyproject.toml``)."""
    for candidate in PACKAGE_DIR.parents:
        if (candidate / "pyproject.toml").is_file():
            return candidate
    return PACKAGE_DIR.parents[2]


PROJECT_DIR = _find_project_root()


def _bool(name: str, default: bool) -> bool:
    return os.environ.get(name, "1" if default else "0") == "1"


@dataclass(frozen=True)
class Settings:
    """Immutable runtime configuration."""

    # --- model discovery ---------------------------------------------------
    # Plug-and-play: models are discovered from this directory. Defaults to the
    # repo's ``models/``; override with ``TRANSCRIDE_MODELS`` if needed.
    models_dir: Path = field(
        default_factory=lambda: Path(
            os.environ.get("TRANSCRIDE_MODELS", str(PROJECT_DIR / "models"))
        ).expanduser().resolve()
    )
    static_dir: Path = field(
        default_factory=lambda: Path(PROJECT_DIR / "frontend" / "dist").resolve()
    )

    # --- server ------------------------------------------------------------
    host: str = field(
        default_factory=lambda: os.environ.get("TRANSCRIDE_HOST", "127.0.0.1")
    )
    port: int = field(
        default_factory=lambda: int(
            os.environ.get("TRANSCRIDE_PORT", os.environ.get("PORT", "8787"))
        )
    )
    open_browser: bool = field(
        default_factory=lambda: _bool("TRANSCRIDE_OPEN_BROWSER", True)
    )

    # --- storage -----------------------------------------------------------
    # Results are stored in MongoDB (the only persistence). Uploads are held in
    # memory and never written to disk.
    mongodb_uri: str = field(
        default_factory=lambda: os.environ.get(
            "MONGODB_URI", "mongodb://127.0.0.1:27017"
        )
    )
    mongodb_name: str = field(
        default_factory=lambda: os.environ.get("MONGODB_NAME", "transcride")
    )

    # --- engine ------------------------------------------------------------
    default_model: str = field(
        default_factory=lambda: os.environ.get("TRANSCRIDE_MODEL", "")
    )

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}"


def load_settings() -> Settings:
    """Resolve the process settings from the environment."""
    return Settings()
