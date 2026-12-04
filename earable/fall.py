"""IMU fall detection: free-fall dip, impact spike, then stillness (T-15, second FallEvent source).

Works on a window of accelerometer samples (n, 3) at a fixed rate. The unit does not matter:
the window's median magnitude is taken as 1 g, so m/s^2 and g both work.
"""
from __future__ import annotations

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
