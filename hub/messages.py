"""Hub-side messages. Mirrors `docs/INTERFACES.md`; EarableFeatures lives in `earable/messages.py`.

If you change a field here, change the doc in the same commit (AGENTS.md rule 4).
"""
from dataclasses import dataclass, field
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
    action: Literal["im_ok", "call", "check_in", "relax", "describe", "find", "touch"]
    target: Optional[str] = None  # "find": what to look for, a COCO label such as "cup" or "cell phone"
    # "touch": the face was tapped; nothing happens except that the person faces the station (heading aligned)


@dataclass
class SpeakRequest:
    ts: float
    text: str
    priority: Literal["normal", "urgent"] = "normal"
    interrupt: bool = False


@dataclass
class UiState:
    ts: float
    mode: Literal["ok", "stress", "breathing", "fall_alert", "calling", "guiding", "describe", "find"]
    message: str
    hr_bpm: Optional[float] = None
    countdown_s: Optional[int] = None
    expression: Optional[Literal["neutral", "happy", "listening", "calm", "concerned"]] = None
    gaze_x: Optional[float] = None  # -1 .. 1, left to right as you look at the screen; None: nobody in view
    scene: Optional[list[dict]] = None  # "describe": [{"label", "x", "distance_m"}], x in screen coordinates
    pointer: Optional[dict] = None      # "find": {"label", "x", "distance_m", "age_s", "right_m", "forward_m", "guiding"}, or None


@dataclass
class PresenceEvent:
    ts: float
    x: float  # horizontal position of the person in the camera image, -1 (left) .. 1 (right)
    distance_m: Optional[float] = None  # from stereo depth; None without depth


@dataclass
class HeadOrientation:
    ts: float
    yaw_deg: float          # relative head yaw from the earphone IMU, unwrapped; + = turned LEFT (earable/heading.py)
    still: bool = True      # the head is not turning right now
    mag_ok: bool = False    # the compass correction is active (field looks undisturbed)


@dataclass
class LlmRequest:
    ts: float
    ref: int  # the reply carries it back; only the newest request is answered
    kind: str  # "describe" | "chat" | "vision" (a visual fallback)
    text: str               # describe: the template answer (the facts); chat: what the person said
    fallback: str  # said instead when the model is off, slow or fails
    context: str = ""  # chat/vision: recent dialogue and room context
    frame: bytes | None = (
        None  # vision: one recent JPEG, attached just before the request
    )


@dataclass
class LlmReply:
    ts: float
    ref: int
    kind: str
    text: str               # the model's words, or the fallback
    from_model: bool = False


@dataclass
class EarableButton:
    ts: float               # the earphone's button was pressed (one event per press; earable/phone_ws.py)


@dataclass
class UserUtterance:
    ts: float
    text: str  # what the station's microphone heard, already transcribed (voice/listen.py)


@dataclass
class SeenObject:
    label: str                 # COCO label, e.g. "cup", "cell phone", "chair"
    confidence: float          # 0..1
    x: float                   # centre in the camera image, -1 (left) .. 1 (right)
    distance_m: Optional[float] = None  # from stereo depth; None without depth
    box: Optional[tuple[float, float, float, float]] = None  # xmin, ymin, xmax, ymax in the image, 0..1; None: unknown


@dataclass
class SceneSnapshot:
    ts: float
    objects: list[SeenObject] = field(default_factory=list)  # everything seen in this frame, people included


@dataclass
class CallRequest:
    ts: float
    reason: str  # "no answer after a fall" | "call button"
