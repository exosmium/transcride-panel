"""HTTP layer — the FastAPI application.

This is the *outermost* layer. It does almost no business logic: it parses
HTTP into calls on the :class:`JobService` / :class:`UploadService` (injected),
serializes domain types to JSON, and maps :class:`~transcride.errors.AppError`
subclasses to HTTP statuses. Keeping it this thin means the whole domain is
tested without touching FastAPI, and the web layer itself is trivial.

Dependency flow (Dependency Inversion / Layered):
    web  ->  application  ->  model
                      \\-->  storage (via JobRepository)
                      \\-->  engine  (via BaseBackend)
"""
from typing import Annotated

from pydantic import BaseModel, Field
from fastapi import Depends, FastAPI, File, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..application import JobService, UploadService
from ..config import Settings
from ..container import Container
from ..errors import AppError, NotFoundError, TranscriptionError, ValidationError


class TranscribeRequest(BaseModel):
    """Body of ``POST /api/transcribe``."""

    file_id: str = Field(min_length=1)
    model: str | None = None
    lang: str | None = None


def _error_response(exc: AppError) -> JSONResponse:
    return JSONResponse({"error": exc.message}, status_code=exc.status)


def create_app(container: Container) -> FastAPI:
    """Build the FastAPI app bound to a pre-assembled :class:`Container`.

    The container is passed in (not created here) so tests can inject fakes and
    the composition root stays in ``container.py``.
    """
    settings: Settings = container.settings
    jobs: JobService = container.jobs
    uploads: UploadService = container.uploads
    catalog = container.catalog

    app = FastAPI(title="Transcride Panel", version=__version__, docs_url=None, redoc_url=None)
    app.state.container = container

    @app.exception_handler(AppError)
    async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
        return _error_response(exc)

    # Only the local UI may call the API; the server binds to localhost.
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$",
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ---- dependencies ------------------------------------------------------
    # Field names must not be `jobs`/`uploads`: FastAPI treats a bare field of a
    # known type as a dependency to *call*, so we give them explicit names.
    def get_job_service() -> JobService:
        return jobs

    def get_upload_service() -> UploadService:
        return uploads

    JobSvc = Annotated[JobService, Depends(get_job_service)]
    UploadSvc = Annotated[UploadService, Depends(get_upload_service)]

    # ---- API ---------------------------------------------------------------
    @app.get("/api/health")
    async def health() -> dict:
        running = any(j.status.is_active for j in jobs.list())
        return {"ok": True, "version": __version__, "status": "busy" if running else "idle"}

    @app.get("/api/models")
    async def models() -> dict:
        return catalog.to_dict()

    @app.post("/api/upload")
    async def upload(request: Request, file: UploadFile = File(...)) -> dict:
        payload = await file.read()
        uploaded = uploads.save(payload, file.filename or "audio")
        return {"file_id": uploaded.file_id, "filename": uploaded.filename, "size": uploaded.size}

    @app.post("/api/transcribe")
    async def transcribe(body: TranscribeRequest, svc: JobSvc) -> dict:
        if ".." in body.file_id:
            raise ValidationError("invalid file_id")
        job = svc.create_job(body.file_id, body.model, body.lang)
        return {"job_id": job.id}

    @app.get("/api/history")
    async def history(svc: JobSvc) -> dict:
        return {"jobs": [j.to_dict() for j in svc.list()]}

    @app.get("/api/job/{job_id}")
    async def get_job(job_id: str, svc: JobSvc) -> dict:
        return svc.get(job_id).to_dict()

    @app.get("/api/job/{job_id}/progress")
    async def job_progress(job_id: str, svc: JobSvc) -> dict:
        return svc.get(job_id).progress_snapshot()

    @app.post("/api/cancel/{job_id}")
    async def cancel(job_id: str, svc: JobSvc) -> dict:
        svc.request_cancel(job_id)
        return {"ok": True}

    @app.delete("/api/job/{job_id}")
    async def delete_job(job_id: str, svc: JobSvc) -> dict:
        svc.delete_job(job_id)
        return {"ok": True}

    # Rendered transcript formats stored in MongoDB. Map a format to a download
    # filename + content type so the browser treats it as a file, not the app.
    _OUTPUT_MEDIA: dict[str, str] = {
        "txt": "text/plain",
        "srt": "application/x-subrip",
        "vtt": "text/vtt",
        "json": "application/json",
    }

    @app.get("/api/job/{job_id}/output/{fmt}")
    async def output(job_id: str, fmt: str, svc: JobSvc) -> PlainTextResponse:
        job = svc.get(job_id)
        content = job.outputs.get(fmt)
        if content is None:
            raise NotFoundError(f"no {fmt} output for this job")
        return PlainTextResponse(
            content,
            media_type=_OUTPUT_MEDIA.get(fmt, "text/plain"),
            headers={"Content-Disposition": f'attachment; filename="{job.filename}.{fmt}"'},
        )

    # ---- static frontend ---------------------------------------------------
    static_dir = settings.static_dir
    assets_dir = static_dir / "assets"
    if static_dir.is_dir():
        # The assets dir is only present in a real Vite build; mount it only if
        # it exists so a bare index.html (tests, minimal build) still works.
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")
        if (static_dir / "index.html").exists():
            @app.get("/{full_path:path}")
            async def spa(full_path: str) -> object:
                # Serve the built asset if it exists, else fall back to index.html
                # for the SPA client-side routes.
                candidate = (static_dir / full_path).resolve()
                if full_path and candidate.is_file() and candidate.is_relative_to(static_dir.resolve()):
                    return FileResponse(candidate)
                return FileResponse(static_dir / "index.html")
    else:  # pragma: no cover - dev mode: frontend served by Vite
        @app.get("/")
        async def index() -> PlainTextResponse:
            return PlainTextResponse(
                "Transcride Panel backend is running, but the frontend build is missing.\n"
                "Run: cd frontend && npm run build"
            )

    return app
