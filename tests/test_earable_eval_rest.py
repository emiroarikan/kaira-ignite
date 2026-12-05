"""T-05 regression on real recordings at rest: the brain must not raise a stress alert (every one would be false)."""
from pathlib import Path

import numpy as np
import pytest

from earable.eval_rest import DATA, Event, feature_stream, load_events
from hub.brain import Brain, BrainConfig
from hub.messages import StressEvent

FIXTURES = Path(__file__).parent / "fixtures"


def stress_events(events, cfg):
    brain, n, hrs = Brain(cfg), 0, []
    for f in feature_stream(events):
        n += sum(isinstance(m, StressEvent) for m in brain.handle(f) + brain.tick(f.ts))
        if f.hr_bpm is not None:
            hrs.append(f.hr_bpm)
    return n, hrs, brain.baseline


def fixture_events():
    ppg = np.loadtxt(FIXTURES / "earable_rest_ppg.csv", delimiter=",", comments="#", skiprows=3)
    acc = np.loadtxt(FIXTURES / "earable_rest_acc.csv", delimiter=",", comments="#", skiprows=3)
    ev = [Event(t, "ppg", t, list(v)) for t, *v in ppg] + [Event(t, "acc", t, list(v)) for t, *v in acc]
    return sorted(ev, key=lambda e: e.rx)


@pytest.mark.parametrize("cfg", [BrainConfig(), BrainConfig.demo()], ids=["default", "demo"])
def test_calm_fixture_gives_no_stress_event(cfg):
    n, hrs, _ = stress_events(fixture_events(), cfg)
    assert n == 0
    assert len(hrs) >= 5 and all(65 < h < 82 for h in hrs)


@pytest.mark.skipif(not (DATA / "eduroam_rest_2min_raw.jsonl").exists(), reason="recording not in data/")
def test_calm_raw_recording_gives_no_stress_event():
    ev = load_events(DATA / "eduroam_rest_2min_raw.jsonl")
    ev = [e for e in ev if e.rx < ev[0].rx + 50]  # first 50 s keeps it fast
    n, hrs, baseline = stress_events(ev, BrainConfig.demo())
    assert n == 0
    assert baseline is not None and 60 < baseline < 72  # real rest HR was 62 to 69 bpm
    assert len(hrs) >= 30
