"""Transcription engine — a small model registry with pluggable backends.

Two backends, both on Apple-Silicon MLX:

  * "whisper"   — the Latvian fine-tuned Whisper large-v3 ("LATE") via
    mlx-whisper. Highest Latvian accuracy (~3% WER). Slower (~9× realtime).
  * "parakeet"  — NVIDIA Parakeet-TDT 0.6B v3 (25 European languages incl.
    Latvian) via parakeet-mlx. Much faster; lower Latvian WER than LATE.

Each backend exposes the same ``transcribe(audio_path, *, out_prefix,
progress_cb, cancel_event)`` interface and returns the same shape:
``{text, segments, seconds, name, outputs}``. The rest of the app is
backend-agnostic; the UI picks the model via the /api/models list.
"""
from __future__ import annotations

import json
import time
import threading
import numpy as np
from pathlib import Path

from . import config

try:
    import mlx_whisper
except ImportError:  # pragma: no cover
    mlx_whisper = None

try:
    import mlx.core as mx
    from parakeet_mlx import from_pretrained as _pq_from_pretrained
except ImportError:  # pragma: no cover
    mx = None
    _pq_from_pretrained = None

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------
class TranscribeError(RuntimeError):
    pass


def _decode_to_16k_mono(path: Path) -> np.ndarray:
    """Decode any audio/video file to a 16 kHz mono float32 numpy array via
    ffmpeg. Surfaces corrupt/invalid files early instead of mid-transcription."""
    import subprocess
    cmd = [
        "ffmpeg", "-v", "error", "-i", str(path),
        "-ac", "1", "-ar", "16000", "-f", "f32le", "-",
    ]
    try:
        raw = subprocess.check_output(cmd, stderr=subprocess.PIPE)
    except subprocess.CalledProcessError as e:
        err = (e.stderr or b"").decode(errors="ignore").strip()
        raise TranscribeError(f"could not decode audio: {err[:300]}") from e
    arr = np.frombuffer(raw, dtype=np.float32)
    if arr.size == 0:
        raise TranscribeError("audio decoded to zero samples (empty or corrupt file)")
    return arr


