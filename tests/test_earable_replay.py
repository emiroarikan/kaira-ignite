"""T-22: the real recording replayed as a stream, and the hub's replay source."""
import asyncio

from earable.messages import EarableFeatures
from earable.pipeline import EarableProcessor
from earable.replay import FixturePlayer
from hub.bus import Bus
from hub.mock import ReplayEarable


def _hr_series(speed: float, seconds: int) -> list:
    player, proc, out = FixturePlayer.from_fixture(), EarableProcessor(), []
    for _ in range(seconds):
        for c in player.next_chunks(1.0, speed):
            proc.push(c)
        out.append(proc.compute().hr_bpm)
    return out[10:]  # skip the first window fill


def test_replay_loops_with_a_real_heart_rate():
    hrs = _hr_series(1.0, 70)  # past two turns of the 25 s recording
    valid = [h for h in hrs if h is not None]
    assert len(valid) >= 0.75 * len(hrs)  # only the recording's own short dropouts are missing
    assert all(65 < h < 82 for h in valid)


def test_faster_replay_raises_the_measured_heart_rate():
    valid = [h for h in _hr_series(1.4, 30) if h is not None]
    assert valid and all(95 < h < 115 for h in valid)


async def test_replay_earable_publishes_pipeline_features():
    bus = Bus()
    feats = bus.subscribe(EarableFeatures)
    task = asyncio.create_task(ReplayEarable(bus, period_s=0.01).run())
    await asyncio.sleep(0.3)
    task.cancel()
    got = [feats.get_nowait() for _ in range(feats.qsize())]
    assert any(f.hr_bpm and 65 < f.hr_bpm < 82 and f.quality > 0.3 for f in got)


async def test_replay_stays_on_the_wall_clock():
    """The brain drops features more than 10 s old, so the replay must not fall behind over a long run."""
    import time

    bus = Bus()
    feats = bus.subscribe(EarableFeatures)
    task = asyncio.create_task(ReplayEarable(bus, period_s=0.01).run())
    lags = []
    for _ in range(100):  # 100 ticks; each tick used to lose its compute time
        lags.append(time.time() - (await feats.get()).ts)
    task.cancel()
    assert max(lags[20:]) < 0.15
