import asyncio

from earable.messages import EarableFeatures
from hub.bus import Bus
from hub.messages import UiState
from hub.mock import MockEarable


async def test_spike_survives_repeated_ok_states_and_ends_when_breathing_starts():
    bus = Bus()
    feats = bus.subscribe(EarableFeatures)
    mock = MockEarable(bus, base=70, period_s=0.01)
    task = asyncio.create_task(mock.run())
    mock.spike()
    for _ in range(5):  # the hub repeats the "ok" screen state every second
        bus.publish(UiState(ts=0, mode="ok", message="All good"))
        await asyncio.sleep(0.02)
    assert mock.stressed
    bus.publish(UiState(ts=0, mode="breathing", message="Breathe"))
    await asyncio.sleep(0.05)
    assert not mock.stressed
    task.cancel()
    assert feats.qsize() > 0 and feats.get_nowait().quality > 0.3


def test_bus_delivers_only_subscribed_types():
    bus = Bus()
    q = bus.subscribe(UiState)
    bus.publish(UiState(ts=0, mode="ok", message="x"))
    bus.publish(EarableFeatures(ts=0))
    assert q.qsize() == 1
