import asyncio
import json

import pytest
from aiohttp.test_utils import TestClient, TestServer

from ui.mock import run_mock
from ui.server import UiServer


@pytest.fixture
async def setup():
    actions: list[dict] = []

    async def on_action(a: dict) -> None:
        actions.append(a)

    server = UiServer(on_action=on_action, debug=True)
    client = TestClient(TestServer(server.app))
    await client.start_server()
    yield server, client, actions
    await client.close()


async def test_find_carries_a_short_target(setup):
    _, client, actions = setup
    async with client.ws_connect("/ws") as ws:
        await ws.receive()
        await ws.send_str(json.dumps({"type": "action", "action": "find", "target": " cell phone "}))
        await ws.send_str(json.dumps({"type": "action", "action": "find", "target": "x" * 100}))
        await ws.send_str(json.dumps({"type": "action", "action": "find", "target": 5}))  # not a string
        await ws.send_str(json.dumps({"type": "action", "action": "find"}))
        await ws.send_str(json.dumps({"type": "action", "action": "im_ok", "target": "cup"}))
        await ws.close()
    assert [a.get("target") for a in actions] == ["cell phone", "x" * 40, None, None, "cup"]
    assert [a["action"] for a in actions] == ["find"] * 4 + ["im_ok"]


async def test_scene_and_pointer_go_to_the_screen_and_clear_again(setup):
    server, client, _ = setup
    scene = [{"label": "cup", "x": -0.2, "distance_m": 0.7}]
    pointer = {"label": "cell phone", "x": -0.5, "distance_m": 1.6, "age_s": 120.0}
    async with client.ws_connect("/ws") as ws:
        first = json.loads((await ws.receive()).data)
        assert first["scene"] is None and first["pointer"] is None
        await server.push_state("describe", "I can see a cup", 70, scene=scene)
        msg = json.loads((await ws.receive()).data)
        assert (msg["mode"], msg["scene"], msg["pointer"]) == ("describe", scene, None)
        await server.push_state("find", "Your phone is on your left", 70, pointer=pointer)
        msg = json.loads((await ws.receive()).data)
        assert (msg["mode"], msg["scene"], msg["pointer"]) == ("find", None, pointer)
        assert [e["label"] for e in msg["events"]] == ["Looking around", "Finding something"]


async def test_standalone_mock_keeps_the_answer_on_screen():
    server = UiServer(debug=True)
    pointer = {"label": "cup", "x": 0.1, "distance_m": 1.0, "age_s": 3.0}
    await server.push_state("find", "Your cup is here", 70, pointer=pointer)
    task = asyncio.create_task(run_mock(server, tick_s=0.01))
    await asyncio.sleep(0.1)
    task.cancel()
    assert server.state["mode"] == "find"
    assert server.state["message"] == "Your cup is here" and server.state["pointer"] == pointer
