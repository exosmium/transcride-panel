"""Application paths and local server settings; no credentials are required."""
import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = PACKAGE_DIR.parents[1]
DEFAULT_HOME = (
    PROJECT_DIR if (PROJECT_DIR / "pyproject.toml").is_file()
    else Path.home() / "Library/Application Support/transcride-panel"
)
ROOT = Path(os.environ.get("TRANSCRIDE_HOME", DEFAULT_HOME)).expanduser().resolve()
MODELS_DIR = ROOT / "models"
DATA_DIR = ROOT / "data"
UPLOADS_DIR = DATA_DIR / "uploads"
OUTPUTS_DIR = DATA_DIR / "outputs"
HISTORY_DIR = DATA_DIR / "history"
RUNTIME_DIR = ROOT / "runtime"
PIDFILE = RUNTIME_DIR / "server.pid"
WEB_DIR = PACKAGE_DIR / "static"
DEFAULT_MODEL = os.environ.get("TRANSCRIDE_MODEL", "whisper")
MODEL_ID = "Whisper / Parakeet · MLX"
HOST = "127.0.0.1"
PORT = int(os.environ.get("TRANSCRIDE_PORT", os.environ.get("PORT", "8787")))
OPEN_BROWSER = os.environ.get("TRANSCRIDE_OPEN_BROWSER", "1") == "1"


def ensure_directories():
    """Create private runtime storage when the server starts."""
    for directory in (MODELS_DIR, UPLOADS_DIR, OUTPUTS_DIR, HISTORY_DIR, RUNTIME_DIR):
        directory.mkdir(parents=True, exist_ok=True)
