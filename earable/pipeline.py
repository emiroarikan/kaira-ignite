"""Streaming wrapper: feed `SignalChunk`s in, get `EarableFeatures` out.

    proc = EarableProcessor()
    proc.push(chunk)                # any channel, any order, as the phone relay delivers them
    feats = proc.compute(now)       # call about once per second

Live readers must pass `now` (same clock as the chunk timestamps): if no PPG arrived for `stale_s`,
`compute(now)` reports no heart rate. Without `now` it keeps reporting the last full window, which is
only right for offline work and the replay mock.

Runs on the Jetson inside the hub process (and on a laptop for offline work). The phone only relays.
"""
from __future__ import annotations

import logging
from collections import deque

import numpy as np

from . import features as F
from .messages import EarableFeatures, SignalChunk

log = logging.getLogger(__name__)

PPG_CHANNELS = ("ppg.green", "ppg.ir", "ppg.red")  # candidates for the pulse; ppg.ambient is only a reference
ACC_CHANNELS = ("acc.x", "acc.y", "acc.z")


class EarableProcessor:
    def __init__(
        self,
        fs: float = 50.0,
        window_s: float = 10.0,
        long_window_s: float = 30.0,
        min_perfusion: float = 1e-4,
        motion_block: float = 0.5,
        min_quality: float = 0.3,
        cancel_motion_min: float = 0.05,
        stale_s: float = 2.0,
    ) -> None:
        self.fs = fs
        self.window_s = window_s
        self.long_window_s = long_window_s
        self.min_perfusion = min_perfusion
        self.motion_block = motion_block  # above this motion level HR/HRV are not reported
        self.min_quality = min_quality
        self.cancel_motion_min = cancel_motion_min  # below this the IMU is just sensor noise: do not cancel with it
        self.stale_s = stale_s  # compute(now): no PPG for this long means no heart rate (stream dropout, T-21)
        self._t: dict[str, deque] = {}
        self._v: dict[str, deque] = {}
        self._hr_history: deque[float] = deque(maxlen=5)

    # ---- input ----
    def push(self, chunk: SignalChunk) -> None:
        n = len(chunk.samples)
        if n == 0 or chunk.fs_hz <= 0:
            return
        t = self._t.setdefault(chunk.channel, deque())
        v = self._v.setdefault(chunk.channel, deque())
        t.extend(chunk.ts_start + np.arange(n) / chunk.fs_hz)
        v.extend(chunk.samples)
        horizon = t[-1] - (self.long_window_s + 5.0)
        while t and t[0] < horizon:
            t.popleft()
            v.popleft()

    def _series(self, channel: str) -> tuple[np.ndarray, np.ndarray] | None:
        t = self._t.get(channel)
        if not t or len(t) < 10:
            return None
        return np.asarray(t), np.asarray(self._v[channel])

    def acc_raw(self, window_s: float) -> tuple[np.ndarray, np.ndarray] | None:
        """The last `window_s` seconds of raw accelerometer samples: (times (n,), values (n, 3)), or None.

        Not resampled, for the fall detector (T-15). Needs x, y and z with the same sample times, which is how
        the readers push them (one event gives all three axes)."""
        s = [self._series(c) for c in ACC_CHANNELS]
        if any(x is None for x in s) or len({len(x[0]) for x in s}) != 1:
            return None
        t = s[0][0]
        keep = t >= t[-1] - window_s
        return t[keep], np.column_stack([x[1][keep] for x in s])

    def _uniform(self, channel: str, t0: float, t1: float) -> np.ndarray | None:
        s = self._series(channel)
        if s is None:
            return None
        t, v = s
        if t[0] > t0 + 1.0 or t[-1] < t1 - 1.0:  # not enough coverage of the window
            return None
        return F.resample_uniform(t, v, self.fs, t0, t1)

    # ---- output ----
    def compute(self, now: float | None = None) -> EarableFeatures:
        ends = [self._t[c][-1] for c in PPG_CHANNELS if self._t.get(c)]
        if not ends:
            return EarableFeatures(ts=now or 0.0)
        if now is not None and now - max(ends) > self.stale_s:
            self._hr_history.clear()
            return EarableFeatures(ts=now)  # the stream stopped: never repeat an old heart rate
        t1 = min(ends) if now is None else min(now, max(ends))
        out = EarableFeatures(ts=t1)

        # Motion from the accelerometer (None if no IMU data).
        t0 = t1 - self.window_s
        acc_cols = [self._uniform(c, t0, t1) for c in ACC_CHANNELS]
        acc = np.column_stack(acc_cols) if all(c is not None for c in acc_cols) else None
        if acc is not None:
            out.motion_level = F.motion_level(acc)

        # Pick the PPG channel with the best spectral quality in the short window.
        best = None  # (quality, bpm, channel, cleaned window)
        for ch in PPG_CHANNELS:
            raw = self._uniform(ch, t0, t1)
            if raw is None or F.perfusion_index(raw, self.fs) < self.min_perfusion:
                continue
            bp = F.bandpass(raw, self.fs, *F.BEAT_BAND_HZ)
            if acc is not None and (out.motion_level or 0.0) > self.cancel_motion_min:
                bp = F.remove_motion(bp, acc, self.fs)
            bpm, conc = F.spectral_hr(bp, self.fs)
            q = F.spectral_quality(conc)
            if bpm is not None and (best is None or q > best[0]):
                best = (q, bpm, ch, bp)
        if best is None:
            self._hr_history.clear()
            return out  # no usable signal, e.g. earphone not in the ear

        q, spec_bpm, ch, bp = best
        motion = out.motion_level or 0.0
        out.quality = float(q * (1.0 - 0.7 * motion))
        if out.quality < self.min_quality or motion > self.motion_block:
            self._hr_history.clear()  # do not average pre-motion values into the next valid one
            return out  # report quality and motion only, no HR/HRV: the hub must ignore the vitals

        beats = F.detect_beats(bp, self.fs)
        beat_hr = F.hr_from_intervals(F.clean_intervals(beats))
        # Two independent estimates must agree and the beats must be regular, otherwise it is not a pulse.
        regular = F.interval_regularity(beats)
        if beat_hr is None or abs(beat_hr - spec_bpm) > 10 or regular < 0.7:
            self._hr_history.clear()
            out.quality = min(out.quality, 0.2)
            return out
        hr = beat_hr
        self._hr_history.append(hr)
        w = np.arange(1, len(self._hr_history) + 1)
        out.hr_bpm = float(np.average(list(self._hr_history), weights=w))

        # HRV and breathing need a longer window; use the same channel and the quiet-motion rule.
        tl0 = t1 - self.long_window_s
        raw_long = self._uniform(ch, tl0, t1)
        if raw_long is not None:
            bp_long = F.bandpass(raw_long, self.fs, *F.BEAT_BAND_HZ)
            if acc is not None:
                accl = [self._uniform(c, tl0, t1) for c in ACC_CHANNELS]
                if all(c is not None for c in accl):
                    acc_long = np.column_stack(accl)
                    m_long = F.motion_level(acc_long)
                    if m_long > 0.2:
                        return out  # HRV is only valid at rest
                    if m_long > self.cancel_motion_min:
                        bp_long = F.remove_motion(bp_long, acc_long, self.fs)
            out.hrv_rmssd_ms = F.rmssd_ms(F.detect_beats(bp_long, self.fs))
            out.resp_rate_bpm = F.respiration_rate(raw_long, self.fs)
        return out