def _srt_ts(t: float) -> str:
    ms = int(round(t * 1000)); h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000); s, ms = divmod(ms, 1_000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _vtt_ts(t: float) -> str:
    ms = int(round(t * 1000)); h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000); s, ms = divmod(ms, 1_000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def _make_name(name_words: list[dict], fallback_segments: list[dict],
               fallback_stem: str) -> str:
    """Display name: first few words of actual speech. Each word is stripped
    (some tokenizers emit a leading space per word)."""
    if name_words:
        name = " ".join(w["word"] for w in name_words[:5]).strip()
        if len(name) > 60:
            name = name[:57] + "…"
        if name:
            return name
    if fallback_segments:
        words = fallback_segments[0]["text"].split()
        if len(words) >= 2:
            name = " ".join(words[:5]).strip()
            if len(name) > 60:
                name = name[:57] + "…"
            return name
    return fallback_stem


def _write_outputs(out_prefix: Path, full_text: str, all_segments: list[dict],
                   seconds: float) -> dict:
    """Write txt/srt/vtt/json next to out_prefix. Returns the outputs map."""
    sub_segments = [s for s in all_segments if s["text"]]
    txt = out_prefix.with_suffix(".txt")
    srt = out_prefix.with_suffix(".srt")
    vtt = out_prefix.with_suffix(".vtt")
    jsn = out_prefix.with_suffix(".json")

    txt.write_text(full_text + "\n", encoding="utf-8")
    with open(srt, "w", encoding="utf-8") as f:
        for i, seg in enumerate(sub_segments, 1):
            f.write(f"{i}\n{_srt_ts(seg['start'])} --> {_srt_ts(seg['end'])}\n{seg['text']}\n\n")
    with open(vtt, "w", encoding="utf-8") as f:
        f.write("WEBVTT\n\n")
        for seg in sub_segments:
            f.write(f"{_vtt_ts(seg['start'])} --> {_vtt_ts(seg['end'])}\n{seg['text']}\n\n")
    jsn.write_text(
        json.dumps({"text": full_text, "segments": all_segments,
                    "seconds": round(seconds, 2)}, indent=2),
        encoding="utf-8",
    )
    return {"txt": str(txt), "srt": str(srt), "vtt": str(vtt), "json": str(jsn)}


def _check_cancel(cancel_event) -> None:
    """Raise TranscribeError('cancelled') if the cancel event is set. Called
    between chunks (MLX ops run inline on the worker thread and can't be
    interrupted mid-op, so between-chunk checks are the reliable cancel point)."""
    if cancel_event is not None and cancel_event.is_set():
        raise TranscribeError("cancelled")


# ===========================================================================
# Backend 1 — Whisper (LATE) via mlx-whisper
# ===========================================================================
class WhisperBackend:
    id = "whisper"
    label = "Whisper large-v3 (lv) · LATE"
    device = "mlx"
    tagline = "Latvian speech recognition with Whisper large-v3."

    def __init__(self):
        self.model_dir = config.MODELS_DIR / "mlx--whisper-large-v3-lv-late-cv19"
        self.lang = "lv"
        self.chunk_s = 30
        self._rms_floor = 0.006
        self._rep_ratio = 0.6
        self._loaded = False

    def available(self) -> bool:
        if mlx_whisper is None:
            return False
        return (
            (self.model_dir / "weights.safetensors").exists()
            or (self.model_dir / "model.safetensors").exists()
        )

    def load(self) -> None:
        if self._loaded:
            return
        if not (self.model_dir / "weights.safetensors").exists() \
                and not (self.model_dir / "model.safetensors").exists():
            raise TranscribeError(
                f"Whisper model not found at {self.model_dir}. Download with: "
                "hf download mlx-community/whisper-large-v3-lv-late-cv19 "
                f"--local-dir {self.model_dir}"
            )
        t0 = time.time()
        try:
            mlx_whisper.transcribe(
                np.zeros(self.chunk_s * 16000, dtype=np.float32),
                path_or_hf_repo=str(self.model_dir),
                language=self.lang,
                verbose=None,
                fp16=True,
            )
        except Exception:
            pass  # the attempt still warms the ModelHolder cache
        self._loaded = True
        print(f"[engine] Whisper (LATE) ready in {time.time() - t0:.1f}s")

    def _is_hallucination(self, text: str) -> bool:
        if not text:
            return False
        words = text.split()
        if len(words) >= 4:
            from collections import Counter
            top, n = Counter(words).most_common(1)[0]
            if n / len(words) >= self._rep_ratio:
                return True
        return False

    def _transcribe_chunk(self, arr: np.ndarray) -> dict:
        rms = float(np.sqrt(np.mean(np.square(arr))))
        if rms < self._rms_floor:
            return {"text": "", "segments": [], "words": []}

        res = mlx_whisper.transcribe(
            arr,
            path_or_hf_repo=str(self.model_dir),
            language=self.lang,
            task="transcribe",
            word_timestamps=True,
            verbose=None,
            fp16=True,
            no_speech_threshold=0.6,
            compression_ratio_threshold=2.4,
            logprob_threshold=-1.0,
            hallucination_silence_threshold=2.0,
        )
        full_text = (res.get("text") or "").strip()
        if self._is_hallucination(full_text):
            return {"text": "", "segments": [], "words": []}

        segments, words = [], []
        for s in res.get("segments", []):
            txt = (s.get("text") or "").strip()
            if not txt:
                continue
            segments.append({
                "start": round(float(s.get("start", 0.0)), 3),
                "end": round(float(s.get("end", 0.0)), 3),
                "text": txt,
            })
            if not words and s.get("words"):
                words = [
                    {"word": (w.get("word") or "").strip(),
                     "start": float(w.get("start", 0.0)),
                     "end": float(w.get("end", 0.0))}
                    for w in s["words"] if (w.get("word") or "").strip()
                ]
        return {"text": full_text, "segments": segments, "words": words}

    def transcribe(self, audio_path: Path, *, out_prefix: Path,
                   progress_cb=None, cancel_event=None) -> dict:
        self.load()
        audio_path = Path(audio_path)
        if not audio_path.exists():
            raise TranscribeError(f"file not found: {audio_path}")
        out_prefix = Path(out_prefix)

        def cb(frac: float, stage: str):
            if cancel_event is not None and cancel_event.is_set():
                raise TranscribeError("cancelled")
            if progress_cb:
                progress_cb(min(1.0, max(0.0, frac)), stage)

        cb(0.02, "decoding audio")
        audio = _decode_to_16k_mono(audio_path)
        total_samples = audio.size
        cb(0.10, "decoding audio")

        cb(0.11, "transcribing")
        all_segments: list[dict] = []
        name_words: list[dict] = []
        n_chunks = max(1, int(np.ceil(total_samples / (self.chunk_s * 16000))))
        t0 = time.time()

        for i in range(n_chunks):
            if cancel_event is not None and cancel_event.is_set():
                raise TranscribeError("cancelled")
            start = i * self.chunk_s * 16000
            end = min(start + self.chunk_s * 16000, total_samples)
            chunk = audio[start:end]
            if chunk.size == 0:
                break
            t_off = start / 16000.0
            res = self._transcribe_chunk(chunk)
            if res["segments"]:
                for seg in res["segments"]:
                    all_segments.append({
                        "start": round(t_off + seg["start"], 3),
                        "end": round(t_off + seg["end"], 3),
                        "text": seg["text"],
                    })
                if not name_words and res["words"]:
                    name_words = res["words"]
            else:
                all_segments.append({
                    "start": round(t_off, 3),
                    "end": round(end / 16000.0, 3),
                    "text": "",
                })
            frac = 0.10 + 0.85 * ((i + 1) / n_chunks)
            cb(frac, f"transcribing {i + 1}/{n_chunks}")

        cb(0.96, "writing outputs")
        seconds = time.time() - t0
        full_text = " ".join(s["text"] for s in all_segments if s["text"]).strip()
        name = _make_name(name_words, [s for s in all_segments if s["text"]],
                          audio_path.stem)
        outputs = _write_outputs(out_prefix, full_text, all_segments, seconds)
        cb(1.0, "done")
        return {"text": full_text, "segments": all_segments,
                "seconds": round(seconds, 2), "name": name, "outputs": outputs}


# ===========================================================================
# Backend 2 — Parakeet v3 (25-language) via parakeet-mlx
# ===========================================================================
class ParakeetBackend:
    id = "parakeet"
    label = "Parakeet v3 · 25-lang"
    device = "mlx"
    tagline = "Very fast. 25 European languages incl. Latvian."

    def __init__(self):
        self.model_repo = "mlx-community/parakeet-tdt-0.6b-v3"
        self.model_dir = config.MODELS_DIR / "mlx--parakeet-tdt-0.6b-v3"
        # Chunk long audio. parakeet-mlx overlaps chunks to stitch token
        # boundaries; 60s chunks with 15s overlap keep memory bounded while
        # giving real per-chunk progress.
        self.chunk_s = 60.0
        self.overlap_s = 15.0
        self._model = None

    def available(self) -> bool:
        if _pq_from_pretrained is None:
            return False
        # Model must be present locally (we don't auto-download at runtime).
        return (self.model_dir / "model.safetensors").exists()

    def load(self) -> None:
        if self._model is not None:
            return
        t0 = time.time()
        # Prefer the local dir (fast, no network); fall back to the HF repo id.
        use_path = str(self.model_dir) if (self.model_dir / "model.safetensors").exists() \
            else self.model_repo
        self._model = _pq_from_pretrained(use_path)
        # Warm up the MLX command queue + JIT with a tiny silent clip so the
        # first real chunk isn't slower.
        try:
            import numpy as _np
            import mlx.core as _mx
            from parakeet_mlx.audio import get_logmel
            sil = _np.zeros(int(self._model.preprocessor_config.sample_rate),
                            dtype=_np.float32)
            mel = get_logmel(_mx.array(sil), self._model.preprocessor_config)
            self._model.generate(mel)
        except Exception:
            pass
        print(f"[engine] Parakeet v3 ready in {time.time() - t0:.1f}s")

    def _transcribe_chunk(self, arr: np.ndarray, t_off: float) -> dict:
        """Run one 16kHz mono chunk through Parakeet. Returns
        {text, segments, words} with absolute times (offset by t_off)."""
        from parakeet_mlx.audio import get_logmel
        mel = get_logmel(mx.array(arr), self._model.preprocessor_config)
        result = self._model.generate(mel)[0]
        segments, words = [], []
        for sent in result.sentences:
            txt = (sent.text or "").strip()
            if not txt:
                continue
            segments.append({
                "start": round(t_off + float(sent.start), 3),
                "end": round(t_off + float(sent.end), 3),
                "text": txt,
            })
            if not words and sent.tokens:
                words = [
                    {"word": (tok.text or "").strip(),
                     "start": round(t_off + float(tok.start), 3),
                     "end": round(t_off + float(tok.end), 3)}
                    for tok in sent.tokens if (tok.text or "").strip()
                ]
        return {"text": (result.text or "").strip(),
                "segments": segments, "words": words}

    def transcribe(self, audio_path: Path, *, out_prefix: Path,
                   progress_cb=None, cancel_event=None) -> dict:
        self.load()
        audio_path = Path(audio_path)
        if not audio_path.exists():
            raise TranscribeError(f"file not found: {audio_path}")
        out_prefix = Path(out_prefix)
        sr = self._model.preprocessor_config.sample_rate

        def cb(frac: float, stage: str):
            _check_cancel(cancel_event)
            if progress_cb:
                progress_cb(min(1.0, max(0.0, frac)), stage)

        # Decode to 16kHz mono (also validates the file early).
        cb(0.02, "decoding audio")
        audio = _decode_to_16k_mono(audio_path)
        total_samples = audio.size
        cb(0.10, "decoding audio")

        # Chunk manually so we get real progress + a cancel point between
        # chunks (parakeet's own chunking would only let us cancel at the very
        # end). A small overlap lets token boundaries stitch cleanly.
        cb(0.11, "transcribing")
        all_segments: list[dict] = []
        name_words: list[dict] = []
        chunk_samples = int(self.chunk_s * sr)
        hop_samples = int((self.chunk_s - self.overlap_s) * sr)
        t0 = time.time()
        i = 0
        for start in range(0, total_samples, hop_samples):
            _check_cancel(cancel_event)
            end = min(start + chunk_samples, total_samples)
            if end - start < self._model.preprocessor_config.hop_length:
                break
            chunk = audio[start:end]
            t_off = start / sr
            res = self._transcribe_chunk(chunk, t_off)
            if res["segments"]:
                all_segments.extend(res["segments"])
                if not name_words and res["words"]:
                    name_words = res["words"]
            i += 1
            n_chunks = max(1, (total_samples + hop_samples - 1) // hop_samples)
            cb(0.10 + 0.85 * (i / n_chunks), f"transcribing {i}/{n_chunks}")

        cb(0.96, "writing outputs")
        seconds = time.time() - t0
        full_text = " ".join(s["text"] for s in all_segments if s["text"]).strip()
        name = _make_name(name_words, all_segments, audio_path.stem)
        outputs = _write_outputs(out_prefix, full_text, all_segments, seconds)
        cb(1.0, "done")
        return {"text": full_text, "segments": all_segments,
                "seconds": round(seconds, 2), "name": name, "outputs": outputs}


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------
_WHISPER = WhisperBackend()
_PARAKEET = ParakeetBackend()
_REGISTRY: dict[str, object] = {
    _WHISPER.id: _WHISPER,
    _PARAKEET.id: _PARAKEET,
}


def models() -> list[dict]:
    """List available models for the UI selector."""
    out = []
    for be in _REGISTRY.values():
        out.append({
            "id": be.id,
            "label": be.label,
            "tagline": be.tagline,
            "device": be.device,
            "available": be.available(),
        })
    return out


def get(model_id: str):
    be = _REGISTRY.get(model_id)
    if be is None:
        raise TranscribeError(f"unknown model: {model_id}")
    return be


# Back-compat: the app historically imported engine.transcribe / engine.load_model
# / engine.MODEL_ID / engine._device. Keep a default (Whisper) facade.
_default = _WHISPER


def transcribe(audio_path, lang=None, out_prefix=None,
               progress_cb=None, cancel_event=None) -> dict:
    """Default (Whisper) transcribe. The app uses get(model).transcribe() for
    the selected model, but this keeps the legacy interface working."""
    return _default.transcribe(
        Path(audio_path), out_prefix=Path(out_prefix) if out_prefix else Path(audio_path),
        progress_cb=progress_cb, cancel_event=cancel_event,
    )


def load_model() -> None:
    """Warm the default (Whisper) backend. The app loads each backend lazily."""
    _default.load()


# Display device for health/legacy.
_device = "mlx"
