import asyncio
import io
import time
import wave

from hub.messages import SpeakRequest
from voice.player import Player, wav_seconds
from voice.speaker import FILLERS, Speaker


def tone(seconds: float) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * int(8000 * seconds))
    return buf.getvalue()


class FakeTTS:
    """'long' sentences last 1 s, others 0.05 s; 'broken' raises."""

    def __init__(self):
        self.calls = []

    def synth(self, text):
        self.calls.append(text)
        if "broken" in text:
            raise RuntimeError("voice model missing")
        return tone(1.0 if "long" in text else 0.05)


async def run_speaker(requests, wait=0.4, gap=0.0):
    started = []

    async def on_start(text, urgent):
        started.append((text, urgent))

    tts = FakeTTS()
    sp = Speaker(tts, Player("none"), on_start=on_start)
    q: asyncio.Queue = asyncio.Queue()
    task = asyncio.create_task(sp.run(q))
    for r in requests:
        q.put_nowait(r)
        await asyncio.sleep(gap)
    await asyncio.sleep(wait)
    task.cancel()
    return started, tts


def req(text, urgent=False, ts=None):
    return SpeakRequest(ts=time.time() if ts is None else ts, text=text,
                        priority="urgent" if urgent else "normal", interrupt=urgent)


def test_wav_seconds():
    assert abs(wav_seconds(tone(0.5)) - 0.5) < 1e-6
    assert wav_seconds(b"not a wav") == 0.0


async def test_sentences_play_in_order():
    started, _ = await run_speaker([req("one"), req("two"), req("three")])
    assert [t for t, _ in started] == ["one", "two", "three"]


async def test_urgent_interrupts_and_drops_the_queue():
    started, _ = await run_speaker([req("long small talk"), req("queued chat")], wait=0.1)
    assert [t for t, _ in started] == ["long small talk"]
    started, _ = await run_speaker([req("long small talk"), req("queued chat"), req("Are you alright?", urgent=True)],
                                   wait=0.3, gap=0.05)
    assert [t for t, _ in started] == ["long small talk", "Are you alright?"]
    assert started[-1][1] is True


async def test_stale_sentence_is_skipped():
    started, _ = await run_speaker([req("old news", ts=time.time() - 60), req("fresh")])
    assert [t for t, _ in started] == ["fresh"]


async def test_broken_voice_still_shows_the_caption_and_keeps_going():
    started, _ = await run_speaker([req("broken sentence"), req("next one")])
    assert [t for t, _ in started] == ["broken sentence", "next one"]


async def test_repeated_sentences_come_from_the_cache():
    started, tts = await run_speaker([req("hello"), req("hello"), req("hello")])
    assert len(started) == 3 and tts.calls == ["hello"]


async def test_stop_request_cuts_off_and_only_tells_the_screen():
    started, ended = [], []

    async def on_start(text, urgent):
        started.append((text, urgent))

    tts = FakeTTS()
    sp = Speaker(tts, Player("none"), on_start=on_start, on_end=ended.append)
    q: asyncio.Queue = asyncio.Queue()
    task = asyncio.create_task(sp.run(q))
    q.put_nowait(req("a long answer"))
    q.put_nowait(req("and more"))
    await asyncio.sleep(0.2)
    q.put_nowait(SpeakRequest(ts=time.time(), text="", priority="urgent", interrupt=True))
    await asyncio.sleep(0.3)
    task.cancel()
    assert started == [("a long answer", False), ("", True)]   # "and more" was dropped, nothing new spoken
    assert "" not in tts.calls and ended == []                    # cut off: no "finished" for the brain


async def test_on_end_after_a_sentence_played_to_the_end():
    ended = []
    sp = Speaker(FakeTTS(), Player("none"), on_end=ended.append)
    q: asyncio.Queue = asyncio.Queue()
    task = asyncio.create_task(sp.run(q))
    q.put_nowait(req("short one"))
    await asyncio.sleep(0.3)
    task.cancel()
    assert ended == ["short one"]


async def test_a_long_new_answer_plays_sentence_by_sentence_while_the_next_is_made():
    log = []

    class SlowTTS:
        def synth(self, text):
            log.append(("synth", text))
            time.sleep(0.1)
            return tone(0.3)

    class LogPlayer(Player):
        async def play(self, wav):
            log.append(("play", None))
            await asyncio.sleep(0.3)
            log.append(("played", None))

    started, ended = [], []

    async def on_start(text, urgent):
        started.append(text)

    sp = Speaker(SlowTTS(), LogPlayer("none"), on_start=on_start, on_end=ended.append)
    text = "Oh! I can see a cup on the table, close to you. Out of sight, I remember your keys by the sofa."
    q: asyncio.Queue = asyncio.Queue()
    task = asyncio.create_task(sp.run(q))
    q.put_nowait(req(text))
    await asyncio.sleep(1.2)
    task.cancel()
    assert [t for k, t in log if k == "synth"] == ["Oh! I can see a cup on the table, close to you.",
                                                   "Out of sight, I remember your keys by the sofa."]
    assert [k for k, _ in log] == ["synth", "play", "synth", "played", "play", "played"]  # made while playing
    assert started == [text] and ended == [text]           # one caption, one "finished" for the whole answer


