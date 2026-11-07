"""Transcription job — the central aggregate.

A :class:`Job` is a dataclass (immutable-ish, value-object-ish) plus a tiny
state machine in :class:`JobStatus`. It deliberately knows nothing about HTTP,
MongoDB or the engine — those live in their own layers and only *use* this
type. That separation is what keeps the SOLID seams clean:

* Single Responsibility — the type holds job state + transitions, nothing else.
* Open/Closed — adding a new terminal state means adding one enum member and
  one rule to ``next_statuses``; no existing call site changes.
* Dependency Inversion — repositories and services program against this
  abstraction, not against storage or the engine.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping

from ..errors import ValidationError


class JobStatus(str, Enum):
    """Lifecycle of a transcription job.

    Terminal states (done / error / cancelled) have no outgoing transitions.
    """

    QUEUED = "queued"
    RUNNING = "running"
    CANCELLING = "cancelling"
    DONE = "done"
    ERROR = "error"
    CANCELLED = "cancelled"

    @property
    def is_active(self) -> bool:
        """True while the job still occupies a worker or is winding down."""
        return self in (
            JobStatus.QUEUED,
            JobStatus.RUNNING,
            JobStatus.CANCELLING,
        )

    @property
    def is_terminal(self) -> bool:
        return self in (JobStatus.DONE, JobStatus.ERROR, JobStatus.CANCELLED)

    def can_transition_to(self, target: "JobStatus") -> bool:
        """The single source of truth for legal state transitions."""
        rules: dict[JobStatus, tuple[JobStatus, ...]] = {
            JobStatus.QUEUED: (JobStatus.RUNNING, JobStatus.CANCELLING, JobStatus.ERROR),
            JobStatus.RUNNING: (JobStatus.CANCELLING, JobStatus.DONE, JobStatus.ERROR),
            JobStatus.CANCELLING: (JobStatus.CANCELLED, JobStatus.ERROR),
            JobStatus.DONE: (),
            JobStatus.ERROR: (),
            JobStatus.CANCELLED: (),
        }
        return target in rules[self.value]


@dataclass(frozen=True)
class Segment:
    """One timed utterance of the transcript."""

    start: float
    end: float
    text: str

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Segment":
        return cls(
            start=float(data.get("start", 0.0)),
            end=float(data.get("end", 0.0)),
            text=str(data.get("text", "")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {"start": self.start, "end": self.end, "text": self.text}


@dataclass
class Job:
    """A single transcription request and its result.

    Mutable on purpose: the worker updates progress in place while running.
    Mutations are meant to go through the provided helpers so the invariants
    (terminal states are stable, progress stays in [0, 1]) hold.
    """

    id: str
    file_id: str
    filename: str
    size: int
    model_id: str
    model: str
    device: str
    created: str
    lang: str | None = None
    status: JobStatus = JobStatus.QUEUED
    progress: float = 0.0
    stage: str = "queued"
    speed: float | None = None
    eta: float | None = None
    duration: float | None = None
    text: str | None = None
    segments: list[Segment] = field(default_factory=list)
    # Rendered transcript in each format (txt/srt/vtt/json), stored in MongoDB.
    # Keys are the format names; values are the full file contents as strings.
    outputs: dict[str, str] = field(default_factory=dict)
    error: str | None = None

    # --- state machine ------------------------------------------------------
    def transition(self, status: JobStatus, **fields: Any) -> None:
        """Move to ``status`` if legal, applying any extra field updates.

        Raises :class:`ValidationError` on an illegal transition so a bug in a
        worker cannot silently corrupt a job into an impossible state.
        """
        current = self.status
        if not current.can_transition_to(status):
            raise ValidationError(
                f"illegal job transition {current.value} -> {status.value}"
            )
        self.status = status
        for key, value in fields.items():
            if not hasattr(self, key):
                raise ValidationError(f"unknown job field: {key}")
            setattr(self, key, value)

    def record_progress(self, progress: float, stage: str, now: float | None = None) -> None:
        """Update live progress. ``now`` is an optional wall-clock timestamp
        used to derive ``speed`` (realtime factor) and ``eta``."""
        self.progress = min(1.0, max(0.0, progress))
        self.stage = stage
        stamp = now if now is not None else time.time()
        if self.speed is None:
            self._started = stamp
        elapsed = stamp - getattr(self, "_started", stamp)
        if progress > 0:
            self.speed = round(elapsed / progress, 2)
        if self.duration:
            self.eta = round(self.duration * (1.0 - progress))

    def finish(self, result: Mapping[str, Any]) -> bool:
        """Apply a successful engine result and move to DONE.

        Returns ``True`` if the job reached DONE. Returns ``False`` if a cancel
        is in flight (the job is in ``CANCELLING`` state) and the transition to
        DONE is not legal — the caller should let the worker's cancel check
        finalise the job as ``CANCELLED``.
        """
        segments = [
            Segment(
                start=float(s.get("start", 0.0)),
                end=float(s.get("end", 0.0)),
                text=str(s.get("text", "")),
            )
            for s in result.get("segments", [])
        ]
        self.text = result.get("text")
        self.segments = segments
        self.outputs = dict(result.get("outputs", {}))
        if result.get("name"):
            self.name = result["name"]
        if not self.status.can_transition_to(JobStatus.DONE):
            # A cancel is in flight; do not override the CANCELLING state.
            return False
        self.transition(
            JobStatus.DONE,
            progress=1.0,
            stage="done",
        )
        return True

    def fail(self, error: str, cancelled: bool = False) -> None:
        """Move to a terminal failure state."""
        self.error = None if cancelled else error
        self.transition(
            JobStatus.CANCELLED if cancelled else JobStatus.ERROR,
            stage="cancelled" if cancelled else "error",
        )

    # --- (de)serialization --------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        """JSON-safe mapping for the HTTP API and file storage."""
        return {
            "id": self.id,
            "file_id": self.file_id,
            "filename": self.filename,
            "size": self.size,
            "model": self.model,
            "model_id": self.model_id,
            "device": self.device,
            "status": self.status.value,
            "progress": self.progress,
            "stage": self.stage,
            "speed": self.speed,
            "eta": self.eta,
            "duration": self.duration,
            "created": self.created,
            "lang": self.lang,
            "text": self.text,
            "segments": [s.to_dict() for s in self.segments],
            "name": getattr(self, "name", None) or self.filename,
            "outputs": self.outputs,
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Job":
        job = cls(
            id=data["id"],
            file_id=data.get("file_id", ""),
            filename=data.get("filename", ""),
            size=int(data.get("size", 0)),
            model_id=data.get("model_id", ""),
            model=data.get("model", ""),
            device=data.get("device", ""),
            created=data.get("created", ""),
            lang=data.get("lang"),
            status=JobStatus(data.get("status", "queued")),
            progress=float(data.get("progress", 0.0)),
            stage=data.get("stage", "queued"),
            speed=data.get("speed"),
            eta=data.get("eta"),
            duration=data.get("duration"),
            text=data.get("text"),
            segments=[Segment.from_dict(s) for s in data.get("segments", []) or []],
            outputs=dict(data.get("outputs", {}) or {}),
            error=data.get("error"),
        )
        if data.get("name"):
            job.name = data["name"]
        return job

    def progress_snapshot(self) -> dict[str, Any]:
        """Only the fields the live progress bar needs (cheap to poll)."""
        return {
            "id": self.id,
            "status": self.status.value,
            "progress": self.progress,
            "stage": self.stage,
            "speed": self.speed,
            "eta": self.eta,
            "name": getattr(self, "name", None) or self.filename,
            "filename": self.filename,
        }
