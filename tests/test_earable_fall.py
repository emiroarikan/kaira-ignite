"""T-15: IMU fall detection in the live path. A synthetic fall (impact spike, then stillness) is injected into
calm accelerometer data: the real rest fixture, and a pure synthetic stream."""
import asyncio

import numpy as np
import pytest

from earable.eval_rest import DATA, imu_falls, load_events
from earable.fall import FallWatcher
from earable.messages import SignalChunk
from earable.pipeline import EarableProcessor
from earable.phone_ws import PhoneEarable
from earable.replay import FixturePlayer
from hub.messages import FallEvent
from test_earable_phone_ws import FakeRelay

G = 9.81


def calm(n_s: float, seed: int = 0) -> np.ndarray:
    """Seated wearer: gravity on a tilted axis plus a little noise, 50 Hz, (n, 3) in m/s^2."""
    rng = np.random.default_rng(seed)
    base = np.array([-6.5, 6.5, 4.3])
    return base + rng.normal(0, 0.02, (int(n_s * 50), 3))


def inject_fall(acc: np.ndarray, at_s: float, peak_g: float = 4.0) -> np.ndarray:
    """Free-fall dip (0.2 s), one impact sample, a bounce, then the earphone lies still (the calm data goes on)."""
    out, i = acc.copy(), int(at_s * 50)
    u = out[i] / np.linalg.norm(out[i])  # direction of gravity
    out[i - 10 : i] = u * 0.2 * G
    out[i] = u * peak_g * G
    out[i + 1] = u * 1.8 * G
    out[i + 2] = u * 0.5 * G
    return out