def test_cached_and_short_texts_are_not_split():
    class DiskTTS(FakeTTS):
        def cached(self, text):
            return text.startswith("Prebaked")

    sp = Speaker(DiskTTS(), Player("none"))
    assert sp.parts("Prebaked. A fixed sentence that is long enough to be split otherwise.") == [
        "Prebaked. A fixed sentence that is long enough to be split otherwise."]
    assert sp.parts("Yes? I'm listening.") == ["Yes? I'm listening."]
    assert len(sp.parts("Your phone is on the table, to your right. I saw it a minute ago.")) == 2


async def test_a_slow_answer_gets_a_prebaked_filler_first():
    class SlowForNew(FakeTTS):
        def synth(self, text):
            if text not in FILLERS:
                time.sleep(0.3)  # a new answer over slow Wi-Fi
            return super().synth(text)

    started = []

    async def on_start(text, urgent):
        started.append(text)

    sp = Speaker(SlowForNew(), Player("none"), on_start=on_start, filler_after_s=0.1)
    await sp.warm_up([])
    q: asyncio.Queue = asyncio.Queue()
    task = asyncio.create_task(sp.run(q))
    q.put_nowait(req("Your phone is on the table."))
    await asyncio.sleep(0.6)
    q.put_nowait(req("Are you alright?", urgent=True))   # urgent: never a filler
    await asyncio.sleep(0.6)
    task.cancel()
    assert started == ["One moment.", "Your phone is on the table.", "Are you alright?"]


async def test_no_filler_in_the_fallback_voice_or_for_a_quick_answer():
    class FellBack(FakeTTS):
        def cached(self, text):
            return False  # the cloud failed: what synth returned is the on-device voice

    sp = Speaker(FellBack(), Player("none"), filler_after_s=0.1)
    await sp.warm_up([])
    assert sp._filler_wavs == {}
    started = []

    async def on_start(text, urgent):
        started.append(text)

    sp2 = Speaker(FakeTTS(), Player("none"), on_start=on_start, filler_after_s=0.1)
    await sp2.warm_up([])
    q: asyncio.Queue = asyncio.Queue()
    task = asyncio.create_task(sp2.run(q))
    q.put_nowait(req("quick answer"))
    await asyncio.sleep(0.3)
    task.cancel()
    assert started == ["quick answer"]


async def test_no_filler_right_after_the_station_spoke():
    class SlowForNew(FakeTTS):
        def synth(self, text):
            if text not in FILLERS and text != "Let me have a look.":
                time.sleep(0.3)
            return super().synth(text)

    started = []

    async def on_start(text, urgent):
        started.append(text)

    sp = Speaker(SlowForNew(), Player("none"), on_start=on_start, filler_after_s=0.1)
    await sp.warm_up(["Let me have a look."])
    q: asyncio.Queue = asyncio.Queue()
    task = asyncio.create_task(sp.run(q))
    q.put_nowait(req("Let me have a look."))        # the lead-in, then the slow reworded answer right after it
    q.put_nowait(req("I can see your cup."))
    await asyncio.sleep(0.8)
    task.cancel()
    assert started == ["Let me have a look.", "I can see your cup."]


async def test_streamed_cloud_audio_is_cached_and_a_failed_stream_falls_back(tmp_path):
    from voice.cloud import CachedFallbackTTS

    class Cloud:
        rate = 22050

        async def stream(self, text):
            if text == "offline":
                raise OSError("no network")
            yield bytes(200)
            yield bytes(400)

    class AudioOutput:
        supports_pcm_stream = True

        async def play_pcm(self, chunks, rate):
            assert rate == 22050
            played.append(b"".join([chunk async for chunk in chunks]))

        async def play(self, wav):
            played.append(wav)

    played = []
    fallback = FakeTTS()
    tts = CachedFallbackTTS(Cloud(), fallback, tmp_path)
    speaker = Speaker(tts, AudioOutput())
    await speaker._say(req("online"))
    assert played == [bytes(600)]
    assert tts.cached("online")
    await speaker._say(req("online"))
    assert played[-1] == tts.synth("online")

    await speaker._say(req("offline"))
    assert fallback.calls == ["offline"]
    assert not tts.cached("offline")
    assert played[-1] == tone(0.05)
