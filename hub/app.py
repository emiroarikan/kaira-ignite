"""Wires the hub together: bus, brain, UI server, voice and the sources (real or mock).

--mock: every part that is not given for real is faked (fake earable, fake person and room).
--live: only real parts; what is not given is simply absent (no earable: no heart rate on screen).
Every task runs under `_supervise`: if one crashes it is logged and restarted, the hub keeps going.
"""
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


# The loops get their queue from run(): subscribed once, so a restarted loop does not leave a dead queue behind.
async def _brain_loop(q: asyncio.Queue, bus: Bus, brain: Brain) -> None:
    while True:
        for out in brain.handle(await q.get()):
            bus.publish(out)


async def _ticker(bus: Bus, brain: Brain, period_s: float = 1.0) -> None:
    while True:
        for out in brain.tick(time.time()):
            bus.publish(out)
        await asyncio.sleep(period_s)


async def _ui_adapter(q: asyncio.Queue, ui: UiServer) -> None:
    while True:
        s: UiState = await q.get()
        await ui.push_state(s.mode, s.message, s.hr_bpm, s.countdown_s, s.expression, s.gaze_x, s.scene, s.pointer)


# Sentences we want ready before they are needed: the first fall prompt must not wait for synthesis.
WARM_UP = ["Oh! Are you alright? If you can, tap I'm okay.", "Can you hear me? If you're alright, tap I'm okay.",
           "I'm calling someone to help you now. Stay still, you're not alone.",
           "Oh, I'm so glad you're okay. I'll stay right here.", "Hello! It's lovely to see you."]


async def _mock_voice(q: asyncio.Queue, ui: UiServer) -> None:
    """No sound: writes what would be spoken to the log and tells the screen (mouth and caption)."""
    while True:
        s: SpeakRequest = await q.get()
        log.info("SPEAK%s: %s", " (urgent)" if s.priority == "urgent" else "", s.text)
        await ui.push_speech(s.text, s.priority == "urgent")


async def _voice(q: asyncio.Queue, ui: UiServer, backend: str) -> None:
    """Speaks every SpeakRequest through the chosen TTS backend and the speaker (voice/speaker.py)."""
    if backend == "mock":
        await _mock_voice(q, ui)
        return
    from voice import get_tts
    from voice.player import get_player
    from voice.speaker import Speaker

    try:
        tts = get_tts(backend)
    except Exception as e:  # noqa: BLE001 - a missing voice must not stop the station
        log.error("voice %r not available (%s); speech goes to the log only. Check: python -m hub.doctor", backend, e)
        await _mock_voice(q, ui)
        return
    player = get_player()
    log.info("voice: %s through %s", backend, player.kind)
    speaker = Speaker(tts, player, on_start=ui.push_speech)
    asyncio.create_task(speaker.warm_up(WARM_UP))
    await speaker.run(q)


async def _mock_notifier(q: asyncio.Queue) -> None:
    """Stands in for the emergency call (T-18)."""
    while True:
        m = await q.get()
        if isinstance(m, CallRequest):
            log.warning("CALL REQUESTED (simulated): %s", m.reason)
        else:
            log.info("stress event: %s %.2f (%s)", m.level, m.score, m.reason)


async def _supervise(name: str, factory) -> None:
    """Run a task forever: if it crashes, log it and start it again (a dead hub means a dead station)."""
    while True:
        try:
            await factory()
            log.warning("%s stopped; starting it again", name)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("%s crashed; restarting in 2 s", name)
        await asyncio.sleep(2)


async def run(mock: bool, host: str, port: int, cfg: BrainConfig, replay: bool = False,
              phone_url: str | None = None, oak: bool = False, voice: str = "mock") -> None:
    reminders = ReminderSchedule.from_file()
    bus, brain = Bus(), Brain(cfg, reminders)
    if phone_url:
        earable = PhoneEarable(phone_url, bus.publish, publish_fall=bus.publish)
        log.info("earable: real OpenEarable through the phone relay at %s", phone_url)
    elif replay:
        earable = ReplayEarable(bus)
        log.info("earable: replaying a real recording through EarableProcessor (key 2 plays it faster)")
    elif mock:
        earable = MockEarable(bus)
    else:
        earable = None
        log.warning("earable: none (--live without --phone): no heart rate, no stress, no IMU fall")

    async def on_action(a: dict) -> None:
        bus.publish(UiAction(ts=a["ts"], action=a["action"], target=a.get("target")))

    presence = MockPresence(bus) if mock else None  # key 8: a fake person; with --oak the real camera runs next to it
    scene = MockScene(bus, presence) if mock and not oak else None  # with --oak the camera publishes the snapshots
    sources = [("earable", earable.run)] if earable else []
    sources += [("mock person", presence.run)] if presence else []
    sources += [("mock room", scene.run)] if scene else []
    if not mock and not oak:
        log.warning("camera: none (--live without --oak): no eyes following, no describe or find")
    camera = None
    if oak:
        from vision.oak import OakPresence

        detector = OakPresence(bus.publish, preview=True)
        sources.append(("camera", detector.run))
        camera = lambda: detector.latest_jpeg  # noqa: E731
        log.info("vision: OAK-D person detection, the eyes follow the closest person; camera view at /camera")
    ui = UiServer(on_action=on_action, debug=True, on_debug=MockInjector(bus, earable, presence, scene, reminders), camera=camera)
    runner = web.AppRunner(ui.app)
    await runner.setup()
    await web.TCPSite(runner, host, port).start()
    log.info("screen: http://%s:%d  (keys 1 ok, 2 stress, 4 fall by camera, 5 call, 7 fall by IMU, "
             "8 person walks in or out, 9 move the cup and the phone, 0 next reminder)", host, port)

    q_brain = bus.subscribe(EarableFeatures, FallEvent, UiAction, PresenceEvent, SceneSnapshot)
    q_screen, q_voice, q_note = bus.subscribe(UiState), bus.subscribe(SpeakRequest), bus.subscribe(CallRequest, StressEvent)
    loops = [("brain", lambda: _brain_loop(q_brain, bus, brain)), ("ticker", lambda: _ticker(bus, brain)),
             ("screen", lambda: _ui_adapter(q_screen, ui)), ("voice", lambda: _voice(q_voice, ui, voice)),
             ("notifier", lambda: _mock_notifier(q_note)), *sources]
    tasks = [asyncio.create_task(_supervise(name, f)) for name, f in loops]
    try:
        await asyncio.gather(*tasks)
    finally:
        for t in tasks:
            t.cancel()
        await runner.cleanup()
