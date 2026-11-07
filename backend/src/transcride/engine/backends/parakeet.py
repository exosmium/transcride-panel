"""Parakeet-TDT 0.6B v3 via parakeet-mlx.

Very fast, 25 European languages. Chunks are large with an overlap so token
boundaries stitch cleanly; the overlap is handled by re-emitting only the
new (non-overlapping) part of each chunk.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..base import BaseBackend
from ..helpers import TranscriptionError


class ParakeetBackend(BaseBackend):
    family = "parakeet"

    def __init__(self, model_id: str, model_dir: Path, params: dict[str, Any]) -> None:
        super().__init__(model_id, model_dir, params)
        try:
            from parakeet_mlx import from_pretrained as _pq  # type: ignore
        except ImportError:  # pragma: no cover
            _pq = None
        self._pq = _pq
        self._model: Any = None

    @property
    def sample_rate(self) -> int:
        # Parakeet's feature extractor runs at its own rate; fall back to 16k
        # for the decode step, the engine re-samples internally.
        if self._model is not None:
            try:
                return int(self._model.preprocessor_config.sample_rate)
            except Exception:  # noqa: BLE001
                pass
        from ..helpers import AUDIO_SAMPLE_RATE

        return AUDIO_SAMPLE_RATE

    def available(self) -> tuple[bool, str | None]:
        if self._pq is None:
            return False, "parakeet-mlx not installed"
        if not (self.model_dir / "model.safetensors").exists():
            return False, f"weights not found at {self.model_dir}"
        return True, None

    def load(self) -> None:
        if self._pq is None:
            raise TranscriptionError("parakeet-mlx is not installed")
        use_path = str(self.model_dir) if (self.model_dir / "model.safetensors").exists() else (
            self.params.get("model_repo") or str(self.model_dir)
        )
        self._model = self._pq(use_path)
        try:  # warm the MLX command queue + JIT with a tiny silent clip
            import numpy as _np
            import mlx.core as _mx  # type: ignore
            from parakeet_mlx.audio import get_logmel  # type: ignore

            sr = self.sample_rate
            sil = _np.zeros(int(sr), dtype=_np.float32)
            mel = get_logmel(_mx.array(sil), self._model.preprocessor_config)
            self._model.generate(mel)
        except Exception:  # noqa: BLE001 - warming is best-effort
            pass

    def _chunk_plan(self, total_samples: int, sr: int) -> list[tuple[int, int]]:
        chunk_s = float(self.params.get("chunk_s", 60.0))
        overlap_s = float(self.params.get("overlap_s", 15.0))
        chunk = int(chunk_s * sr)
        hop = int((chunk_s - overlap_s) * sr)
        plan: list[tuple[int, int]] = []
        for start in range(0, total_samples, hop):
            end = min(start + chunk, total_samples)
            if end - start < chunk:  # only emit the tail of the last chunk
                plan.append((start, end))
                break
            plan.append((start, end))
        return plan

    def transcribe_chunk(self, arr: Any, t_off: float, cancel_event) -> dict[str, Any]:
        from parakeet_mlx.audio import get_logmel  # type: ignore
        import mlx.core as mx  # type: ignore

        if self._model is None:
            raise TranscriptionError("parakeet model not loaded")
        mel = get_logmel(mx.array(arr), self._model.preprocessor_config)
        result = self._model.generate(mel)[0]
        segments, words = [], []
        for sent in result.sentences:
            txt = (sent.text or "").strip()
            if not txt:
                continue
            segments.append(
                {
                    "start": round(t_off + float(sent.start), 3),
                    "end": round(t_off + float(sent.end), 3),
                    "text": txt,
                }
            )
            if not words and sent.tokens:
                words = [
                    {
                        "word": (tok.text or "").strip(),
                        "start": round(t_off + float(tok.start), 3),
                        "end": round(t_off + float(tok.end), 3),
                    }
                    for tok in sent.tokens
                    if (tok.text or "").strip()
                ]
        return {"text": (result.text or "").strip(), "segments": segments, "words": words}
