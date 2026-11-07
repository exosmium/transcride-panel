# Transcride Panel

A local-first transcription workspace for Apple Silicon. Drop in audio, choose a
speech model, and turn recordings into readable transcripts and subtitles.
Uploads are held in memory (never written to disk) and results are stored in
MongoDB. No `userdata/` directory of any kind — the panel is completely
disk-free for user data.

**Stack:** a Python (FastAPI) backend with a plug-and-play MLX engine layer, and a
TypeScript + Vite + Vue 3 frontend. The backend serves both the API and the built
frontend. No API key, no cloud — everything runs on your Mac.

## Features

- Whisper (Latvian / multilingual) and Parakeet transcription, powered by MLX.
- A glassmorphism browser panel: upload, live progress, cancellation, local history.
- Text, SRT, VTT and JSON exports (served from MongoDB, rendered in-memory).
- Plug-and-play models — drop weights into `models/` and they appear; no config.
- **Zero-disk persistence** — uploads are in memory, results in MongoDB, nothing
  is written to a `userdata/` tree.

## Quick start

Requires an Apple Silicon Mac, Python 3.12+, Node 20+, FFmpeg, and MongoDB.

```sh
brew install ffmpeg node
git clone https://github.com/exosmium/transcride-panel.git
cd transcride-panel

./start.sh install     # python venv + backend deps
./start.sh build       # npm install + vite build (frontend/dist)
./start.sh run         # start the app at http://127.0.0.1:8787 (requires MongoDB)
```

`./start.sh run` will auto-start MongoDB via Docker (`docker compose up -d mongo`)
or a local `mongod` if Docker isn't available. You can also start MongoDB
manually:

```sh
docker compose up -d mongo    # or: brew services start mongodb-community
```

Download one or both models before transcribing (the catalog auto-disables any
model whose weights are missing):

```sh
.venv/bin/hf download mlx-community/whisper-large-v3-lv-late-cv19 \
  --local-dir models/mlx--whisper-large-v3-lv-late-cv19
.venv/bin/hf download mlx-community/parakeet-tdt-0.6b-v3 \
  --local-dir models/mlx--parakeet-tdt-0.6b-v3
```

Stop with `Ctrl+C` or `./start.sh stop`.

### `start.sh` commands

| command      | what it does                                                       |
|--------------|--------------------------------------------------------------------|
| `install`    | create `.venv` and `pip install -e .` (backend deps)               |
| `build`      | `npm install` + `vite build` into `frontend/dist`                  |
| `run`        | build the frontend if needed, ensure MongoDB, start the backend    |
| `stop`       | stop a previously started backend (and any local mongod)           |

## Plug-and-play models — no configuration

There is **no config file**. The panel scans `models/` at startup and offers
every subfolder that contains supported weights:

- the **backend** (Whisper vs Parakeet) is inferred from the folder's `config.json`;
- **availability** is probed from the weights on disk (and whether the matching
  MLX package is importable);
- the **label** is derived from the folder name (`mlx--org--name` → `org / name`).

```
models/
  mlx--parakeet-tdt-0.6b-v3/        # → Parakeet
  mlx--whisper-large-v3-lv-late-cv19/   # → Whisper
```

To **add** a model, drop its weights into `models/<folder>`. To **remove** one,
delete the folder. To use a **new engine family**, add one class under
`backend/transcride/engine/backends/` and register it in `engine/registry.py`.
Set `TRANSCRIDE_MODEL` to override the default (otherwise the first available
model is chosen).

## Project layout

```text
backend/
  src/transcride/
    model/        Domain: Job, JobStatus, Segment, ModelInfo, ModelCatalog
    engine/       BaseBackend + whisper/parakeet/mock, discovery, catalog, registry
    storage/      JobRepository ABC + MongoJobRepository (MongoDB only)
    application/  JobService, UploadService, UploadStore (in-memory, disk-free)
    web/          FastAPI app (thin HTTP layer, DI)
    container.py  Composition root (wires everything; the only place that builds concretes)
    config.py     Frozen Settings resolved from the environment
    server.py     Entrypoint (python -m transcride)
  tests/          Backend test suite (python -m unittest discover -s backend/tests)
models/           ← drop weights here (auto-detected, no config)
frontend/
  src/
    app/          FSD app layer: entry, App shell, global styles
    pages/        FSD pages: the transcribe panel (ui + model + api)
    shared/       FSD shared: typed api transport + icon ui kit
  dist/           built bundle, served by the backend
start.sh          local install / build / run / stop
docker-compose.yml  cozy local MongoDB (mongo:8)
```

The frontend follows **Feature-Sliced Design** (pages-first): `app` owns the entry
point and global styles, `pages/transcribe` is the whole panel (its `ui/` components,
`model/` Pinia store and `api/` contract), and `shared` holds only truly generic code
(the fetch transport and the icon). Each slice exposes a public `index.ts`.

Layers depend downward: `web → application → model`, with `application` depending on
the `engine` and `storage` **abstractions** (Dependency Inversion). Concrete
engines and repositories are constructed only in `container.py`.

## Storage — MongoDB only

The panel uses **MongoDB** as its sole persistence layer. There is no file-based
storage and no `userdata/` directory:

- **Uploads** are held in an in-memory map (bytes + metadata), keyed by `file_id`.
  They are released as soon as the job that consumed them terminates.
- **Results** (jobs + rendered transcripts in txt/srt/vtt/json) are stored as
  documents in the `jobs` MongoDB collection.
- **Source audio is never written to disk.** The audio is decoded in memory via
  FFmpeg (reading from `stdin`) and discarded.

Start MongoDB with `docker compose up -d mongo` or let `./start.sh run` boot it
for you. Configure the connection with `MONGODB_URI` and `MONGODB_NAME`.

## Configuration

Environment variables:

| variable                | default       | meaning                                  |
|-------------------------|---------------|------------------------------------------|
| `TRANSCRIDE_PORT` / `PORT` | `8787`      | server port                              |
| `TRANSCRIDE_HOST`       | `127.0.0.1`   | bind host (local only)                   |
| `TRANSCRIDE_MODEL`      | (auto)        | override the default model               |
| `TRANSCRIDE_MODELS`     | `models/`     | model weights directory                  |
| `MONGODB_URI`           | `mongodb://127.0.0.1:27017` | mongo connection   |
| `MONGODB_NAME`          | `transcride`  | mongo database name                      |
| `TRANSCRIDE_OPEN_BROWSER` | `1`         | `0` disables the auto-open browser        |

`models/`, `.mongo-data/` and `.env` files are excluded from Git. The server
binds to localhost and has no authentication — keep it local.

## Development

```sh
# Frontend: format + lint + type-check + build
cd frontend && npm run check && npm run build

# Backend tests (requires MongoDB running, no MLX needed)
PYTHONPATH=backend/src .venv/bin/python -m unittest discover -s backend/tests -v
```

CI (`.github/workflows/ci.yml`) runs the backend test suite against MongoDB (no MLX)
and the frontend `oxfmt` + `oxlint` + `vue-tsc` + `vite build` on every push/PR.
