"""Audio decoding + transcript rendering shared by engines.

These are the *shared* concerns every engine needs. Keeping them out of the
concrete engines means Whisper and Parakeet each only contain their own
model-specific logic (Single Responsibility). They raise
:class:`~transcride.errors.TranscriptionError` so the job worker can map them
to a clean terminal state.

Everything here is *in-memory*: audio is decoded from a ``bytes`` payload (the
upload is never written to disk) and transcripts are rendered to strings. The
panel keeps no on-disk files — results live in MongoDB.
"""
from __future__ import annotations

import json
import subprocess
from typing import Mapping

from ..errors import TranscriptionError

AUDIO_SAMPLE_RATE = 16_000


def decode_to_16k_mono(payload: bytes) -> bytes:
    """Decode any audio/video payload to 16 kHz mono float32 (raw ``f32le``).

    Uses FFmpeg (reading the audio from ``stdin``) so the supported-format list
    is huge and the source file never touches disk. Returns raw
    little-endian float32 bytes; engines convert to their preferred array type
    (numpy for MLX).

    A payload that decodes to zero samples (pure silence / no audio track) is
    not an error — it simply produces an empty transcript. Only a *failed*
    decode raises.
    """
    if not payload:
        return b""
    # Read the audio from stdin ("-") and write raw f32le to stdout ("-").
    cmd = [
        "ffmpeg",
        "-v", "error",
        "-i", "-",
        "-f", "f32le",
        "-ac", "1",
        "-ar", str(AUDIO_SAMPLE_RATE),
        "-",
    ]
    try:
        raw = subprocess.check_output(cmd, input=payload, stderr=subprocess.PIPE)
    except FileNotFoundError as exc:
        raise TranscriptionError("ffmpeg not found — install it with `brew install ffmpeg`") from exc
    except subprocess.CalledProcessError as exc:
        err = (exc.stderr or b"").decode(errors="ignore").strip()
        raise TranscriptionError(f"could not decode audio: {err[:300]}") from exc
    return raw


def _srt_ts(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1_000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _vtt_ts(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1_000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def render_txt(full_text: str) -> str:
    return full_text + "\n"


def render_srt(segments: list[Mapping[str, float | str]]) -> str:
    sub = [s for s in segments if s.get("text")]
    lines: list[str] = []
    for i, seg in enumerate(sub, 1):
        lines.append(f"{i}\n{_srt_ts(seg['start'])} --> {_srt_ts(seg['end'])}\n{seg['text']}\n")
    return "\n".join(lines)


def render_vtt(segments: list[Mapping[str, float | str]]) -> str:
    sub = [s for s in segments if s.get("text")]
    lines = ["WEBVTT\n"]
    for seg in sub:
        lines.append(f"{_vtt_ts(seg['start'])} --> {_vtt_ts(seg['end'])}\n{seg['text']}\n")
    return "\n".join(lines)


def render_json(full_text: str, segments: list[Mapping[str, float | str]], seconds: float) -> str:
    sub = [s for s in segments if s.get("text")]
    return json.dumps(
        {
            "text": full_text,
            "segments": [dict(s) for s in sub],
            "seconds": round(seconds, 2),
        },
        indent=2,
    )


def make_display_name(words: list[dict], segments: list[dict], fallback: str) -> str:
    """A friendly name: the first few words of actual speech, else the stem."""
    if words:
        name = " ".join(w["word"] for w in words[:5]).strip()
        if name:
            return name[:57] + "…" if len(name) > 60 else name
    if segments:
        text_words = segments[0]["text"].split()
        if len(text_words) >= 2:
            name = " ".join(text_words[:5]).strip()
            return name[:57] + "…" if len(name) > 60 else name
    return fallback
