"""T-23: PhoneEarable against a fake phone relay that replays the real fixture as device events."""
import asyncio
from types import SimpleNamespace

import numpy as np

from earable.phone_ws import PhoneEarable, pick_sensors
from earable.replay import FixturePlayer

SENSORS = [
    SimpleNamespace(sensor_id="accelerometer_0", name="Accelerometer", axis_names=["X", "Y", "Z"]),
    SimpleNamespace(sensor_id="photoplethysmography_3", name="PPG", axis_names=["RED", "IR", "GREEN", "AMBIENT"]),
    SimpleNamespace(sensor_id="accelerometer_7", name="Bone Conduction Accelerometer", axis_names=["X", "Y", "Z"]),
]


class FakeSub:
    def __init__(self, events, stop_after=None, rate=0.0005):
        self.events, self.stop_after, self.rate = events, stop_after, rate

    def __aiter__(self):
        return self._gen()

    async def _gen(self):
        for i, data in enumerate(self.events):
            if self.stop_after is not None and i >= self.stop_after:
                await asyncio.Event().wait()  # socket open, but this stream went silent
            yield SimpleNamespace(data=data)
            await asyncio.sleep(self.rate)
        await asyncio.Event().wait()

    async def close(self):
        return {}


class FakeRelay:
    """Each connect is one session. In the first session PPG stops after 15 s of data (like T-02)."""

    def __init__(self):
        self.sessions, self.configured = 0, []
        p = FixturePlayer.from_fixture(t0=1_796_424_385.0)
        ch = {}
        for _ in range(3):  # 75 s of the ping-pong recording
            for c in p.next_chunks(25.0):
                ch.setdefault(c.channel, []).append((c.ts_start, c.samples))
        self.data = {k: (v[0][0], np.concatenate([s for _, s in v])) for k, v in ch.items()}

    def __call__(self, url):
        self.sessions += 1
        return FakeClient(self, self.sessions)

    def events(self, prefix, axes, offset_s):
        t0 = self.data[f"{prefix}.{axes[0]}"][0] + offset_s
        cols = [self.data[f"{prefix}.{a}"][1] for a in axes]
        return [{"timestamp": int((t0 + i / 50) * 1e6), "values": [c[i] for c in cols]} for i in range(len(cols[0]))]


class FakeClient:
    def __init__(self, relay, n):
        self.relay, self.n = relay, n

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        pass

    async def list_connected(self):
        return [SimpleNamespace(device_id="dev", name="OpenEarable-test")]

    async def list_sensors(self, device_id):
        return SENSORS

    def wearable(self, device_id):
        async def configure(name, key):
            self.relay.configured.append((self.n, name, key))

        async def sensor_values(sensor_id):
            stop = 15 * 50 if self.n == 1 else None
            offset = 100.0 * (self.n - 1)  # the device clock moves on between sessions
            if sensor_id.startswith("photo"):
                return FakeSub(self.relay.events("ppg", ["red", "ir", "green", "ambient"], offset), stop)
            return FakeSub(self.relay.events("acc", ["x", "y", "z"], offset))

        return SimpleNamespace(actions=SimpleNamespace(set_sensor_configuration=configure),
                               streams=SimpleNamespace(sensor_values=sensor_values))


def test_pick_sensors_skips_bone_conduction():
    chosen = pick_sensors(SENSORS)
    assert set(chosen) == {"accelerometer_0", "photoplethysmography_3"}
    assert chosen["photoplethysmography_3"][1] == ["ppg.red", "ppg.ir", "ppg.green", "ppg.ambient"]


async def test_heart_rate_then_dropout_then_reconnect():
    relay, feats = FakeRelay(), []
    src = PhoneEarable("ws://fake", feats.append, period_s=0.05, stall_s=0.4, stale_s=0.2, retry_s=0.05,
                       client_factory=relay)
    task = asyncio.create_task(src.run())
    await asyncio.sleep(4.0)
    task.cancel()
    hrs = [f.hr_bpm for f in feats]
    first_hr = next(i for i, h in enumerate(hrs) if h)
    gap = next(i for i in range(first_hr, len(hrs)) if hrs[i] is None)  # PPG stopped: no stale heart rate
    assert feats[gap].quality == 0.0
    assert any(h and 65 < h < 82 for h in hrs[gap:])  # back after the reconnect
    assert src.sessions == 2 and relay.sessions >= 2
    assert sum(1 for n, *_ in relay.configured if n == 2) == 3  # sensors switched on again


