"""Speech through the phone relay (D-009, T-16): the phone app stores the WAV and plays it.

    player = EarphonePlayer(get_client, fallback=get_player())   # same play(wav) as voice.player.Player
    await player.play(wav_bytes)

Where it is heard: the OpenEarable app plays the sound with its own media player (`audioplayers`, app source
`websocket_audio_playback_service.dart`), i.e. on the PHONE's current audio output. It reaches the earphone only
when the phone sends its media audio to the earphone over Bluetooth (LE Audio); otherwise it comes out of the phone
speaker. `play_sound` takes no device id.

`get_client()` returns the live OpenWearable IPC client (the hub shares the one PhoneEarable already has open) or
None while the relay is not connected. Each sentence is uploaded once per connection (`store_sound`, codec
`pcm16wav`, id from a hash of the audio; the app keeps it in memory) and then only `play_sound` is sent. `play`
waits as long as the sound lasts, so the speaker queue and the microphone mute work as with the station speaker.
The app stops its current sound before playing a new one; when a sentence is cut off (an urgent one interrupts)
a short silence is played to stop it.

If there is no client, or the relay fails or is slow, the sentence plays on `fallback` (the station speaker), so a
missing phone never makes the station silent. `both=True` plays on both at once.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import io
import logging
import time
import wave
from typing import Any, Awaitable, Callable, Optional

from .player import Player, wav_seconds

log = logging.getLogger(__name__)

GetClient = Callable[[], Optional[Any]]
SILENCE_ID = "kaira_silence"


def wav_format(wav: bytes) -> tuple[int, int]:
    """(sample rate, channels) from the WAV header; the app needs them next to the codec."""
    with wave.open(io.BytesIO(wav)) as w:
        return w.getframerate(), w.getnchannels()


def silence_wav(seconds: float = 0.05, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x00\x00" * int(seconds * rate))
    return buf.getvalue()


class EarphonePlayer:
    def __init__(self, get_client: GetClient, fallback: Optional[Player] = None, both: bool = False,
                 timeout_s: float = 4.0, volume: Optional[float] = None,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self.get_client, self.fallback, self.both = get_client, fallback, both
        self.timeout_s, self.volume, self.sleep = timeout_s, volume, sleep
        self.kind = "phone relay + speaker" if both else "phone relay (earphone)"
        self._stored: set[str] = set()
        self._stored_for: Optional[int] = None  # id() of the client the sounds were uploaded to
        self._warned = 0.0
        self._reported = False
        self._stopper: Optional[asyncio.Task] = None

    async def play(self, wav: bytes) -> None:
        if self.both and self.fallback is not None:
            await asyncio.gather(self._to_phone(wav, fallback=False), self.fallback.play(wav))
        else:
            await self._to_phone(wav, fallback=True)

    async def _to_phone(self, wav: bytes, fallback: bool) -> None:
        client = self.get_client()
        if client is None:
            self._warn("the phone relay is not connected")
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

    async def _store(self, client: Any, sid: str, wav: bytes) -> None:
        rate, channels = wav_format(wav)
        await asyncio.wait_for(client.store_sound_bytes(sid, wav, codec="pcm16wav", sample_rate=rate,
                                                        num_channels=channels), self.timeout_s)
        self._stored.add(sid)

    async def _play_id(self, client: Any, sid: str, wav: bytes) -> Any:
        kw = {"volume": self.volume} if self.volume is not None else {}
        try:
            return await asyncio.wait_for(client.play_sound(sid, **kw), self.timeout_s)
        except Exception as e:  # noqa: BLE001
            if "unknown sound_id" not in str(e).lower():
                raise
            # The app forgot it (restarted with the same connection object): upload again, once.
            self._stored.discard(sid)
            await self._store(client, sid, wav)
            return await asyncio.wait_for(client.play_sound(sid, **kw), self.timeout_s)

    async def _send(self, client: Any, wav: bytes) -> None:
        if self._stored_for != id(client):  # a new connection: the app may have forgotten the sounds
            self._stored, self._stored_for = set(), id(client)
        if self._stopper is not None and not self._stopper.done():
            await self._stopper  # the silence that stops the last sentence must not cut off this one
        sid = "kaira_" + hashlib.sha1(wav).hexdigest()[:12]
        t0 = time.monotonic()
        if sid not in self._stored:
            await self._store(client, sid, wav)
        t1 = time.monotonic()
        reply = await self._play_id(client, sid, wav)
        started = time.monotonic()
        if not self._reported:  # once, so the first test run shows what the app did
            self._reported = True
            log.info("phone relay plays speech: upload %.2f s, start %.2f s, reply %s", t1 - t0, started - t1, reply)
        try:
            rest = wav_seconds(wav) - (time.monotonic() - started)
            if rest > 0:
                await self.sleep(rest)
        except asyncio.CancelledError:
            self._stop_phone(client)  # cut off by an urgent sentence: stop the phone too, not only our wait
            raise

    def _stop_phone(self, client: Any) -> None:
        async def stop() -> None:
            with contextlib.suppress(Exception):
                if SILENCE_ID not in self._stored:
                    await self._store(client, SILENCE_ID, silence_wav())
                await asyncio.wait_for(client.play_sound(SILENCE_ID), self.timeout_s)

        self._stopper = asyncio.ensure_future(stop())  # keep a reference until it is done

    def _warn(self, why: str) -> None:
        now = time.monotonic()
        if now - self._warned > 30:  # once per 30 s, not per sentence
            self._warned = now
            log.warning("speech through the phone relay failed (%s); using the station speaker", why)
