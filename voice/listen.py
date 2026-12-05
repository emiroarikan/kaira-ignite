"""Microphone -> speech segments -> text (D-007).

    MicSource (30 ms blocks) -> Segmenter (energy VAD) -> STT in a thread -> on_text(text)

- `MicSource` backends: sounddevice (PortAudio), arecord (Linux/ALSA subprocess), phone (the phone's microphone
  over a WebSocket, voice/phonemic.py), none, and FakeMic for tests.
  Choose with MIC_BACKEND=auto|sounddevice|arecord|phone|none and MIC_DEVICE (name or index; ALSA name for arecord).
- `Segmenter` is pure: feed it blocks, it tells you when a speech segment starts and ends.
- `Listener` glues it together. It drops audio while the station speaks (so it does not hear itself) and never
  blocks the event loop: transcription runs in a thread on a small queue; if it falls behind, the oldest
  segment is dropped and logged.
- Barge-in (optional, `barge_in`): while the station speaks, the microphone keeps listening in short pieces,
  but such a piece reaches `on_text` only if `barge_in(text)` says so (the hub passes "is it a stop?"). So
  "stop" cuts the station off, and the station's own voice ("...call for help") can never trigger anything.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from typing import TYPE_CHECKING, Awaitable, Callable, Optional

import numpy as np

if TYPE_CHECKING:
    from .stt import STT

log = logging.getLogger(__name__)

RATE = 16000
BLOCK = 480  # 30 ms


# --------------------------------------------------------------------------------------- segmenter
class Segmenter:
    """Adaptive energy VAD. `feed(block)` returns a list of events:

    ("start", None)    speech began
    ("end", pcm)       speech ended; pcm is float32 mono (pre-roll included), or None if it was too short
    """

    def __init__(self, rate: int = RATE, block: int = BLOCK, factor: float = 3.0, min_rms: float = 0.01,
                 preroll_s: float = 0.3, end_silence_s: float = 0.7, min_speech_s: float = 0.35,
                 max_s: float = 8.0, init_floor: float = 0.003) -> None:
        bs = block / rate
        self.factor, self.min_rms = factor, min_rms
        self.floor = init_floor
        self._preroll: deque[np.ndarray] = deque(maxlen=max(1, round(preroll_s / bs)))
        self._end_blocks = max(1, round(end_silence_s / bs))
        self._min_blocks = max(1, round(min_speech_s / bs))
        self._max_blocks = max(1, round(max_s / bs))
        self._buf: list[np.ndarray] = []
        self._rms: list[float] = []
        self._quiet = 0
        self._pre_n = 0
        self.in_speech = False

    @property
    def threshold(self) -> float:
        return max(self.floor * self.factor, self.min_rms)

    def reset(self) -> None:
        self._preroll.clear()
        self._buf, self._rms, self._quiet, self.in_speech = [], [], 0, False

    @property
    def length_s(self) -> float:
        """How long the current speech segment is so far (0 when not in speech)."""
        return sum(len(b) for b in self._buf) / RATE if self.in_speech else 0.0

    def cut(self) -> Optional[np.ndarray]:
        """End the current segment now (no noise-floor learning); its pcm, or None if it was too short."""
        return self._finish(trim=0) if self.in_speech else None

    def feed(self, block: np.ndarray) -> list[tuple[str, Optional[np.ndarray]]]:
        rms = float(np.sqrt(np.mean(np.square(block, dtype=np.float64)))) if block.size else 0.0
        loud = rms > self.threshold
        events: list[tuple[str, Optional[np.ndarray]]] = []
        if not self.in_speech:
            if loud:
                self.in_speech = True
                self._pre_n = len(self._preroll)
                self._buf = list(self._preroll) + [block]
                self._rms = [rms]
                self._quiet = 0
                self._preroll.clear()
                events.append(("start", None))
            else:
                self._preroll.append(block)
                # fast down, slow up: a door slam must not deafen us
                a = 0.1 if rms < self.floor else 0.005
                self.floor = max(0.0005, (1 - a) * self.floor + a * rms)
            return events
        self._buf.append(block)
        self._rms.append(rms)
        self._quiet = 0 if loud else self._quiet + 1
        if self._quiet >= self._end_blocks:
            events.append(("end", self._finish(trim=self._quiet)))
        elif len(self._buf) >= self._max_blocks:
            # Cut. Constant loud noise has no pauses: its quiet 10th percentile is the new floor.
            p10 = float(np.percentile(self._rms, 10))
            if p10 >= 0.6 * float(np.median(self._rms)):  # stationary = noise; speech has dips
                self.floor = max(self.floor, p10)
            events.append(("end", self._finish(trim=0)))
        return events

    def _finish(self, trim: int) -> Optional[np.ndarray]:
        keep = len(self._buf) - max(0, trim - 2)  # leave ~60 ms of tail
        voiced = len(self._buf) - self._pre_n - trim
        pcm = np.concatenate(self._buf[:keep]).astype(np.float32) if voiced >= self._min_blocks else None
        self._buf, self._rms, self._quiet, self.in_speech = [], [], 0, False
        return pcm


# ----------------------------------------------------------------------------------------- sources
class MicSource:
    """Delivers float32 mono 16 kHz blocks of BLOCK samples through an asyncio queue.

    Subclasses push blocks from any thread with `_push`. The queue is bounded: the oldest block is dropped
    when the consumer is too slow, and the drops are logged.
    """

    name = "base"

    def __init__(self, max_blocks: int = 200) -> None:
        self.max_blocks = max_blocks
        self._q: asyncio.Queue[Optional[np.ndarray]] = asyncio.Queue()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self.dropped = 0

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()

    async def stop(self) -> None:
        pass

    def _push(self, block: Optional[np.ndarray]) -> None:
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._put, block)

    def _put(self, block: Optional[np.ndarray]) -> None:
        if self._q.qsize() >= self.max_blocks:
            with contextlib.suppress(asyncio.QueueEmpty):
                self._q.get_nowait()
            self.dropped += 1
            if self.dropped % 100 == 1:
                log.warning("mic buffer overflow: dropped %d blocks so far", self.dropped)
        self._q.put_nowait(block)

    async def get(self) -> Optional[np.ndarray]:
        """Next block, or None when the source has ended."""
        return await self._q.get()


class NullMic(MicSource):
    name = "none"

    async def get(self) -> Optional[np.ndarray]:
        await asyncio.Event().wait()  # never any audio
        return None


class FakeMic(MicSource):
    """Feeds a given array (float32 or int16) in 30 ms blocks, then ends (get returns None)."""

    name = "fake"

    def __init__(self, audio: np.ndarray, realtime: bool = False) -> None:
        super().__init__(max_blocks=10**9)
        if audio.dtype == np.int16:
            audio = audio.astype(np.float32) / 32768.0
        audio = audio.astype(np.float32)
        pad = (-len(audio)) % BLOCK
        self.audio = np.concatenate([audio, np.zeros(pad, np.float32)])
        self.realtime = realtime
        self.pos = 0  # samples handed out

    async def get(self) -> Optional[np.ndarray]:
        if self.pos >= len(self.audio):
            return None
        block = self.audio[self.pos:self.pos + BLOCK]
        self.pos += BLOCK
        if self.realtime:
            await asyncio.sleep(BLOCK / RATE)
        else:
            await asyncio.sleep(0)
        return block


class SoundDeviceMic(MicSource):
    name = "sounddevice"

    def __init__(self, device: Optional[str] = None) -> None:
        super().__init__()
        self.device: Optional[object] = int(device) if device and device.isdigit() else (device or None)
        self._stream = None

    async def start(self) -> None:
        await super().start()
        import sounddevice as sd  # lazy: PortAudio may be missing

        def cb(indata, frames, t, status) -> None:  # runs in PortAudio's thread
            if status:
                log.debug("sounddevice status: %s", status)
            self._push(indata[:, 0].astype(np.float32) / 32768.0)

        self._stream = sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=BLOCK,
                                      device=self.device, callback=cb)
        self._stream.start()
        log.info("microphone: sounddevice, device %s", self.device if self.device is not None else "default")

    async def stop(self) -> None:
        if self._stream is not None:
            with contextlib.suppress(Exception):
                self._stream.stop()
                self._stream.close()
            self._stream = None


class ArecordMic(MicSource):
    name = "arecord"

    def __init__(self, device: Optional[str] = None) -> None:
        super().__init__()
        self.device = device or None
        self._proc: Optional[subprocess.Popen] = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def _cmd(self) -> list[str]:
        cmd = ["arecord", "-q", "-f", "S16_LE", "-r", str(RATE), "-c", "1", "-t", "raw"]
        return cmd + (["-D", self.device] if self.device else [])

    async def start(self) -> None:
        await super().start()
        self._thread = threading.Thread(target=self._run, name="arecord", daemon=True)
        self._thread.start()
        log.info("microphone: arecord, device %s", self.device or "default")

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._proc = subprocess.Popen(self._cmd(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
                while not self._stop.is_set():
                    raw = self._proc.stdout.read(BLOCK * 2)
                    if len(raw) < BLOCK * 2:
                        break
                    self._push(np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0)
            except Exception as e:  # noqa: BLE001
                log.error("arecord failed: %s", e)
            finally:
                if self._proc is not None:
                    with contextlib.suppress(Exception):
                        self._proc.kill()
                        self._proc.wait()  # no zombie per retry
            if not self._stop.is_set():
                log.error("arecord stopped; retrying in 3 s (device unplugged?)")
                self._stop.wait(3)

    async def stop(self) -> None:
        self._stop.set()
        if self._proc is not None:
            with contextlib.suppress(Exception):
                self._proc.kill()


def _sd_input_devices() -> list[str]:
    """Names of input devices PortAudio sees. Raises if sounddevice or PortAudio is missing."""
    import sounddevice as sd

    return [d["name"] for d in sd.query_devices() if d.get("max_input_channels", 0) > 0]


def resolve_backend(backend: Optional[str] = None) -> str:
    """The concrete backend (sounddevice | arecord | phone | none) for MIC_BACKEND, resolving "auto"."""
    backend = (backend or os.environ.get("MIC_BACKEND", "auto")).lower()
    if backend != "auto":
        if backend not in ("sounddevice", "arecord", "phone", "none"):
            raise ValueError(f"unknown MIC_BACKEND {backend!r} (auto | sounddevice | arecord | phone | none)")
        return backend
    with contextlib.suppress(Exception):
        if _sd_input_devices():
            return "sounddevice"
    if sys.platform.startswith("linux") and shutil.which("arecord"):
        return "arecord"
    return "none"


def get_mic(backend: Optional[str] = None, device: Optional[str] = None,
            phone_ips: Optional[list[str]] = None) -> MicSource:
    b = resolve_backend(backend)
    device = device or os.environ.get("MIC_DEVICE") or None
    if b == "sounddevice":
        return SoundDeviceMic(device)
    if b == "arecord":
        return ArecordMic(device)
    if b == "phone":  # the phone's microphone over a WebSocket (D-019)
        from .phonemic import PhoneMic

        extra = [x.strip() for x in os.environ.get("PHONE_MIC_ALLOW", "").split(",")]
        return PhoneMic(int(os.environ["PHONE_MIC_PORT"]) if os.environ.get("PHONE_MIC_PORT") else None,
                        allow_from=list(phone_ips or []) + extra)
    return NullMic()


# ---------------------------------------------------------------------------------------- listener
OnText = Callable[[str], Awaitable[None]]
OnSpeech = Callable[[bool], Awaitable[None]]


class Listener:
    def __init__(self, stt: "STT", on_text: OnText, on_speech: Optional[OnSpeech] = None,
                 is_muted: Callable[[], bool] = lambda: False, source: Optional[MicSource] = None,
                 mute_tail_s: float = 0.6, max_pending: int = 3, segmenter: Optional[Segmenter] = None,
                 clock: Callable[[], float] = time.monotonic, barge_in: Optional[Callable[[str], bool]] = None,
                 barge_piece_s: float = 2.0) -> None:
        self.stt, self.on_text, self.on_speech, self.is_muted = stt, on_text, on_speech, is_muted
        self.source = source if source is not None else get_mic()
        self.mute_tail_s, self.max_pending = mute_tail_s, max_pending
        self.seg = segmenter or Segmenter()
        self.clock = clock
        self.barge_in, self.barge_piece_s = barge_in, barge_piece_s
        self._muted_until = 0.0
        self._barge = False      # the current segment overlaps the station's own speech
        self._announced = False  # on_speech(True) was sent for the current segment
        self.dropped_segments = 0
        self._segments: Optional[asyncio.Queue] = None

    async def _speech(self, on: bool) -> None:
        if self.on_speech:
            try:
                await self.on_speech(on)
            except Exception:  # noqa: BLE001 - a broken screen must not stop listening
                log.exception("on_speech failed")

    def _muted(self) -> bool:
        now = self.clock()
        if self.is_muted():
            self._muted_until = now + self.mute_tail_s
            return True
        return now < self._muted_until

    def _enqueue(self, pcm: np.ndarray, barge: bool = False) -> None:
        q = self._segments
        while q.qsize() >= self.max_pending:
            with contextlib.suppress(asyncio.QueueEmpty):
                q.get_nowait()
                q.task_done()
            self.dropped_segments += 1
            log.warning("transcription is behind: dropped the oldest speech segment")
        q.put_nowait((pcm, barge))

    async def _worker(self) -> None:
        while True:
            pcm, barge = await self._segments.get()
            try:
                await self._handle(pcm, barge)
            finally:
                self._segments.task_done()

    async def _handle(self, pcm: np.ndarray, barge: bool = False) -> None:
        t = time.time()
        try:
            text = (await asyncio.to_thread(self.stt.transcribe, pcm)).strip()
        except Exception:  # noqa: BLE001
            log.exception("transcription failed")
            return
        if barge:
            ok = False
            with contextlib.suppress(Exception):
                ok = bool(text) and self.barge_in(text)
            log.debug("heard while speaking %r: %s", text, "passes" if ok else "ignored")
            if not ok:
                return  # most likely the station's own voice
        log.info("heard %r (%.1f s of audio, %.2f s to transcribe)", text, len(pcm) / RATE, time.time() - t)
        if text:
            try:
                await self.on_text(text)
            except Exception:  # noqa: BLE001
                log.exception("on_text failed")

    async def _end_segment(self, pcm: Optional[np.ndarray]) -> None:
        if self._announced:
            self._announced = False
            await self._speech(False)
        if pcm is not None:
            self._enqueue(pcm, self._barge)
        self._barge = False

    async def run(self) -> None:
        self._segments = asyncio.Queue()
        worker = asyncio.create_task(self._worker())
        try:
            await self.source.start()
            while True:
                block = await self.source.get()
                if block is None:
                    break
                muted = self._muted()
                if muted and self.barge_in is None:
                    if self.seg.in_speech or self.seg._preroll:
                        was = self.seg.in_speech
                        self.seg.reset()
                        if was:
                            await self._end_segment(None)
                    continue
                if muted and self.seg.in_speech:
                    self._barge = True
                for kind, pcm in self.seg.feed(block):
                    if kind == "start":
                        self._barge = muted
                        if not muted:  # no ear badge on the screen for the station's own voice
                            self._announced = True
                            await self._speech(True)
                    else:
                        await self._end_segment(pcm)
                if self._barge and self.seg.length_s >= self.barge_piece_s:
                    await self._end_segment(self.seg.cut())  # short pieces: a "stop" must not wait for silence
            await self._segments.join()  # source ended (tests, unplugged): finish queued segments
        finally:
            worker.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await worker
            with contextlib.suppress(Exception):
                await self.source.stop()
