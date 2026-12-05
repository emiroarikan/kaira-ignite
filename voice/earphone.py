"""Speech in the earphone (D-009, T-16): the phone relay stores the WAV and the earable plays it.

    player = EarphonePlayer(get_client, fallback=get_player())   # same play(wav) as voice.player.Player
    await player.play(wav_bytes)

`get_client()` returns the live OpenWearable IPC client (the hub shares the one PhoneEarable already has
open) or None while the earphone is not connected. Each sentence is uploaded once per connection
(`store_sound`, id from a hash of the audio) and then only `play_sound` is sent, so a repeated sentence
costs one small request. `play` then waits as long as the sound lasts, so the speaker queue and the
microphone mute work as with the station speaker.

If there is no client, or the relay fails or is slow, the sentence plays on `fallback` (the station
speaker), so a missing earphone never makes the station silent. `both=True` plays on both at once.

Limit: the relay has no "stop sound" call, so an urgent sentence cannot cut off the one already playing
in the ear; it starts right after it (the station speaker is cut off as before).
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from typing import Any, Awaitable, Callable, Optional

from .player import Player, wav_seconds

log = logging.getLogger(__name__)

GetClient = Callable[[], Optional[Any]]


class EarphonePlayer:
    def __init__(self, get_client: GetClient, fallback: Optional[Player] = None, both: bool = False,
                 timeout_s: float = 4.0, volume: Optional[float] = None,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self.get_client, self.fallback, self.both = get_client, fallback, both
        self.timeout_s, self.volume, self.sleep = timeout_s, volume, sleep
        self.kind = "earphone + speaker" if both else "earphone"
        self._stored: set[str] = set()
        self._stored_for: Optional[int] = None  # id() of the client the sounds were uploaded to
        self._warned = 0.0

    async def play(self, wav: bytes) -> None:
        if self.both and self.fallback is not None:
            await asyncio.gather(self._to_ear(wav, fallback=False), self.fallback.play(wav))
        else:
            await self._to_ear(wav, fallback=True)

    async def _to_ear(self, wav: bytes, fallback: bool) -> None:
        client = self.get_client()
        if client is None:
            self._warn("earphone not connected")
        else:
            try:
                await self._send(client, wav)
                return
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - the relay failing must not make the station silent
                self._warn(f"{type(e).__name__}: {e}")
        if fallback and self.fallback is not None:
            await self.fallback.play(wav)

    async def _send(self, client: Any, wav: bytes) -> None:
        if self._stored_for != id(client):  # a new connection: the app may have forgotten the sounds
            self._stored, self._stored_for = set(), id(client)
        sid = "kaira_" + hashlib.sha1(wav).hexdigest()[:12]
        t0 = time.monotonic()
        if sid not in self._stored:
            await asyncio.wait_for(client.store_sound_bytes(sid, wav), self.timeout_s)
            self._stored.add(sid)
        kw = {"volume": self.volume} if self.volume is not None else {}
        t1 = time.monotonic()
        await asyncio.wait_for(client.play_sound(sid, **kw), self.timeout_s)
        log.debug("earphone: upload %.2f s, play request %.2f s", t1 - t0, time.monotonic() - t1)
        rest = wav_seconds(wav) - (time.monotonic() - t1)
        if rest > 0:
            await self.sleep(rest)

    def _warn(self, why: str) -> None:
        now = time.monotonic()
        if now - self._warned > 30:  # once per 30 s, not per sentence
            self._warned = now
            log.warning("speech in the earphone failed (%s); using the station speaker", why)
