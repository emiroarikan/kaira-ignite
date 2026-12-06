"""Speech out of the phone (`AUDIO_OUTPUT=phone`, D-028): the phone microphone page plays what the station says.

    player = PhonePagePlayer(lambda: PhoneMic.active, fallback=other_player)   # same play(wav) as voice.player.Player
    await player.play(wav_bytes)

The page at `https://<station-ip>:8443/` (voice/phonemic.py) already holds a WebSocket to the station for the
microphone. The station sends each sentence on that socket as one binary frame (a WAV file); the page decodes it
and plays it with Web Audio on the phone's media output. A text frame `{"type": "stop"}` stops it (an urgent
sentence cut in). `play` waits as long as the sentence lasts plus a short tail, so the station's microphone stays
muted while the phone speaks, exactly as with the station speaker: the phone does not hear itself.

No page connected: the sentence goes to `fallback` (the phone relay app, then the station speaker), so a closed
page never makes the station silent in the log, and a warning says why.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable, Optional

from .player import Player, wav_seconds

log = logging.getLogger(__name__)

GetPage = Callable[[], Optional[Any]]  # returns the live PhoneMic (it has send_wav / stop_sound) or None


class PhonePagePlayer:
    supports_pcm_stream = False  # whole sentences only: the ElevenLabs voice is synthesised first, then sent

    def __init__(self, get_page: GetPage, fallback: Optional[Player] = None, tail_s: float = 0.3,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self.get_page, self.fallback, self.tail_s, self.sleep = get_page, fallback, tail_s, sleep
        self.kind = "the phone (microphone page)"
        self._warned = 0.0

    async def play(self, wav: bytes) -> None:
        page = self.get_page()
        if page is not None and await page.send_wav(wav):
            try:
                await self.sleep(wav_seconds(wav) + self.tail_s)  # the phone plays it now; keep the mic muted
            except asyncio.CancelledError:
                page.stop_sound()  # cut off by an urgent sentence: stop the phone too, not only our wait
                raise
            return
        now = time.monotonic()
        if now - self._warned > 30:  # once per 30 s, not per sentence
            self._warned = now
            log.warning("speech: the phone page is not connected (open https://<station-ip>:8443/ on the phone); "
                        "using %s", getattr(self.fallback, "kind", "nothing") if self.fallback else "nothing")
        if self.fallback is not None:
            await self.fallback.play(wav)
        else:
            await self.sleep(wav_seconds(wav))
