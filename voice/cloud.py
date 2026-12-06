"""ElevenLabs voice (D-015, proposed) with a safety net: the station must never go silent.

    tts = CachedFallbackTTS(ElevenLabsTTS(), fallback=PiperTTS())

- ElevenLabsTTS calls the ElevenLabs API (ELEVENLABS_API_KEY, ELEVENLABS_VOICE_ID, ELEVENLABS_MODEL) and gets raw
  16-bit PCM back, wrapped as WAV. Standard library only, short timeout. The HTTPS connection is kept open
  between sentences: on slow venue Wi-Fi setting it up costs 1-3 s, so only the first sentence pays it.
- CachedFallbackTTS keeps every ElevenLabs result on disk (models/tts_cache/, gitignored), so a sentence said once
  is available offline next time; `scripts/prebake_voice.py` fills the cache with the fixed sentences before the
  demo. When the API fails or is slow it uses the on-device fallback (Piper, `say`, espeak) for that sentence.
"""
from __future__ import annotations

import hashlib
import http.client
import io
import json
import logging
import os
import ssl
import threading
import time
import wave
from functools import lru_cache
from collections.abc import AsyncIterator
from contextlib import aclosing
from pathlib import Path
from typing import Optional

import aiohttp

log = logging.getLogger(__name__)

HOST = "api.elevenlabs.io"
PATH = "/v1/text-to-speech/{voice}?output_format=pcm_{rate}"
DEFAULT_VOICE = "21m00Tcm4TlvDq8ikWAM"   # "Rachel", a calm premade voice; set ELEVENLABS_VOICE_ID for another
DEFAULT_MODEL = "eleven_flash_v2_5"      # the low-latency model


@lru_cache(maxsize=1)
def tls_context() -> ssl.SSLContext:
    """HTTPS that also works with python.org Python on macOS, which trusts no certificates until its
    'Install Certificates' step has run (CERTIFICATE_VERIFY_FAILED): use certifi's bundle when it is there."""
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


CACHE_DIR = Path(__file__).resolve().parent.parent / "models" / "tts_cache"


def pcm_to_wav(pcm: bytes, rate: int) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


class ElevenLabsTTS:
    def __init__(self, api_key: Optional[str] = None, voice_id: Optional[str] = None, model: Optional[str] = None,
                 rate: int = 22050, timeout_s: float = 6.0) -> None:
        self.api_key = api_key or os.environ.get("ELEVENLABS_API_KEY", "")
        if not self.api_key:
            raise ValueError("ELEVENLABS_API_KEY is not set (.env)")
        self.voice_id = voice_id or os.environ.get("ELEVENLABS_VOICE_ID") or DEFAULT_VOICE
        self.model = model or os.environ.get("ELEVENLABS_MODEL") or DEFAULT_MODEL
        self.rate, self.timeout_s = rate, timeout_s
        self._local = threading.local()  # one kept-open connection per thread (warm-up and speaker run in parallel)

    def _connection(self) -> tuple[http.client.HTTPSConnection, bool]:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            return conn, False
        conn = http.client.HTTPSConnection(HOST, timeout=self.timeout_s, context=tls_context())
        self._local.conn = conn
        return conn, True

    def _drop_connection(self) -> None:
        conn = getattr(self._local, "conn", None)
        self._local.conn = None
        if conn is not None:
            conn.close()

    def _payload(self, text: str) -> dict:
        return {
            "text": text,
            "model_id": self.model,
            "voice_settings": {"stability": 0.6, "similarity_boost": 0.8, "style": 0.2},
        }

    def synth(self, text: str) -> bytes:
        body = json.dumps(self._payload(text)).encode()
        headers = {"xi-api-key": self.api_key, "Content-Type": "application/json", "Accept": "audio/pcm"}
        path = PATH.format(voice=self.voice_id, rate=self.rate)
        while True:
            conn, fresh = self._connection()
            try:
                conn.request("POST", path, body=body, headers=headers)
                r = conn.getresponse()
                pcm = r.read()
                break
            except (http.client.HTTPException, OSError) as e:
                self._drop_connection()
                if fresh:  # a new connection failed: the network is down, let the fallback speak
                    raise RuntimeError(f"ElevenLabs: {type(e).__name__}: {e}") from e
                # the kept connection had gone stale (server closed it while idle): once more on a new one
        if r.status >= 400:
            raise RuntimeError(f"ElevenLabs HTTP {r.status}: {pcm[:200].decode(errors='replace')}")
        if len(pcm) < 200:
            raise RuntimeError(f"ElevenLabs returned {len(pcm)} bytes")
        return pcm_to_wav(pcm, self.rate)

    async def stream(self, text: str) -> AsyncIterator[bytes]:
        """Yield 16-bit mono PCM as it arrives for playback on the station."""
        url = f"https://{HOST}/v1/text-to-speech/{self.voice_id}/stream"
        timeout = aiohttp.ClientTimeout(
            sock_connect=self.timeout_s, sock_read=self.timeout_s
        )
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(
                url,
                params={"output_format": f"pcm_{self.rate}"},
                headers={"xi-api-key": self.api_key},
                json=self._payload(text),
                ssl=tls_context(),
            ) as response:
                response.raise_for_status()
                async for chunk in response.content.iter_chunked(4096):
                    yield chunk


