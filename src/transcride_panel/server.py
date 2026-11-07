#!/usr/bin/env python3
"""Local transcription server. Serves the web UI and a small JSON API.

Endpoints:
  GET  /api/health            -> {ok, model, device, status}
  GET  /api/history           -> list of previous jobs
  GET  /api/job/<id>          -> one job (incl. transcript text)
  POST /api/transcribe        -> {file_id, lang}  (file uploaded via /api/upload)
  POST /api/upload            -> multipart file upload -> {file_id}
  DELETE /api/job/<id>        -> remove a job
  GET  /files/<job_id>/<name> -> download an output file

Run: python -m transcride_panel (or ./start.sh).
"""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
import shutil
import webbrowser
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, unquote
from pathlib import Path

from . import config, engine

# ---------------------------------------------------------------------------
# Job store (in-memory + history/ on disk)
# ---------------------------------------------------------------------------
JOBS: dict[str, dict] = {}
CANCEL_EVENTS: dict[str, threading.Event] = {}  # separate: not serialised
_LOCK = threading.Lock()
# Serialize actual transcription work: only one job runs the model at a time.
# This prevents two huge files from OOMing the machine (each builds large
# segment lists). Queued jobs wait for the GPU.
_WORK_LOCK = threading.Lock()


def _load_history():
    """Rebuild JOBS from data/history/*.json at startup.

    Any job saved as running/queued/cancelling was in flight when the process
    died (a restart, crash, or manual stop). Its worker thread is gone, so we
    reset it to a terminal 'error' state instead of letting it appear hung in
    the UI with a frozen progress bar."""
    recovered = 0
    for p in sorted(config.HISTORY_DIR.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if data.get("status") in ("running", "queued", "cancelling"):
                data["status"] = "error"
                data["stage"] = "error"
                data["error"] = "interrupted by server restart"
                data["progress"] = data.get("progress", 0.0)
                recovered += 1
                try:
                    p.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
                except Exception:
                    pass
            JOBS[data["id"]] = data
        except Exception:
            continue
    print(f"[server] loaded {len(JOBS)} previous job(s) from history"
          + (f" ({recovered} interrupted)" if recovered else ""))


def _save_job(job: dict):
    p = config.HISTORY_DIR / f"{job['id']}.json"
    p.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")


def _audio_duration(path: Path) -> float:
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            stderr=subprocess.DEVNULL,
        ).decode().strip()
        return round(float(out), 3)
    except Exception:
        return 0.0


