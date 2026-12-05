"""Fake hub for the UI: heart rate drifting around 70 bpm, modes follow the demo script, and a person
slowly walking past so the companion's eyes have someone to follow."""
from __future__ import annotations

import asyncio
import math
import random
import time

from ui.server import MESSAGES, UiServer

# Where the heart rate settles in each mode (bpm above the base).
LIFT = {"ok": 0, "stress": 28, "breathing": 6, "fall_alert": 35, "calling": 35, "guiding": 5, "describe": 0, "find": 0}


async def run_mock(server: UiServer, hr_base: float = 70.0, tick_s: float = 1.0) -> None:
    """Push a state every tick. HR eases towards the target of the current mode; the fall
    countdown runs here and ends in "calling" (in the real system the hub owns that timer)."""
    t0 = time.time()
    hr = hr_base
    while True:
        mode = server.state["mode"]
        countdown = server.state.get("countdown_s")
        if mode == "fall_alert" and countdown is not None:
            countdown -= 1
            if countdown <= 0:
                mode, countdown = "calling", None
        elif mode != "fall_alert":
            countdown = None
        hr += (hr_base + LIFT[mode] - hr) * 0.2
        shown = round(hr + 2 * math.sin((time.time() - t0) / 5) + random.uniform(-1, 1))
        gaze = round(0.7 * math.sin((time.time() - t0) / 4), 2)
        await server.push_state(mode, MESSAGES[mode], shown, countdown, gaze_x=gaze,
                                scene=server.state.get("scene"), pointer=server.state.get("pointer"))
        await asyncio.sleep(tick_s)
