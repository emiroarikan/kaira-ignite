"""Wires the hub together: bus, brain, UI server, voice and the sources (real or mock).

--mock: every part that is not given for real is faked (fake earable, fake person and room).
--live: only real parts; what is not given is simply absent (no earable: no heart rate on screen).
Every task runs under `_supervise`: if one crashes it is logged and restarted, the hub keeps going.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Optional

from aiohttp import web

from earable.messages import EarableFeatures
from earable.phone_ws import PhoneEarable
from ui.server import UiServer

from . import intent
from .brain import FALL_LAST_PROMPT, FALL_PROMPT, Brain, BrainConfig, arrival_words
from .bus import Bus
from .llm import get_llm
from .llm import serve as llm_serve
from .messages import (CallRequest, EarableButton, FallEvent, HeadOrientation, LlmReply, LlmRequest, PresenceEvent,
                       SceneSnapshot, SpeakRequest, StressEvent, UiAction, UiState, UserUtterance)
from .notify import Notifier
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
WARM_UP = ["Oh! Are you alright? If you can, tap I'm okay.", FALL_PROMPT, FALL_LAST_PROMPT,
           "I'm calling someone to help you now. Stay still, you're not alone.",
           "Oh, I'm so glad you're okay. I'll stay right here."]


def _warm_up(name: str = "") -> list[str]:
    """WARM_UP plus the greeting for the time of day it is now (the arrival greeting is the first thing said)."""
    return WARM_UP + [arrival_words(time.time(), name)]


async def _mock_voice(q: asyncio.Queue, ui: UiServer) -> None:
    """No sound: writes what would be spoken to the log and tells the screen (mouth and caption)."""
    while True:
        s: SpeakRequest = await q.get()
        log.info("SPEAK%s: %s", " (urgent)" if s.priority == "urgent" else "", s.text or "(stop)")
        await ui.push_speech(s.text, s.priority == "urgent")  # empty text ("stop"): the mouth stops


def _make_speaker(ui: UiServer, backend: str, earable=None, audio_out: str = "speaker", brain: Optional[Brain] = None):
    """The real voice (voice/speaker.py), or None for the log-only mock voice.

    audio_out: speaker (station), phone (the phone microphone page plays it, D-028), earphone (through the phone
    relay, station speaker as fallback) or both."""
    if backend == "mock":
        return None
    from voice import get_tts
    from voice.player import get_player
    from voice.speaker import Speaker

    try:
        tts = get_tts(backend)
    except Exception as e:  # noqa: BLE001 - a missing voice must not make the station silent
        from voice.tts import MockTTS, _local_fallback

        tts = _local_fallback()
        if isinstance(tts, MockTTS):
            log.error("voice %r not available (%s) and no on-device voice; log only. Check: python -m hub.doctor",
                      backend, e)
            return None
        log.error("voice %r not available (%s); using the on-device voice %s instead", backend, e, type(tts).__name__)
    player = get_player()
    if audio_out == "phone":
        from voice.phonemic import PhoneMic
        from voice.phoneout import PhonePagePlayer

        fallback = player
        if isinstance(earable, PhoneEarable):  # page closed: the relay app plays it on the phone, then the station
            from voice.earphone import EarphonePlayer

            fallback = EarphonePlayer(lambda: earable.client, fallback=player)
        player = PhonePagePlayer(lambda: PhoneMic.active, fallback=fallback)
        if os.environ.get("MIC_BACKEND", "").lower() != "phone":
            log.warning("AUDIO_OUTPUT=phone needs the phone page: set MIC_BACKEND=phone and start with --listen")
    elif audio_out in ("earphone", "both"):
        if isinstance(earable, PhoneEarable):
            from voice.earphone import EarphonePlayer

            player = EarphonePlayer(lambda: earable.client, fallback=player, both=audio_out == "both")
            log.info("speech goes to the phone app, which plays it on the phone's media output: route that to the "
                     "earphone (Bluetooth), otherwise it comes out of the phone (station speaker if the relay fails)")
        else:
            log.warning("speech in the earphone needs the real earphone (--phone); using the station speaker")
    log.info("voice: %s (%s) through %s", backend, type(tts).__name__, player.kind)
    on_end = (lambda _text: brain.speech_finished(time.time())) if brain is not None else None
    return Speaker(tts, player, on_start=ui.push_speech, on_end=on_end)


async def _voice(q: asyncio.Queue, ui: UiServer, speaker, name: str = "") -> None:
    """Speaks every SpeakRequest (or only logs it when there is no real voice)."""
    if speaker is None:
        await _mock_voice(q, ui)
        return
    asyncio.create_task(speaker.warm_up(_warm_up(name)))
    await speaker.run(q)


def _make_listener(bus: Bus, ui: UiServer, speaker, backend: str, brain: Optional[Brain] = None,
                   phone_url: Optional[str] = None):
    """The always-on microphone (voice/listen.py): speech -> text -> UserUtterance. None if it cannot start."""
    try:
        from voice.listen import Listener, get_mic
        from voice.stt import get_stt

        from urllib.parse import urlparse

        host = urlparse(phone_url).hostname if phone_url else None  # the phone the earphone relay uses
        stt, mic = get_stt(backend), get_mic(phone_ips=[host] if host else None)
        if brain is not None and hasattr(stt, "expecting_reply"):  # a bare "thank you" counts only after an answer
            stt.expecting_reply = lambda: brain.expecting_reply(time.time())
    except Exception as e:  # noqa: BLE001 - no microphone must not stop the station
        log.error("listening not available (%s). Check: python -m hub.doctor", e)
        return None

    try:
        from .intent_router import get_refiner

        refiner = get_refiner()  # INTENT_BACKEND: rules (default, no change) | fuzzy | gemma (T-38)
    except Exception as e:  # noqa: BLE001 - a bad setting must not take the microphone down
        log.error("intent router not available (%s), using the rules only", e)
        refiner = None

    async def on_text(text: str) -> None:
        # the screen shows what was heard; the brain gets the text the router may have repaired ("Cup, am I?")
        said = await asyncio.to_thread(refiner.refine, text) if refiner is not None and refiner.router is not None else text
        bus.publish(UserUtterance(ts=time.time(), text=said))
        await ui.push_heard(text)

    log.info("listening: %s speech to text, microphone %s", backend, getattr(mic, "kind", type(mic).__name__))
    # While the station speaks only "stop" gets through (its own voice in the microphone must trigger nothing).
    return Listener(
        stt,
        on_text,
        on_speech=ui.push_listening,
        is_muted=speaker.muted if speaker is not None else (lambda: False),
        source=mic,
        mute_tail_s=0.0,  # the speaker already holds the microphone gate through its echo tail
        barge_in=lambda text: intent.parse(text).kind == "stop",
    )


def _make_llm(backend: str):
    """The scoped language model (hub/llm.py), or None: templates only (also when the key is missing)."""
    try:
        llm = get_llm(backend)
    except Exception as e:  # noqa: BLE001 - no model must not stop the station: the templates speak
        log.error("language model %r not available (%s); using the fixed sentences", backend, e)
        return None
    log.info("words: %s", f"templates, reworded by {type(llm).__name__}" if llm else "templates")
    return llm


async def _remember(brain: Brain, path, every_s: float = 10.0) -> None:
    """Write the room's memory (where things were last seen) to disk whenever it changed."""
    last = None
    while True:
        await asyncio.sleep(every_s)
        now = brain.world.to_json()
        if now != last:
            await asyncio.to_thread(brain.world.save, path)
            last = now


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
              phone_url: str | None = None, oak: bool = False, voice: str = "mock", listen: str | None = None,
              audio_out: str = "speaker", llm_backend: str = "templates") -> None:
    reminders = ReminderSchedule.from_file()
    llm = _make_llm(llm_backend)
    cfg.llm = llm is not None
    cfg.vision_llm = oak and not mock and bool(getattr(llm, "vision_agent_id", ""))
    bus, brain = Bus(), Brain(cfg, reminders)
    if phone_url:
        earable = PhoneEarable(phone_url, bus.publish, publish_fall=bus.publish, publish_heading=bus.publish,
                               publish_button=bus.publish)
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

    async def on_say(text: str) -> None:  # typed on the keyboard (key t): handled exactly like speech
        bus.publish(UserUtterance(ts=time.time(), text=text))
        await ui.push_heard(text)

    presence = MockPresence(bus) if mock else None  # key 8: a fake person; with --oak the real camera runs next to it
    scene = MockScene(bus, presence) if mock and not oak else None  # with --oak the camera publishes the snapshots
    sources = [("earable", earable.run)] if earable else []
    sources += [("mock person", presence.run)] if presence else []
    sources += [("mock room", scene.run)] if scene else []
    if not mock and not oak:
        log.warning("camera: none (--live without --oak): no eyes following, no describe or find")
    camera = camera_depth = None
    context_frame = None
    if oak:
        from vision.oak import OakPresence

        detector = OakPresence(bus.publish, preview=True)
        if cfg.vision_llm:
            detector.capture_context = True
            context_frame = detector.context_frame
        sources.append(("camera", detector.run))
        camera = lambda: detector.latest_jpeg  # noqa: E731
        camera_depth = lambda: detector.latest_depth_jpeg  # noqa: E731
        log.info("vision: OAK-D person detection, the eyes follow the closest person; camera view at /camera")
    ui = UiServer(on_action=on_action, debug=True, on_debug=MockInjector(bus, earable, presence, scene, reminders), camera=camera,
                  on_say=on_say, camera_depth=camera_depth)
    if oak:
        detector.wanted = lambda: ui.camera_viewers > 0  # draw and encode the preview only while someone watches
    runner = web.AppRunner(ui.app)
    await runner.setup()
    await web.TCPSite(runner, host, port).start()
    log.info("screen: http://%s:%d", host, port)
    if mock:
        log.info("keys: 1 ok, 2 stress, 4 fall by camera, 5 call, 7 fall by IMU, 8 person walks in or out, "
                 "9 move the cup and the phone, 0 next reminder, b earphone button, t type a sentence")

    q_brain = bus.subscribe(EarableFeatures, FallEvent, UiAction, PresenceEvent, SceneSnapshot, UserUtterance,
                            HeadOrientation, EarableButton, LlmReply)
    speaker = _make_speaker(ui, voice, earable, audio_out, brain)
    listener = _make_listener(bus, ui, speaker, listen, brain, phone_url) if listen else None
    q_screen, q_voice = bus.subscribe(UiState), bus.subscribe(SpeakRequest)
    q_note = bus.subscribe(CallRequest, StressEvent, UiState)
    notifier = Notifier()
    log.info("alerts: %s", "n8n webhook" if notifier.url else "simulated (no N8N_WEBHOOK_URL)")
    loops = [("brain", lambda: _brain_loop(q_brain, bus, brain)), ("ticker", lambda: _ticker(bus, brain)),
             ("screen", lambda: _ui_adapter(q_screen, ui)),
             ("voice", lambda: _voice(q_voice, ui, speaker, cfg.person_name)),
             ("notifier", lambda: notifier.run(q_note, ui.push_notice)), *sources]
    if listener is not None:
        loops.append(("microphone", listener.run))
    if llm is not None:
        q_llm = bus.subscribe(LlmRequest)
        timeout = float(os.environ.get("LLM_TIMEOUT_S", "1.5"))
        loops.append(
            (
                "language model",
                lambda: llm_serve(llm, q_llm, bus.publish, timeout, context_frame),
            )
        )
    memory = os.environ.get("WORLD_FILE", "data/world.json") if oak else ""  # the mock room is not remembered
    if memory:
        n = brain.world.load(Path(memory))
        log.info("room memory: %s (%d things remembered)", memory, n)
        loops.append(("memory", lambda: _remember(brain, Path(memory))))
    tasks = [asyncio.create_task(_supervise(name, f)) for name, f in loops]
    try:
        await asyncio.gather(*tasks)
    finally:
        for t in tasks:
            t.cancel()
        await runner.cleanup()
