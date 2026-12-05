"""T-23: the real earable source. Reads the OpenEarable through the phone app's WebSocket relay (D-008).

    src = PhoneEarable("ws://<phone-ip>:8765/ws", publish=bus.publish)
    await src.run()        # runs forever, reconnects by itself

Every `period_s` it publishes one `EarableFeatures` computed by `EarableProcessor`. While no PPG data
arrives (earphone out, BLE drop, Wi-Fi drop) it publishes features with no heart rate and quality 0,
never a stale value. A session ends when the socket closes or when no sample arrives for `stall_s`
(the stream can stop while the socket stays open, see docs/earable-device.md section 6). Then it
reconnects, switches the demo sensors on again (they are off after a reconnect) and starts a fresh
pipeline, because the device clock and the data before the gap are of no use.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from typing import Any, Callable, Optional

from hub.messages import EarableButton, FallEvent, HeadOrientation

from .fall import FallWatcher, WornHistory
from .heading import HeadingTracker
from .messages import EarableFeatures, SignalChunk
from .pipeline import EarableProcessor

log = logging.getLogger(__name__)

# Sensor configuration names and keys as `python earable/probe.py list` prints them (same as probe.py).
DEMO_CONFIG = {
    "9-Axis IMU": "50.0 stream",
    "Pulse Oximeter": "50.0 stream",
    "Skin Temperature Sensor": "4.0 stream",
}
FS_HZ = 50.0


def _default_client(url: str) -> Any:
    from open_wearables.ipc import OpenWearableIPCClient  # only needed for the real device

    return OpenWearableIPCClient(url)


def button_pressed(data: Any) -> Optional[bool]:
    """True for a press, False for a release, None if unknown. The app library sends ButtonEvent.pressed/released
    (open_earable_flutter, from the device byte 1/0); how the relay writes it in JSON is not documented, so accept
    the likely forms: "pressed", "ButtonEvent.pressed", 1/0, true/false, or a dict holding one of those."""
    if isinstance(data, dict):
        for k in ("event", "state", "button_state", "buttonState", "value", "name", "type"):
            if k in data:
                return button_pressed(data[k])
        return None
    if isinstance(data, bool):
        return data
    if isinstance(data, (int, float)):
        return {1: True, 0: False}.get(int(data))
    if isinstance(data, str):
        t = data.lower()
        return False if "release" in t else True if "press" in t else None
    return None


def pick_sensors(sensors: list) -> dict[str, tuple[str, list[str]]]:
    """sensor_id -> (sensor_id, our channel names) for the PPG, the main (non bone-conduction) accelerometer, and the
    IMU's gyroscope and magnetometer (head direction, earable/heading.py)."""
    out: dict[str, tuple[str, list[str]]] = {}
    acc_done = False
    for s in sorted(sensors, key=lambda s: s.sensor_id):
        sid, name = s.sensor_id, (s.name or "").lower()
        if sid.startswith("photoplethysmography"):
            out[sid] = (sid, [f"ppg.{a.lower()}" for a in s.axis_names])
        elif sid.startswith("accelerometer") and "bone" not in name and not acc_done:
            out[sid] = (sid, [f"acc.{a.lower()}" for a in s.axis_names])
            acc_done = True
        elif sid.startswith("gyroscope"):
            out[sid] = (sid, [f"gyro.{a.lower()}" for a in s.axis_names])
        elif sid.startswith("magnetometer"):
            out[sid] = (sid, [f"mag.{a.lower()}" for a in s.axis_names])
    return out


