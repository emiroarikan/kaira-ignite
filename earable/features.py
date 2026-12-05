"""Pure signal-processing functions for the earable (numpy + scipy, no I/O, no state).

Method follows the OpenWearables phone app's heart tracker (`apps/heart_tracker`, Dart):
band-pass the PPG, remove motion with the accelerometer, detect beats, take the median
inter-beat interval for HR and the successive differences for HRV (RMSSD), and grade the
signal quality. Added on top: a spectral HR cross-check and respiration from baseline wander.
All functions take uniformly sampled numpy arrays; `pipeline.py` does the resampling.
"""
from __future__ import annotations

import numpy as np
from scipy import signal as sps

# 54..198 bpm. The lower edge was 0.7 Hz (42 bpm). Real recordings (data/eduroam_dropout_raw.jsonl) show a slow
# wave at about 0.77 Hz (46 per minute) that beat the pulse in the spectrum on all PPG colours, and once the beat
# count agreed with it: 46 bpm at quality 1.0 while the pulse was about 73. At 0.9 Hz coverage rose on all
# three recordings and the wrong value is gone. Cost: a real pulse below 54 bpm is not reported (the pipeline
# refuses, it does not guess). Revisit if a wearer's resting rate is below that.
HR_BAND_HZ = (0.9, 3.3)
BEAT_BAND_HZ = (0.5, 4.0)
RESP_BAND_HZ = (0.1, 0.5)  # 6..30 breaths per minute


def bandpass(x: np.ndarray, fs: float, lo: float, hi: float, order: int = 3) -> np.ndarray:
    """Zero-phase Butterworth band-pass. Returns zeros if the window is too short."""
    x = np.asarray(x, dtype=float)
    nyq = fs / 2.0
    hi = min(hi, nyq * 0.95)
    if len(x) < 40 or lo >= hi:
        return np.zeros_like(x)
    sos = sps.butter(order, [lo / nyq, hi / nyq], btype="band", output="sos")
    return sps.sosfiltfilt(sos, x)


def resample_uniform(t: np.ndarray, x: np.ndarray, fs: float, t0: float, t1: float) -> np.ndarray:
    """Linear interpolation of (t, x) onto a uniform grid from t0 to t1 at fs Hz."""
    grid = np.arange(t0, t1, 1.0 / fs)
    return np.interp(grid, t, x)


def motion_level(acc_xyz: np.ndarray, full_scale: float = 2.0) -> float:
    """0..1 motion from the accelerometer window (n, 3).

    Uses the standard deviation of the acceleration magnitude (gravity drops out).
    `full_scale` is the std that counts as "1.0"; 2.0 m/s^2 is a guess that must be tuned on
    real recordings (T-21). The earable's accelerometer gives m/s^2 (confirmed in T-02).
    """
    if acc_xyz.shape[0] < 5:
        return 0.0
    mag = np.linalg.norm(acc_xyz, axis=1)
    return float(np.clip(np.std(mag) / full_scale, 0.0, 1.0))


def remove_motion(ppg_bp: np.ndarray, acc_xyz: np.ndarray, fs: float) -> np.ndarray:
    """Subtract the part of the PPG that a linear mix of the band-passed accelerometer explains.

    A cheap stand-in for the adaptive noise canceller in the phone app (`_MultiReferenceMotionCanceler`).
    """
    if acc_xyz.shape[0] != ppg_bp.shape[0] or ppg_bp.shape[0] < 40:
        return ppg_bp
    refs = np.column_stack([bandpass(acc_xyz[:, i], fs, *BEAT_BAND_HZ) for i in range(acc_xyz.shape[1])])
    coef, *_ = np.linalg.lstsq(refs, ppg_bp, rcond=None)
    return ppg_bp - (refs * coef).sum(axis=1)  # no `@`: spurious matmul warnings on some numpy/macOS builds


def perfusion_index(ppg_raw: np.ndarray, fs: float) -> float:
    """AC/DC ratio of the raw PPG. Near zero means no skin contact (earphone out of the ear)."""
    dc = float(np.mean(np.abs(ppg_raw)))
    if dc <= 1e-9:
        return 0.0
    return float(np.std(bandpass(ppg_raw, fs, *BEAT_BAND_HZ)) / dc)


def spectral_hr(x: np.ndarray, fs: float) -> tuple[float | None, float]:
    """Dominant frequency in the heart-rate band, and how concentrated the power is around it.

    Returns (bpm or None, concentration 0..1). Concentration = share of the 0.5..5 Hz power that
    sits at the peak (+-0.2 Hz) and its second harmonic. About 0.8+ for a clean pulse, about 0.2 for noise.
    """
    n_in = len(x)
    if n_in < int(4 * fs):
        return None, 0.0
    xw = (x - np.mean(x)) * np.hanning(n_in)
    n_fft = 1 << int(np.ceil(np.log2(n_in * 8)))
    power = np.abs(np.fft.rfft(xw, n_fft)) ** 2
    f = np.fft.rfftfreq(n_fft, 1.0 / fs)
    band = (f >= HR_BAND_HZ[0]) & (f <= HR_BAND_HZ[1])
    wide = (f >= 0.5) & (f <= min(5.0, fs / 2 * 0.95))
    if not band.any() or power[wide].sum() <= 0:
        return None, 0.0
    fp = f[band][np.argmax(power[band])]
    near = ((np.abs(f - fp) <= 0.2) | (np.abs(f - 2 * fp) <= 0.3)) & wide
    return float(fp * 60.0), float(power[near].sum() / power[wide].sum())


