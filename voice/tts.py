"""TTS backends. Synthesis returns WAV bytes; playback lives elsewhere."""
from __future__ import annotations

import io
import logging
import os
import shutil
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


class EspeakTTS:
    """Robotic but always there: espeak-ng (apt install espeak-ng). Last-resort fallback (D-007)."""

    def __init__(self, voice: str = "en-gb", speed: int = 150) -> None:
        self.exe = next((e for e in ("espeak-ng", "espeak") if shutil.which(e)), None)
        if self.exe is None:
            raise FileNotFoundError("espeak-ng not installed (sudo apt install espeak-ng)")
        self.voice, self.speed = voice, speed

    def synth(self, text: str) -> bytes:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.wav"
            subprocess.run([self.exe, "-v", self.voice, "-s", str(self.speed), "-w", str(out), text],
                           check=True, capture_output=True)
            return out.read_bytes()


class SayTTS:
    """macOS only: the system voice through `say`. For trying the whole station on the Mac."""

    def __init__(self, voice: str | None = None) -> None:
        if not shutil.which("say"):
            raise FileNotFoundError("`say` exists only on macOS")
        self.voice = voice or os.environ.get("SAY_VOICE") or None

    def synth(self, text: str) -> bytes:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.wav"
            cmd = ["say", "--file-format=WAVE", "--data-format=LEI16@22050", "-o", str(out)]
            subprocess.run(cmd + (["-v", self.voice] if self.voice else []) + [text], check=True, capture_output=True)
            return out.read_bytes()


def get_tts(backend: str | None = None) -> TTS:
    """Pick the backend: the argument, else TTS_BACKEND (default mock)."""
    backend = (backend or os.environ.get("TTS_BACKEND", "mock")).lower()
    if backend == "piper":
        return PiperTTS()
    if backend == "espeak":
        return EspeakTTS()
    if backend == "say":
        return SayTTS()
    if backend == "mock":
        return MockTTS()
    if backend == "elevenlabs":
        from voice.cloud import CachedFallbackTTS, ElevenLabsTTS

        return CachedFallbackTTS(ElevenLabsTTS(), fallback=_local_fallback())
    raise ValueError(f"unknown TTS_BACKEND: {backend}")


def _local_fallback() -> TTS:
    """The best on-device voice this machine has, for when the cloud voice is not reachable."""
    for make in (PiperTTS, SayTTS, EspeakTTS):
        try:
            return make()
        except (FileNotFoundError, OSError):
            continue
    return MockTTS()
