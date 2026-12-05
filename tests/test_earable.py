"""Smoke tests for earable signal processing on a real OpenEarable recording (no hardware needed).

The fixture is 25 s from OpenEarable-5F99, wearer seated at rest, streamed through the phone relay
on 2026-12-04 (see docs/earable-device.md). Independent spectral estimates on that recording gave
72 to 75 bpm, so the pipeline must land in that region.

Run from the repo root: python -m pytest tests/test_earable.py
"""
from pathlib import Path

import numpy as np

from earable.fall import detect_impact_then_stillness
from earable.messages import SignalChunk
from earable.pipeline import EarableProcessor

FIXTURES = Path(__file__).parent / "fixtures"
PPG_CHANNELS = ["ppg.red", "ppg.ir", "ppg.green", "ppg.ambient"]
ACC_CHANNELS = ["acc.x", "acc.y", "acc.z"]


def load(name: str) -> tuple[np.ndarray, np.ndarray]:
    data = np.loadtxt(FIXTURES / f"earable_rest_{name}.csv", delimiter=",", comments="#", skiprows=3)
    return data[:, 0], data[:, 1:]


def to_chunks(t: np.ndarray, values: np.ndarray, channels: list[str], chunk_s: float = 1.0) -> list[SignalChunk]:
    """Cut a recording into chunks the way a live reader would deliver them."""
    fs = (len(t) - 1) / (t[-1] - t[0])
    size = max(1, int(round(chunk_s * fs)))
    out = []
    for i in range(0, len(t), size):
        for j, ch in enumerate(channels):
            out.append(SignalChunk(float(t[i]), fs, ch, values[i : i + size, j].tolist()))
    return out


def test_fixture_rates_are_50hz():
    for name in ("ppg", "acc"):
        t, _ = load(name)
        assert 48.0 < (len(t) - 1) / (t[-1] - t[0]) < 52.0
        assert np.diff(t).max() < 0.1  # the fixture is the gap-free part of the recording


def test_real_rest_heart_rate():
    tp, ppg = load("ppg")
    ta, acc = load("acc")
    proc = EarableProcessor()
    for c in to_chunks(tp, ppg, PPG_CHANNELS) + to_chunks(ta, acc, ACC_CHANNELS):
        proc.push(c)
    f = proc.compute()
    assert f.hr_bpm is not None and 65.0 < f.hr_bpm < 80.0
    assert f.quality > 0.5
    assert f.motion_level is not None and f.motion_level < 0.2


def test_real_streaming_is_stable():
    """Feed the recording second by second, as live data arrives, and compute after each second."""
    tp, ppg = load("ppg")
    ta, acc = load("acc")
    ppg_chunks = to_chunks(tp, ppg, PPG_CHANNELS)
    acc_chunks = to_chunks(ta, acc, ACC_CHANNELS)
    proc = EarableProcessor()
    hrs = []
    n_ppg, n_acc = len(PPG_CHANNELS), len(ACC_CHANNELS)  # chunks per second
    for s in range(len(ppg_chunks) // n_ppg):
        for c in ppg_chunks[s * n_ppg : (s + 1) * n_ppg] + acc_chunks[s * n_acc : (s + 1) * n_acc]:
            proc.push(c)
        f = proc.compute()
        if f.hr_bpm is not None:
            hrs.append(f.hr_bpm)
    assert len(hrs) >= 5  # HR appears once the 10 s window is full
    assert all(65.0 < h < 80.0 for h in hrs)  # never reports a wrong HR at rest


def test_no_heart_rate_after_the_stream_stops():
    """The relay can drop (T-21): the last heart rate must not be repeated as if it were live."""
    tp, ppg = load("ppg")
    ta, acc = load("acc")
    proc = EarableProcessor()
    for c in to_chunks(tp, ppg, PPG_CHANNELS) + to_chunks(ta, acc, ACC_CHANNELS):
        proc.push(c)
    assert proc.compute(now=tp[-1]).hr_bpm is not None
    f = proc.compute(now=tp[-1] + 5.0)
    assert f.hr_bpm is None and f.quality == 0.0 and f.ts == tp[-1] + 5.0


def test_real_rest_has_no_fall():
    ta, acc = load("acc")
    fs = (len(ta) - 1) / (ta[-1] - ta[0])
    assert detect_impact_then_stillness(acc, fs) is None


def test_empty_processor():
    f = EarableProcessor().compute()
    assert f.hr_bpm is None and f.quality == 0.0
