"""Turns SpeakRequests into sound, one sentence at a time.

- Sentences are spoken in order. An `interrupt` request stops the current sound and drops what was
  waiting (a fall prompt must not queue behind small talk).
- A normal sentence that waited more than `stale_s` is skipped (it is no longer true).
- Synthesis runs in a thread so the hub's event loop never blocks; repeated sentences come from a cache,
  which matters on the Jetson (Piper takes ~0.5-1 s per sentence there).
- Pipelining: a long answer that is not cached yet (describe, find) is cut into sentences; the first one plays
  as soon as it is ready while the next is synthesised. Cached text (the prebaked fixed sentences) plays whole.
- `on_start(text, urgent)` is called when a sentence starts playing, so the screen can move the mouth.
- `on_end(text)` is called when a sentence has played to the end (not when it was cut off), so the brain can
  start the reply window then.
- A request with empty text and `interrupt` only stops: "stop" from the person silences the station at once
  (the screen gets `on_start("", ...)` so the mouth stops too).
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from collections import OrderedDict, deque
from typing import Awaitable, Callable, Optional

from hub.messages import SpeakRequest

from .player import Player
from .tts import TTS

log = logging.getLogger(__name__)

OnStart = Callable[[str, bool], Awaitable[None]]
OnEnd = Callable[[str], None]


class Speaker:
    def __init__(self, tts: TTS, player: Player, on_start: Optional[OnStart] = None, cache_size: int = 64,
                 stale_s: float = 20.0, clock: Callable[[], float] = time.time,
                 on_end: Optional[OnEnd] = None, split_min_chars: int = 60) -> None:
        self.tts, self.player, self.on_start, self.on_end = tts, player, on_start, on_end
        self.split_min_chars = split_min_chars
        self.stale_s, self.clock = stale_s, clock
        self._cache: OrderedDict[str, bytes] = OrderedDict()
        self._playing = False
        self._quiet_until = 0.0
        self._cache_size = cache_size

    async def synth(self, text: str) -> bytes:
        wav = self._cache.get(text)
        if wav is None:
            wav = await asyncio.to_thread(self.tts.synth, text)
            self._cache[text] = wav
            if len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        else:
            self._cache.move_to_end(text)
        return wav

    async def warm_up(self, texts: list[str]) -> None:
        """Synthesise the sentences we know we will need, so the first fall prompt is not late."""
        for t in texts:
            with contextlib.suppress(Exception):
                await self.synth(t)

    def _is_cached(self, text: str) -> bool:
        cached = getattr(self.tts, "cached", None)  # CachedFallbackTTS: on disk (prebaked)
        return text in self._cache or bool(cached and cached(text))

    def parts(self, text: str) -> list[str]:
        """The pieces to synthesise one after the other: sentences of a long, not yet cached text."""
        if len(text) < self.split_min_chars or self._is_cached(text):
            return [text]
        out: list[str] = []
        for s in re.split(r"(?<=[.!?])\s+", text.strip()):
            if out and len(out[-1]) < 25:  # "Oh!" alone sounds clipped: keep very short bits with the next one
                out[-1] += " " + s
            else:
                out.append(s)
        return [p for p in out if p]

    async def _say(self, req: SpeakRequest) -> None:
        urgent = req.priority == "urgent"
        parts = self.parts(req.text)
        nxt: Optional[asyncio.Future] = asyncio.ensure_future(self.synth(parts[0]))
        started = False
        try:
            for i in range(len(parts)):
                try:
                    wav = await nxt
                except Exception as e:  # noqa: BLE001 - a broken voice must never stop the hub
                    log.error("speech synthesis failed: %s", e)
                    if not started and self.on_start:
                        await self.on_start(req.text, urgent)  # the screen still shows the caption
                    return
                # the next sentence is synthesised while this one plays
                nxt = asyncio.ensure_future(self.synth(parts[i + 1])) if i + 1 < len(parts) else None
                if not started:
                    started = True
                    if self.on_start:
                        await self.on_start(req.text, urgent)  # the whole text: one caption, one mouth
                self._playing = True
                try:
                    await self.player.play(wav)
                finally:
                    self._playing = False
                    self._quiet_until = time.time() + 0.6  # the room echo dies down
        finally:
            if nxt is not None and not nxt.done():
                nxt.cancel()
        if self.on_end:  # not reached when the sentence was cut off (CancelledError)
            try:
                self.on_end(req.text)
            except Exception:  # noqa: BLE001
                log.exception("on_end failed")

    def muted(self) -> bool:
        """True while the station speaks (and just after): the microphone must not hear the station itself."""
        return self._playing or time.time() < self._quiet_until

    async def run(self, q: "asyncio.Queue[SpeakRequest]") -> None:
        pending: deque[SpeakRequest] = deque()
        playing: Optional[asyncio.Task] = None
        getter: asyncio.Task = asyncio.ensure_future(q.get())
        try:
            while True:
                waits = {getter} | ({playing} if playing else set())
                done, _ = await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
                if getter in done:
                    req = getter.result()
                    getter = asyncio.ensure_future(q.get())
                    log.info("SPEAK%s: %s", " (urgent)" if req.priority == "urgent" else "", req.text or "(stop)")
                    if req.interrupt:
                        pending.clear()
                        if playing:
                            playing.cancel()
                            with contextlib.suppress(asyncio.CancelledError, Exception):
                                await playing
                            playing = None
                    if req.text:
                        pending.append(req)
                    elif self.on_start:  # "stop": nothing to say, but the screen's mouth must stop too
                        with contextlib.suppress(Exception):
                            await self.on_start("", req.priority == "urgent")
                if playing is not None and playing.done():
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        playing.result()
                    playing = None
                while playing is None and pending:
                    req = pending.popleft()
                    if req.priority != "urgent" and self.clock() - req.ts > self.stale_s:
                        log.info("skipped a stale sentence: %s", req.text)
                        continue
                    playing = asyncio.ensure_future(self._say(req))
        finally:
            getter.cancel()
            if playing:
                playing.cancel()
