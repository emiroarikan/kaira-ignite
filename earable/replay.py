"""Replay a real OpenEarable recording as a live stream of `SignalChunk`s (T-22).

    player = FixturePlayer.from_fixture()          # the 25 s rest recording in tests/fixtures/
    chunks = player.next_chunks(1.0, speed=1.0)    # one second of every channel

The recording plays forward, then backward, forever (ping-pong), so the loop has no jump that the
pipeline would reject. The rest recording has one stretch (about 20 to 22 s) where the pipeline itself
reports no heart rate; that dropout is real and stays in.

`speed` > 1 plays it faster, which raises the heart rate the pipeline measures by the same factor:
a stand-in for a stress spike that still runs the real signal through `EarableProcessor`.
It is not real stress data.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from .messages import SignalChunk

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
PPG_CHANNELS = ("ppg.red", "ppg.ir", "ppg.green", "ppg.ambient")  # column order of earable_rest_ppg.csv
ACC_CHANNELS = ("acc.x", "acc.y", "acc.z")  # column order of earable_rest_acc.csv


def _load(path: Path) -> tuple[np.ndarray, np.ndarray]:
    data = np.loadtxt(path, delimiter=",", comments="#", skiprows=3)
    return data[:, 0], data[:, 1:]


class FixturePlayer:
    def __init__(self, channels: dict[str, np.ndarray], fs: float = 50.0, t0: float = 0.0,
                 pingpong: bool = True) -> None:
        if pingpong:
            channels = {ch: np.concatenate([v, v[-2:0:-1]]) for ch, v in channels.items()}
        self.channels = channels  # channel name -> samples on a uniform grid at `fs`
        self.fs = fs
        self.n = min(len(v) for v in channels.values())
        self._pos = 0.0  # read position in recording samples (fractional when speed != 1)
        self._t = t0  # stream time of the next output sample

    @classmethod
    def from_fixture(cls, name: str = "earable_rest", fs: float = 50.0, t0: float = 0.0,
                     pingpong: bool = True) -> "FixturePlayer":
        """Load `<name>_ppg.csv` and `<name>_acc.csv` and resample both onto one grid at `fs`."""
        tp, ppg = _load(FIXTURES / f"{name}_ppg.csv")
        ta, acc = _load(FIXTURES / f"{name}_acc.csv")
        start, end = max(tp[0], ta[0]), min(tp[-1], ta[-1])
        grid = np.arange(start, end, 1.0 / fs)
        chans = {ch: np.interp(grid, tp, ppg[:, i]) for i, ch in enumerate(PPG_CHANNELS)}
        chans.update({ch: np.interp(grid, ta, acc[:, i]) for i, ch in enumerate(ACC_CHANNELS)})
        return cls(chans, fs, t0, pingpong)

    def next_chunks(self, duration_s: float, speed: float = 1.0) -> list[SignalChunk]:
        """The next `duration_s` of stream at `fs`, reading the recording `speed` times faster."""
        k = int(round(duration_s * self.fs))
        idx = (self._pos + speed * np.arange(k)) % self.n
        self._pos = float((self._pos + speed * k) % self.n)
        lo = np.floor(idx).astype(int)
        hi = (lo + 1) % self.n
        frac = idx - lo
        out = [SignalChunk(self._t, self.fs, ch, (v[lo] * (1 - frac) + v[hi] * frac).tolist())
               for ch, v in self.channels.items()]
        self._t += k / self.fs
        return out
