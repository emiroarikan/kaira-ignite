import asyncio
import time

import numpy as np
import pytest

from voice.listen import BLOCK, RATE, FakeMic, Listener, Segmenter, get_mic, resolve_backend
from voice.stt import MockSTT

rng = np.random.default_rng(0)


def noise(sec: float, level: float = 0.002) -> np.ndarray:
    return (rng.standard_normal(int(sec * RATE)) * level).astype(np.float32)


def burst(sec: float, level: float = 0.1) -> np.ndarray:
    t = np.arange(int(sec * RATE)) / RATE
    return (level * np.sin(2 * np.pi * 220 * t) * np.sqrt(2)).astype(np.float32)


def speechy(sec: float, level: float = 0.1) -> np.ndarray:
    """Like speech: loudness rises and falls at syllable rate."""
    t = np.arange(int(sec * RATE)) / RATE
    return burst(sec, level) * (0.2 + 0.8 * np.abs(np.sin(2 * np.pi * 2 * t))).astype(np.float32)


def run_seg(seg: Segmenter, audio: np.ndarray) -> list:
    out = []
    for i in range(0, len(audio) - BLOCK + 1, BLOCK):
        out += seg.feed(audio[i:i + BLOCK])
    return out


def segments(events):
    return [p for k, p in events if k == "end" and p is not None]


def test_noise_only_gives_nothing():
    assert run_seg(Segmenter(), noise(5)) == []


def test_burst_gives_one_segment_with_preroll():
    ev = run_seg(Segmenter(), np.concatenate([noise(2), burst(1.0), noise(2)]))
    assert [k for k, _ in ev] == ["start", "end"]
    seg = segments(ev)[0]
    assert 1.2 < len(seg) / RATE < 1.8  # 0.3 s pre-roll + 1.0 s + short tail
    assert np.abs(seg[: int(0.2 * RATE)]).max() < 0.02  # the start is the pre-roll (quiet), not cut off


def test_two_bursts_with_pause_give_two():
    ev = run_seg(Segmenter(), np.concatenate([noise(1), burst(0.8), noise(1.5), burst(0.8), noise(1.5)]))
    assert len(segments(ev)) == 2


def test_short_pause_inside_speech_does_not_split():
    ev = run_seg(Segmenter(), np.concatenate([noise(1), burst(0.8), noise(0.4), burst(0.8), noise(1.5)]))
    assert len(segments(ev)) == 1


def test_short_click_is_ignored():
    ev = run_seg(Segmenter(), np.concatenate([noise(1), burst(0.1), noise(2)]))
    assert segments(ev) == []
    assert [k for k, _ in ev] == ["start", "end"]  # on_speech still gets its False


def test_long_burst_is_cut_at_8s():
    ev = run_seg(Segmenter(), np.concatenate([noise(1), speechy(12), noise(2)]))
    segs = segments(ev)
    assert len(segs) == 2
    assert 7.9 < len(segs[0]) / RATE < 8.2


def test_floor_adapts_to_louder_noise():
    seg = Segmenter()
    quiet = seg.floor
    # steady loud noise (fan, street): cut once, then absorbed as the new floor
    run_seg(seg, noise(30, 0.02))
    assert seg.floor > quiet * 3
    assert run_seg(seg, noise(5, 0.02)) == []
    assert len(segments(run_seg(seg, np.concatenate([burst(1.0, 0.3), noise(2, 0.02)])))) == 1


async def listen(audio, stt=None, muted=lambda: False, **kw):
    texts, flags = [], []

    async def on_text(t):
        texts.append(t)

    async def on_speech(b):
        flags.append(b)

    lst = Listener(stt or MockSTT("where is my phone"), on_text, on_speech, muted, FakeMic(audio), **kw)
    await asyncio.wait_for(lst.run(), 10)
    return texts, flags, lst


async def test_listener_text_per_segment_and_speech_flags():
    audio = np.concatenate([noise(1), burst(0.8), noise(1.5), burst(0.8), noise(1.5)])
    texts, flags, _ = await listen(audio)
    assert texts == ["where is my phone"] * 2
    assert flags == [True, False, True, False]


async def test_listener_drops_audio_while_muted():
    audio = np.concatenate([noise(1), burst(0.8), noise(1.5)])
    texts, flags, _ = await listen(audio, muted=lambda: True, mute_tail_s=0.0)
    assert texts == [] and flags == []


async def test_listener_mute_tail_then_hears_again():
    audio = np.concatenate([noise(1), burst(0.8), noise(1.5), burst(0.8), noise(1.5)])
    n = {"i": 0}

    def clock():  # audio time: one block per clock read in is_muted below
        return n["i"] * BLOCK / RATE

    def muted():
        n["i"] += 1
        return clock() < 1.5  # the first burst (1.0 - 1.8 s) starts inside mute, then the tail drops the rest

    texts, _, _ = await listen(audio, muted=muted, clock=clock, mute_tail_s=0.6)
    assert texts == ["where is my phone"]  # only the second burst


class Pieces:
    """Says `text` for every piece and remembers how long each piece was."""

    def __init__(self, text):
        self.text, self.lengths = text, []

    def transcribe(self, pcm):
        self.lengths.append(len(pcm) / RATE)
        return self.text


def speaking_until(t_end):
    """is_muted/clock pair: the station speaks for the first `t_end` seconds of the audio."""
    n = {"i": 0}

    def clock():
        return n["i"] * BLOCK / RATE

    def muted():
        n["i"] += 1
        return clock() < t_end

    return muted, clock


async def test_barge_in_passes_only_stop_while_the_station_speaks():
    audio = np.concatenate([noise(1), speechy(5.0), noise(1.5)])  # the station's voice in the microphone
    for said, heard in (("stop", ["stop"]), ("Shall I call for help?", [])):
        muted, clock = speaking_until(6.0)
        stt = Pieces(said)
        texts, flags, _ = await listen(audio, stt=stt, muted=muted, clock=clock,
                                       barge_in=lambda t: t == "stop")
        assert set(texts) <= set(heard) and (texts != []) == (heard != []), said
        assert flags == []                                # no ear badge for the station's own voice
        assert stt.lengths and max(stt.lengths) <= 2.5    # short pieces: a "stop" does not wait for silence


async def test_without_barge_in_nothing_is_heard_while_speaking():
    muted, clock = speaking_until(6.0)
    stt = Pieces("stop")
    texts, _, _ = await listen(np.concatenate([noise(1), speechy(5.0), noise(1.5)]), stt=stt, muted=muted,
                               clock=clock)
    assert texts == [] and stt.lengths == []


async def test_slow_stt_does_not_block_and_drops_old_segments():
    class Slow:
        def transcribe(self, pcm):
            time.sleep(0.3)
            return "x"

    bursts = [np.concatenate([burst(0.6), noise(1.0)]) for _ in range(8)]
    texts, _, lst = await listen(np.concatenate([noise(0.5)] + bursts), stt=Slow(), max_pending=2)
    assert lst.dropped_segments >= 1
    assert 1 <= len(texts) < 8


async def test_failing_stt_keeps_listening():
    class Boom:
        def transcribe(self, pcm):
            raise RuntimeError("no")

    audio = np.concatenate([noise(1), burst(0.8), noise(1.5)])
    texts, flags, _ = await listen(audio, stt=Boom())
    assert texts == [] and flags == [True, False]


def test_get_mic_none_and_unknown():
    assert get_mic("none").name == "none"
    assert resolve_backend("arecord") == "arecord"
    with pytest.raises(ValueError):
        resolve_backend("bogus")
