"""Server entry point.

Wires the composition root, starts the browser if requested, and runs uvicorn
on the configured host/port. This is the only module with a ``main()``.
"""
from __future__ import annotations

import os
import webbrowser
import threading

import uvicorn

from .config import Settings
from .container import build_container
from .web.app import create_app


def main() -> None:
    settings = Settings()
    container = build_container(settings)
    app = create_app(container)
    container.app = app  # keep a handle so shutdown can close the repo

    if settings.open_browser:
        threading.Timer(1.2, lambda: webbrowser.open(settings.url)).start()

    print(f"[transcride] Transcride Panel running at {settings.url}  (Ctrl+C to stop)")
    print(f"[transcride] mongo={settings.mongodb_uri}/{settings.mongodb_name}  default_model={container.catalog.default}")
    try:
        uvicorn.run(app, host=settings.host, port=settings.port, log_level="info", lifespan="off")
    finally:
        container.close()


if __name__ == "__main__":
    main()