class HangingExitClient(FakeClient):
    """A socket whose network is gone: closing it never returns (eduroam_dropout: 'connected' for 25 s after the cut)."""

    async def __aexit__(self, *a):
        await asyncio.Event().wait()


class HangingExitRelay(FakeRelay):
    def __call__(self, url):
        self.sessions += 1
        return HangingExitClient(self, self.sessions)


async def test_reconnects_even_if_closing_the_dead_socket_hangs():
    relay, feats = HangingExitRelay(), []
    src = PhoneEarable("ws://fake", feats.append, period_s=0.05, stall_s=0.4, stale_s=0.2, retry_s=0.05,
                       close_s=0.2, client_factory=relay)
    task = asyncio.create_task(src.run())
    await asyncio.sleep(3.0)
    task.cancel()
    assert src.sessions == 2 and relay.sessions >= 2  # without the bounded close it stays in session 1
    assert any(f.hr_bpm for f in feats[len(feats) // 2 :])  # and the heart rate is back


async def test_client_is_shared_only_while_streaming():
    """voice/earphone.py plays speech through `src.client`: set while streaming, None after a drop."""
    relay, seen = FakeRelay(), []
    src = PhoneEarable("ws://fake", lambda f: seen.append(src.client), period_s=0.05, stall_s=0.4, stale_s=0.2,
                       retry_s=0.3, client_factory=relay)
    task = asyncio.create_task(src.run())
    await asyncio.sleep(4.0)
    task.cancel()
    assert any(c is not None for c in seen) and any(c is None for c in seen[5:])  # None during the dropout


def test_button_events_in_the_forms_the_relay_may_use():
    from earable.phone_ws import button_pressed

    for data in ("pressed", "ButtonEvent.pressed", 1, True, {"event": "pressed"}, {"buttonState": 1}):
        assert button_pressed(data) is True, data
    for data in ("released", "ButtonEvent.released", 0, False, {"state": 0}):
        assert button_pressed(data) is False, data
    assert button_pressed("held?") is None and button_pressed({"x": 1}) is None


class ButtonSub(FakeSub):
    """The button stream: the current state first, then a press, a bounce and a second press; then it ends."""

    SCRIPT = ((0.0, "released"), (0.8, "pressed"), (0.1, "released"), (0.05, "pressed"), (0.6, "released"),
              (0.1, "pressed"))

    def __init__(self):
        super().__init__([])

    async def _gen(self):
        for delay, data in self.SCRIPT:
            await asyncio.sleep(delay)
            yield SimpleNamespace(data=data)


class ButtonRelay(FakeRelay):
    def __call__(self, url):
        self.sessions += 1
        client = FakeClient(self, self.sessions)
        plain = client.wearable

        def wearable(device_id):
            w = plain(device_id)

            async def button_events():
                return ButtonSub()

            w.streams.button_events = button_events
            return w

        client.wearable = wearable
        return client


async def test_button_presses_reach_the_hub_and_heart_rate_keeps_going():
    relay, feats, presses = ButtonRelay(), [], []
    src = PhoneEarable("ws://fake", feats.append, period_s=0.05, stall_s=5, stale_s=0.2, retry_s=0.05,
                       client_factory=relay, publish_button=presses.append)
    task = asyncio.create_task(src.run())
    await asyncio.sleep(2.5)
    task.cancel()
    assert len(presses) == 2                       # the state read and the bounce are not presses
    assert relay.sessions == 1                     # the button stream ending did not end the session
    assert any(f.hr_bpm for f in feats)


async def test_a_failing_publish_does_not_stop_the_publisher():
    calls = []

    def publish(f):
        calls.append(f)
        if len(calls) == 1:
            raise RuntimeError("bus hiccup")

    src = PhoneEarable("ws://fake", publish, period_s=0.01)
    task = asyncio.create_task(src._publisher())
    await asyncio.sleep(0.2)
    task.cancel()
    assert len(calls) > 3
