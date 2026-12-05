"""Wires the hub together: bus, brain, UI server and the (mock) sources."""
from __future__ import annotations

import asyncio
import logging
import time

from aiohttp import web

from earable.messages import EarableFeatures
from earable.phone_ws import PhoneEarable
from ui.server import UiServer

from .brain import Brain, BrainConfig
from .bus import Bus
from .messages import (CallRequest, FallEvent, PresenceEvent, SceneSnapshot, SpeakRequest, StressEvent, UiAction,
                       UiState)
from .reminders import ReminderSchedule
from .mock import MockEarable, MockInjector, MockPresence, MockScene, ReplayEarable

log = logging.getLogger(__name__)


async def _brain_loop(bus: Bus, brain: Brain) -> None:
    q = bus.subscribe(EarableFeatures, FallEvent, UiAction, PresenceEvent, SceneSnapshot)
    while True:
        for out in brain.handle(await q.get()):
            bus.publish(out)


async def _ticker(bus: Bus, brain: Brain, period_s: float = 1.0) -> None:
    while True:
        for out in brain.tick(time.time()):
            bus.publish(out)
        await asyncio.sleep(period_s)


async def _ui_adapter(bus: Bus, ui: UiServer) -> None:
    q = bus.subscribe(UiState)
    while True:
        s: UiState = await q.get()
        await ui.push_state(s.mode, s.message, s.hr_bpm, s.countdown_s, s.expression, s.gaze_x, s.scene, s.pointer)


async def _mock_voice(bus: Bus, ui: UiServer) -> None:
    """Stands in for `voice/`: writes what would be spoken to the log and tells the screen (mouth and caption)."""
    q = bus.subscribe(SpeakRequest)
    while True:
        s: SpeakRequest = await q.get()
        log.info("SPEAK%s: %s", " (urgent)" if s.priority == "urgent" else "", s.text)
        await ui.push_speech(s.text, s.priority == "urgent")


async def _mock_notifier(bus: Bus) -> None:
    """Stands in for the emergency call (T-18)."""
    q = bus.subscribe(CallRequest, StressEvent)
    while True:
        m = await q.get()
        if isinstance(m, CallRequest):
            log.warning("CALL REQUESTED (simulated): %s", m.reason)
        else:
            log.info("stress event: %s %.2f (%s)", m.level, m.score, m.reason)


async def run(mock: bool, host: str, port: int, cfg: BrainConfig, replay: bool = False,
              phone_url: str | None = None, oak: bool = False) -> None:
    if not mock:
        raise SystemExit("Only --mock exists so far: the real earable, vision and voice backends are not written yet.")
    reminders = ReminderSchedule.from_file()
    bus, brain = Bus(), Brain(cfg, reminders)
    if phone_url:
        earable = PhoneEarable(phone_url, bus.publish, publish_fall=bus.publish)
        log.info("earable: real OpenEarable through the phone relay at %s", phone_url)
    elif replay:
        earable = ReplayEarable(bus)
        log.info("earable: replaying a real recording through EarableProcessor (key 2 plays it faster)")
    else:
        earable = MockEarable(bus)

    async def on_action(a: dict) -> None:
        bus.publish(UiAction(ts=a["ts"], action=a["action"], target=a.get("target")))

    presence = MockPresence(bus)  # key 8: a fake person; with --oak the real camera runs next to it
    scene = None if oak else MockScene(bus, presence)  # with --oak the camera publishes the snapshots
    sources = [earable.run(), presence.run()] + ([scene.run()] if scene else [])
    camera = None
    if oak:
        from vision.oak import OakPresence

        detector = OakPresence(bus.publish, preview=True)
        sources.append(detector.run())
        camera = lambda: detector.latest_jpeg  # noqa: E731
        log.info("vision: OAK-D person detection, the eyes follow the closest person; camera view at /camera")
    ui = UiServer(on_action=on_action, debug=True, on_debug=MockInjector(bus, earable, presence, scene, reminders), camera=camera)
    runner = web.AppRunner(ui.app)
    await runner.setup()
    await web.TCPSite(runner, host, port).start()
    log.info("screen: http://%s:%d  (keys 1 ok, 2 stress, 4 fall by camera, 5 call, 7 fall by IMU, "
             "8 person walks in or out, 9 move the cup and the phone, 0 next reminder)", host, port)

    tasks = [asyncio.create_task(c) for c in (
        _brain_loop(bus, brain), _ticker(bus, brain), _ui_adapter(bus, ui), _mock_voice(bus, ui),
        _mock_notifier(bus), *sources)]
    try:
        await asyncio.gather(*tasks)
    finally:
        for t in tasks:
            t.cancel()
        await runner.cleanup()