def spectral_quality(concentration: float) -> float:
    """Map spectral concentration to 0..1 (0.2 is noise level, 0.7 is clearly periodic)."""
    return float(np.clip((concentration - 0.2) / 0.5, 0.0, 1.0))


def detect_beats(x_bp: np.ndarray, fs: float) -> np.ndarray:
    """Beat (systolic peak) times in seconds from the window start, refined to sub-sample accuracy.

    At 50 Hz one sample is 20 ms, which would swamp HRV, so each peak is refined by parabolic interpolation.
    """
    if len(x_bp) < int(3 * fs) or np.std(x_bp) <= 0:
        return np.array([])
    peaks, _ = sps.find_peaks(x_bp, distance=max(1, int(0.3 * fs)), prominence=0.3 * np.std(x_bp))
    times = []
    for p in peaks:
        if 0 < p < len(x_bp) - 1:
            y0, y1, y2 = x_bp[p - 1], x_bp[p], x_bp[p + 1]
            denom = y0 - 2 * y1 + y2
            shift = 0.5 * (y0 - y2) / denom if denom != 0 else 0.0
            times.append((p + float(np.clip(shift, -1, 1))) / fs)
    return np.array(times)


def clean_intervals(beat_times: np.ndarray) -> np.ndarray:
    """Inter-beat intervals in seconds. Drops physiologically impossible ones and ones far from the median."""
    if len(beat_times) < 3:
        return np.array([])
    ibi = np.diff(beat_times)
    ibi = ibi[(ibi >= 0.33) & (ibi <= 1.5)]
    if len(ibi) < 2:
        return np.array([])
    med = np.median(ibi)
    return ibi[np.abs(ibi - med) <= 0.3 * med]


def interval_regularity(beat_times: np.ndarray) -> float:
    """Share (0..1) of inter-beat intervals that are plausible and close to the median.

    A real pulse gives about 0.9 or more. Noise, which still has spectral peaks, gives much less.
    """
    if len(beat_times) < 4:
        return 0.0
    ibi = np.diff(beat_times)
    med = np.median(ibi)
    return float(np.mean((ibi >= 0.33) & (ibi <= 1.5) & (np.abs(ibi - med) <= 0.25 * med)))


def hr_from_intervals(ibi: np.ndarray) -> float | None:
    if len(ibi) < 2:
        return None
    hr = 60.0 / float(np.median(ibi))
    return hr if 40.0 <= hr <= 200.0 else None


def rmssd_ms(beat_times: np.ndarray) -> float | None:
    """RMSSD in ms from consecutive intervals only (a gap or a bad beat breaks the chain, as it should)."""
    if len(beat_times) < 9:
        return None
    ibi = np.diff(beat_times)
    ok = (ibi >= 0.33) & (ibi <= 1.5)
    diffs = [ibi[i + 1] - ibi[i] for i in range(len(ibi) - 1) if ok[i] and ok[i + 1]]
    if len(diffs) < 6:
        return None
    # An ectopic or missed beat gives a huge jump; drop jumps over 200 ms.
    diffs = [d for d in diffs if abs(d) < 0.2]
    if len(diffs) < 6:
        return None
    value = float(np.sqrt(np.mean(np.square(diffs))) * 1000.0)
    return value if 2.0 <= value <= 300.0 else None


def respiration_rate(ppg_raw: np.ndarray, fs: float) -> float | None:
    """Breaths per minute from the slow baseline modulation of the PPG. Needs about 30 s of data."""
    if len(ppg_raw) < int(25 * fs):
        return None
    # Decimate to 10 Hz first: the band is tiny and a narrow filter at 50 Hz is numerically poor.
    factor = max(1, int(round(fs / 10.0)))
    x = sps.decimate(ppg_raw - np.mean(ppg_raw), factor, zero_phase=True) if factor > 1 else ppg_raw
    fs2 = fs / factor
    x = bandpass(x, fs2, *RESP_BAND_HZ, order=2)
    n_fft = 1 << int(np.ceil(np.log2(len(x) * 8)))
    power = np.abs(np.fft.rfft(x * np.hanning(len(x)), n_fft)) ** 2
    f = np.fft.rfftfreq(n_fft, 1.0 / fs2)
    band = (f >= RESP_BAND_HZ[0]) & (f <= RESP_BAND_HZ[1])
    if not band.any() or power[band].sum() <= 0:
        return None
    fp = f[band][np.argmax(power[band])]
    near = band & (np.abs(f - fp) <= 0.06)
    if power[near].sum() < 0.5 * power[band].sum():  # no clear peak
        return None
    return float(fp * 60.0)
