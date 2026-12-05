"""Run the UI alone with fake data: python -m ui --mock [--port 8080]"""
from __future__ import annotations

import argparse
import asyncio
import logging

from aiohttp import web

from ui.mock import run_mock
from ui.server import MESSAGES, UiServer


# Standalone mock answers for "find": what the hub would say, and the pointer it would send.
CANNED_FIND = {
    "cell phone": ("Your phone is on your left, near the table, about one and a half metres from me. "
                   "I saw it two minutes ago.",
                   {"label": "cell phone", "x": -0.5, "distance_m": 1.6, "age_s": 120.0}),
    "cup": ("Your cup is a little to your left, near the table, about two metres from me. I saw it just now.",
            {"label": "cup", "x": -0.22, "distance_m": 1.7, "age_s": 3.0}),
}


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mock", action="store_true", help="fake heart rate; keys 1-6 switch mode (7, 8, 9, 0 only do something under the hub)")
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
        elif action["action"] == "describe":
            text = ("I can see a cup a little to your left within arm's reach, a chair in front of you about "
                    "two metres away, and a television on your right about three metres away.")
            await server.push_state("describe", text, server.state.get("hr_bpm"), expression="listening", scene=[
                {"label": "cup", "x": -0.2, "distance_m": 0.7}, {"label": "chair", "x": 0.0, "distance_m": 2.0},
                {"label": "tv", "x": 0.7, "distance_m": 3.0}])
        elif action["action"] == "find":
            target = action.get("target") or "cell phone"
            if target in CANNED_FIND:
                text, pointer = CANNED_FIND[target]
                await server.push_state("find", text, server.state.get("hr_bpm"), expression="happy", pointer=pointer)
            else:
                text = f"I haven't seen your {target} yet. If you hold it up in front of me, I'll remember where it is."
                await server.push_state("find", text, server.state.get("hr_bpm"), expression="listening")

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
