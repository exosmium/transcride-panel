"""Composition root — the only place concrete classes are assembled.

Everything else in the codebase depends on abstractions. The container is the
single point where :class:`Settings`, the engine :class:`EngineRegistry`, the
storage adapter and the application services are wired together. This is the
practical heart of Dependency Inversion:

* The job service receives a :class:`JobRepository` (MongoDB) and a backend
  factory, not concrete classes.
* The :class:`UploadStore` is in-memory — uploads are never written to disk.

Because the wiring lives in one small module, the rest of the app is unaware
of the concrete storage choice.
"""
from __future__ import annotations

from dataclasses import dataclass

from .application import JobService, UploadService
from .application.upload_service import UploadStore
from .config import Settings, load_settings
from .engine import EngineRegistry, build_catalog
from .model.models import ModelCatalog
from .storage import JobRepository
from .storage.mongo_repository import MongoJobRepository


@dataclass
class Container:
    """Holds the assembled singletons for the running application."""

    settings: Settings
    catalog: ModelCatalog
    repository: JobRepository
    jobs: JobService
    uploads: UploadService
    app: object | None = None

    def close(self) -> None:
        closer = getattr(self.repository, "close", None)
        if closer:
            closer()


def build_container(settings: Settings | None = None) -> Container:
    """Assemble the application. Called once at startup (and in each test)."""
    settings = settings or load_settings()

    registry = EngineRegistry()
    # Plug-and-play: models are discovered purely from the `models/` directory —
    # drop weights in and they appear, no configuration file.
    catalog = build_catalog(
        registry,
        models_root=settings.models_dir,
        default_override=settings.default_model or None,
    )

    repository = MongoJobRepository(settings.mongodb_uri, settings.mongodb_name)
    recovered = repository.recover_inflight()
    if recovered:
        print(f"[transcride] recovered {recovered} interrupted job(s)")

    upload_store = UploadStore()

    def backend_factory(model_id: str):
        model = catalog.get(model_id)
        # Each discovered model id is the folder name under `models/`.
        model_dir = settings.models_dir / model.id
        return registry.create(model.backend, model_id, model_dir, dict(model.params))

    jobs = JobService(
        settings=settings,
        repository=repository,
        catalog=catalog,
        backend_factory=backend_factory,
        upload_store=upload_store,
        concurrency=1,
    )
    uploads = UploadService(upload_store)

    return Container(
        settings=settings,
        catalog=catalog,
        repository=repository,
        jobs=jobs,
        uploads=uploads,
    )
