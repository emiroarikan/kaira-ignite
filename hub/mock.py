"""Fake sources for `python -m hub --mock`: a heart rate that reacts to the screen, and injected events."""
from __future__ import annotations

import asyncio
import logging
import math
import random
import time

from earable.fall import FallWatcher
from earable.messages import EarableFeatures
from earable.pipeline import EarableProcessor
from earable.replay import FixturePlayer

from .bus import Bus
from .messages import (EarableButton, FallEvent, HeadOrientation, PresenceEvent, SceneSnapshot, SeenObject, UiAction,
                       UiState)

log = logging.getLogger(__name__)


class MockEarable:
    """Heart rate around `base` bpm. `spike()` pushes it up (the stress beat of the demo).
    It follows the screen like a real person would: it comes down while the breathing circle is on."""

    def __init__(self, bus: Bus, base: float = 72.0, period_s: float = 1.0) -> None:
        self.bus, self.base, self.period_s = bus, base, period_s
        self.stressed = False
        self.mode = "ok"
        self.yaw = 0.0  # fake head direction (keys [ and ] turn it), so the facing logic can be shown without an earphone
        self._ui = bus.subscribe(UiState)

    def spike(self) -> None:
        self.stressed = True

    def calm(self) -> None:
        self.stressed = False

    def _target(self) -> float:
        if self.mode in ("fall_alert", "calling"):
            return self.base * 1.35
        if self.mode == "breathing":
            return self.base + 3  # following the circle brings the pulse down
        return self.base * 1.4 if self.stressed else self.base

    def _follow_screen(self) -> None:
        while not self._ui.empty():
            mode = self._ui.get_nowait().mode
            if mode != self.mode and mode in ("breathing", "ok"):  # only a change of screen calms the mock
                self.stressed = False
            self.mode = mode

    async def run(self) -> None:
        hr = self.base
        while True:
            self._follow_screen()
            hr += (self._target() - hr) * 0.25
            self.bus.publish(HeadOrientation(ts=time.time(), yaw_deg=self.yaw))
            self.bus.publish(EarableFeatures(ts=time.time(), hr_bpm=round(hr + random.uniform(-0.8, 0.8), 1),
                                             quality=0.95, motion_level=0.03))
            await asyncio.sleep(self.period_s)


class ReplayEarable(MockEarable):
    """Like MockEarable, but the numbers come from the real pipeline (T-22): a real OpenEarable recording
    is replayed through `EarableProcessor`. The stress spike plays the recording faster, so the measured
    pulse rises; the screen and the debug keys work exactly as with the fake earable."""

    def __init__(self, bus: Bus, base: float = 72.0, period_s: float = 1.0, prime_s: float = 10.0) -> None:
        super().__init__(bus, base, period_s)
        self.prime_s = prime_s  # fill the pipeline window at start so a heart rate shows at once

    async def run(self) -> None:
        player = FixturePlayer.from_fixture(t0=time.time() - self.prime_s)
        proc, watcher = EarableProcessor(), FallWatcher()
        stream_t = self._push(proc, player.next_chunks(self.prime_s))
        speed = 1.0
        while True:
            self._follow_screen()
            speed += (self._target() / self.base - speed) * 0.25
            # Play up to the wall clock, not a fixed period_s: each loop takes period_s plus the compute
            # time, so fixed steps fell ~15 ms behind per tick and the hub saw stale data after ~11 min.
            stream_t = self._push(proc, player.next_chunks(max(0.0, time.time() - stream_t), speed), stream_t)
            self.bus.publish(proc.compute())
            self.bus.publish(HeadOrientation(ts=time.time(), yaw_deg=self.yaw))
            det = watcher.check(proc)  # T-15: the same IMU fall detector as the live reader
            if det is not None:
                self.bus.publish(FallEvent(ts=time.time(), confidence=det.confidence, source="imu"))
            await asyncio.sleep(self.period_s)

    @staticmethod
    def _push(proc: EarableProcessor, chunks: list, stream_t: float = 0.0) -> float:
        """Push chunks into the pipeline; return the stream time right after the last sample."""
        for c in chunks:
            proc.push(c)
            stream_t = c.ts_start + len(c.samples) / c.fs_hz
        return stream_t


class MockPresence:
    """Fake person detector: while `present`, someone strolls slowly across the camera image."""

    def __init__(self, bus: Bus, period_s: float = 0.3) -> None:
        self.bus, self.period_s = bus, period_s
        self.present = False

    def toggle(self) -> None:
        self.present = not self.present

    async def run(self) -> None:
        while True:
            if self.present:
                self.bus.publish(PresenceEvent(ts=time.time(), x=round(0.7 * math.sin(time.time() / 4), 2),
                                               distance_m=round(1.8 + 0.4 * math.sin(time.time() / 7), 2)))
            await asyncio.sleep(self.period_s)


