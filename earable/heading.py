"""Which way is the head turned? Yaw from the earphone's IMU, whatever way the earphone sits in the ear.

    tr = HeadingTracker()
    tr.update(t, acc_xyz, gyro_xyz_dps, mag_xyz_uT)    # every IMU sample (50 Hz)
    tr.yaw_deg                                        # relative yaw, unwrapped, + = turned to the LEFT (CCW from above)

- Gravity comes from the low-passed accelerometer; the yaw rate is the gyro projected on it, so the mounting does not
  matter (the earphone axes are tilted in the ear and differ between people).
- Gyro bias is learned while the head is still (it is what makes integrated yaw drift).
- The magnetometer, made horizontal with the same gravity, can pull the yaw slowly towards the compass heading, but
  only while the field strength looks normal (indoors, steel and electronics bend it). It is OFF by default
  (EARABLE_MAG_GAIN=0): the OpenEarable's own speaker magnet gives a field about 50 times Earth's that turns with the
  head, so the uncalibrated compass hardly moves and would pull every real turn back to zero within seconds.
- The yaw is relative: it says how far the head turned, not where the station is. The hub anchors it to the room when
  the person clearly faces the station (hub/brain.py).

Not yet checked on a real turn: the sign of the device axes. `python -m earable.heading <recording.jsonl>` prints
the yaw of a recording; turn the head 90 degrees to the right and check it goes to about -90 (else set YAW_SIGN=-1).
"""
from __future__ import annotations

import math
import os
from typing import Optional, Sequence

import numpy as np

YAW_SIGN = float(os.environ.get("EARABLE_YAW_SIGN", "1"))  # flip if a right turn reads positive on the real device
MAG_GAIN = float(os.environ.get("EARABLE_MAG_GAIN", "0"))  # compass pull per sample; 0 until the magnet is calibrated


def _unit(v: np.ndarray) -> Optional[np.ndarray]:
    n = float(np.linalg.norm(v))
    return None if n < 1e-9 else v / n


class HeadingTracker:
    def __init__(self, gravity_alpha: float = 0.04, bias_alpha: float = 0.02, still_dps: float = 3.0,
                 mag_gain: float = MAG_GAIN, mag_tolerance: float = 0.2, sign: float = YAW_SIGN) -> None:
        self.gravity_alpha, self.bias_alpha, self.still_dps = gravity_alpha, bias_alpha, still_dps
        self.mag_gain, self.mag_tolerance, self.sign = mag_gain, mag_tolerance, sign
        self.yaw_deg = 0.0
        self.still = True
        self.samples = 0
        self._g: Optional[np.ndarray] = None
        self._bias = np.zeros(3)
        self._t: Optional[float] = None
        self._ref: Optional[np.ndarray] = None       # a horizontal reference axis fixed to the head
        self._mag_norm: Optional[float] = None
        self._mag_offset: Optional[float] = None     # compass heading minus our yaw, learned slowly
        self.mag_ok = False

    def update(self, t: float, acc: Sequence[float], gyro_dps: Sequence[float],
               mag: Optional[Sequence[float]] = None) -> float:
        a, w = np.asarray(acc, float), np.asarray(gyro_dps, float)
        self._g = a.copy() if self._g is None else (1 - self.gravity_alpha) * self._g + self.gravity_alpha * a
        up = _unit(self._g)
        dt = 0.0 if self._t is None else min(0.2, max(0.0, t - self._t))  # gaps (BLE drops) are not integrated
        self._t = t
        self.samples += 1
        if up is None:
            return self.yaw_deg
        self.still = float(np.linalg.norm(w - self._bias)) < self.still_dps
        if self.still:  # gyro bias, learned only while the head does not move
            self._bias = (1 - self.bias_alpha) * self._bias + self.bias_alpha * w
        rate = float(np.dot(w - self._bias, up))  # deg/s about the vertical
        self.yaw_deg += self.sign * rate * dt
        if mag is not None and self.mag_gain > 0:
            self._fuse_mag(np.asarray(mag, float), up, dt)
        return self.yaw_deg

    def _fuse_mag(self, m: np.ndarray, up: np.ndarray, dt: float) -> None:
        norm = float(np.linalg.norm(m))
        if norm < 1e-6:
            return
        self._mag_norm = norm if self._mag_norm is None else 0.999 * self._mag_norm + 0.001 * norm
        self.mag_ok = abs(norm - self._mag_norm) <= self.mag_tolerance * self._mag_norm
        if not self.mag_ok:
            return
        if self._ref is None:  # a head-fixed axis that is not vertical, flattened onto the horizontal plane
            axis = np.eye(3)[int(np.argmin(np.abs(up)))]
            self._ref = axis
        ref_h = _unit(self._ref - np.dot(self._ref, up) * up)
        m_h = _unit(m - np.dot(m, up) * up)
        if ref_h is None or m_h is None:
            return
        # angle of north as seen from the head; it turns the opposite way to the head
        north = math.degrees(math.atan2(float(np.dot(np.cross(ref_h, m_h), up)), float(np.dot(ref_h, m_h))))
        compass = -north * self.sign
        diff = compass - self.yaw_deg
        if self._mag_offset is None:
            self._mag_offset = diff
            return
        err = (diff - self._mag_offset + 180.0) % 360.0 - 180.0
        self.yaw_deg += self.mag_gain * err * min(1.0, dt * 50.0)  # a slow pull, about 2% per sample at 50 Hz


def _replay(path: str) -> None:
    """Print the yaw of a probe.py recording once per second (to check the sign on a real head turn)."""
    import json

    tr, last, acc, gyro, mag, t_print = HeadingTracker(), {}, None, None, None, None
    for line in open(path):
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        s, d = ev.get("sensor", ""), ev.get("data", {})
        t, v = d.get("timestamp", 0) / 1e6, d.get("values")
        if not v:
            continue
        if s.startswith("accelerometer_0"):
            acc = v
        elif s.startswith("gyroscope"):
            gyro = v
        elif s.startswith("magnetometer"):
            mag = v
        if s.startswith("gyroscope") and acc is not None:
            tr.update(t, acc, gyro, mag)
            if t_print is None or t - t_print >= 1.0:
                t_print = t
                print(f"{t - (last.setdefault('t0', t)):6.1f} s  yaw {tr.yaw_deg:7.1f} deg  "
                      f"{'still' if tr.still else 'moving'}  mag {'ok' if tr.mag_ok else '--'}")


if __name__ == "__main__":
    import sys

    _replay(sys.argv[1])
