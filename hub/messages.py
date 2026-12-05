"""Hub-side messages. Mirrors `docs/INTERFACES.md`; EarableFeatures lives in `earable/messages.py`.

If you change a field here, change the doc in the same commit (AGENTS.md rule 4).
"""
from dataclasses import dataclass
from typing import Literal, Optional


@dataclass
class StressEvent:
    ts: float
    level: Literal["low", "medium", "high"]
    score: float  # 0..1
    reason: str


@dataclass
class FallEvent:
    ts: float
    confidence: float  # 0..1
    source: Literal["camera", "imu"]


@dataclass
class UiAction:
    ts: float
    action: Literal["im_ok", "call", "check_in", "relax", "describe"]


@dataclass
class SpeakRequest:
    ts: float
    text: str
    priority: Literal["normal", "urgent"] = "normal"
    interrupt: bool = False


@dataclass
class UiState:
    ts: float
    mode: Literal["ok", "stress", "breathing", "fall_alert", "calling", "guiding"]
    message: str
    hr_bpm: Optional[float] = None
    countdown_s: Optional[int] = None
    expression: Optional[Literal["neutral", "happy", "listening", "calm", "concerned"]] = None
    gaze_x: Optional[float] = None  # -1 .. 1, left to right as you look at the screen; None: nobody in view


@dataclass
class PresenceEvent:
    ts: float
    x: float  # horizontal position of the person in the camera image, -1 (left) .. 1 (right)


@dataclass
class CallRequest:
    ts: float
    reason: str  # "no answer after a fall" | "call button"
