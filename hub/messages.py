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
    action: Literal["im_ok", "call"]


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


@dataclass
class CallRequest:
    ts: float
    reason: str  # "no answer after a fall" | "call button"
