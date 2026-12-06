# Interfaces

The contracts between modules. If you change anything here, do it in the same commit as the code change and add a line to the log in `PROGRESS.md`.

## Transport

For now everything runs in one process. The hub owns an `asyncio` event bus; modules publish and subscribe to the message types below. If we later split processes, the same messages go over JSON (local WebSocket or ZeroMQ, to be decided in `DECISIONS.md`).

All timestamps are `ts: float`, Unix seconds on the hub's clock. Optional fields may be `None`. The earable's own timestamps (microseconds, device clock) are converted on arrival; if in doubt, stamp a message with the hub's `time.time()` when it arrives. The decision logic compares message times with its own clock, so a skewed `ts` delays or hides alerts.

## Messages

```python
from dataclasses import dataclass
from typing import Literal, Optional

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

# earable -> hub: which way the head is turned (earable/heading.py), about 5 times a second. Yaw from the gyroscope
# about gravity (independent of how the earphone sits), optionally corrected by the magnetometer (off by default, EARABLE_MAG_GAIN).
# Relative only: the hub aligns it to the room when the person taps the screen (they face the station then), using
# where the camera on the station sees them. Mock: keys [ and ] turn the fake head 90 degrees left/right.
@dataclass
class HeadOrientation:
    ts: float
    yaw_deg: float        # unwrapped; + = turned to the LEFT (counter-clockwise seen from above)
    still: bool = True    # not turning right now
    mag_ok: bool = False  # compass correction active

# hub -> llm -> hub: the scoped language model (hub/llm.py, D-018, LLM_BACKEND=templates|elevenlabs|claude|mock). Only two
# text request kinds: "describe" rewords the factual template and "chat" answers unmatched speech. An optional
# "vision" fallback accepts a fresh JPEG with a room question or a request for an object the hub has not seen.
# Help, falls, calls, reminders, heart-rate values and metric guidance stay with the hub.
# The hub uses the fallback if the model fails or exceeds its deadline. Vision gets at least five seconds.
# The hub drops older replies when the user asks a newer question, says "stop", or changes mode.
@dataclass
class LlmRequest:
    ts: float
    ref: int              # comes back in the reply
    kind: str             # "describe" | "chat" | "vision"
    text: str             # describe: the template answer; chat: what the person said
    fallback: str         # said instead when there is no model answer in time
    context: str = ""     # chat/vision: recent dialogue and room context
    frame: bytes | None = None  # vision: one recent JPEG, attached just before the request

@dataclass
class LlmReply:
    ts: float
    ref: int
    kind: str
    text: str             # the model's words or the fallback
    from_model: bool = False

# earable -> hub: the earphone's button was pressed (through the phone relay's `button_events`). The hub: "I'm okay"
# during a fall alert (not during a call), closes an open answer or breathing, "done" to a reminder, otherwise
# "Yes? I'm listening." (a reply needs no wake word then). Mock: debug key b.
@dataclass
class EarableButton:
    ts: float

# vision -> hub: a person is in view (T-26, D-013). Sent a few times per second while someone is seen,
# nothing while nobody is. No events for a while means the person left; the next one is an arrival
# (the companion greets them). Mock: debug key 8 in `python -m hub --mock`
@dataclass
class PresenceEvent:
    ts: float
    x: float              # horizontal position in the camera image, -1 (left) .. 1 (right)
    distance_m: Optional[float] = None   # from stereo depth (OAK-D); None without depth

# vision -> hub: what the camera sees, about once per second (T-19 describe, "find my ..." memory).
# Coordinates are the camera's: x = -1 is the left of the image. The hub mirrors x for anything shown
# or said to the person, because the camera faces them: image left is the person's right.
@dataclass
class SeenObject:
    label: str            # COCO label, e.g. "cup", "cell phone", "chair", "person"
    confidence: float     # 0..1
    x: float              # centre in the camera image, -1 (left) .. 1 (right)
    distance_m: Optional[float] = None   # from stereo depth; None without depth
    box: Optional[tuple[float, float, float, float]] = None  # xmin, ymin, xmax, ymax, image 0..1 (top-left
                                         # origin); used for "on the table" and sizes. None: unknown

@dataclass
class SceneSnapshot:
    ts: float
    objects: list[SeenObject]   # everything seen in this frame; empty list: nothing seen

# ui -> hub: button presses on the touchscreen
@dataclass
class UiAction:
    ts: float
    action: Literal["im_ok", "call", "check_in", "relax", "describe", "find", "touch"]
    target: Optional[str] = None   # "find": COCO label to look for, e.g. "cup", "cell phone", "remote"
    # "touch": the robot face was tapped (the page plays its own reaction); the hub only aligns the earphone heading,
    # since whoever taps the screen faces the station.
    # "call" is sent after a 2 s press-and-hold; "im_ok" also cancels a call or ends a breathing session.
    # "check_in": the person asks how they are doing; "relax": starts a breathing session (T-26, D-013).
    # "describe" (T-19): what does the camera see right now; the hub answers from the latest SceneSnapshot.
    # "find": where did the station last see `target`; the hub answers from its memory of snapshots

# hub -> notifier: start the emergency call (T-18). Demo version: simulated call and an alert to a teammate
@dataclass
class CallRequest:
    ts: float
    reason: str           # "no answer after a fall" | "call button"

# voice (speech to text) -> hub. The station microphone listens all the time (voice/listen.py, `--listen`);
# hub/intent.py turns the text into an intent. The brain acts only on the wake word ("Jonathan, ..."), a reply
# within `listen_window_s` after the station finished speaking, or an emergency ("help", "I fell"), which starts the
# fall flow. While the station speaks the microphone passes only "stop" ("stop", "be quiet", "that's enough"), which
# cuts the speech off at once (barge-in); during a fall alert or a call "stop" means "I'm okay".
# Speech the rules do not understand can go to an intent router first (hub/intent_router.py, INTENT_BACKEND=rules|fuzzy|gemma, D-024):
# it can only produce describe, find, check_in or relax, and its result is parsed again by the rules. Safety words never go through it.
# The earphone's own microphone cannot stream through the phone app (record-only), so it is not used.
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
# text "" with interrupt=True only stops ("stop" from the person): nothing is spoken, the screen gets speak "".

# hub -> ui
@dataclass
class UiState:
    ts: float
    mode: Literal["ok", "stress", "breathing", "fall_alert", "calling", "guiding", "describe", "find"]
    message: str                        # "describe" / "find": the spoken answer, shown in large text
    hr_bpm: Optional[float] = None
    countdown_s: Optional[int] = None   # fall_alert: seconds until the call starts; the hub owns the timer
    expression: Optional[Literal["neutral", "happy", "listening", "calm", "concerned"]] = None
                                        # companion face (D-013); None: the screen picks one from the mode
    gaze_x: Optional[float] = None      # where the face looks, -1 .. 1, left to right as you look at the screen.
                                        # The hub mirrors PresenceEvent.x (the camera faces the person), so the
                                        # eyes follow them. None: nobody in view, the eyes wander
    scene: Optional[list[dict]] = None  # "describe" and "find": the live room map from the hub's digital twin (hub/world.py),
                                        # refreshed every second while the screen is open:
                                        # [{"id": int, "label": str, "x": float, "distance_m": float | None,
                                        #   "visible": bool, "age_s": float, "moved": bool}]
                                        # x in screen coordinates like gaze_x (already mirrored). id is stable per
                                        # thing; visible False = remembered (out of sight); moved = moved in the last 6 s.
                                        # The map is the station's top view (the camera is on the station). The person
                                        # it talks to comes first with "you": True, label "you", at their position,
                                        # "facing_deg" (screen degrees, 0 = up/away from the station, clockwise) and
                                        # "aligned" (True when that direction comes from the earphone, not assumed).
                                        # Also "describe" and "find" (05 Dec, T-32): metric top view "lat_m" (sideways,
                                        # + = right as seen facing the station) and "dep_m" (metres from the station),
                                        # None without depth; "near" (furniture label) and "on" (bool) when next to /
                                        # on furniture; "w_m" real width when the box is known; "target": True for the
                                        # thing "find" looks for (always in the list). At most 10 things plus "you".
    pointer: Optional[dict] = None      # "find": {"label", "x", "distance_m", "age_s", "right_m", "forward_m",
                                        # "guiding"} where it was last seen, screen coordinates; None: never seen.
                                        # right_m / forward_m: where it is from where the PERSON stands (metres,
                                        # right of the person / the way they face: towards the station, or where the
                                        # earphone says when "aligned" is True); None when the person was not
                                        # in view with a distance. guiding: the hub is walking the person to it
                                        # and sends fresh right_m / forward_m every second
```

