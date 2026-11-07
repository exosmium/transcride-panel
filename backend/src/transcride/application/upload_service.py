"""Uploaded-audio storage — *in memory only*.

The panel keeps no on-disk files: uploaded audio is held in a short-lived
in-memory map (audio bytes + metadata) and discarded as soon as its job
finishes. Transcripts are returned by the engine as text and persisted in
MongoDB, so there is nothing to write to a ``userdata/`` tree of any kind.

The upload is decoupled from HTTP (which parses the multipart body into
``(payload, filename)``) so it is trivially testable, and it only exposes a
:class:`UploadStore` contract the job service programs against.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass

from ..errors import UploadError, NotFoundError


@dataclass(frozen=True)
class UploadedAudio:
    """A held upload: its bytes plus the metadata a job needs."""

    file_id: str
    filename: str
    size: int
    payload: bytes


class UploadStore:
    """Short-lived in-memory store of uploaded audio.

    Entries are keyed by ``file_id`` and deleted when the job that consumed
    them reaches a terminal state (see :meth:`release`). The store is guarded
    by a lock because uploads arrive over HTTP while jobs are drained on
    worker threads.
    """

    def __init__(self) -> None:
        self._items: dict[str, UploadedAudio] = {}
        self._lock = threading.Lock()

    def save(self, payload: bytes, filename: str) -> UploadedAudio:
        if not payload:
            raise UploadError("empty upload")
        import uuid

        filename = filename or "audio"
        file_id = uuid.uuid4().hex[:16]
        with self._lock:
            self._items[file_id] = UploadedAudio(
                file_id=file_id,
                filename=filename,
                size=len(payload),
                payload=payload,
            )
        return self._items[file_id]

    def get(self, file_id: str) -> UploadedAudio:
        with self._lock:
            item = self._items.get(file_id)
        if item is None:
            raise NotFoundError("file_id not found")
        return item

    def release(self, file_id: str) -> None:
        """Drop a held upload once its job is done (memory hygiene)."""
        with self._lock:
            self._items.pop(file_id, None)


class UploadService:
    """Use case: accept an uploaded audio file and hold it in memory."""

    def __init__(self, store: UploadStore) -> None:
        self._store = store

    def save(self, payload: bytes, filename: str) -> UploadedAudio:
        return self._store.save(payload, filename)
