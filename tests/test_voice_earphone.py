"""D-009 / T-16: speech in the earphone through the phone relay, with the station speaker as the fallback."""
import asyncio
import contextlib
import io
import wave

from voice.earphone import EarphonePlayer


def wav(seconds=0.05, rate=16000, tone=1):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(bytes([tone, 0]) * int(seconds * rate))
    return buf.getvalue()


class FakeRelay:
    def __init__(self, fail=False, hang=False):
        self.calls, self.fail, self.hang = [], fail, hang

    async def store_sound_bytes(self, sound_id, audio_bytes, **kw):
        if self.hang:
            await asyncio.Event().wait()
        if self.fail:
            raise RuntimeError("relay said no")
        self.calls.append(("store", sound_id, len(audio_bytes)))
        self.kw = kw
        return {"stored": True}

    async def play_sound(self, sound_id, **kw):
        self.calls.append(("play", sound_id))
        return {"playing": True}


class FakeSpeaker:
    kind = "fake"

    def __init__(self):
        self.played = []

    async def play(self, w):
        self.played.append(w)


async def no_sleep(_):
    pass


async def test_uploads_once_then_only_plays_and_waits_for_the_sound():
    relay, slept = FakeRelay(), []

    async def sleep(s):
        slept.append(s)

    p = EarphonePlayer(lambda: relay, fallback=FakeSpeaker(), sleep=sleep)
    a = wav(1.0)
    await p.play(a)
    await p.play(a)
    await p.play(wav(0.5, tone=2))
    kinds = [c[0] for c in relay.calls]
    assert kinds == ["store", "play", "play", "store", "play"]
    assert relay.calls[1][1] == relay.calls[2][1] != relay.calls[4][1]
    assert 0.9 < slept[0] <= 1.0  # play() lasts as long as the sentence (speaker queue, microphone mute)
    assert p.fallback.played == []


async def test_a_new_connection_uploads_again():
    relays = [FakeRelay(), FakeRelay()]
    current = [relays[0]]
    p = EarphonePlayer(lambda: current[0], sleep=no_sleep)
    a = wav()
    await p.play(a)
    current[0] = relays[1]  # the phone relay reconnected
    await p.play(a)
    assert [c[0] for c in relays[1].calls] == ["store", "play"]


async def test_no_earphone_or_a_failing_relay_uses_the_station_speaker():
    spk = FakeSpeaker()
    await EarphonePlayer(lambda: None, fallback=spk, sleep=no_sleep).play(wav())
    await EarphonePlayer(lambda: FakeRelay(fail=True), fallback=spk, sleep=no_sleep).play(wav())
    await EarphonePlayer(lambda: FakeRelay(hang=True), fallback=spk, timeout_s=0.05, sleep=no_sleep).play(wav())
    assert len(spk.played) == 3


async def test_both_plays_on_the_earphone_and_the_speaker():
    relay, spk = FakeRelay(), FakeSpeaker()
    await EarphonePlayer(lambda: relay, fallback=spk, both=True, sleep=no_sleep).play(wav())
    assert [c[0] for c in relay.calls] == ["store", "play"] and len(spk.played) == 1
    relay.fail = True  # earphone fails in "both": the speaker still plays it once, not twice
    await EarphonePlayer(lambda: FakeRelay(fail=True), fallback=spk, both=True, sleep=no_sleep).play(wav(tone=3))
    assert len(spk.played) == 2


async def test_store_tells_the_app_the_wav_format():
    relay = FakeRelay()
    await EarphonePlayer(lambda: relay, sleep=no_sleep).play(wav(rate=22050))
    # without a codec the app saves the bytes as a .bin file (audio_playback_config.dart)
    assert relay.kw == {"codec": "pcm16wav", "sample_rate": 22050, "num_channels": 1}


async def test_a_forgotten_sound_is_uploaded_again():
    class Forgetful(FakeRelay):
        async def play_sound(self, sound_id, **kw):
            if sum(1 for c in self.calls if c[0] == "store") < 2:
                self.calls.append(("play?", sound_id))
                raise RuntimeError("Bad state: Unknown sound_id: " + sound_id)
            return await super().play_sound(sound_id, **kw)

    relay, spk = Forgetful(), FakeSpeaker()
    await EarphonePlayer(lambda: relay, fallback=spk, sleep=no_sleep).play(wav())
    assert [c[0] for c in relay.calls] == ["store", "play?", "store", "play"] and spk.played == []


async def test_an_interrupted_sentence_is_stopped_on_the_phone_before_the_next_one():
    relay = FakeRelay()
    p = EarphonePlayer(lambda: relay)  # real sleep: the sentence lasts 2 s
    task = asyncio.ensure_future(p.play(wav(2.0)))
    await asyncio.sleep(0.05)
    task.cancel()  # an urgent sentence interrupts
    with contextlib.suppress(asyncio.CancelledError):
        await task
    await p.play(wav(0.01, tone=9))  # the urgent sentence
    ids = [c[1] for c in relay.calls if c[0] == "play"]
    assert ids[1] == "kaira_silence" and ids[2] not in (ids[0], "kaira_silence")  # stop first, then the new one
