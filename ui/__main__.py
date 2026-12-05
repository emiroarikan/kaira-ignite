"""Run the UI alone with fake data: python -m ui --mock [--port 8080]"""
from __future__ import annotations

import argparse
import asyncio
import logging

from aiohttp import web

from ui.mock import run_mock
from ui.server import MESSAGES, UiServer


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mock", action="store_true", help="fake heart rate; keys 1-6 switch mode (7 only does something under the hub)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)

    server: UiServer

    async def on_action(action: dict) -> None:
        if action["action"] == "im_ok":  # also cancels a call
            await server.push_state("ok", MESSAGES["ok"], server.state.get("hr_bpm"))
        elif action["action"] == "call":
            await server.push_state("calling", MESSAGES["calling"], server.state.get("hr_bpm"))
        elif action["action"] == "relax":
            await server.push_state("breathing", MESSAGES["breathing"], server.state.get("hr_bpm"))

    server = UiServer(on_action=on_action, debug=args.mock)
    runner = web.AppRunner(server.app)
    await runner.setup()
    await web.TCPSite(runner, args.host, args.port).start()
    logging.info("UI on http://%s:%d", args.host, args.port)
    if args.mock:
        await run_mock(server)
    else:
        await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
