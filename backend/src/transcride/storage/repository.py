"""The persistence abstraction (interface).

Lives in its own module (not the package ``__init__``) so concrete repositories
can import the ABC without a circular import. Only the contract and a shared
helper live here — no driver imports.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from ..model import Job, JobStatus


class JobRepository(ABC):
    """Persistence contract for transcription jobs."""

    @abstractmethod
    def add(self, job: Job) -> None:
        """Create a new job (it must not already exist)."""

    @abstractmethod
    def update(self, job: Job) -> None:
        """Persist the current state of a job (upsert)."""

    @abstractmethod
    def get(self, job_id: str) -> Job | None:
        """Return the job or None."""

    @abstractmethod
    def list(self) -> list[Job]:
        """All jobs, most recently created first."""

    @abstractmethod
    def remove(self, job_id: str) -> bool:
        """Delete a job; return True if it existed."""

    @abstractmethod
    def active(self) -> list[Job]:
        """Jobs still in a non-terminal state (queued/running/cancelling)."""

    @abstractmethod
    def recover_inflight(self) -> int:
        """Mark jobs that died mid-run as errored. Returns count recovered."""


def _inflight_to_error(job: Job) -> Job:
    if job.status in (JobStatus.QUEUED, JobStatus.RUNNING, JobStatus.CANCELLING):
        job.status = JobStatus.ERROR
        job.stage = "error"
        job.error = "interrupted by server restart"
    return job
