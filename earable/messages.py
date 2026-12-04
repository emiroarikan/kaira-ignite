"""Messages of the earable module. Mirrors `docs/INTERFACES.md` (SignalChunk, EarableFeatures).

If you change a field here, change the doc in the same commit (AGENTS.md rule 4).
"""
from dataclasses import dataclass
from typing import Optional


@dataclass
class SignalChunk:
    ts_start: float  # time of the first sample, seconds
    fs_hz: float  # sampling rate of this channel
    channel: str  # "ppg.green", "ppg.ir", "ppg.red", "ppg.ambient", "acc.x", "acc.y", "acc.z", ...
    samples: list[float]


@dataclass
class EarableFeatures:
    ts: float
    hr_bpm: Optional[float] = None
    hrv_rmssd_ms: Optional[float] = None
    resp_rate_bpm: Optional[float] = None
    motion_level: Optional[float] = None  # 0..1, from the IMU
    quality: float = 0.0  # 0..1, trust in the PPG-derived values