## Voice backends

```python
from typing import AsyncIterable, Protocol

class TTS(Protocol):
    def synth(self, text: str) -> bytes:
        """Return WAV bytes."""

class STT(Protocol):
    def transcribe(self, pcm: "np.ndarray") -> str: ...   # mono float32 -1..1 at 16 kHz -> text ("" for nothing)

class StreamingSTT(Protocol):
    async def transcribe_stream(self, chunks: "AsyncIterable[np.ndarray]") -> str: ...
    # stream mono float32 -1..1 at 16 kHz, return only the final text
```

The live demo selects `elevenlabs` for `STT_BACKEND`, `LLM_BACKEND` and `TTS_BACKEND` (D-022). Scribe streams from either microphone source through the listener. Only a final transcript reaches the hub as `UserUtterance`. For speech playback, the station plays uncached ElevenLabs PCM as it arrives on ALSA and keeps a WAV cache. Whisper (`STT_BACKEND=whisper`) and local synthesis such as Piper remain selectable. The mock path runs without credentials.

## Mock rule

Every module that produces messages must have a mock that emits realistic fake data, for example a heart rate drifting around 70 bpm with a spike on a key press. The full demo flow must be runnable with `python -m hub --mock`.

## Screen WebSocket (`ui/server.py` <-> `ui/static/index.html`, path `/ws`)

hub -> page:
- `{"type": "state", ...UiState fields, "debug": bool}`: the current screen; sent on every change and to new clients.
- `{"type": "speak", "text": str, "urgent": bool}`: a sentence starts playing (mouth moves, caption). Empty
  text: the speech was cut off ("stop"), so the mouth and the caption stop.
- `{"type": "heard", "text": str}`: what the microphone understood (shown as "You said ...").
- `{"type": "listening", "on": bool}`: someone is speaking right now (ear badge, listening face).
- `{"type": "notice", "text": str}`: a status line for the calling screen ("Your family has been notified", hub/notify.py).

page -> hub:
- `{"type": "action", "action": UiAction.action, "target": str?}`: a button.
- `{"type": "debug", "mode": str}`: debug keys (mock and live runs).
- `{"type": "say", "text": str}`: typed text handled exactly like speech (key `t`; demo backup for a loud hall).

