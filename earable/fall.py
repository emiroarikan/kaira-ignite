"""IMU fall detection: free-fall dip, impact spike, then stillness (T-15, second FallEvent source).

Works on a window of accelerometer samples (n, 3) at a fixed rate. The unit does not matter:
the window's median magnitude is taken as 1 g, so m/s^2 and g both work.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def detect_impact_then_stillness(
    acc_xyz: np.ndarray,
    fs: float,
    impact_g: float = 2.5,
    still_s: float = 2.0,
    still_std_g: float = 0.08,
) -> float | None:
    """Return the impact time in seconds from the window start, or None if no fall pattern.

    Pattern: magnitude over `impact_g`, then `still_s` seconds with a small spread (the person lies still).
    The window must contain the impact and at least `still_s` seconds after it.
    """
    if acc_xyz.shape[0] < int((still_s + 1.0) * fs):
        return None
    mag = np.linalg.norm(acc_xyz, axis=1)
    g = float(np.median(mag))
    if g <= 1e-6:
        return None
    mag = mag / g
    n_still = int(still_s * fs)
    for i in np.flatnonzero(mag > impact_g):
        tail = mag[i + int(0.5 * fs) : i + int(0.5 * fs) + n_still]  # skip the bounce right after impact
        if len(tail) == n_still and np.std(tail) < still_std_g:
            return float(i / fs)
    return None


@dataclass
class FallDetection:
    impact_ts: float  # device time of the impact, seconds (same clock as the chunks pushed into the processor)
    peak_g: float  # peak acceleration around the impact, in units of the window's median magnitude
    confidence: float  # 0.6 for an impact just over the threshold, up to 0.9 at 5 g or more


class FallWatcher:
    """Runs `detect_impact_then_stillness` over the recent accelerometer samples of an `EarableProcessor` (T-15).

        watcher = FallWatcher()
        det = watcher.check(proc)      # about once per second; returns a FallDetection once per fall, else None

    A fall is only seen about `still_s + 0.5` seconds after the impact, because the stillness after it is part of
    the pattern. The same impact is reported once; a second one within `cooldown_s` is ignored. Raw samples are used
    (not the resampled grid) so that a one-sample spike keeps its height; a window is cut at the last stream gap.
    """

    def __init__(self, window_s: float = 8.0, cooldown_s: float = 5.0, max_gap_s: float = 0.2, **detector_kwargs) -> None:
        self.window_s, self.cooldown_s, self.max_gap_s = window_s, cooldown_s, max_gap_s
        self.detector_kwargs = detector_kwargs
        self._last_impact: float | None = None

    def check(self, proc) -> FallDetection | None:
        w = proc.acc_raw(self.window_s)
        if w is None:
            return None
        t, acc = w
        gaps = np.flatnonzero(np.diff(t) > self.max_gap_s)
        if len(gaps):  # a dropout in the window: the index to seconds mapping only holds after it
            t, acc = t[gaps[-1] + 1 :], acc[gaps[-1] + 1 :]
        if len(t) < 50:
            return None
        fs = (len(t) - 1) / (t[-1] - t[0])
        imp = detect_impact_then_stillness(acc, fs, **self.detector_kwargs)
        if imp is None:
            return None
        impact_ts = float(t[0] + imp)
        if self._last_impact is not None and impact_ts - self._last_impact < self.cooldown_s:
            return None  # the same impact again (the window still holds it), or a bounce
        self._last_impact = impact_ts
        mag = np.linalg.norm(acc, axis=1)
        i = int(round(imp * fs))
        peak = float(np.max(mag[i : i + int(0.3 * fs) + 1]) / np.median(mag))
        conf = 0.6 + 0.3 * min(1.0, max(0.0, (peak - 2.5) / 2.5))
        return FallDetection(impact_ts, peak, conf)
