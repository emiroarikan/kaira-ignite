"""python -m hub --mock [--replay | --phone ws://<phone-ip>:8765/ws] [--oak] [--host 127.0.0.1] [--port 8080]"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os

from .app import run
from .brain import BrainConfig


def main() -> None:
    p = argparse.ArgumentParser(prog="hub")
    p.add_argument("--mock", action="store_true", help="fake earable, voice and call; needs no hardware or keys")
    p.add_argument("--replay", action="store_true",
                   help="with --mock: heart rate from a real recording run through the earable pipeline")
    p.add_argument("--phone", metavar="URL", default=None,
                   help="real OpenEarable through the phone relay, e.g. ws://<phone-ip>:8765/ws (env EARABLE_WS_URL)")
    p.add_argument("--oak", action="store_true", help="with --mock: real OAK-D person detection (eyes follow you)")
    p.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to show the screen on another device")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--slow", action="store_true", help="real timings (60 s baseline) instead of the short demo ones")
    a = p.parse_args()
    env_url = os.environ.get("EARABLE_WS_URL", "")
    a.phone = a.phone or (env_url if env_url and "<" not in env_url else None)  # ignore the .env.example placeholder
    if a.replay and a.phone:
        p.error("--replay and --phone exclude each other")
    if (a.replay or a.phone or a.oak) and not a.mock:
        p.error("--replay, --phone and --oak need --mock for now: the other parts are only mocked so far")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S")
    try:
        asyncio.run(run(a.mock, a.host, a.port, BrainConfig() if a.slow else BrainConfig.demo(), a.replay, a.phone,
                        a.oak))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
