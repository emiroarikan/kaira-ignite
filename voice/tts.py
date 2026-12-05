"""TTS backends. Synthesis returns WAV bytes; playback lives elsewhere."""
from __future__ import annotations

import io
import logging
import os
import subprocess
import sys
import tempfile
import wave
from pathlib import Path
from typing import Protocol

log = logging.getLogger(__name__)

MODELS_DIR = Path(__file__).resolve().parent.parent / "models" / "piper"


class TTS(Protocol):
    def synth(self, text: str) -> bytes:
        """Return WAV bytes."""


class MockTTS:
    """Logs the text and returns 0.5 s of silence. Needs nothing installed."""

    def synth(self, text: str) -> bytes:
        log.info("mock TTS: %s", text)
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(16000)
            w.writeframes(b"\x00\x00" * 8000)
        return buf.getvalue()


class PiperTTS:
    """On-device neural voice. Calls `python -m piper`, so it works across piper-tts versions."""

    def __init__(self, voice: str | None = None) -> None:
        voice = voice or os.environ.get("PIPER_VOICE", "en_US-lessac-medium")
        self.model = MODELS_DIR / f"{voice}.onnx"
        if not self.model.exists():
            raise FileNotFoundError(
                f"{self.model} missing. Run: bash scripts/download_piper_voice.sh {voice}"
            )

    def synth(self, text: str) -> bytes:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.wav"
            subprocess.run(
                [sys.executable, "-m", "piper", "--model", str(self.model), "--output_file", str(out)],
                input=text.encode("utf-8"),
                check=True,
                capture_output=True,
            )
            return out.read_bytes()


def get_tts() -> TTS:
    """Pick the backend from TTS_BACKEND (default mock)."""
    backend = os.environ.get("TTS_BACKEND", "mock").lower()
    if backend == "piper":
        return PiperTTS()
    if backend == "mock":
        return MockTTS()
    raise ValueError(f"unknown TTS_BACKEND: {backend}")
