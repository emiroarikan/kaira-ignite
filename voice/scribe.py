"""Server-side ElevenLabs Scribe streaming for candidate microphone turns."""

from __future__ import annotations

import asyncio
import base64
import os
from collections.abc import AsyncIterable
from typing import Callable

import aiohttp
import numpy as np

from .cloud import HOST, tls_context
from .listen import RATE
from .stt import clean

URL = f"wss://{HOST}/v1/speech-to-text/realtime"
DEFAULT_MODEL = "scribe_v3_live"


class ScribeSTT:
    def __init__(self) -> None:
        self.api_key = os.environ.get("ELEVENLABS_API_KEY", "")
        if not self.api_key:
            raise ValueError("ELEVENLABS_API_KEY is not set (.env)")
        self.model = os.environ.get("ELEVENLABS_STT_MODEL") or DEFAULT_MODEL
        if self.model not in ("scribe_v3_live", "scribe_v2_realtime"):
            raise ValueError(
                "ELEVENLABS_STT_MODEL must be scribe_v3_live or scribe_v2_realtime"
            )
        self.expecting_reply: Callable[[], bool] = lambda: False
        self._ssl = tls_context()
        self._params = [
            ("model_id", self.model),
            ("audio_format", f"pcm_{RATE}"),
            ("language_code", "en"),
            ("commit_strategy", "manual"),
        ]
        for term in os.environ.get("ELEVENLABS_STT_KEYTERMS", "Jonathan").split(","):
            if term.strip():
                self._params.append(("keyterms", term.strip()))

    def _connect(self, session: aiohttp.ClientSession):
        return session.ws_connect(
            URL,
            params=self._params,
            ssl=self._ssl,
            headers={"xi-api-key": self.api_key},
        )

    @staticmethod
    async def _receive(ws: aiohttp.ClientWebSocketResponse, expected: str) -> dict:
        async for message in ws:
            if message.type != aiohttp.WSMsgType.TEXT:
                break
            event = message.json()
            kind = event.get("message_type")
            if kind == expected:
                return event
            if kind not in ("partial_transcript", "warning"):
                # Provider payloads may contain user audio or text. Log only the event type.
                raise RuntimeError(f"Scribe returned {kind!r}")
        raise RuntimeError(f"Scribe closed before {expected}")

    async def check(self) -> None:
        """Authenticate and confirm the configured model can open a session."""
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=4)
        ) as session:
            async with self._connect(session) as ws:
                await asyncio.wait_for(self._receive(ws, "session_started"), timeout=3)

    async def transcribe_stream(self, chunks: AsyncIterable[np.ndarray]) -> str:
        # A session per turn overlaps TLS setup with speech and discards any uncommitted
        # audio when the microphone drops out. A deadline also bounds stalled writes.
        try:
            return await asyncio.wait_for(self._transcribe(chunks), timeout=12)
        except aiohttp.WSServerHandshakeError as exc:
            raise RuntimeError(f"Scribe handshake failed (HTTP {exc.status})") from None

    async def _transcribe(self, chunks: AsyncIterable[np.ndarray]) -> str:
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=4)
        ) as session:
            async with self._connect(session) as ws:
                await asyncio.wait_for(self._receive(ws, "session_started"), timeout=3)
                pending = bytearray()

                async def send(commit: bool) -> None:
                    await ws.send_json(
                        {
                            "message_type": "input_audio_chunk",
                            "audio_base_64": base64.b64encode(pending).decode("ascii"),
                            "sample_rate": RATE,
                            "commit": commit,
                        }
                    )
                    pending.clear()

                async for chunk in chunks:
                    pcm = (np.clip(chunk, -1.0, 1.0) * 32767).astype("<i2")
                    pending.extend(pcm.tobytes())
                    if len(pending) >= RATE * 2 * 0.12:
                        await send(commit=False)
                await send(commit=True)
                result = await asyncio.wait_for(
                    self._receive(ws, "committed_transcript"), timeout=2.5
                )
                return clean(result["text"], expecting_reply=self.expecting_reply())
