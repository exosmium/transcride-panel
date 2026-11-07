"""The engine abstraction.

:class:`BaseBackend` is the seam the rest of the app programs against
(Dependency Inversion). A concrete engine only has to implement
:meth:`available`, :meth:`load` and :meth:`transcribe`. Everything around the
model call — progress reporting, cancellation, output writing, error mapping —
is shared behaviour provided by the base class so engines stay small.
"""
from __future__ import annotations

import time
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from ..errors import CancelledError, TranscriptionError
from .helpers import (
    decode_to_16k_mono,
    make_display_name,
    render_json,
    render_srt,
    render_txt,
    render_vtt,
)

ProgressCb = Callable[[float, str], None]


@dataclass(frozen=True)
class TranscribeResult:
    """Engine-agnostic result shape every backend returns.

    This is the contract between the engine layer and the job service. Keeping
    it a small frozen dataclass (rather than a raw dict) means a typo in a
    backend is caught at construction, and the job service has one stable type
    to consume.
    """

    text: str
    segments: list[dict[str, Any]] = field(default_factory=list)
    words: list[dict[str, Any]] = field(default_factory=list)
    name: str = ""
    outputs: dict[str, str] = field(default_factory=dict)
    seconds: float = 0.0


class BaseBackend(ABC):
    """One transcription engine family (e.g. Whisper, Parakeet).

    An instance is configured by a discovered model (``ModelInfo`` from the
    ``models/`` directory), so the same class can serve many concrete models
    with different weights / parameters — this is what makes the model list
    plug-and-play and trivially extendable.
    """

    family: str = "base"

    def __init__(self, model_id: str, model_dir: Path, params: Mapping[str, Any]) -> None:
        self.model_id = model_id
        self.model_dir = model_dir
        self.params: dict[str, Any] = dict(params)
        self._loaded = False
        self._lock = threading.Lock()

    # -- to be implemented by subclasses ------------------------------------
    @abstractmethod
    def available(self) -> tuple[bool, str | None]:
        """Return (usable, reason). Cheap, no model load.

        The reason is surfaced to the UI when a model is unavailable so a user
        knows what to do (e.g. "weights not found").
        """

    @abstractmethod
    def load(self) -> None:
        """Load / warm the model. Must be idempotent and thread-safe."""

    @abstractmethod
    def transcribe_chunk(self, arr: Any, t_off: float, cancel_event: threading.Event) -> dict[str, Any]:
        """Run one chunk through the model. Returns {text, segments, words}
        with absolute times (offset by ``t_off`` seconds)."""

    # -- shared orchestration ----------------------------------------------
    @property
    def sample_rate(self) -> int:
        from .helpers import AUDIO_SAMPLE_RATE

        return AUDIO_SAMPLE_RATE

    def _check_cancel(self, cancel_event: threading.Event | None) -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError("cancelled")

    def _emit(self, progress_cb: ProgressCb | None, cancel_event: threading.Event | None, frac: float, stage: str) -> None:
        self._check_cancel(cancel_event)
        if progress_cb:
            progress_cb(min(1.0, max(0.0, frac)), stage)

    def transcribe(
        self,
        audio: bytes,
        *,
        fallback_name: str = "",
        progress_cb: ProgressCb | None = None,
        cancel_event: threading.Event | None = None,
    ) -> TranscribeResult:
        """Template method: decode -> chunk -> transcribe -> render outputs.

        Runs entirely in memory: the audio arrives as raw ``bytes`` (the upload
        is never written to disk) and the transcript is returned as text. The
        caller persists the result (in MongoDB) — the engine writes no files.
        Concrete engines only customise chunking by overriding
        :meth:`_chunk_plan` (which yields (start, end) sample ranges) and
        :meth:`transcribe_chunk`. This keeps the progress/cancel/output logic
        in one place.
        """
        with self._lock:
            if not self._loaded:
                self.load()
                self._loaded = True

        self._emit(progress_cb, cancel_event, 0.02, "decoding audio")
        raw = decode_to_16k_mono(audio)
        import numpy as np

        audio = np.frombuffer(raw, dtype=np.float32)
        total = audio.size
        self._emit(progress_cb, cancel_event, 0.10, "decoding audio")

        sr = self.sample_rate
        all_segments: list[dict[str, Any]] = []
        name_words: list[dict[str, Any]] = []
        t0 = time.time()
        plan = list(self._chunk_plan(total, sr))
        n_chunks = max(1, len(plan))

        for i, (start, end) in enumerate(plan):
            self._check_cancel(cancel_event)
            chunk = audio[start:end]
            if chunk.size == 0:
                break
            t_off = start / sr
            res = self.transcribe_chunk(chunk, t_off, cancel_event)
            if res.get("segments"):
                for seg in res["segments"]:
                    all_segments.append(
                        {
                            "start": round(t_off + float(seg["start"]), 3),
                            "end": round(t_off + float(seg["end"]), 3),
                            "text": seg["text"],
                        }
                    )
                if not name_words and res.get("words"):
                    name_words = res["words"]
            else:
                all_segments.append({"start": round(t_off, 3), "end": round(end / sr, 3), "text": ""})
            self._emit(progress_cb, cancel_event, 0.10 + 0.85 * ((i + 1) / n_chunks), f"transcribing {i + 1}/{n_chunks}")

        self._emit(progress_cb, cancel_event, 0.96, "rendering outputs")
        seconds = time.time() - t0
        full_text = " ".join(s["text"] for s in all_segments if s["text"]).strip()
        name = make_display_name(name_words, [s for s in all_segments if s["text"]], fallback_name)
        outputs = {
            "txt": render_txt(full_text),
            "srt": render_srt(all_segments),
            "vtt": render_vtt(all_segments),
            "json": render_json(full_text, all_segments, seconds),
        }
        self._emit(progress_cb, cancel_event, 1.0, "done")
        return TranscribeResult(
            text=full_text,
            segments=all_segments,
            words=name_words,
            name=name,
            outputs=outputs,
            seconds=round(seconds, 2),
        )

    def _chunk_plan(self, total_samples: int, sr: int) -> list[tuple[int, int]]:
        """Default: fixed-size non-overlapping chunks. Engines with chunk
        stitching (Parakeet) override this to add overlap."""
        chunk = int(self.params.get("chunk_s", 30.0) * sr)
        return [(s, min(s + chunk, total_samples)) for s in range(0, total_samples, chunk)]
