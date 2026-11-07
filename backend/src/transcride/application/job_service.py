"""The transcription job service — the heart of the application.

Responsibilities (Single Responsibility): turn an uploaded file into a running
job, drive it to a terminal state in a background worker, and expose job
queries. It knows *nothing* about HTTP, about which storage backend, or about
which engine family — all three are injected as abstractions:

* ``JobRepository``  — persistence (MongoDB)
* ``BaseBackend``    — resolved per job through the catalog
* ``UploadStore``    — the held (in-memory) upload

The job runs on its own worker thread; a shared semaphore bounds how many
models run at once. The whole flow is disk-free: audio is read from memory,
the transcript is rendered in memory by the engine, and the finished job (with
its transcript) is written to MongoDB. The held upload is released as soon as
the job terminates.
"""
from __future__ import annotations

import threading
import time
import uuid

from ..config import Settings
from ..model import Job, JobStatus
from ..engine.base import BaseBackend
from ..model.models import ModelCatalog
from ..storage import JobRepository
from .upload_service import UploadStore


class JobService:
    def __init__(
        self,
        settings: Settings,
        repository: JobRepository,
        catalog: ModelCatalog,
        backend_factory,
        upload_store: UploadStore,
        concurrency: int = 1,
    ) -> None:
        self._settings = settings
        self._repo = repository
        self._catalog = catalog
        self._backend_factory = backend_factory  # (model_id) -> BaseBackend
        self._uploads = upload_store
        self._slots = threading.Semaphore(max(1, concurrency))
        self._cancel: dict[str, threading.Event] = {}
        self._cancel_lock = threading.Lock()

    # -- creation ------------------------------------------------------------
    def create_job(self, file_id: str, model_id: str | None, lang: str | None = None) -> Job:
        upload = self._uploads.get(file_id)
        model = self._resolve_model(model_id)
        job = Job(
            id=uuid.uuid4().hex[:12],
            file_id=file_id,
            filename=upload.filename,
            size=upload.size,
            model_id=model.id,
            model=model.label,
            device=model.device,
            created=time.strftime("%Y-%m-%d %H:%M:%S"),
            lang=lang,
            status=JobStatus.QUEUED,
            stage="queued",
        )
        self._register_cancel(job.id)
        self._repo.add(job)
        threading.Thread(target=self._run, args=(job.id,), daemon=True).start()
        return job

    def _resolve_model(self, model_id: str | None):
        if model_id:
            try:
                model = self._catalog.get(model_id)
            except KeyError:
                model = self._default_model()
        else:
            model = self._default_model()
        if not model.available:
            fallback = self._catalog.first_available()
            if fallback is not None:
                model = fallback
        return model

    def _default_model(self):
        try:
            return self._catalog.get(self._catalog.default)
        except KeyError:
            fallback = self._catalog.first_available()
            if fallback is None:
                from ..errors import TranscriptionError

                raise TranscriptionError("no available model")
            return fallback

    # -- cancellation --------------------------------------------------------
    def _register_cancel(self, job_id: str) -> None:
        with self._cancel_lock:
            self._cancel[job_id] = threading.Event()

    def _cancel_event(self, job_id: str) -> threading.Event | None:
        with self._cancel_lock:
            return self._cancel.get(job_id)

    def request_cancel(self, job_id: str) -> bool:
        job = self._repo.get(job_id)
        event = self._cancel_event(job_id)
        if job and job.status.is_active and event:
            event.set()
            if job.status in (JobStatus.QUEUED, JobStatus.RUNNING):
                job.transition(JobStatus.CANCELLING, stage="cancelling")
                self._repo.update(job)
            return True
        return False

    # -- queries -------------------------------------------------------------
    def get(self, job_id: str) -> Job:
        return self._repo.get_required(job_id)

    def list(self) -> list[Job]:
        return self._repo.list()

    def active(self) -> list[Job]:
        return self._repo.active()

    # -- worker --------------------------------------------------------------
    def _run(self, job_id: str) -> None:
        event = self._cancel_event(job_id)
        started = time.time()
        try:
            job = self._repo.get(job_id)
            if job is None:
                return
            # Acquire a model slot; queued jobs wait here for a free slot.
            self._slots.acquire()
            try:
                job = self._repo.get(job_id)
                if job is None:
                    return
                if job.status == JobStatus.CANCELLING:
                    job.fail("cancelled", cancelled=True)
                    self._repo.update(job)
                    return
                job.transition(JobStatus.RUNNING, stage="starting")
                self._repo.update(job)
                self._transcribe(job, event, started)
                # If a cancel was requested mid-transcription, finish() declined
                # to move the job to DONE; finalise it as CANCELLED here.
                job = self._repo.get(job_id)
                if job is not None and job.status == JobStatus.CANCELLING:
                    job.fail("cancelled", cancelled=True)
                    self._repo.update(job)
            finally:
                self._slots.release()
        except Exception as exc:  # noqa: BLE001 - unexpected failures must not kill the process
            self._mark_error(job_id, str(exc))
        finally:
            with self._cancel_lock:
                self._cancel.pop(job_id, None)
            # The held upload is no longer needed; drop it from memory.
            job = self._repo.get(job_id)
            if job is not None:
                self._uploads.release(job.file_id)

    def _transcribe(self, job: Job, event: threading.Event | None, started: float) -> None:
        backend = self._backend_factory(job.model_id)
        audio = self._uploads.get(job.file_id)

        def progress_cb(frac: float, stage: str) -> None:
            current = self._repo.get(job.id)
            if current is None:
                return
            current.record_progress(frac, stage)
            # Throttle writes: persist every ~5% and on completion.
            if int(frac * 100) % 5 == 0 or frac >= 1.0:
                self._repo.update(current)

        result = backend.transcribe(
            audio.payload,
            fallback_name=job.filename,
            progress_cb=progress_cb,
            cancel_event=event,
        )
        job = self._repo.get(job.id)
        if job is None:
            return
        finished = job.finish(
            {
                "text": result.text,
                "segments": result.segments,
                "name": result.name,
                "outputs": result.outputs,
            }
        )
        if finished:
            job.speed = round(time.time() - started, 2)
        self._repo.update(job)

    def _mark_error(self, job_id: str, message: str) -> None:
        job = self._repo.get(job_id)
        if job and not job.status.is_terminal:
            job.fail(message)
            self._repo.update(job)

    # -- housekeeping --------------------------------------------------------
    def delete_job(self, job_id: str) -> None:
        job = self._repo.get_required(job_id)
        if job.status.is_active:
            event = self._cancel_event(job_id)
            if event:
                event.set()
        self._repo.remove(job_id)
        self._uploads.release(job.file_id)