class CachedFallbackTTS:
    """Cloud voice first (from the disk cache if said before), the on-device voice when the cloud fails."""

    def __init__(self, primary, fallback, cache_dir: Path = CACHE_DIR, retry_after_s: float = 30.0) -> None:
        self.primary, self.fallback, self.cache_dir = primary, fallback, Path(cache_dir)
        self.retry_after_s = retry_after_s
        self._down_until = 0.0  # after a failure, don't wait for the cloud on every sentence
        self.key_tag = f"{getattr(primary, 'voice_id', '')}-{getattr(primary, 'model', '')}"

    def _path(self, text: str) -> Path:
        h = hashlib.sha1(f"{self.key_tag}|{text}".encode()).hexdigest()[:20]
        return self.cache_dir / f"{h}.wav"

    def cached(self, text: str) -> bool:
        return self._path(text).exists()

    @property
    def stream_rate(self) -> int:
        return self.primary.rate

    def can_stream(self, text: str) -> bool:
        return (
            hasattr(self.primary, "stream")
            and time.time() >= self._down_until
            and not self.cached(text)
        )

    def _store(self, path: Path, wav: bytes) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_bytes(wav)
        tmp.replace(path)  # only complete WAV files are visible to readers

    def _cloud_failed(self, exc: Exception) -> None:
        self._down_until = time.time() + self.retry_after_s
        log.warning(
            "cloud voice failed (%s); on-device voice for the next %.0f s",
            exc,
            self.retry_after_s,
        )

    async def stream(self, text: str) -> AsyncIterator[bytes]:
        pcm = bytearray()
        try:
            async with aclosing(self.primary.stream(text)) as chunks:
                async for chunk in chunks:
                    pcm.extend(chunk)
                    yield chunk
            if len(pcm) < 200 or len(pcm) % 2:
                raise RuntimeError(f"ElevenLabs returned {len(pcm)} PCM bytes")
        except (aiohttp.ClientError, OSError, RuntimeError) as exc:
            self._cloud_failed(exc)
            raise
        try:
            self._store(self._path(text), pcm_to_wav(pcm, self.stream_rate))
        except OSError:
            log.warning("could not cache streamed speech", exc_info=True)

    def synth(self, text: str) -> bytes:
        p = self._path(text)
        if p.exists():
            return p.read_bytes()
        if time.time() >= self._down_until:
            try:
                wav = self.primary.synth(text)
                self._store(p, wav)
                return wav
            except (OSError, RuntimeError, ValueError) as exc:
                self._cloud_failed(exc)
        return self.fallback.synth(text)
