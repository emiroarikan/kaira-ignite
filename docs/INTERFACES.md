# Interfaces

The contracts between modules. If you change anything here, do it in the same commit as the code change and add a line to the log in `PROGRESS.md`.

## Transport

For now everything runs in one process. The hub owns an `asyncio` event bus; modules publish and subscribe to the message types below. If we later split processes, the same messages go over JSON (local WebSocket or ZeroMQ, to be decided in `DECISIONS.md`).

All timestamps are `ts: float`, Unix seconds on the hub's clock. Optional fields may be `None`. The earable's own timestamps (microseconds, device clock) are converted on arrival; if in doubt, stamp a message with the hub's `time.time()` when it arrives. The decision logic compares message times with its own clock, so a skewed `ts` delays or hides alerts.

## Messages

```python
from dataclasses import dataclass
from typing import Literal, Optional

# earable -> hub: not used. The pipeline sends SignalChunk and EarableFeatures instead; kept for reference
@dataclass
class EarableSample:
    ts: float
    hr_bpm: Optional[float] = None
    spo2_pct: Optional[float] = None
    skin_temp_c: Optional[float] = None
    acc: Optional[tuple[float, float, float]] = None   # m/s^2
    gyro: Optional[tuple[float, float, float]] = None  # deg/s
    rssi_dbm: Optional[float] = None                   # as seen by the hub

# earable -> hub: raw signal chunks. Confirmed on our device in T-02 (docs/earable-device.md):
# the relay sends one sample per event (device timestamp in microseconds), so the reader groups
# samples into chunks. Demo rates: ppg.* and acc/gyro/mag 50 Hz, optical_temp 4 Hz.
# The firmware sends no heart rate, so we compute it ourselves from ppg.*
@dataclass
class SignalChunk:
    ts_start: float        # time of the first sample
    fs_hz: float           # sampling rate of this channel
    channel: str           # "ppg.red", "ppg.ir", "ppg.green", "ppg.ambient", "acc.x", "gyro.x", "mag.x",
                           # "bone_acc.x", "optical_temp", "mic.inner", "mic.outer" (names follow open-wearables)
    samples: list[float]

# earable (signal processing) -> hub: derived features, about once per second. In use: earable/messages.py,
# read by hub/brain.py. No PPG for 2 s (stream dropout): hr_bpm is None and quality 0
@dataclass
class EarableFeatures:
    ts: float
    hr_bpm: Optional[float] = None
    hrv_rmssd_ms: Optional[float] = None
    resp_rate_bpm: Optional[float] = None
    motion_level: Optional[float] = None   # 0..1, from IMU
    quality: float = 0.0                   # 0..1, trust in the PPG-derived values

# hub (decision logic) -> everyone
@dataclass
class StressEvent:
    ts: float
    level: Literal["low", "medium", "high"]
    score: float          # 0..1
    reason: str           # e.g. "HR 32% over baseline for 60 s"

# vision or earable IMU -> hub
@dataclass
class FallEvent:
    ts: float
    confidence: float     # 0..1
    source: Literal["camera", "imu"]

# earable / hub -> hub
@dataclass
class ZoneEvent:
    ts: float
    zone: str             # e.g. "near_station", "far", "kitchen"
    confidence: float

# ui -> hub: button presses on the touchscreen
@dataclass
class UiAction:
    ts: float
    action: Literal["im_ok", "call"]   # "call" is sent after a 2 s press-and-hold; "im_ok" also cancels a call
    # proposed (T-19, optional): "describe" asks the camera what is in front of the person

# hub -> notifier: start the emergency call (T-18). Demo version: simulated call and an alert to a teammate
@dataclass
class CallRequest:
    ts: float
    reason: str           # "no answer after a fall" | "call button"

# voice (speech to text) -> hub
@dataclass
class UserUtterance:
    ts: float
    text: str

# hub -> voice
@dataclass
class SpeakRequest:
    ts: float
    text: str
    priority: Literal["normal", "urgent"] = "normal"
    interrupt: bool = False   # stop whatever is playing

# hub -> ui
@dataclass
class UiState:
    ts: float
    mode: Literal["ok", "stress", "breathing", "fall_alert", "calling", "guiding"]
    message: str
    hr_bpm: Optional[float] = None
    countdown_s: Optional[int] = None   # fall_alert: seconds until the call starts; the hub owns the timer
    # proposed (T-19, optional): mode "describe" shows `message` (scene description) in large text
```

## Voice backends

```python
from typing import Protocol

class TTS(Protocol):
    def synth(self, text: str) -> bytes:
        """Return WAV bytes."""

class STT(Protocol):
    def transcribe(self, wav: bytes) -> str: ...
```

Backends: `piper` (default), `espeak`, `kokoro` (to try), `mock`. All run on the Jetson. The backend is chosen by `TTS_BACKEND` / `STT_BACKEND` in `.env`; see DECISIONS.md D-007. Playback stays separate from synthesis, so any backend can play through the station speaker.

## Mock rule

Every module that produces messages must have a mock that emits realistic fake data, for example a heart rate drifting around 70 bpm with a spike on a key press. The full demo flow must be runnable with `python -m hub --mock`.
