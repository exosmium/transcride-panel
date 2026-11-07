"""Mock backend — deterministic preview without any MLX weights.

Useful for local development and tests when no models are downloaded: it
produces a stable transcript from the audio duration so the full pipeline
(upload -> job -> progress -> outputs -> history) can be exercised end to end.

The mock overrides :meth:`transcribe` entirely so it never touches FFmpeg or
numpy — it just estimates a duration from the payload size and returns a
deterministic transcript.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable, Mapping

from ..base import BaseBackend, TranscribeResult
from ..helpers import (
    render_json,
    render_srt,
    render_txt,
    render_vtt,
)

ProgressCb = Callable[[float, str], None]


class MockBackend(BaseBackend):
    family = "mock"

    def available(self) -> tuple[bool, str | None]:
        return True, None

    def load(self) -> None:
        return None

    def _chunk_plan(self, total_samples: int, sr: int) -> list[tuple[int, int]]:
        # One chunk for the whole file so progress is simple and stable.
        return [(0, total_samples)] if total_samples > 0 else []

    def transcribe_chunk(self, arr: Any, t_off: float, cancel_event) -> dict[str, Any]:
        seconds = len(arr) / self.sample_rate
        text = f"[mock transcript] {seconds:.1f}s of audio processed."
        return {
            "text": text,
            "segments": [{"start": t_off, "end": t_off + seconds, "text": text}],
            "words": [{"word": "mock", "start": t_off, "end": t_off + 0.5}],
        }

    def transcribe(
        self,
        audio: bytes,
        *,
        fallback_name: str = "",
        progress_cb: ProgressCb | None = None,
        cancel_event=None,
    ) -> TranscribeResult:
        """Deterministic mock: no FFmpeg, no MLX. Estimates duration from the
        payload byte count (assuming 16 kHz mono float32 = 4 bytes/sample)."""
        t0 = time.time()

        self._emit(progress_cb, cancel_event, 0.02, "decoding audio")

        # Estimate seconds: bytes / (4 bytes per float32 sample) / 16000 Hz
        seconds = len(audio) / 4 / self.sample_rate if audio else 0.0
        # Clamp to a sane range so the mock always produces meaningful output.
        seconds = max(0.5, min(seconds, 60.0))

        self._emit(progress_cb, cancel_event, 0.50, "transcribing 1/1")

        text = f"[mock transcript] {seconds:.1f}s of audio processed."
        segments = [{"start": 0.0, "end": round(seconds, 3), "text": text}]
        words = [{"word": "mock", "start": 0.0, "end": round(seconds / 2, 3)}]

        elapsed = time.time() - t0
        outputs = {
            "txt": render_txt(text),
            "srt": render_srt(segments),
            "vtt": render_vtt(segments),
            "json": render_json(text, segments, elapsed),
        }

        self._emit(progress_cb, cancel_event, 1.0, "done")
        return TranscribeResult(
            text=text,
            segments=segments,
            words=words,
            name=fallback_name or "audio",
            outputs=outputs,
            seconds=round(seconds, 2),
        )
