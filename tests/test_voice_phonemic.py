import asyncio
import json

import aiohttp
import numpy as np
import pytest

from voice.listen import BLOCK, RATE, Listener, get_mic, resolve_backend
from voice.phonemic import PAGE, PhoneMic, ensure_cert, resample
from voice.stt import MockSTT


def pcm16(x: np.ndarray) -> bytes:
    return (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()


def tone(sec: float, rate: int = RATE, level: float = 0.2) -> np.ndarray:
    t = np.arange(int(sec * rate)) / rate
    return (level * np.sin(2 * np.pi * 300 * t)).astype(np.float32)


def test_backend_phone_is_selectable(monkeypatch):
    assert resolve_backend("phone") == "phone"
    monkeypatch.setenv("MIC_BACKEND", "phone")
    assert isinstance(get_mic(), PhoneMic)


def test_frames_become_30ms_blocks_and_the_rest_waits():
    async def go():
        mic = PhoneMic(tls=False)
        mic._loop = asyncio.get_running_loop()
        mic.feed_pcm16(pcm16(tone(0.1)))  # 1600 samples = 3 blocks + 160 left
        await asyncio.sleep(0)
        assert mic._q.qsize() == 3 and len(mic._pending) == 160
        mic.feed_pcm16(pcm16(tone(0.1)) + b"\x01")  # odd trailing byte is dropped
        await asyncio.sleep(0)
        assert mic._q.qsize() == 6
        block = await mic.get()
        assert block.shape == (BLOCK,) and block.dtype == np.float32 and 0.15 < np.abs(block).max() < 0.25
    asyncio.run(go())


def test_other_sample_rates_are_resampled():
    out = resample(tone(1.0, 48000), 48000)
    assert abs(len(out) - RATE) <= 1
    assert abs(float(np.abs(out).max()) - 0.2) < 0.02


def test_websocket_audio_reaches_the_listener_and_is_transcribed():
    """A fake phone sends a tone burst between silences through the real socket; the Listener hears one segment."""
    async def go():
        mic = PhoneMic(port=0, tls=False)
        heard: list[str] = []

        async def on_text(t: str) -> None:
            heard.append(t)

        listener = Listener(MockSTT("hello jonathan"), on_text, source=mic)
        task = asyncio.create_task(listener.run())
        for _ in range(100):
            await asyncio.sleep(0.02)
            if mic._runner is not None and mic.port:
                break
        async with aiohttp.ClientSession() as s:
            async with s.get(f"http://127.0.0.1:{mic.port}/") as r:
                assert r.status == 200 and "Start microphone" in await r.text()
            async with s.ws_connect(f"http://127.0.0.1:{mic.port}/ws") as ws:
                await ws.send_str(json.dumps({"rate": RATE}))
                quiet = np.zeros(RATE // 2, np.float32)
                audio = np.concatenate([quiet, tone(1.0), quiet, quiet])
                for i in range(0, len(audio), BLOCK):
                    await ws.send_bytes(pcm16(audio[i:i + BLOCK]))
                for _ in range(100):
                    await asyncio.sleep(0.05)
                    if heard:
                        break
                assert mic.connected
        await asyncio.sleep(0.1)
        assert not mic.connected
        task.cancel()
        await mic.stop()
        assert heard == ["hello jonathan"], "no segment reached the speech to text"
    asyncio.run(go())


def test_newest_phone_replaces_the_old_one():
    async def go():
        mic = PhoneMic(port=0, tls=False)
        await mic.start()
        try:
            async with aiohttp.ClientSession() as s:
                a = await s.ws_connect(f"http://127.0.0.1:{mic.port}/ws")
                await asyncio.sleep(0.1)
                b = await s.ws_connect(f"http://127.0.0.1:{mic.port}/ws")
                await asyncio.sleep(0.2)
                msg = await a.receive(timeout=2)
                assert msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED)
                assert mic.connected  # the second one is still live
                await b.close()
        finally:
            await mic.stop()
    asyncio.run(go())


def test_page_asks_for_the_microphone_and_keeps_the_screen_on():
    for needle in ("getUserMedia", "wakeLock", "/ws", "AudioWorklet"):
        assert needle in PAGE


def test_certificate_is_made_once(tmp_path):
    import shutil
    if not shutil.which("openssl"):
        pytest.skip("no openssl")
    cert, key = ensure_cert(tmp_path)
    first = cert.read_bytes()
    assert key.exists() and b"BEGIN CERTIFICATE" in first
    assert ensure_cert(tmp_path)[0].read_bytes() == first


class _Req:
    def __init__(self, ip):
        self.remote = ip


def test_only_the_earphone_phone_may_send_audio():
    mic = PhoneMic(tls=False, allow_from=["192.168.43.7"])
    assert mic._allowed(_Req("192.168.43.7"))
    assert mic._allowed(_Req("127.0.0.1"))        # this machine itself
    assert not mic._allowed(_Req("192.168.43.99"))  # another device on the hotspot
    assert PhoneMic(tls=False)._allowed(_Req("10.0.0.5"))  # nothing configured: any device


def test_the_relay_phone_ip_reaches_the_microphone(monkeypatch):
    monkeypatch.delenv("PHONE_MIC_ALLOW", raising=False)
    mic = get_mic("phone", phone_ips=["192.168.43.7"])
    assert mic.allow_from == {"192.168.43.7"}
    monkeypatch.setenv("PHONE_MIC_ALLOW", "10.0.0.2, 10.0.0.3")
    assert get_mic("phone", phone_ips=["192.168.43.7"]).allow_from == {"192.168.43.7", "10.0.0.2", "10.0.0.3"}


def test_page_starts_by_itself_after_the_first_tap():
    assert "kaira-mic" in PAGE and "permissions.query" in PAGE