class PhoneEarable:
    def __init__(
        self,
        url: str,
        publish: Callable[[EarableFeatures], None],
        period_s: float = 1.0,
        stall_s: float = 5.0,
        stale_s: float = 3.0,
        retry_s: float = 2.0,
        close_s: float = 2.0,
        client_factory: Callable[[str], Any] = _default_client,
        publish_fall: Optional[Callable[[FallEvent], None]] = None,
        worn_kwargs: Optional[dict] = None,
        publish_heading: Optional[Callable[[HeadOrientation], None]] = None,
        publish_button: Optional[Callable[[EarableButton], None]] = None,
    ) -> None:
        self.publish_button = publish_button  # EarableButton per press (None: the button is not watched)
        self._pressed_ts = 0.0
        self.publish_heading = publish_heading  # HeadOrientation about 5 times a second (None: not tracked)
        self.heading = HeadingTracker()
        self._imu: dict[str, list[float]] = {}  # last acc / mag sample for the heading tracker
        self._heading_sent = 0.0
        self.url, self.publish = url, publish
        self.period_s, self.stall_s, self.stale_s, self.retry_s = period_s, stall_s, stale_s, retry_s
        self.close_s = close_s  # longest wait for the socket to close before reconnecting
        self.client_factory = client_factory
        self.publish_fall = publish_fall  # FallEvent(source="imu") goes here (T-15); None: IMU falls are not reported
        self.impact_lag_s = 3.0  # recognition time minus impact time, see FallWatcher
        self.fall = FallWatcher()
        self.worn_kwargs = worn_kwargs or {}  # WornHistory settings; tests shrink them (the fake relay is fast)
        self.worn = WornHistory(**self.worn_kwargs)  # IMU falls only count while the earphone sits in the ear
        self._last_acc: Optional[float] = None  # monotonic time of the last accelerometer sample
        self.proc = EarableProcessor()
        self.connected = False
        self.client: Any = None  # the open relay client while streaming; voice/earphone.py plays speech through it
        self.sessions = 0  # sessions that delivered data; > 1 means a reconnect worked
        self._last_ppg: Optional[float] = None  # monotonic time of the last PPG sample
        self._session_ppg = 0.0
        self._ppg_this_session = 0
        self._ppg_count = 0  # PPG samples since the last status log line
        self.log_every_s = 10.0

    # The UI's debug keys call these on the mock earables. The real pulse cannot be faked.
    def spike(self) -> None:
        log.info("real earable: the stress key does nothing, raise the heart rate for real")

    def calm(self) -> None:
        pass

    async def run(self) -> None:
        pub = asyncio.create_task(self._publisher())
        try:
            while True:
                try:
                    await self._session()
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # socket refused, phone IP changed, relay restarted, ...
                    log.warning("phone relay %s: %s: %s", self.url, type(e).__name__, e)
                self.connected = False
                await asyncio.sleep(self.retry_s)
        finally:
            pub.cancel()

    async def _publisher(self) -> None:
        n = 0
        while True:
            await asyncio.sleep(self.period_s)
            n += 1
            try:
                self._tick(n)
            except Exception:  # one bad tick must not end the task: nobody awaits it and the heart rate would stop for good
                log.exception("earable tick failed")

    def _tick(self, n: int) -> None:
        now = time.time()
        fresh = self._last_ppg is not None and time.monotonic() - self._last_ppg < self.stale_s
        if fresh:
            # No `now` here: the chunks carry the earphone's own clock, which is not synchronized with
            # this computer. Staleness is checked above on the receiver clock instead.
            f = self.proc.compute()
            f.ts = now  # the pipeline works in device time; the hub wants receiver time
        else:
            f = EarableFeatures(ts=now)  # no data: no heart rate, quality 0
        self.publish(f)
        self.worn.add(time.monotonic(), f.hr_bpm is not None or f.quality >= self.proc.min_quality)
        self._check_fall(now)
        if n % max(1, round(self.log_every_s / self.period_s)) == 0:  # enough to see why HR is missing
            log.info("hr=%s quality=%.2f motion=%s ppg_rate=%.0f/s%s",
                     f"{f.hr_bpm:.0f}" if f.hr_bpm else "-", f.quality,
                     f"{f.motion_level:.2f}" if f.motion_level is not None else "-",
                     self._ppg_count / self.log_every_s, "" if fresh else " (no PPG data)")
            self._ppg_count = 0

    def _check_fall(self, now: float) -> None:
        """T-15: impact then stillness in the accelerometer. Independent of PPG (the IMU can outlive it, T-02)."""
        if self.publish_fall is None or self._last_acc is None or time.monotonic() - self._last_acc >= self.stale_s:
            return
        det = self.fall.check(self.proc)
        if det is not None:
            # The fall is recognised about `still_s + 0.5` s after the impact; look at the PPG before the impact.
            if not self.worn.worn_before(time.monotonic() - self.impact_lag_s):
                log.info("IMU fall pattern ignored: the earphone was not in the ear (no usable PPG before it)")
                return
            log.warning("IMU fall: %.1f g impact, then stillness (confidence %.2f)", det.peak_g, det.confidence)
            # Stamped when it is recognised (about 3 s after the impact), so the hub's countdown starts now.
            self.publish_fall(FallEvent(ts=now, confidence=det.confidence, source="imu"))

    async def _session(self) -> None:
        # Not `async with`: closing a socket whose network is gone can block for tens of seconds (data/
        # eduroam_dropout: the reader still said "connected" 25 s after the last sample), and the reconnect
        # must not wait for that.
        cm = self.client_factory(self.url)
        client = await cm.__aenter__()
        try:
            await self._stream(client)
        finally:
            self.connected = False
            self.client = None
            with contextlib.suppress(Exception):
                await asyncio.wait_for(cm.__aexit__(None, None, None), self.close_s)

    async def _stream(self, client: Any) -> None:
        devices = await client.list_connected()
        if not devices:
            log.warning("phone relay is up but no earable is connected in the app")
            return
        dev = devices[0]
        wearable = client.wearable(dev.device_id)
        for name, key in DEMO_CONFIG.items():
            await wearable.actions.set_sensor_configuration(name, key)
        chosen = pick_sensors(await client.list_sensors(dev.device_id))
        if not any(sid.startswith("photoplethysmography") for sid in chosen):
            log.warning("%s has no PPG sensor in the relay's list", dev.name)
            return
        subs = [(await wearable.streams.sensor_values(sensor_id=sid), chans) for sid, chans in chosen.values()]
        self.proc = EarableProcessor()  # fresh pipeline per session
        self.fall = FallWatcher()
        self.worn = WornHistory(**self.worn_kwargs)  # the device clock and the data before the gap are of no use
        self._session_ppg = time.monotonic()  # watchdog clock: last PPG sample of this session
        self._ppg_this_session = 0
        self.connected = True
        self.client = client
        log.info("streaming from %s (%s)", dev.name, ", ".join(chosen))
        tasks = [asyncio.create_task(self._pump(sub, chans)) for sub, chans in subs]
        tasks.append(asyncio.create_task(self._watchdog()))
        button = await self._button_stream(wearable)
        if button is not None:
            tasks.append(asyncio.create_task(self._buttons(button)))
            subs.append((button, []))
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for t in done:
                if t.exception():
                    raise t.exception()
            log.warning("phone relay stream ended, reconnecting")
        finally:
            for t in tasks:
                t.cancel()
            for sub, _ in subs:
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(sub.close(), 1.0)

    async def _button_stream(self, wearable: Any) -> Any:
        if self.publish_button is None:
            return None
        try:
            return await wearable.streams.button_events()
        except Exception as e:  # noqa: BLE001 - an older relay without buttons must not stop the heart rate
            log.info("earphone button not available through the relay (%s)", e)
            return None

    async def _buttons(self, sub: Any) -> None:
        """One EarableButton per press. The first event right after subscribing is the current state, not a press.
        Never ends by itself (the session must not end when the button stream does)."""
        start = time.monotonic()
        try:
            async for ev in sub:
                data = getattr(ev, "data", ev)
                pressed = button_pressed(data)
                log.info("earphone button event %r -> %s", data, pressed)  # the relay's format is not documented
                now = time.monotonic()
                if pressed and now - start > 0.5 and now - self._pressed_ts > 0.4:  # skip the state read, bounces
                    self._pressed_ts = now
                    self.publish_button(EarableButton(ts=time.time()))
        except Exception as e:  # noqa: BLE001
            log.warning("earphone button stream failed: %s", e)
        await asyncio.Event().wait()

    async def _pump(self, sub: Any, chans: list[str]) -> None:
        is_ppg = chans[0].startswith("ppg.")
        is_acc = chans[0].startswith("acc.")
        kind = chans[0].split(".")[0]
        async for ev in sub:
            data = ev.data
            ts, values = data["timestamp"] / 1e6, data["values"]  # device time in microseconds
            if kind in ("gyro", "mag"):  # head direction only, not the heart-rate pipeline
                self._head(kind, ts, values)
                continue
            if is_acc:
                self._imu["acc"] = [float(v) for v in values]
            for ch, v in zip(chans, values):
                self.proc.push(SignalChunk(ts, FS_HZ, ch, [float(v)]))
            if is_acc:
                self._last_acc = time.monotonic()
            if is_ppg:
                now = time.monotonic()
                if self._ppg_this_session == 0:
                    self.sessions += 1
                    log.info("PPG data arriving")
                self._ppg_this_session += 1
                self._ppg_count += 1
                self._last_ppg = self._session_ppg = now

    def _head(self, kind: str, ts: float, values: list) -> None:
        if kind == "mag":
            self._imu["mag"] = [float(v) for v in values]
            return
        if self.publish_heading is None or "acc" not in self._imu:
            return
        self.heading.update(ts, self._imu["acc"], [float(v) for v in values], self._imu.get("mag"))
        now = time.time()
        if now - self._heading_sent >= 0.2:
            self._heading_sent = now
            self.publish_heading(HeadOrientation(ts=now, yaw_deg=round(self.heading.yaw_deg, 1),
                                                 still=self.heading.still, mag_ok=self.heading.mag_ok))

    async def _watchdog(self) -> None:
        while True:
            await asyncio.sleep(0.5)
            if time.monotonic() - self._session_ppg > self.stall_s:
                # The IMU can keep streaming while PPG has stopped (seen in T-02), so watch PPG only.
                log.warning("no PPG data for %.0f s although the socket is open, reconnecting", self.stall_s)
                return