def _start_transcribe_job(job_id: str, file_id: str, lang: str | None,
                          model: str | None = None):
    """Background worker for one transcription. Runs under _WORK_LOCK so only
    one job uses the model at a time (prevents concurrent OOM on huge files)."""
    audio_path = config.UPLOADS_DIR / file_id
    job_outdir = config.OUTPUTS_DIR / job_id
    job_outdir.mkdir(parents=True, exist_ok=True)
    out_prefix = job_outdir / Path(file_id).stem
    cancel = CANCEL_EVENTS.get(job_id) or threading.Event()

    # Precompute audio duration so the UI can show an ETA while waiting.
    dur = _audio_duration(audio_path)
    with _LOCK:
        job = JOBS.get(job_id)
        if job:
            job["duration"] = dur
    _save_job(job)

    t0 = time.time()

    def prog(frac, stage):
        with _LOCK:
            j = JOBS.get(job_id)
            if not j:
                return
            j["progress"] = frac
            j["stage"] = stage
            elapsed = time.time() - t0
            if frac > 0:
                j["speed"] = round(elapsed / max(frac, 1e-6), 2)
            if j.get("duration"):
                j["eta"] = round(j["duration"] * (1.0 - frac))
        # throttle history writes
        if int(frac * 100) % 5 == 0 or frac >= 1.0:
            _save_job(job)

    # Wait for the model. While waiting, show "waiting" + ETA.
    with _LOCK:
        job = JOBS.get(job_id)
        if job:
            job["status"] = "queued"
            job["stage"] = "waiting for GPU"
    _save_job(job)

    _WORK_LOCK.acquire()  # block until a previous job frees the model
    try:
        with _LOCK:
            job = JOBS.get(job_id)
            if job:
                job["status"] = "running"
                job["stage"] = "starting"
        _save_job(job)

        # Select the backend for this job's model (Whisper LATE or Parakeet).
        backend = engine.get(model or config.DEFAULT_MODEL)
        result = backend.transcribe(
            audio_path, out_prefix=out_prefix,
            progress_cb=prog, cancel_event=cancel,
        )
        with _LOCK:
            j = JOBS.get(job_id)
            if j:
                j.update({
                    "status": "done",
                    "progress": 1.0,
                    "stage": "done",
                    "speed": round(time.time() - t0, 2),
                    "text": result["text"],
                    "segments": result["segments"],
                    "name": result.get("name", j.get("filename", "")),
                    "outputs": {
                        k: Path(v).name for k, v in result["outputs"].items()
                    },
                    "outputs_dir": str(job_outdir),
                })
                _save_job(j)
        CANCEL_EVENTS.pop(job_id, None)
    except engine.TranscribeError as e:
        cancelled = str(e) == "cancelled"
        with _LOCK:
            j = JOBS.get(job_id)
            if j:
                j.update({
                    "status": "cancelled" if cancelled else "error",
                    "error": None if cancelled else str(e),
                    "stage": "cancelled" if cancelled else "error",
                })
                _save_job(j)
        CANCEL_EVENTS.pop(job_id, None)
    except Exception as e:
        with _LOCK:
            j = JOBS.get(job_id)
            if j:
                j.update({"status": "error", "error": f"unexpected: {e}", "stage": "error"})
                _save_job(j)
        CANCEL_EVENTS.pop(job_id, None)
    finally:
        _WORK_LOCK.release()


def _new_job(file_id: str, filename: str, size: int, lang: str | None,
             model: str | None = None) -> dict:
    job_id = uuid.uuid4().hex[:12]
    CANCEL_EVENTS[job_id] = threading.Event()
    src = config.UPLOADS_DIR / file_id
    model_id = model or config.DEFAULT_MODEL
    try:
        backend = engine.get(model_id)
    except Exception:
        backend = engine.get(config.DEFAULT_MODEL)
        model_id = config.DEFAULT_MODEL
    job = {
        "id": job_id,
        "file_id": file_id,
        "filename": filename,
        "size": size,
        "lang": lang,
        "model": backend.label,
        "model_id": model_id,
        "device": backend.device,
        "status": "queued",
        "progress": 0.0,
        "stage": "queued",
        "speed": None,
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "duration": _audio_duration(src),
        "text": None,
        "segments": None,
        "outputs": None,
        "outputs_dir": None,
        "error": None,
    }
    with _LOCK:
        JOBS[job_id] = job
    _save_job(job)
    return job


