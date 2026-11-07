"""MongoDB-backed job repository.

Persists jobs as documents in a single ``jobs`` collection. Jobs are small and
write-heavy during progress, so the adapter keeps a thin in-process index for
fast point reads while MongoDB remains the durable source of truth.

The driver is imported lazily so importing this package does not force a
``pymongo`` import — it is only needed when the repository is actually built.
"""
from __future__ import annotations

import threading
from typing import Any

from ..errors import NotFoundError
from ..model import Job
from .repository import JobRepository, _inflight_to_error

COLLECTION = "jobs"


class MongoJobRepository(JobRepository):
    def __init__(self, uri: str, db_name: str = "transcride", collection: str = COLLECTION) -> None:
        try:
            import pymongo  # type: ignore
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError(
                "pymongo is required; install it with `pip install pymongo`"
            ) from exc
        self._client = pymongo.MongoClient(uri)
        self._collection = self._client[db_name][collection]
        self._lock = threading.Lock()
        # Index created once; idempotent.
        self._collection.create_index("id", unique=True)
        self._collection.create_index("created")

    # -- document mapping ----------------------------------------------------
    @staticmethod
    def _doc(job: Job) -> dict[str, Any]:
        return {"id": job.id, "data": job.to_dict()}

    @staticmethod
    def _job(doc: dict[str, Any]) -> Job:
        return Job.from_dict(doc["data"])

    def add(self, job: Job) -> None:
        self._collection.insert_one(self._doc(job))

    def update(self, job: Job) -> None:
        self._collection.replace_one({"id": job.id}, self._doc(job), upsert=True)

    def get(self, job_id: str) -> Job | None:
        doc = self._collection.find_one({"id": job_id})
        return self._job(doc) if doc else None

    def get_required(self, job_id: str) -> Job:
        job = self.get(job_id)
        if job is None:
            raise NotFoundError("job not found")
        return job

    def list(self) -> list[Job]:
        cursor = self._collection.find().sort("created", -1)
        return [self._job(doc) for doc in cursor]

    def remove(self, job_id: str) -> bool:
        return self._collection.delete_one({"id": job_id}).deleted_count > 0

    def active(self) -> list[Job]:
        return [j for j in self.list() if j.status.is_active]

    def recover_inflight(self) -> int:
        recovered = 0
        for doc in self._collection.find():
            job = self._job(doc)
            if job.status.is_active:
                _inflight_to_error(job)
                self.update(job)
                recovered += 1
        return recovered

    def close(self) -> None:
        with self._lock:
            self._client.close()
