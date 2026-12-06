"""Plays WAV bytes on the speaker, and can be stopped half-way (an urgent sentence interrupts).

    player = get_player()            # AUDIO_PLAYER = auto | aplay | paplay | afplay | none
    await player.play(wav_bytes)     # returns when done; cancelling the task stops the sound

aplay (ALSA, Jetson) takes AUDIO_DEVICE (e.g. "plughw:1,0", see `aplay -l`). "none" plays nothing and
just waits as long as the sound would last, for tests and silent runs.
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import logging
import os
import shutil
import tempfile
import wave
from collections.abc import AsyncIterable

log = logging.getLogger(__name__)


def wav_seconds(wav: bytes) -> float:
    try:
        with wave.open(io.BytesIO(wav)) as w:
            return w.getnframes() / float(w.getframerate())
    except (wave.Error, EOFError, ZeroDivisionError):
        return 0.0


class Player:
    def __init__(self, kind: str = "auto", device: str | None = None) -> None:
        if kind == "auto":
            kind = next((k for k in ("aplay", "paplay", "afplay") if shutil.which(k)), "none")
        self.kind, self.device = kind, device

    def _cmd(self, path: str) -> list[str]:
        if self.kind == "aplay":
            return ["aplay", "-q"] + (["-D", self.device] if self.device else []) + [path]
        if self.kind == "paplay":
            return ["paplay"] + ([f"--device={self.device}"] if self.device else []) + [path]
        if self.kind == "afplay":
            return ["afplay", path]
        raise ValueError(f"unknown AUDIO_PLAYER {self.kind!r}")

    @property
    def supports_pcm_stream(self) -> bool:
        return self.kind == "aplay"

    async def play_pcm(self, chunks: AsyncIterable[bytes], rate: int) -> None:
        cmd = self._cmd("-")[:-1] + [
            "-t",
            "raw",
            "-f",
            "S16_LE",
            "-c",
            "1",
            "-r",
            str(rate),
            "-",
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdin=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            async for chunk in chunks:
                proc.stdin.write(chunk)
                await proc.stdin.drain()
            proc.stdin.close()
            err = await proc.stderr.read()
            if await proc.wait():
                log.warning(
                    "aplay failed (%s): %s",
                    proc.returncode,
                    err.decode(errors="replace").strip(),
                )
        finally:
            proc.stdin.close()
            await self._terminate(proc)
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                await proc.stdin.wait_closed()

    @staticmethod
    async def _terminate(proc: asyncio.subprocess.Process) -> None:
        if proc.returncode is not None:
            return
        with contextlib.suppress(ProcessLookupError):
            proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), 1.0)
        except asyncio.TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()

    async def play(self, wav: bytes) -> None:
        if self.kind == "none":
            await asyncio.sleep(wav_seconds(wav))
            return
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            f.write(wav)
            path = f.name
        proc = None
        try:
            proc = await asyncio.create_subprocess_exec(*self._cmd(path), stdout=asyncio.subprocess.DEVNULL,
                                                        stderr=asyncio.subprocess.PIPE)
            _, err = await proc.communicate()
            if proc.returncode:
                log.warning("%s failed (%s): %s", self.kind, proc.returncode, err.decode(errors="replace").strip())
        finally:
            if proc is not None:
                await self._terminate(proc)
            with contextlib.suppress(OSError):
                os.unlink(path)


def get_player() -> Player:
    return Player(os.environ.get("AUDIO_PLAYER", "auto").lower(), os.environ.get("AUDIO_DEVICE") or None)
