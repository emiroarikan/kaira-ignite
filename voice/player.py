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
            if proc is not None and proc.returncode is None:  # cancelled: stop the sound now
                with contextlib.suppress(ProcessLookupError):
                    proc.terminate()
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(proc.wait(), 1.0)
            with contextlib.suppress(OSError):
                os.unlink(path)


def get_player() -> Player:
    return Player(os.environ.get("AUDIO_PLAYER", "auto").lower(), os.environ.get("AUDIO_DEVICE") or None)
