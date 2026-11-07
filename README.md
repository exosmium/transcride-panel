# Transcride Panel

**Coming soon.** A local-first transcription workspace for Apple Silicon.

Drop in audio, choose a speech model, and turn recordings into readable transcripts and subtitles. Audio and transcript history stay on your machine. Model files are downloaded separately.

This repository is an early source preview. A polished installation flow and the first packaged release are still ahead.

## In the preview

- Whisper for Latvian speech and Parakeet for multilingual transcription, powered by MLX.
- A browser panel with upload, progress, cancellation and local history.
- Text, SRT, VTT and JSON exports.

## Run from source

Requires an Apple Silicon Mac, Python 3.12+ and FFmpeg.

```sh
brew install ffmpeg
git clone https://github.com/exosmium/transcride-panel.git
cd transcride-panel
./start.sh install
```

Download one or both models before transcribing:

```sh
.venv/bin/hf download mlx-community/whisper-large-v3-lv-late-cv19 \
  --local-dir models/mlx--whisper-large-v3-lv-late-cv19
.venv/bin/hf download mlx-community/parakeet-tdt-0.6b-v3 \
  --local-dir models/mlx--parakeet-tdt-0.6b-v3
./start.sh
```

Open `http://127.0.0.1:8787`. Stop with `Ctrl+C` or `./start.sh stop`.

## Project layout

```text
src/transcride_panel/
  server.py       Local HTTP API and job management
  engine.py       Whisper and Parakeet backends
  config.py       Storage and server settings
  static/         Browser interface and icons
tests/            API and storage-boundary checks
pyproject.toml    Package metadata and dependencies
start.sh          Local install, run and stop commands
```

Models go in `models/`; recordings, transcripts and history go in `data/`; process files go in `runtime/`. These directories and `.env` files are excluded from Git. No API key is needed. The app does not load `.env` files automatically.

Optional environment variables: `TRANSCRIDE_HOME` selects a local storage folder, `TRANSCRIDE_PORT` changes the port, `TRANSCRIDE_MODEL` selects the default backend (`whisper` or `parakeet`), and `TRANSCRIDE_OPEN_BROWSER=0` disables browser opening. The server binds to localhost and has no user authentication; keep it local.

## Next

- A guided model-download and setup flow.
- A packaged macOS release.
- More transcription and subtitle editing tools.

## Development

```sh
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -v
```

API tests use a simulated transcription backend, so they need no model downloads or GPU inference.
