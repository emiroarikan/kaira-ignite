import json

import pytest
from aiohttp.test_utils import TestClient, TestServer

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


async def test_page_is_served(setup):
    _, client, _ = setup
    resp = await client.get("/")
    assert resp.status == 200
    assert "I'm okay" in await resp.text()


async def test_state_is_pushed_and_action_comes_back(setup):
    server, client, actions = setup
    async with client.ws_connect("/ws") as ws:
        first = json.loads((await ws.receive()).data)
        assert first["mode"] == "ok"  # new clients get the current state at once

        await server.push_state("fall_alert", "Are you okay?", 88)
        msg = json.loads((await ws.receive()).data)
        assert (msg["mode"], msg["hr_bpm"]) == ("fall_alert", 88)

        await ws.send_str(json.dumps({"type": "action", "action": "im_ok"}))
        await ws.send_str(json.dumps({"type": "action", "action": "bogus"}))  # ignored
        await ws.close()
    assert [a["action"] for a in actions] == ["im_ok"]


async def test_unknown_mode_is_rejected(setup):
    server, _, _ = setup
    with pytest.raises(ValueError):
        await server.push_state("panic", "x")


async def test_call_action_and_event_history(setup):
    server, client, actions = setup
    async with client.ws_connect("/ws") as ws:
        await ws.receive()
        await server.push_state("fall_alert", "Are you okay?", 90, countdown_s=20)
        msg = json.loads((await ws.receive()).data)
        assert msg["countdown_s"] == 20
        await server.push_state("calling", "Calling for help", 92)
        msg = json.loads((await ws.receive()).data)
        assert [e["label"] for e in msg["events"]] == ["Fall detected", "Calling for help"]
        assert msg["hr_history"] == [90, 92]
        await ws.send_str(json.dumps({"type": "action", "action": "call"}))
        await ws.close()
    assert [a["action"] for a in actions] == ["call"]


async def test_mock_fall_countdown_ends_in_calling():
    import asyncio

    from ui.mock import run_mock

    server = UiServer(debug=True)
    await server.push_state("fall_alert", "Are you okay?", 70, countdown_s=2)
    task = asyncio.create_task(run_mock(server, tick_s=0.01))
    for _ in range(100):
        await asyncio.sleep(0.01)
        if server.state["mode"] == "calling":
            break
    task.cancel()
    assert server.state["mode"] == "calling"
    assert server.state["countdown_s"] is None


async def test_companion_actions_and_face_fields(setup):
    server, client, actions = setup
    async with client.ws_connect("/ws") as ws:
        await ws.receive()
        await server.push_state("ok", "I'm right here with you", 70, expression="happy", gaze_x=-0.4)
        msg = json.loads((await ws.receive()).data)
        assert (msg["expression"], msg["gaze_x"]) == ("happy", -0.4)
        for a in ("check_in", "relax", "describe"):
            await ws.send_str(json.dumps({"type": "action", "action": a}))
        await ws.close()
    assert [a["action"] for a in actions] == ["check_in", "relax", "describe"]


async def test_speech_reaches_the_client(setup):
    server, client, _ = setup
    async with client.ws_connect("/ws") as ws:
        await ws.receive()
        await server.push_speech("Hello there", urgent=True)
        msg = json.loads((await ws.receive()).data)
        assert msg == {"type": "speak", "text": "Hello there", "urgent": True}
        await server.push_state("describe", "I see a cup", scene=[{"label": "cup", "x": 0.2, "distance_m": 1.0}])
        msg = json.loads((await ws.receive()).data)
        assert msg["mode"] == "describe" and msg["scene"][0]["label"] == "cup" and msg["pointer"] is None


async def test_find_action_carries_the_target(setup):
    _, client, actions = setup
    async with client.ws_connect("/ws") as ws:
        await ws.receive()
        await ws.send_str(json.dumps({"type": "action", "action": "find", "target": "cup"}))
        await ws.close()
    assert actions[0]["action"] == "find" and actions[0]["target"] == "cup"
