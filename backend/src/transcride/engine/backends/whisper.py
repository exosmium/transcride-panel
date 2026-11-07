"""Whisper (LATE / turbo) via mlx-whisper.

Highest Latvian accuracy. The model is loaded lazily and warmed once; chunks
are fixed-size and non-overlapping (Whisper handles boundaries internally).
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

from ..base import BaseBackend
from ..helpers import TranscriptionError


class WhisperBackend(BaseBackend):
    family = "whisper"

    def __init__(self, model_id: str, model_dir: Path, params: dict[str, Any]) -> None:
        super().__init__(model_id, model_dir, params)
        try:
            import mlx_whisper  # type: ignore
        except ImportError:  # pragma: no cover
            mlx_whisper = None
        self._mlx_whisper = mlx_whisper

    def available(self) -> tuple[bool, str | None]:
        if self._mlx_whisper is None:
            return False, "mlx-whisper not installed"
        has_weights = (self.model_dir / "weights.safetensors").exists() or (
            self.model_dir / "model.safetensors"
        ).exists()
        if not has_weights:
            return False, f"weights not found at {self.model_dir}"
        return True, None

    def load(self) -> None:
        if self._mlx_whisper is None:
            raise TranscriptionError("mlx-whisper is not installed")
        import numpy as np

        chunk_s = float(self.params.get("chunk_s", 30.0))
        try:
            self._mlx_whisper.transcribe(
                np.zeros(int(chunk_s * self.sample_rate), dtype=np.float32),
                path_or_hf_repo=str(self.model_dir),
                language=self.params.get("language", "auto"),
                verbose=None,
                fp16=bool(self.params.get("fp16", True)),
            )
        except Exception:  # noqa: BLE001 - warming still populates the cache
            pass

    def _is_hallucination(self, text: str) -> bool:
        if not text:
            return False
        words = text.split()
        if len(words) >= 4:
            top, n = Counter(words).most_common(1)[0]
            if n / len(words) >= float(self.params.get("rep_ratio", 0.6)):
                return True
        return False

    def transcribe_chunk(self, arr: Any, t_off: float, cancel_event) -> dict[str, Any]:
        import numpy as np

        rms = float(np.sqrt(np.mean(np.square(arr))))
        if rms < float(self.params.get("rms_floor", 0.006)):
            return {"text": "", "segments": [], "words": []}

        res = self._mlx_whisper.transcribe(
            arr,
            path_or_hf_repo=str(self.model_dir),
            language=self.params.get("language", "auto"),
            task="transcribe",
            word_timestamps=True,
            verbose=None,
            fp16=bool(self.params.get("fp16", True)),
            no_speech_threshold=float(self.params.get("no_speech_threshold", 0.6)),
            compression_ratio_threshold=float(self.params.get("compression_ratio_threshold", 2.4)),
            logprob_threshold=float(self.params.get("logprob_threshold", -1.0)),
            hallucination_silence_threshold=float(self.params.get("hallucination_silence_threshold", 2.0)),
        )
        full_text = (res.get("text") or "").strip()
        if self._is_hallucination(full_text):
            return {"text": "", "segments": [], "words": []}

        segments, words = [], []
        for s in res.get("segments", []):
            txt = (s.get("text") or "").strip()
            if not txt:
                continue
            segments.append(
                {
                    "start": round(float(s.get("start", 0.0)), 3),
                    "end": round(float(s.get("end", 0.0)), 3),
                    "text": txt,
                }
            )
            if not words and s.get("words"):
                words = [
                    {
                        "word": (w.get("word") or "").strip(),
                        "start": float(w.get("start", 0.0)),
                        "end": float(w.get("end", 0.0)),
                    }
                    for w in s["words"]
                    if (w.get("word") or "").strip()
                ]
        return {"text": full_text, "segments": segments, "words": words}
