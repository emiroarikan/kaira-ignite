"""Speech recognition backends (docs/INTERFACES.md).

`STT_BACKEND`: "elevenlabs" (Scribe Live), "whisper" (faster-whisper, CPU int8, on-device) or "mock". `STT_MODEL` picks the Whisper
model (default tiny.en; base.en is better on a Mac). Models are cached in models/whisper/ (gitignored).
`STT_VAD` (default 1): Whisper's own Silero voice detector drops the non-speech parts of a segment first, so
noise does not turn into made-up words; 0 turns it off.
faster-whisper is imported lazily, so the hub runs without it.
"""
from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    AsyncIterable,
    Callable,
    Optional,
    Protocol,
    runtime_checkable,
)

if TYPE_CHECKING:
    import numpy as np

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parent.parent
MODEL_DIR = ROOT / "models" / "whisper"
PROMPT = ("Kaira. What's around me? Where is my phone, cup, remote, glasses, keys? How am I? "
          "Help! I fell. I'm okay. Call for help. Breathe.")
# What Whisper makes up on silence or noise. "okay" is NOT here: it is a real answer ("are you okay?").
HALLUCINATIONS = {"thanks for watching", "thank you for watching",
                  "you", "bye", "bye bye", "the end", "so", "uh", "um", "hmm", "mm", "mhm"}
# Made up on noise just as often, but also what people say after an answer: kept only while a reply is expected.
REPLY_ONLY = {"thank you", "thanks", "thank you very much"}


class STT(Protocol):
    def transcribe(self, pcm: "np.ndarray") -> str:
        """Mono float32 in -1..1 at 16 kHz -> text ("" if nothing)."""


@runtime_checkable
class StreamingSTT(Protocol):
    async def transcribe_stream(self, chunks: AsyncIterable["np.ndarray"]) -> str:
        """Stream a single speech segment, returning only its final transcript."""


def clean(text: str, expecting_reply: bool = False) -> str:
    """Strip the text; return "" for known silence hallucinations or text without a letter. A bare "thank you" is
    kept only when `expecting_reply` (the station just answered, so it is probably real)."""
    text = " ".join(text.split())
    norm = re.sub(r"[^a-z' ]", "", text.lower()).strip()
    if not re.search(r"[A-Za-z0-9]", text) or norm in HALLUCINATIONS or (norm in REPLY_ONLY and not expecting_reply):
        return ""
    if re.fullmatch(r"[\[(].*[\])]", text):  # "[BLANK_AUDIO]", "(music)"
        return ""
    return text


class MockSTT:
    def __init__(self, text: str = "") -> None:
        self.text = text

    def transcribe(self, pcm: "np.ndarray") -> str:
        return self.text


class WhisperSTT:
    def __init__(self, model: Optional[str] = None, model_dir: Optional[Path] = None) -> None:
        self.model_name = model or os.environ.get("STT_MODEL", "tiny.en")
        self.model_dir = Path(model_dir or MODEL_DIR)
        self._model = None
        self.expecting_reply: Callable[[], bool] = lambda: False  # the hub sets it: is the station waiting for a reply?
        self.vad = os.environ.get("STT_VAD", "1").strip() != "0"

    def _load(self):
        if self._model is None:
            from faster_whisper import WhisperModel  # lazy: optional dependency

            self.model_dir.mkdir(parents=True, exist_ok=True)
            log.info("loading whisper %s (cache %s)", self.model_name, self.model_dir)
            self._model = WhisperModel(self.model_name, device="cpu", compute_type="int8",
                                       download_root=str(self.model_dir))
        return self._model

    def transcribe(self, pcm: "np.ndarray") -> str:
        import numpy as np

        audio = np.asarray(pcm, dtype=np.float32)
        if audio.size < 1600:  # < 0.1 s
            return ""
        segments, _ = self._load().transcribe(audio, language="en", beam_size=1, vad_filter=self.vad,
                                              initial_prompt=PROMPT, condition_on_previous_text=False,
                                              no_speech_threshold=0.6)
        return clean(" ".join(s.text.strip() for s in segments), expecting_reply=self.expecting_reply())


def get_stt(backend: Optional[str] = None) -> STT | StreamingSTT:
    backend = (backend or os.environ.get("STT_BACKEND", "mock")).lower()
    if backend == "elevenlabs":
        from .scribe import ScribeSTT

        return ScribeSTT()
    if backend == "whisper":
        return WhisperSTT()
    if backend == "mock":
        return MockSTT()
    raise ValueError(f"unknown STT_BACKEND {backend!r} (elevenlabs | whisper | mock)")
