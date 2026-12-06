"""AUDIO_OUTPUT=phone: the phone microphone page plays the station's speech (voice/phoneout.py, D-028)."""
import asyncio
import io
import wave

import aiohttp

from voice.phonemic import PAGE, PhoneMic
from voice.phoneout import PhonePagePlayer


def wav(seconds: float = 0.2, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x01\x00" * int(seconds * rate))
    return buf.getvalue()


class FakePage:
    def __init__(self, ok: bool = True) -> None:
        self.ok, self.sent, self.stopped = ok, [], 0

    async def send_wav(self, data: bytes) -> bool:
        self.sent.append(data)
        return self.ok

    def stop_sound(self) -> None:
        self.stopped += 1


class FakePlayer:
    kind = "fake speaker"

    def __init__(self) -> None:
        self.played = []

    async def play(self, data: bytes) -> None:
        self.played.append(data)


def test_speech_goes_to_the_page_and_waits_as_long_as_it_lasts():
    page, fb, waited = FakePage(), FakePlayer(), []

    async def sleep(s: float) -> None:
        waited.append(s)

    asyncio.run(PhonePagePlayer(lambda: page, fallback=fb, tail_s=0.3, sleep=sleep).play(wav(0.5)))
    assert len(page.sent) == 1 and fb.played == []
    assert abs(waited[0] - 0.8) < 0.01  # the mic stays muted while the phone speaks, plus a tail


def test_no_page_or_a_failed_send_uses_the_fallback():
    fb = FakePlayer()
    p = PhonePagePlayer(lambda: None, fallback=fb, sleep=lambda s: asyncio.sleep(0))
    asyncio.run(p.play(wav()))
    assert len(fb.played) == 1
    p2 = PhonePagePlayer(lambda: FakePage(ok=False), fallback=fb, sleep=lambda s: asyncio.sleep(0))
    asyncio.run(p2.play(wav()))
    assert len(fb.played) == 2


def test_an_urgent_sentence_stops_the_phone():
    page = FakePage()

    async def go():
        t = asyncio.ensure_future(PhonePagePlayer(lambda: page).play(wav(5.0)))
        await asyncio.sleep(0.05)
        t.cancel()
        try:
            await t
        except asyncio.CancelledError:
            pass

    asyncio.run(go())
    assert page.stopped == 1


def test_the_page_receives_the_wav_and_the_stop_over_its_socket():
    async def go():
        mic = PhoneMic(port=0, tls=False)
        await mic.start()
        try:
            assert PhoneMic.active is mic
            assert await mic.send_wav(wav()) is False  # nobody connected yet
            async with aiohttp.ClientSession() as s:
                async with s.ws_connect(f"http://127.0.0.1:{mic.port}/ws") as ws:
                    await ws.send_str('{"rate": 16000, "sound": "on"}')
                    await asyncio.sleep(0.1)
                    assert mic.sound == "on"
                    data = wav(0.1)
                    assert await mic.send_wav(data) is True
                    msg = await ws.receive(timeout=2)
                    assert msg.type == aiohttp.WSMsgType.BINARY and msg.data == data
                    mic.stop_sound()
                    msg = await ws.receive(timeout=2)
                    assert msg.type == aiohttp.WSMsgType.TEXT and '"stop"' in msg.data
        finally:
            await mic.stop()
        assert PhoneMic.active is None

    asyncio.run(go())


def test_page_plays_what_the_station_sends():
    assert "decodeAudioData" in PAGE and "ws.onmessage" in PAGE and "stopSound" in PAGE
    assert "Tap anywhere to turn on the sound" in PAGE
