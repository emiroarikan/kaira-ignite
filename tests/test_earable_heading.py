import math

import numpy as np

from earable.heading import HeadingTracker

UP = np.array([0.0, 0.0, 1.0])
FIELD = np.array([0.0, 20.0, -40.0])  # Earth's field in µT: north and down


def rot_z(deg):
    a = math.radians(deg)
    return np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])


def random_mounting(seed):
    q, _ = np.linalg.qr(np.random.default_rng(seed).normal(size=(3, 3)))
    return q if np.linalg.det(q) > 0 else -q


def simulate(yaw_profile, mounting, fs=50.0, gyro_bias=(0.0, 0.0, 0.0), mag_disturb=None, seed=0,
             head_field=(0.0, 0.0, 0.0), tracker=None):
    """Feed a tracker with what an earphone mounted at `mounting` would measure while the head yaws as given.

    head_field: a magnetic field fixed to the earphone (its own speaker magnet), in device axes."""
    rng = np.random.default_rng(seed)
    tr = tracker or HeadingTracker()
    prev = yaw_profile(0.0)
    n = int(len_s(yaw_profile) * fs)
    for i in range(n):
        t = i / fs
        psi = yaw_profile(t)
        rate = (psi - prev) * fs
        prev = psi
        to_dev = mounting @ rot_z(-psi)            # world -> device
        acc = to_dev @ (9.81 * UP) + rng.normal(0, 0.05, 3)
        gyro = mounting @ np.array([0, 0, rate]) + np.array(gyro_bias) + rng.normal(0, 0.2, 3)
        field = FIELD * (3.0 if mag_disturb and mag_disturb[0] <= t < mag_disturb[1] else 1.0)
        mag = to_dev @ field + np.array(head_field) + rng.normal(0, 0.3, 3)
        tr.update(t, acc, gyro, mag)
    return tr


def len_s(profile):
    return getattr(profile, "seconds", 20.0)


def turn(at_s, by_deg, over_s=2.0, total_s=20.0):
    def f(t):
        return by_deg * min(1.0, max(0.0, (t - at_s) / over_s))
    f.seconds = total_s
    return f


def test_a_left_turn_reads_positive_whatever_the_mounting():
    for seed in range(5):
        tr = simulate(turn(5, 90), random_mounting(seed))
        assert abs(tr.yaw_deg - 90) < 6, (seed, tr.yaw_deg)
        tr = simulate(turn(5, -60), random_mounting(seed + 10))
        assert abs(tr.yaw_deg + 60) < 6, (seed, tr.yaw_deg)


def test_gyro_bias_is_learned_while_still_and_does_not_drift_much():
    still = turn(0, 0, total_s=60.0)
    tr = simulate(still, random_mounting(3), gyro_bias=(0.8, -0.5, 0.6))
    assert abs(tr.yaw_deg) < 10, tr.yaw_deg   # 1.1 deg/s bias would be ~66 deg after a minute without learning


def test_a_disturbed_magnetic_field_is_ignored():
    tr = simulate(turn(5, 45, total_s=25.0), random_mounting(7), mag_disturb=(10.0, 20.0))
    assert abs(tr.yaw_deg - 45) < 6, tr.yaw_deg


# The real OpenEarable reads about (587, 6, 2505) at rest (data/earable_hr_60s.jsonl): a field fixed to the earphone,
# 50 times Earth's. A compass made from it hardly turns with the head, so it must not pull the yaw back.
EARPHONE_MAGNET = (587.0, 6.0, 2505.0)


def test_a_turn_holds_with_the_earphones_own_magnet():
    tr = simulate(turn(5, 90, total_s=30.0), random_mounting(4), head_field=EARPHONE_MAGNET)
    assert abs(tr.yaw_deg - 90) < 6, tr.yaw_deg


def test_the_compass_still_works_when_switched_on_in_a_clean_field():
    tr = simulate(turn(5, 90), random_mounting(5), tracker=HeadingTracker(mag_gain=0.02))
    assert tr.mag_ok and abs(tr.yaw_deg - 90) < 6, (tr.mag_ok, tr.yaw_deg)