# A living room seen from a desk station: (label, camera x, distance_m). Camera x: -1 is the left of the image.
FIXED_OBJECTS = [
    ("chair", -0.55, 2.1), ("dining table", 0.30, 1.9), ("bottle", 0.12, 1.6), ("book", 0.50, 1.2),
    ("tv", -0.85, 3.3), ("potted plant", 0.88, 2.7),
]
# The things people lose: two layouts, key 9 swaps them so "find" gives a different answer.
MOVING_OBJECTS = [
    [("cup", 0.22, 1.7), ("cell phone", 0.45, 1.9), ("remote", -0.60, 2.0)],
    [("cup", -0.58, 2.2), ("cell phone", -0.15, 0.7), ("remote", 0.35, 1.8)],
]


# Rough real sizes (width m, height m) and where the box's bottom edge sits in the image (0 top .. 1 bottom), so the
# mock boxes stack like a real camera's: small things rest on the table top or the chair seat.
_SIZES = {"chair": (0.5, 0.9, 0.90), "dining table": (1.2, 0.75, 0.92), "tv": (1.0, 0.6, 0.45),
          "potted plant": (0.4, 0.8, 0.88), "person": (0.5, 1.7, 0.98)}
_SMALL = (0.12, 0.15, 0.57)
_HALF_W = math.tan(math.radians(69.0) / 2)  # OAK-D Lite colour camera: half width of the view at 1 m


def mock_box(label: str, x: float, d: float) -> tuple[float, float, float, float]:
    """An image box (0..1) for a thing of this kind at camera x (-1..1) and distance d."""
    w_m, h_m, bottom = _SIZES.get(label, _SMALL)
    cx, half = (x + 1) / 2, w_m / (d * 2 * _HALF_W) / 2
    h = min(0.95, h_m / (d * 0.9))
    return (round(max(0.0, cx - half), 3), round(max(0.0, bottom - h), 3), round(min(1.0, cx + half), 3), bottom)


class MockScene:
    """Fake object detector: a SceneSnapshot every second with a plausible room, a little jitter and now
    and then a missed object, plus a person while `presence.present`."""

    def __init__(self, bus: Bus, presence: MockPresence | None = None, period_s: float = 1.0,
                 miss_rate: float = 0.12) -> None:
        self.bus, self.presence, self.period_s, self.miss_rate = bus, presence, period_s, miss_rate
        self.layout = 0

    def move_objects(self) -> None:
        self.layout = (self.layout + 1) % len(MOVING_OBJECTS)

    def snapshot(self, now: float | None = None) -> SceneSnapshot:
        now = time.time() if now is None else now
        objects = []
        for label, x, d in FIXED_OBJECTS + MOVING_OBJECTS[self.layout]:
            if random.random() < self.miss_rate:
                continue  # the detector misses things now and then
            ox = round(max(-1.0, min(1.0, x + random.uniform(-0.02, 0.02))), 2)
            od = round(max(0.3, d + random.uniform(-0.05, 0.05)), 2)
            objects.append(SeenObject(label=label, confidence=round(random.uniform(0.55, 0.92), 2),
                                      x=ox, distance_m=od, box=mock_box(label, ox, od)))
        if self.presence is not None and self.presence.present:
            px, pd = round(0.7 * math.sin(now / 4), 2), round(1.8 + 0.4 * math.sin(now / 7), 2)
            objects.append(SeenObject(label="person", confidence=0.9, x=px, distance_m=pd, box=mock_box("person", px, pd)))
        return SceneSnapshot(ts=now, objects=objects)

    async def run(self) -> None:
        while True:
            self.bus.publish(self.snapshot())
            await asyncio.sleep(self.period_s)


class MockInjector:
    """Turns the UI's debug keys into fake events (keys 1-9)."""

    def __init__(self, bus: Bus, earable: MockEarable, presence: MockPresence | None = None,
                 scene: MockScene | None = None, reminders=None) -> None:
        self.bus, self.earable, self.presence, self.scene = bus, earable, presence, scene
        self.reminders = reminders  # a ReminderSchedule shared with the brain

    async def __call__(self, name: str) -> None:
        now = time.time()
        if name == "stress":
            if hasattr(self.earable, "spike"):
                self.earable.spike()
            else:
                log.info("key 2 (stress) only works with the fake or replayed earable; a real one needs a real pulse")
        elif name == "fall_alert":
            self.bus.publish(FallEvent(ts=now, confidence=0.9, source="camera"))
        elif name == "fall_imu":
            self.bus.publish(FallEvent(ts=now, confidence=0.9, source="imu"))
        elif name == "calling":
            self.bus.publish(UiAction(ts=now, action="call"))
        elif name == "ok":
            if hasattr(self.earable, "calm"):
                self.earable.calm()
            self.bus.publish(UiAction(ts=now, action="im_ok"))
        elif name == "presence" and self.presence:
            self.presence.toggle()
        elif name == "move_object" and self.scene:
            self.scene.move_objects()
        elif name in ("turn_left", "turn_right") and hasattr(self.earable, "yaw"):
            self.earable.yaw += 90.0 if name == "turn_left" else -90.0
            log.info("fake head turned %s (yaw %.0f deg)", name.split("_")[1], self.earable.yaw)
        elif name == "reminder" and self.reminders:
            self.reminders.trigger_next()
        elif name == "earphone_button":
            self.bus.publish(EarableButton(ts=now))
