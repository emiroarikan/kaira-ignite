"""Exercise the Scribe protocol locally without credentials or network access."""

import asyncio
import base64

import numpy as np
from aiohttp import web

from voice.listen import BLOCK, RATE, FakeMic, Listener
from voice.stt import get_stt


async def test_scribe_streams_before_end_of_speech_and_dispatches_only_the_final_text(
    monkeypatch,
):
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test-token")
    monkeypatch.setenv("ELEVENLABS_STT_MODEL", "scribe_v3_live")
    monkeypatch.setenv("ELEVENLABS_STT_KEYTERMS", "Jonathan,remote")
    flags, heard, frames = [], [], []

    async def socket(request):
        assert request.headers["xi-api-key"] == "test-token"
        assert request.query["model_id"] == "scribe_v3_live"
        assert request.query.getall("keyterms") == ["Jonathan", "remote"]
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"message_type": "session_started"})
        async for message in ws:
            data = message.json()
            frames.append(
                (data["commit"], flags[-1], base64.b64decode(data["audio_base_64"]))
            )
            if data["commit"]:
                await ws.send_json(
                    {"message_type": "committed_transcript", "text": "Jonathan, how am I?"}
                )
            else:
                await ws.send_json(
                    {"message_type": "partial_transcript", "text": "Help!"}
                )
        return ws

    async def on_speech(on):
        flags.append(on)

    async def on_text(text):
        heard.append(text)

    app = web.Application()
    app.router.add_get("/realtime", socket)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = runner.addresses[0][1]
        monkeypatch.setattr("voice.scribe.URL", f"ws://127.0.0.1:{port}/realtime")
        samples = np.r_[
            np.zeros(BLOCK * 10), np.full(RATE // 2, 0.2), np.zeros(RATE)
        ].astype(np.float32)
        listener = Listener(
            get_stt("elevenlabs"),
            on_text,
            on_speech,
            source=FakeMic(samples, realtime=True),
        )
        await asyncio.wait_for(listener.run(), 5)
    finally:
        await runner.cleanup()

    assert flags == [True, False]
    assert heard == ["Jonathan, how am I?"]
    assert frames[0][0:2] == (False, True)
    assert frames[-1][0:2] == (True, False)
    assert sum(commit for commit, _, _ in frames) == 1
    assert np.frombuffer(frames[0][2], "<i2")[0] == 0  # pre-roll
