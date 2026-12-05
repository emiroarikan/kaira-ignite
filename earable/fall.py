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


class WornHistory:
    """Was the earphone in the ear before an impact? Puts-down-on-a-table looks like a fall (impact, then stillness).

    One entry per feature tick: `add(t, good)` with good = the PPG gave a usable pulse (quality over the pipeline's
    minimum, or a heart rate). No PPG samples at all counts as not good. `worn_before(impact_t)` looks at the
    `span_s` seconds before the impact (the last `guard_s` before it are skipped: the motion of the fall itself lowers
    the quality). Not worn when fewer than `min_good` of the ticks there were good; the default means "not a single
    good tick", i.e. clearly out of the ear: a loosely fitted earphone (some runs give a pulse in only 20% of the
    seconds) must still report a real fall. No ticks in that span (just connected): unknown, so worn, because a
    missed fall is worse than one needless countdown that can be cancelled.
    """

    def __init__(self, span_s: float = 5.0, guard_s: float = 0.5, min_good: float = 0.01, keep_s: float = 30.0) -> None:
        self.span_s, self.guard_s, self.min_good, self.keep_s = span_s, guard_s, min_good, keep_s
        self._h: list[tuple[float, bool]] = []

    def add(self, t: float, good: bool) -> None:
        self._h.append((t, good))
        while self._h and self._h[0][0] < t - self.keep_s:
            self._h.pop(0)

    def worn_before(self, impact_t: float) -> bool:
        w = [g for t, g in self._h if impact_t - self.span_s <= t <= impact_t - self.guard_s]
        return not w or sum(w) / len(w) >= self.min_good