# ---------------------------------------------------------------------------
# HTTP handler
# ---------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "TranscridePanel/0.1"

    def parse_request(self):
        if not super().parse_request():
            return False
        port = self.server.server_address[1]
        if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            self.send_error(403, "Localhost requests only")
            return False
        origin = self.headers.get("Origin")
        if origin and origin not in (f"http://127.0.0.1:{port}", f"http://localhost:{port}"):
            self.send_error(403, "Cross-origin requests are not allowed")
            return False
        return True

    def log_message(self, fmt, *args):  # quieter
        print("[http]", fmt % args)

    # ---- helpers ----------------------------------------------------------
    def _send(self, code, body_bytes, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body_bytes)))
        self.end_headers()
        self.wfile.write(body_bytes)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json")

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length", 0))
        return self.rfile.read(length) if length else b""

    def _static(self, path: str, ctype: str):
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            self._send(404, b"not found", "text/plain")
            return
        self._send(200, data, ctype)

    # ---- verbs ------------------------------------------------------------
    def do_OPTIONS(self):
        self._send(204, b"")

    def do_GET(self):
        u = urlparse(self.path)
        p = u.path
        if p == "/api/health":
            with _LOCK:
                running = any(j["status"] in ("running", "queued") for j in JOBS.values())
            self._json({
                "ok": True,
                "model": config.MODEL_ID,
                "device": engine._device,
                "status": "busy" if running else "idle",
            })
        elif p == "/api/models":
            # List the selectable transcription models for the UI.
            self._json({
                "models": engine.models(),
                "default": config.DEFAULT_MODEL,
            })
        elif p == "/api/history":
            with _LOCK:
                items = sorted(JOBS.values(), key=lambda j: j["created"], reverse=True)
            self._json({"jobs": items})
        elif p.startswith("/api/job/") and p.endswith("/progress"):
            # Lightweight live-progress endpoint: only the fields the UI needs
            # for the smooth bar (no transcript text / segment list). Cheap
            # enough to poll every ~400ms.
            job_id = unquote(p[len("/api/job/"):-len("/progress")])
            with _LOCK:
                job = JOBS.get(job_id)
                payload = (
                    {k: job.get(k) for k in
                     ("id", "status", "progress", "stage", "speed", "eta",
                      "name", "filename")}
                    if job else None
                )
            if payload is None:
                self._json({"error": "not found"}, 404)
            else:
                self._json(payload)
        elif p.startswith("/api/job/"):
            job_id = unquote(p[len("/api/job/"):])
            with _LOCK:
                job = JOBS.get(job_id)
                job = json.loads(json.dumps(job, ensure_ascii=False)) if job else None
            if not job:
                self._json({"error": "not found"}, 404)
            else:
                self._json(job)
        elif p.startswith("/files/"):
            # /files/<job_id>/<filename>
            parts = p[len("/files/"):].split("/", 1)
            if len(parts) == 2:
                job_id, fname = unquote(parts[0]), unquote(parts[1])
                with _LOCK:
                    job = JOBS.get(job_id)
                if not job or not job.get("outputs_dir"):
                    self._send(404, b"not found", "text/plain")
                    return
                base = Path(job["outputs_dir"]).resolve()
                fpath = (base / fname).resolve()
                if not fpath.is_relative_to(base) or not fpath.is_file():
                    self._send(403, b"forbidden", "text/plain")
                    return
                ctype = {
                    ".txt": "text/plain",
                    ".srt": "text/plain",
                    ".vtt": "text/vtt",
                    ".json": "application/json",
                }.get(fpath.suffix, "application/octet-stream")
                self._send(200, fpath.read_bytes(), ctype)
            else:
                self._json({"error": "bad path"}, 400)
        elif p == "/" or p == "/index.html":
            self._static(config.WEB_DIR / "index.html", "text/html; charset=utf-8")
        elif p.startswith("/"):
            fpath = (config.WEB_DIR / p.lstrip("/")).resolve()
            if not fpath.is_relative_to(config.WEB_DIR.resolve()):
                self._send(403, b"forbidden", "text/plain")
                return
            ctype = {
                ".html": "text/html; charset=utf-8",
                ".css": "text/css",
                ".js": "text/javascript",
                ".svg": "image/svg+xml",
                ".png": "image/png",
                ".ico": "image/x-icon",
            }.get(fpath.suffix, "application/octet-stream")
            self._static(fpath, ctype)
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        u = urlparse(self.path)
        p = u.path

        if p == "/api/upload":
            # multipart/form-data
            ctype = self.headers.get("Content-Type", "")
            if "multipart/form-data" not in ctype:
                self._json({"error": "expected multipart/form-data"}, 400)
                return
            boundary = self.headers.get_boundary()
            if not boundary:
                self._json({"error": "missing multipart boundary"}, 400)
                return
            body = self._read_body()
            file_id = uuid.uuid4().hex[:16]
            filename = "audio"
            data = self._parse_multipart(body, boundary, file_id, filename)
            # data -> (filename, bytes)
            if data is None:
                self._json({"error": "no file part"}, 400)
                return
            filename, payload = data
            dest = config.UPLOADS_DIR / f"{file_id}{Path(filename).suffix}"
            dest.write_bytes(payload)
            self._json({"file_id": file_id, "filename": filename, "size": len(payload)})

        elif p == "/api/transcribe":
            body = self._read_body()
            try:
                req = json.loads(body or b"{}")
            except Exception:
                self._json({"error": "bad json"}, 400)
                return
            if not isinstance(req, dict):
                self._json({"error": "expected a JSON object"}, 400)
                return
            file_id = req.get("file_id")
            if not isinstance(file_id, str) or not file_id or any(
                char not in "0123456789abcdef.-_" for char in file_id
            ) or ".." in file_id:
                self._json({"error": "invalid file_id"}, 400)
                return
            if not file_id or not (config.UPLOADS_DIR / file_id).exists():
                # allow filename lookup
                candidate = list(config.UPLOADS_DIR.glob(f"{file_id}*"))
                if not candidate:
                    self._json({"error": "file_id not found"}, 400)
                    return
                file_id = candidate[0].name
            lang = req.get("lang") or None
            model = req.get("model") or config.DEFAULT_MODEL
            size = (config.UPLOADS_DIR / file_id).stat().st_size
            job = _new_job(file_id, Path(file_id).name, size, lang, model)
            threading.Thread(
                target=_start_transcribe_job,
                args=(job["id"], file_id, lang, job["model_id"]),
                daemon=True,
            ).start()
            self._json({"job_id": job["id"]})

        elif p.startswith("/api/cancel/"):
            job_id = unquote(p[len("/api/cancel/"):])
            with _LOCK:
                job = JOBS.get(job_id)
                cancel = CANCEL_EVENTS.get(job_id)
                # Reflect the cancellation immediately in the UI (the worker
                # thread confirms within ~0.2s and flips the job to error).
                if job and job["status"] in ("running", "queued") and cancel:
                    cancel.set()
                    job["status"] = "cancelling"
                    job["stage"] = "cancelling"
            self._json({"ok": True})
        else:
            self._json({"error": "not found"}, 404)

    def do_DELETE(self):
        u = urlparse(self.path)
        p = u.path
        if p.startswith("/api/job/"):
            job_id = unquote(p[len("/api/job/"):])
            with _LOCK:
                job = JOBS.pop(job_id, None)
            if not job:
                self._json({"error": "not found"}, 404)
                return
            # remove files
            h = config.HISTORY_DIR / f"{job_id}.json"
            if h.exists():
                h.unlink()
            if job.get("outputs_dir"):
                od = Path(job["outputs_dir"])
                if od.exists():
                    for f in od.iterdir():
                        if f.is_file():
                            f.unlink()
                    od.rmdir()
            src = config.UPLOADS_DIR / job["file_id"]
            if src.exists():
                src.unlink()
            self._json({"ok": True})
        else:
            self._json({"error": "not found"}, 404)

    def _parse_multipart(self, body: bytes, boundary: str, file_id: str, default_name: str):
        """Minimal multipart parser: find the file part, return (filename, bytes)."""
        delim = f"--{boundary}".encode()
        parts = body.split(delim)
        for part in parts:
            if b"filename=" in part and b"Content-Type:" in part:
                header_blob, _, content = part.partition(b"\r\n\r\n")
                # filename=
                fn_line = [ln for ln in header_blob.split(b"\r\n")
                           if ln.lower().startswith(b"content-disposition")]
                filename = default_name
                if fn_line:
                    for token in fn_line[0].split(b";"):
                        token = token.strip()
                        if token.lower().startswith(b"filename="):
                            filename = token.split(b"=", 1)[1].strip(b'"').decode()
                # strip trailing CRLF
                if content.endswith(b"\r\n"):
                    content = content[:-2]
                return filename, content
        return None


def main():
    config.ensure_directories()
    _load_history()

    addr = (config.HOST, config.PORT)
    httpd = ThreadingHTTPServer(addr, Handler)
    url = f"http://{addr[0]}:{addr[1]}"
    config.PIDFILE.write_text(str(os.getpid()))
    print(f"[server] Transcride Panel running at {url}  (Ctrl+C to stop)")
    if config.OPEN_BROWSER:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[server] shutting down ...")
    finally:
        httpd.server_close()
        config.PIDFILE.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
