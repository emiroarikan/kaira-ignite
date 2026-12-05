"""A slow wave near the low edge of the heart-rate band must not be reported as the pulse (seen in real data)."""
import numpy as np
import pytest

from earable import features as F
from earable.eval_rest import DATA, feature_stream, load_events
from earable.messages import SignalChunk
from earable.pipeline import EarableProcessor


def test_synthetic_slow_wave_is_not_taken_for_the_pulse():
    fs, t = 50.0, np.arange(0, 40, 1 / 50.0)
    pulse = 1.0 * np.sin(2 * np.pi * 1.2 * t + 0.3 * np.sin(2 * np.pi * 0.05 * t))  # 72 bpm
    slow = 1.4 * np.sin(2 * np.pi * 0.77 * t)  # 46 per minute, stronger than the pulse
    proc = EarableProcessor()
    for ch, gain in (("ppg.green", 1.0), ("ppg.ir", 0.8), ("ppg.red", 0.8)):
        proc.push(SignalChunk(0.0, fs, ch, (100000 + 3000 * gain * (pulse + slow)).tolist()))
    f = proc.compute()
    assert f.hr_bpm is None or abs(f.hr_bpm - 72) < 4  # a wrong 46 is the failure, no value is acceptable


def test_band_edge_is_above_the_slow_wave():
    assert F.HR_BAND_HZ[0] > 0.77


@pytest.mark.skipif(not (DATA / "eduroam_dropout_raw.jsonl").exists(), reason="recording not in data/")
def test_no_implausible_low_heart_rate_in_the_dropout_recording():
    hrs = [f.hr_bpm for f in feature_stream(load_events(DATA / "eduroam_dropout_raw.jsonl")) if f.hr_bpm]
    assert len(hrs) > 50 and min(hrs) > 60  # the wearer's rest rate was 65 to 87; one second used to say 46
