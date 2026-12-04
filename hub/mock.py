"""Fake sources for `python -m hub --mock`: a heart rate that reacts to the screen, and injected events."""
from __future__ import annotations

import asyncio
import random
import time

from earable.messages import EarableFeatures
from earable.pipeline import EarableProcessor
from earable.replay import FixturePlayer

from .bus import Bus
from .messages import FallEvent, UiAction, UiState


class MockEarable:
    """Heart rate around `base` bpm. `spike()` pushes it up (the stress beat of the demo).
    It follows the screen like a real person would: it comes down while the breathing circle is on."""

    def __init__(self, bus: Bus, base: float = 72.0, period_s: float = 1.0) -> None:
        self.bus, self.base, self.period_s = bus, base, period_s
        self.stressed = False
        self.mode = "ok"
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
        proc = EarableProcessor()
        for c in player.next_chunks(self.prime_s):
            proc.push(c)
        speed = 1.0
        while True:
            self._follow_screen()
            speed += (self._target() / self.base - speed) * 0.25
            for c in player.next_chunks(self.period_s, speed):
                proc.push(c)
            self.bus.publish(proc.compute())
            await asyncio.sleep(self.period_s)


class MockInjector:
    """Turns the UI's debug keys into fake events (keys 1-7)."""

    def __init__(self, bus: Bus, earable: MockEarable) -> None:
        self.bus, self.earable = bus, earable

    async def __call__(self, name: str) -> None:
        now = time.time()
        if name == "stress":
            self.earable.spike()
        elif name == "fall_alert":
            self.bus.publish(FallEvent(ts=now, confidence=0.9, source="camera"))
        elif name == "fall_imu":
            self.bus.publish(FallEvent(ts=now, confidence=0.9, source="imu"))
        elif name == "calling":
            self.bus.publish(UiAction(ts=now, action="call"))
        elif name == "ok":
            self.earable.calm()
            self.bus.publish(UiAction(ts=now, action="im_ok"))
