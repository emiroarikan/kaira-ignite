"""Start the station.

    python -m hub --mock                                   # everything fake, no hardware
    python -m hub --mock --replay --oak                    # real camera, recorded heart rate, fake the rest
    python -m hub --live --phone ws://<ip>:8765/ws --oak --voice piper    # the real station

--mock fakes every part not given for real; --live uses only real parts. Settings come from .env
(TTS_BACKEND, EARABLE_WS_URL, AUDIO_DEVICE, REMINDERS_FILE...), flags win over .env.
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
from pathlib import Path

from .app import run
from .brain import BrainConfig


def _load_env() -> None:
    """Read .env next to the repo root if python-dotenv is there; real environment variables win."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)


def main() -> None:
    p = argparse.ArgumentParser(prog="hub")
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--mock", action="store_true", help="fake every part that is not given for real")
    mode.add_argument("--live", action="store_true", help="only real parts (missing ones are absent, not faked)")
    p.add_argument("--replay", action="store_true",
                   help="with --mock: heart rate from a real recording run through the earable pipeline")
    p.add_argument("--phone", metavar="URL", default=None,
                   help="real OpenEarable through the phone relay, e.g. ws://<phone-ip>:8765/ws (env EARABLE_WS_URL)")
    p.add_argument("--oak", action="store_true", help="real OAK-D camera: eyes follow you, describe, find")
    p.add_argument("--voice", choices=("mock", "piper", "espeak", "say", "elevenlabs"), default=None,
                   help="speech: elevenlabs (cloud, falls back to on-device), piper (Jetson), espeak, say (Mac), "
                        "mock (log only). Env TTS_BACKEND")
    p.add_argument("--audio-out", choices=("speaker", "phone", "earphone", "both"), default=None,
                   help="where speech plays: station speaker, phone (the phone microphone page plays it; needs "
                        "MIC_BACKEND=phone and --listen), the earphone (needs --phone; falls back to the speaker) "
                        "or both. Env AUDIO_OUTPUT")
    p.add_argument(
        "--listen",
        nargs="?",
        const="configured",
        default=None,
        metavar="{elevenlabs,whisper,mock}",
        help="speech to text (default with this flag: STT_BACKEND or ElevenLabs); say 'Jonathan, ...'",
    )
    p.add_argument("--llm", choices=("templates", "claude", "elevenlabs", "mock"), default=None,
                   help="words: fixed templates, or a language model that rewords describe answers and answers small "
                        "talk (claude needs LLM_API_KEY; elevenlabs needs ELEVENLABS_AGENT_ID; mock is offline). Env LLM_BACKEND")
    p.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to show the screen on another device")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--slow", action="store_true", help="real timings (60 s baseline) instead of the short demo ones")
    a = p.parse_args()
    _load_env()
    env_url = os.environ.get("EARABLE_WS_URL", "")
    a.phone = a.phone or (
        env_url if a.live and env_url and "<" not in env_url else None
    )  # ignore the .env.example placeholder
    if a.replay and a.phone:
        p.error("--replay and --phone exclude each other")
    if a.replay and not a.mock:
        p.error("--replay needs --mock (it replays a recording instead of a real earable)")
    a.voice = a.voice or (
        "mock" if a.mock else os.environ.get("TTS_BACKEND", "mock").lower()
    )
    a.audio_out = a.audio_out or os.environ.get("AUDIO_OUTPUT", "speaker").lower()
    if a.audio_out not in ("speaker", "phone", "earphone", "both"):
        p.error(f"AUDIO_OUTPUT must be speaker, phone, earphone or both, not {a.audio_out!r}")
    env_stt = os.environ.get("STT_BACKEND", "").lower()
    if a.listen == "configured":
        a.listen = "mock" if a.mock else env_stt or "elevenlabs"
    elif a.listen is None and a.live and env_stt in ("elevenlabs", "whisper"):
        a.listen = env_stt
    if a.listen not in (None, "elevenlabs", "whisper", "mock"):
        p.error("--listen requires elevenlabs, whisper or mock")
    llm = a.llm or (
        "templates" if a.mock else os.environ.get("LLM_BACKEND", "templates")
    )
    llm = llm.lower()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S")
    cfg = BrainConfig() if a.slow else BrainConfig.demo()
    cfg.person_name = os.environ.get("PERSON_NAME", "").strip()  # greetings use it ("Good morning, Anna!")
    try:
        asyncio.run(
            run(
                a.mock,
                a.host,
                a.port,
                cfg,
                a.replay,
                a.phone,
                a.oak,
                a.voice,
                a.listen,
                a.audio_out,
                llm,
            )
        )
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
