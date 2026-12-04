"""python -m hub --mock [--replay] [--host 127.0.0.1] [--port 8080]"""
from __future__ import annotations

import argparse
import asyncio
import logging

from .app import run
from .brain import BrainConfig


def main() -> None:
    p = argparse.ArgumentParser(prog="hub")
    p.add_argument("--mock", action="store_true", help="fake earable, voice and call; needs no hardware or keys")
    p.add_argument("--replay", action="store_true",
                   help="with --mock: heart rate from a real recording run through the earable pipeline")
    p.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to show the screen on another device")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--slow", action="store_true", help="real timings (60 s baseline) instead of the short demo ones")
    a = p.parse_args()
    if a.replay and not a.mock:
        p.error("--replay needs --mock")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S")
    try:
        asyncio.run(run(a.mock, a.host, a.port, BrainConfig() if a.slow else BrainConfig.demo(), a.replay))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