def run(acc: np.ndarray, t0: float = 100.0):
    """Feed one second at a time into the processor and the watcher, like the live reader. -> [(time, detection)]"""
    proc, watcher, found = EarableProcessor(), FallWatcher(), []
    for s in range(len(acc) // 50):
        for j, ch in enumerate(("acc.x", "acc.y", "acc.z")):
            proc.push(SignalChunk(t0 + s, 50.0, ch, acc[s * 50 : (s + 1) * 50, j].tolist()))
        det = watcher.check(proc)
        if det:
            found.append((t0 + s + 1, det))
    return found


def test_synthetic_fall_is_detected_once_after_the_stillness():
    found = run(inject_fall(calm(40), at_s=20.0))
    assert len(found) == 1
    seen_at, det = found[0]
    assert det.impact_ts == pytest.approx(120.0, abs=0.1)
    assert 2.5 <= seen_at - det.impact_ts <= 4.0  # needs 0.5 s bounce skip + 2 s stillness
    assert det.peak_g == pytest.approx(4.0, abs=0.3)
    assert 0.6 < det.confidence < 0.9


def test_harder_impact_means_higher_confidence():
    soft = run(inject_fall(calm(40), 20.0, peak_g=3.0))[0][1]
    hard = run(inject_fall(calm(40), 20.0, peak_g=6.0))[0][1]
    assert soft.confidence < hard.confidence <= 0.9 + 1e-9


def test_impact_followed_by_walking_is_not_a_fall():
    acc = inject_fall(calm(40), 20.0)
    t = np.arange(len(acc)) / 50
    acc[21 * 50 :] += 6.0 * np.sin(2 * np.pi * 2.0 * t[21 * 50 :])[:, None]  # keeps moving at 2 Hz, about 0.6 g
    assert run(acc) == []


def test_bump_without_a_spike_and_calm_data_are_not_falls():
    assert run(calm(40)) == []
    acc = calm(40)
    acc[1000:] += 4.0 * np.sin(2 * np.pi * 0.5 * np.arange(len(acc) - 1000) / 50)[:, None]  # slow sway, under 1.5 g
    assert run(acc) == []


def test_fall_in_the_real_rest_recording():
    """Real accelerometer noise (the 25 s fixture, looped to 45 s) with a fall injected at 15 s."""
    p = FixturePlayer.from_fixture(pingpong=True)
    chunks = p.next_chunks(45.0)
    acc = np.column_stack([next(c.samples for c in chunks if c.channel == ch) for ch in ("acc.x", "acc.y", "acc.z")])
    assert run(acc) == []
    found = run(inject_fall(acc, 15.0))
    assert len(found) == 1 and found[0][1].impact_ts == pytest.approx(115.0, abs=0.1)


def test_gap_in_the_stream_does_not_fake_stillness():
    """An impact, then a dropout of 3 s, then calm data: the 2 s of stillness are not real, so no fall."""
    acc = inject_fall(calm(40), 20.0)
    proc, watcher, found = EarableProcessor(), FallWatcher(), []
    for s in range(40):
        if 21 <= s < 24:
            continue  # the relay delivers nothing for 3 s
        for j, ch in enumerate(("acc.x", "acc.y", "acc.z")):
            proc.push(SignalChunk(100.0 + s, 50.0, ch, acc[s * 50 : (s + 1) * 50, j].tolist()))
        found.append(watcher.check(proc))
    assert not any(found)


class FallRelay(FakeRelay):
    """The fake phone relay, with a fall injected into the accelerometer events (device time 8 s of each session)."""

    def events(self, prefix, axes, offset_s):
        ev = super().events(prefix, axes, offset_s)
        if prefix == "acc":
            v = np.array(ev[400]["values"])
            ev[400]["values"] = list(v / np.linalg.norm(v) * 4.0 * G)
        return ev


async def _run_phone(relay, **kw):
    feats, falls = [], []
    src = PhoneEarable("ws://fake", feats.append, period_s=0.05, stall_s=0.4, stale_s=0.2, retry_s=0.05,
                       client_factory=relay, publish_fall=falls.append, **kw)
    src.impact_lag_s = 0.0 if kw else 3.0
    task = asyncio.create_task(src.run())
    await asyncio.sleep(1.5)
    task.cancel()
    return falls


async def test_phone_earable_publishes_an_imu_fall_event():
    falls = await _run_phone(FallRelay())
    assert falls and all(isinstance(f, FallEvent) and f.source == "imu" and 0.6 <= f.confidence <= 0.9 for f in falls)


async def test_phone_earable_calm_data_publishes_no_fall():
    assert await _run_phone(FakeRelay()) == []


@pytest.mark.skipif(not (DATA / "eduroam_rest_2min_raw.jsonl").exists(), reason="recording not in data/")
def test_no_imu_fall_in_a_real_rest_recording():
    found, peak, secs = imu_falls(load_events(DATA / "eduroam_rest_2min_raw.jsonl"))
    assert secs > 90 and peak < 1.5 and found == []


def test_worn_history_rules():
    from earable.fall import WornHistory

    def hist(good_from, bad_from, n=20):
        h = WornHistory()
        for i in range(n):
            h.add(float(i), good_from <= i < bad_from)
        return h

    assert hist(0, 20).worn_before(15.0)  # in the ear the whole time
    assert not hist(100, 100).worn_before(15.0)  # never a usable pulse: on the table
    assert not hist(0, 8).worn_before(15.0)  # taken out at 8 s, put down at 15 s: the last 5 s are bad
    assert hist(0, 20).worn_before(15.0) and WornHistory().worn_before(15.0)  # no history: unknown counts as worn
    h = WornHistory()
    for i in range(20):
        h.add(float(i), i < 14.4)  # the motion of the fall itself spoils the last 0.5 s only
    assert h.worn_before(15.0)


class NotWornRelay(FallRelay):
    """The earbud lies on a table: the PPG channels carry no pulse (flat), the accelerometer still has the impact."""

    def events(self, prefix, axes, offset_s):
        ev = super().events(prefix, axes, offset_s)
        if prefix == "ppg":
            for e in ev:
                e["values"] = [1000.0 for _ in e["values"]]
        return ev


async def test_phone_earable_ignores_an_imu_fall_when_not_worn():
    # the fake relay is fast: shrink the look-back to the 1.5 s of the test, there is no 3 s recognition lag
    assert await _run_phone(NotWornRelay(), worn_kwargs=dict(span_s=1.4, guard_s=0.0)) == []


def test_loose_fit_with_a_pulse_now_and_then_still_counts_as_worn():
    from earable.fall import WornHistory

    h = WornHistory()
    for i in range(20):  # one good tick in five, like a loosely fitted earphone
        h.add(float(i), good=(i % 5 == 0))
    assert h.worn_before(20.0)
    h2 = WornHistory()
    for i in range(20):  # out of the ear: never a usable pulse
        h2.add(float(i), good=False)
    assert not h2.worn_before(20.0)
